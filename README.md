# Buzz Lightyear — Windows 11 Voice Assistant

A real-time voice assistant for Windows 11 built around the Gemini Live API, a frameless glassmorphic PySide6 status pill, and local Windows system tools.

## Features

- **Real-Time Voice Loop:** Bidirectional PCM audio streaming (`16 kHz` input / `24 kHz` output) with barge-in support, session resumption, and an automatic idle timeout.
- **Floating Glassmorphic Overlay:** Always-on-top draggable pill (`240x40`) showing `Ready`, `Listening`, `Thinking`, `Speaking`, and `Error` states, with a right-click quit menu.
- **Windows 11 System Controls:**
  - Open apps or websites (`open_anything`) and close running apps (`close_app`)
  - Adjust volume (`set_volume`), toggle mute (`toggle_mute`), and set screen brightness (`set_brightness`)
  - Control media playback (`media_control`: `play_pause`, `next`, `previous`)
  - Capture screenshots to the Desktop (`take_screenshot`) and inspect the current screen (`see_screen`)
  - Read clipboard text (`read_clipboard`), search files in Desktop/Documents/Downloads (`search_local_files`), and check battery, CPU, and RAM (`get_system_stats`)

## Project Structure

- `main.py` — Entry point running the PySide6 overlay on the main thread and the `asyncio` Gemini Live engine on a background thread.
- `live_engine.py` — Manages the Gemini Live WebSocket session, `PyAudio` mic/speaker threads, tool execution, screen vision, and session resumption.
- `tools.py` — Windows 11 utility functions exposed to Gemini as callable tools.
- `overlay.py` — Frameless glassmorphic status pill UI (`BuzzOverlay`).
- `wake_word.py` — Hotkey (`Ctrl+Space`) and wake-word listener integration.
- `config.py` — Environment loading, audio sample rates, model/voice settings, and system prompt.
- `requirements.txt` — Python dependencies.

## Setup on Windows 11

1. **Install dependencies:**
   ```powershell
   pip install -r requirements.txt
   ```

   If `PySide6` throws a DLL load error on your system, pin `PySide6==6.8.0`:
   ```powershell
   pip uninstall -y PySide6 PySide6-Essentials PySide6-Addons PySide6-WebEngine PySide6-Pdf shiboken6
   pip install PySide6==6.8.0
   ```

2. **Configure environment variables:**
   Create a `.env` file in the project root (do not commit `.env` to Git):
   ```env
   GEMINI_API_KEY=your_gemini_api_key_here
   PICOVOICE_ACCESS_KEY=
   BUZZ_PPN_PATH=wake_words/buzz_windows.ppn
   BUZZ_LIGHTYEAR_PPN_PATH=wake_words/buzz_lightyear_windows.ppn
   ```
   Leaving `PICOVOICE_ACCESS_KEY` blank runs Buzz in `Ctrl+Space` hotkey mode without requiring a Picovoice trial key.

3. **Run Buzz:**
   ```powershell
   python main.py
   ```
