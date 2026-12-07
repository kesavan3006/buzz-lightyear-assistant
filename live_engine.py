"""Gemini Live session manager: bidirectional audio, tools, screen vision, resumption."""
import asyncio
import json
import queue
import threading
import time
from typing import Callable, Optional

import pyaudio
from google import genai
from google.genai import types

import config
from overlay import (
    STATUS_ERROR,
    STATUS_LISTENING,
    STATUS_READY,
    STATUS_SPEAKING,
    STATUS_THINKING,
    BuzzOverlay,
)
from tools import TOOL_FUNCTIONS, capture_screen_jpeg

MAX_FAILURES = 3


class BuzzLiveEngine:
    """Owns one Gemini Live conversation at a time. Must be used from a single asyncio loop."""

    def __init__(
        self,
        overlay: BuzzOverlay,
        on_session_end: Optional[Callable[[], None]] = None,
    ) -> None:
        self.overlay = overlay
        self.on_session_end = on_session_end
        self.client = genai.Client(
            api_key=config.GEMINI_API_KEY, http_options={"api_version": "v1beta"}
        )
        self._tools = self._build_tools()
        self._resume_handle: Optional[str] = self._load_handle()

        self._task: Optional[asyncio.Task] = None
        self._pa: Optional[pyaudio.PyAudio] = None
        self._in_stream = None
        self._out_stream = None
        self._mic_q: Optional[asyncio.Queue] = None
        self._out_q: "queue.Queue[bytes]" = queue.Queue()
        self._mic_thread: Optional[threading.Thread] = None
        self._player_thread: Optional[threading.Thread] = None
        self._threads_stop = threading.Event()

        self._state = STATUS_READY[0]
        self._speaking = False
        self._turn_done = True
        self._awaiting_reply = False
        self._last_user_speech = 0.0
        self._last_activity = time.monotonic()
        self._got_message = False

    # ------------------------------------------------------------------ public
    @property
    def active(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start_session(self) -> None:
        """Open the mic/speakers and connect to Gemini Live in the background."""
        if self.active:
            return
        self._task = asyncio.create_task(self._run(), name="buzz-live-session")

    async def stop_session(self) -> None:
        """Cancel the session and wait until streams are fully torn down."""
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                print(f"[live] Error while stopping: {exc}")
        self._task = None

    # ------------------------------------------------------------ setup helpers
    def _build_tools(self) -> list:
        tools = []
        try:
            declarations = [
                types.FunctionDeclaration.from_callable(client=self.client, callable=fn)
                for fn in TOOL_FUNCTIONS.values()
            ]
            tools.append(types.Tool(function_declarations=declarations))
        except Exception as exc:
            print(f"[live] Declaring tools via callables instead ({exc}).")
            tools.extend(TOOL_FUNCTIONS.values())
        return tools

    def _build_config(self) -> types.LiveConnectConfig:
        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            system_instruction=types.Content(parts=[types.Part(text=config.SYSTEM_PROMPT)]),
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=config.VOICE_NAME)
                )
            ),
            tools=self._tools,
            input_audio_transcription=types.AudioTranscriptionConfig(),
            context_window_compression=types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow()
            ),
            session_resumption=types.SessionResumptionConfig(handle=self._resume_handle),
        )

    def _load_handle(self) -> Optional[str]:
        try:
            data = json.loads(config.SESSION_HANDLE_FILE.read_text(encoding="utf-8"))
            if time.time() - float(data.get("saved_at", 0)) < config.SESSION_HANDLE_MAX_AGE_SEC:
                return data.get("handle") or None
        except Exception:
            pass
        return None

    def _save_handle(self, handle: Optional[str]) -> None:
        self._resume_handle = handle
        try:
            if handle:
                config.SESSION_HANDLE_FILE.write_text(
                    json.dumps({"handle": handle, "saved_at": time.time()}), encoding="utf-8"
                )
            elif config.SESSION_HANDLE_FILE.exists():
                config.SESSION_HANDLE_FILE.unlink()
        except Exception as exc:
            print(f"[live] Could not persist session handle: {exc}")

    def _set(self, status: tuple) -> None:
        self._state = status[0]
        self.overlay.set_status(*status)

    def _touch(self) -> None:
        self._last_activity = time.monotonic()

    # ------------------------------------------------------------ session driver
    async def _run(self) -> None:
        failures = 0
        errored = False
        try:
            self._open_audio()
            self._set(STATUS_LISTENING)
            self._touch()
            while True:
                try:
                    reconnect = await self._connect_once()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    failures += 1
                    print(f"[live] Connection problem ({failures}/{MAX_FAILURES}): {exc}")
                    if not self._got_message:
                        self._save_handle(None)  # handle was probably stale
                    if failures >= MAX_FAILURES:
                        errored = True
                        break
                    await asyncio.sleep(1.0)
                    continue
                if not reconnect:
                    break
                failures = 0
            if errored:
                self._set(STATUS_ERROR)
                await asyncio.sleep(2.0)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"[live] Session error: {exc}")
            self._set(STATUS_ERROR)
            await asyncio.sleep(2.0)
        finally:
            await self._teardown()
            self._set(STATUS_READY)
            if self.on_session_end is not None:
                try:
                    self.on_session_end()
                except Exception as exc:
                    print(f"[live] on_session_end error: {exc}")

    async def _connect_once(self) -> bool:
        """Run one WebSocket connection. Returns True if we should reconnect (go_away)."""
        self._got_message = False
        async with self.client.aio.live.connect(model=config.MODEL, config=self._build_config()) as session:
            tasks = [
                asyncio.create_task(self._send_audio(session)),
                asyncio.create_task(self._receive(session)),
                asyncio.create_task(self._watchdog()),
            ]
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        for t in done:
            if t.cancelled():
                continue
            if t.exception() is not None:
                raise t.exception()
        return any((not t.cancelled()) and t.result() == "reconnect" for t in done)

    # ------------------------------------------------------------------ audio I/O
    def _open_audio(self) -> None:
        self._pa = pyaudio.PyAudio()
        self._in_stream = self._pa.open(
            format=pyaudio.paInt16, channels=1, rate=config.IN_RATE,
            input=True, frames_per_buffer=config.CHUNK,
        )
        self._out_stream = self._pa.open(
            format=pyaudio.paInt16, channels=1, rate=config.OUT_RATE,
            output=True, frames_per_buffer=config.CHUNK,
        )
        self._mic_q = asyncio.Queue(maxsize=64)
        self._out_q = queue.Queue()
        self._threads_stop.clear()
        self._speaking = False
        self._turn_done = True
        self._awaiting_reply = False

        loop = asyncio.get_running_loop()
        self._mic_thread = threading.Thread(
            target=self._mic_worker, args=(loop,), name="BuzzMic", daemon=True
        )
        self._player_thread = threading.Thread(target=self._player_worker, name="BuzzPlayer", daemon=True)
        self._mic_thread.start()
        self._player_thread.start()

    def _mic_worker(self, loop: asyncio.AbstractEventLoop) -> None:
        while not self._threads_stop.is_set():
            try:
                data = self._in_stream.read(config.CHUNK, exception_on_overflow=False)
            except Exception as exc:
                if not self._threads_stop.is_set():
                    print(f"[live] Mic read error: {exc}")
                break
            try:
                loop.call_soon_threadsafe(self._push_mic, data)
            except RuntimeError:
                break  # loop closed

    def _push_mic(self, data: bytes) -> None:
        q = self._mic_q
        if q is None:
            return
        if q.full():
            try:
                q.get_nowait()  # drop oldest to stay real-time
            except asyncio.QueueEmpty:
                pass
        try:
            q.put_nowait(data)
        except asyncio.QueueFull:
            pass

    def _player_worker(self) -> None:
        while not self._threads_stop.is_set():
            try:
                data = self._out_q.get(timeout=0.1)
            except queue.Empty:
                if self._speaking and self._turn_done:
                    self._speaking = False
                    self._set(STATUS_LISTENING)
                continue
            try:
                self._out_stream.write(data)
            except Exception as exc:
                if not self._threads_stop.is_set():
                    print(f"[live] Playback error: {exc}")
                break

    def _flush_playback(self) -> None:
        try:
            while True:
                self._out_q.get_nowait()
        except queue.Empty:
            pass

    async def _teardown(self) -> None:
        """Stop worker threads first, then close streams (never close mid-read)."""
        self._threads_stop.set()
        for thread in (self._mic_thread, self._player_thread):
            if thread is not None and thread.is_alive():
                await asyncio.to_thread(thread.join, 1.5)
        self._mic_thread = None
        self._player_thread = None

        for stream in (self._in_stream, self._out_stream):
            if stream is None:
                continue
            try:
                stream.stop_stream()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
        self._in_stream = None
        self._out_stream = None

        if self._pa is not None:
            try:
                self._pa.terminate()
            except Exception:
                pass
            self._pa = None

        self._flush_playback()
        self._mic_q = None
        self._speaking = False

    # ------------------------------------------------------------------ session tasks
    async def _send_audio(self, session) -> str:
        mime = f"audio/pcm;rate={config.IN_RATE}"
        while True:
            data = await self._mic_q.get()
            await session.send_realtime_input(audio=types.Blob(data=data, mime_type=mime))

    async def _watchdog(self) -> str:
        """Ends the session after prolonged silence and drives the 'Thinking' state."""
        while True:
            await asyncio.sleep(0.3)
            now = time.monotonic()
            if not self._speaking and now - self._last_activity > config.IDLE_TIMEOUT_SEC:
                print("[live] Idle timeout - ending session.")
                return "end"
            if (
                self._awaiting_reply
                and not self._speaking
                and now - self._last_user_speech > 0.9
                and self._state != STATUS_THINKING[0]
            ):
                self._set(STATUS_THINKING)

    async def _receive(self, session) -> str:
        while True:
            seen = 0
            async for response in session.receive():
                seen += 1
                self._got_message = True
                self._touch()

                update = getattr(response, "session_resumption_update", None)
                if update is not None and update.new_handle:
                    self._save_handle(update.new_handle)

                if getattr(response, "go_away", None) is not None:
                    return "reconnect"

                if response.tool_call is not None:
                    await self._handle_tool_call(session, response.tool_call)

                content = response.server_content
                if content is None:
                    continue

                if content.interrupted:
                    self._flush_playback()
                    self._speaking = False
                    self._turn_done = True
                    self._awaiting_reply = False
                    self._set(STATUS_LISTENING)

                if content.input_transcription is not None and content.input_transcription.text:
                    self._awaiting_reply = True
                    self._last_user_speech = time.monotonic()
                    if not self._speaking:
                        self._set(STATUS_LISTENING)

                if content.model_turn is not None:
                    for part in content.model_turn.parts or []:
                        if part.inline_data is not None and part.inline_data.data:
                            if not self._speaking:
                                self._speaking = True
                                self._set(STATUS_SPEAKING)
                            self._turn_done = False
                            self._awaiting_reply = False
                            self._out_q.put(part.inline_data.data)

                if content.turn_complete:
                    self._turn_done = True
                    self._awaiting_reply = False
                    if not self._speaking and self._state == STATUS_THINKING[0]:
                        self._set(STATUS_LISTENING)

            if seen == 0:
                raise ConnectionError("Live session closed by server.")

    async def _handle_tool_call(self, session, tool_call) -> None:
        self._set(STATUS_THINKING)
        responses = []
        for call in tool_call.function_calls or []:
            name = call.name
            args = dict(call.args or {})
            fn = TOOL_FUNCTIONS.get(name)
            ok = True
            if fn is None:
                result, ok = f"Unknown tool: {name}", False
            else:
                try:
                    result = await asyncio.to_thread(fn, **args)
                except Exception as exc:
                    result, ok = f"Error running {name}: {exc}", False

            if name == "see_screen" and ok:
                try:
                    jpeg = await asyncio.to_thread(capture_screen_jpeg)
                    await session.send_realtime_input(
                        video=types.Blob(data=jpeg, mime_type="image/jpeg")
                    )
                except Exception as exc:
                    result = f"Screen capture failed: {exc}"

            responses.append(
                types.FunctionResponse(id=call.id, name=name, response={"result": str(result)})
            )
        self._touch()
        await session.send_tool_response(function_responses=responses)
