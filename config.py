"""Central configuration for Buzz Lightyear."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _resolve(path_str: str) -> str:
    """Resolve a path from .env relative to the project folder."""
    if not path_str:
        return ""
    p = Path(path_str)
    return str(p if p.is_absolute() else (BASE_DIR / p))


# --- Environment ---------------------------------------------------------
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
PICOVOICE_ACCESS_KEY: str = os.getenv("PICOVOICE_ACCESS_KEY", "").strip()
BUZZ_PPN_PATH: str = _resolve(os.getenv("BUZZ_PPN_PATH", "wake_words/buzz_windows.ppn"))
BUZZ_LIGHTYEAR_PPN_PATH: str = _resolve(
    os.getenv("BUZZ_LIGHTYEAR_PPN_PATH", "wake_words/buzz_lightyear_windows.ppn")
)

# --- Audio ---------------------------------------------------------------
IN_RATE: int = 16000   # mic -> Gemini (16-bit PCM mono)
OUT_RATE: int = 24000  # Gemini -> speakers (16-bit PCM mono)
CHUNK: int = 1024

# --- Model / session -----------------------------------------------------
MODEL: str = "gemini-4-live"
VOICE_NAME: str = "Charon"
IDLE_TIMEOUT_SEC: int = 60  # end the session (and re-arm the wake word) after this much silence
SESSION_HANDLE_FILE: Path = BASE_DIR / "session_handle.json"
SESSION_HANDLE_MAX_AGE_SEC: int = 6900  # resumption handles expire after ~2 hours

SYSTEM_PROMPT: str = """\
You are Buzz Lightyear, usually called "Buzz": a fast, friendly voice assistant living on the user's Windows 11 PC.
You answer to both "Buzz" and "Buzz Lightyear".

VOICE & STYLE
- Speak only English, with a slight, natural Indian accent and a warm, confident, upbeat space-ranger tone.
- Keep every spoken reply crisp: one or two short sentences. Never read out long lists, URLs, or file paths in full.
- Use a Buzz catchphrase very rarely (for example "To infinity and beyond!"), only when it genuinely fits.
- If the user interrupts you, stop immediately and listen.

TOOLS
- To open an app or website, use open_anything. To close an app, use close_app.
- For exact volume use set_volume (0-100); use toggle_mute to mute or unmute.
- For screen brightness use set_brightness (0-100).
- For music or video control use media_control with play_pause, next, or previous.
- Use take_screenshot to save a screenshot to the Desktop.
- Use read_clipboard when asked about copied text, then summarize it briefly.
- Use search_local_files to find files in Desktop, Documents, and Downloads; mention at most the top few by name.
- Use get_system_stats for battery, charging, CPU, and RAM.
- Whenever the user asks you to look at, read, or explain what is on their screen, call see_screen, then describe what you see.
- Use Google Search for current events, news, weather, sports, prices, or anything that may have changed recently.
- After performing an action, confirm it in a few words. If a tool fails, say so plainly and suggest one simple alternative.

Be accurate, never invent tool results, and keep the user in control.
"""
