"""Always-listening Porcupine wake word + Ctrl+Space global hotkey."""
import os
import struct
import threading
import time
from typing import Callable

import keyboard
import pyaudio

import config

try:
    import pvporcupine
except ImportError:  # keeps hotkey-only mode working
    pvporcupine = None

HOTKEY = "ctrl+space"
DEBOUNCE_SEC = 1.0


class WakeWordListener:
    """Fires `on_trigger` on the wake words "Buzz" / "Buzz Lightyear" or on Ctrl+Space.

    pause() fully releases the microphone (blocks briefly until it is closed);
    resume() re-opens it. The hotkey stays active while paused.
    """

    def __init__(self, on_trigger: Callable[[], None]) -> None:
        self._on_trigger = on_trigger
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._released = threading.Event()
        self._released.set()  # no stream open yet
        self._thread: threading.Thread | None = None
        self._porcupine = None
        self._hotkey_handle = None
        self._last_fire = 0.0
        self._fire_lock = threading.Lock()

    # -- public --------------------------------------------------------------
    @property
    def wake_word_enabled(self) -> bool:
        return self._porcupine is not None

    def start(self) -> None:
        self._stop.clear()
        self._paused.clear()

        try:
            self._hotkey_handle = keyboard.add_hotkey(HOTKEY, self._fire)
            print(f"[wake] Hotkey ready: {HOTKEY}")
        except Exception as exc:
            print(f"[wake] Could not register hotkey ({exc}). Try running as Administrator.")

        self._porcupine = self._create_porcupine()
        if self._porcupine is None:
            print("[wake] Wake word disabled - running in hotkey-only mode.")
            return

        self._thread = threading.Thread(target=self._listen, name="BuzzWakeWord", daemon=True)
        self._thread.start()
        print("[wake] Listening for 'Buzz' / 'Buzz Lightyear'.")

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        if self._hotkey_handle is not None:
            try:
                keyboard.remove_hotkey(self._hotkey_handle)
            except Exception:
                pass
            self._hotkey_handle = None

    def pause(self) -> None:
        """Stop listening and release the mic (waits up to 1s for the stream to close)."""
        self._paused.set()
        if self._thread is not None and threading.current_thread() is not self._thread:
            self._released.wait(timeout=1.0)

    def resume(self) -> None:
        self._paused.clear()

    # -- internals -------------------------------------------------------------
    def _create_porcupine(self):
        if pvporcupine is None:
            print("[wake] pvporcupine is not installed.")
            return None
        if not config.PICOVOICE_ACCESS_KEY:
            print("[wake] PICOVOICE_ACCESS_KEY is missing.")
            return None
        paths = [config.BUZZ_PPN_PATH, config.BUZZ_LIGHTYEAR_PPN_PATH]
        missing = [p for p in paths if not os.path.isfile(p)]
        if missing:
            print(f"[wake] Wake word file(s) not found: {', '.join(missing)}")
            return None
        try:
            return pvporcupine.create(access_key=config.PICOVOICE_ACCESS_KEY, keyword_paths=paths)
        except Exception as exc:
            print(f"[wake] Porcupine failed to start: {exc}")
            return None

    def _fire(self) -> None:
        with self._fire_lock:
            now = time.monotonic()
            if now - self._last_fire < DEBOUNCE_SEC:
                return
            self._last_fire = now
        try:
            self._on_trigger()
        except Exception as exc:
            print(f"[wake] Trigger handler error: {exc}")

    @staticmethod
    def _close_stream(stream) -> None:
        try:
            stream.stop_stream()
        except Exception:
            pass
        try:
            stream.close()
        except Exception:
            pass

    def _listen(self) -> None:
        porcupine = self._porcupine
        frame_len = porcupine.frame_length
        pa = pyaudio.PyAudio()
        stream = None
        try:
            while not self._stop.is_set():
                if self._paused.is_set():
                    if stream is not None:
                        self._close_stream(stream)
                        stream = None
                    self._released.set()
                    time.sleep(0.05)
                    continue

                if stream is None:
                    try:
                        stream = pa.open(
                            rate=porcupine.sample_rate,
                            channels=1,
                            format=pyaudio.paInt16,
                            input=True,
                            frames_per_buffer=frame_len,
                        )
                        self._released.clear()
                    except Exception as exc:
                        print(f"[wake] Could not open microphone: {exc}")
                        time.sleep(1.0)
                        continue

                try:
                    pcm = stream.read(frame_len, exception_on_overflow=False)
                except Exception as exc:
                    print(f"[wake] Mic read error: {exc}")
                    self._close_stream(stream)
                    stream = None
                    self._released.set()
                    time.sleep(0.5)
                    continue

                samples = struct.unpack_from("h" * frame_len, pcm)
                if porcupine.process(samples) >= 0:
                    self._fire()
        finally:
            if stream is not None:
                self._close_stream(stream)
            pa.terminate()
            self._released.set()
            try:
                porcupine.delete()
            except Exception:
                pass
            self._porcupine = None
