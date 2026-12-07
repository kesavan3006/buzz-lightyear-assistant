"""Buzz Lightyear - entry point.

Qt overlay on the main thread, Gemini Live on a background asyncio loop,
wake word / hotkey toggling the live session.
"""
import asyncio
import signal
import sys
import threading

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

import config
from live_engine import BuzzLiveEngine
from overlay import BuzzOverlay
from wake_word import WakeWordListener


def main() -> int:
    if not config.GEMINI_API_KEY:
        print("GEMINI_API_KEY is missing. Copy .env.example to .env and fill it in.")
        return 1

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(True)
    overlay = BuzzOverlay()
    overlay.show()

    # Background asyncio loop for the Gemini Live engine.
    loop = asyncio.new_event_loop()
    loop_thread = threading.Thread(target=loop.run_forever, name="BuzzAsyncLoop", daemon=True)
    loop_thread.start()

    listener: WakeWordListener | None = None

    def on_session_end() -> None:
        # Live session finished (user stop, idle timeout, or error): give the mic back to the wake word.
        if listener is not None:
            listener.resume()

    engine = BuzzLiveEngine(overlay, on_session_end=on_session_end)
    toggle_lock = asyncio.Lock()

    async def toggle_session() -> None:
        async with toggle_lock:
            if engine.active:
                await engine.stop_session()
                if listener is not None:
                    listener.resume()
            else:
                if listener is not None:
                    await asyncio.to_thread(listener.pause)  # release the mic first
                await engine.start_session()

    def on_trigger() -> None:
        # Called from the Porcupine / keyboard threads.
        asyncio.run_coroutine_threadsafe(toggle_session(), loop)

    listener = WakeWordListener(on_trigger)
    listener.start()

    shutting_down = False

    def shutdown() -> None:
        nonlocal shutting_down
        if shutting_down:
            return
        shutting_down = True
        print("\nShutting down Buzz...")
        try:
            listener.stop()
        except Exception:
            pass
        try:
            asyncio.run_coroutine_threadsafe(engine.stop_session(), loop).result(timeout=5)
        except Exception:
            pass
        loop.call_soon_threadsafe(loop.stop)
        loop_thread.join(timeout=2)

    app.aboutToQuit.connect(shutdown)

    # Clean Ctrl+C: Qt blocks Python signal handling, so wake the interpreter regularly.
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    heartbeat = QTimer()
    heartbeat.start(200)
    heartbeat.timeout.connect(lambda: None)

    print("Buzz is ready. Say 'Buzz' or press Ctrl+Space. Press Ctrl+C or right-click the pill to quit.")
    code = app.exec()
    shutdown()
    return code


if __name__ == "__main__":
    sys.exit(main())
