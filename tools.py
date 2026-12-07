"""Windows 11 tools exposed to Gemini Live as function calls.

NOTE: no `from __future__ import annotations` here on purpose - the google-genai SDK
builds function declarations from real (non-string) type hints.
"""
import io
import os
import re
import time
import urllib.parse
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Callable

import psutil

# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
WEBSITES: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "google drive": "https://drive.google.com",
    "drive": "https://drive.google.com",
    "google docs": "https://docs.google.com",
    "google sheets": "https://sheets.google.com",
    "google maps": "https://maps.google.com",
    "maps": "https://maps.google.com",
    "google calendar": "https://calendar.google.com",
    "calendar": "https://calendar.google.com",
    "github": "https://github.com",
    "stack overflow": "https://stackoverflow.com",
    "stackoverflow": "https://stackoverflow.com",
    "reddit": "https://www.reddit.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com",
    "linkedin": "https://www.linkedin.com",
    "amazon": "https://www.amazon.in",
    "flipkart": "https://www.flipkart.com",
    "wikipedia": "https://www.wikipedia.org",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "gemini": "https://gemini.google.com",
    "whatsapp web": "https://web.whatsapp.com",
    "netflix": "https://www.netflix.com",
    "hotstar": "https://www.hotstar.com",
    "prime video": "https://www.primevideo.com",
}

_DOMAIN_RE = re.compile(r"^(https?://)?([a-z0-9-]+\.)+[a-z]{2,}(:\d+)?(/\S*)?$", re.IGNORECASE)

_SKIP_DIRS = {"node_modules", "__pycache__", "venv", ".venv", "site-packages", "$recycle.bin"}


def _known_dirs(name: str) -> list[Path]:
    """Return existing user folders (plain + OneDrive-redirected) for Desktop/Documents/Downloads."""
    home = Path.home()
    found: list[Path] = []
    for base in (home / "OneDrive", home):
        p = base / name
        if p.exists() and p not in found:
            found.append(p)
    return found


def _desktop() -> Path:
    dirs = _known_dirs("Desktop")
    return dirs[0] if dirs else Path.home() / "Desktop"


def _google_search(query: str) -> None:
    webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote_plus(query))


def _volume_endpoint():
    """Return the default speaker's IAudioEndpointVolume (thread-safe COM init)."""
    import comtypes
    from comtypes import CLSCTX_ALL
    from ctypes import POINTER, cast
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    try:
        comtypes.CoInitialize()
    except OSError:
        pass  # already initialised in this thread

    device = AudioUtilities.GetSpeakers()
    if hasattr(device, "EndpointVolume"):  # newer pycaw
        return device.EndpointVolume
    interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)  # older pycaw
    return cast(interface, POINTER(IAudioEndpointVolume))


def _clamp(value, low: int = 0, high: int = 100) -> int:
    return max(low, min(high, int(round(float(value)))))


# --------------------------------------------------------------------------
# Tools (Gemini function calling)
# --------------------------------------------------------------------------
def open_anything(target: str) -> str:
    """Open a Windows app or a website. Accepts an app name (e.g. 'notepad'), a site name (e.g. 'youtube'), a domain or a URL. Falls back to a Google search."""
    raw = (target or "").strip()
    if not raw:
        return "No target given."
    key = raw.lower()
    key = re.sub(r"^(the|my)\s+", "", key)
    key = re.sub(r"\s+(website|site|app|application)$", "", key).strip()

    if key in WEBSITES:
        webbrowser.open(WEBSITES[key])
        return f"Opened {key} in the browser."

    if _DOMAIN_RE.match(raw):
        url = raw if raw.lower().startswith("http") else f"https://{raw}"
        webbrowser.open(url)
        return f"Opened {raw}."

    try:
        from AppOpener import open as app_open

        app_open(key, match_closest=True, output=False, throw_error=True)
        return f"Opened {key}."
    except Exception:
        _google_search(raw)
        return f"Could not find an app named '{raw}', so I searched Google for it."


def close_app(app_name: str) -> str:
    """Close a running Windows app by name (e.g. 'chrome', 'notepad')."""
    try:
        from AppOpener import close as app_close

        app_close(app_name.strip().lower(), match_closest=True, output=False, throw_error=True)
        return f"Closed {app_name}."
    except Exception as exc:
        return f"Could not close {app_name}: {exc}"


def set_volume(level: int) -> str:
    """Set the exact system volume from 0 to 100 percent."""
    try:
        pct = _clamp(level)
        _volume_endpoint().SetMasterVolumeLevelScalar(pct / 100.0, None)
        return f"Volume set to {pct} percent."
    except Exception as exc:
        return f"Could not set volume: {exc}"


def toggle_mute() -> str:
    """Toggle the system mute on or off."""
    try:
        endpoint = _volume_endpoint()
        muted = bool(endpoint.GetMute())
        endpoint.SetMute(0 if muted else 1, None)
        return "Unmuted." if muted else "Muted."
    except Exception as exc:
        return f"Could not toggle mute: {exc}"


def set_brightness(level: int) -> str:
    """Set the screen brightness from 0 to 100 percent."""
    try:
        import screen_brightness_control as sbc

        pct = _clamp(level)
        sbc.set_brightness(pct)
        return f"Brightness set to {pct} percent."
    except Exception as exc:
        return f"Could not set brightness: {exc}"


def media_control(action: str) -> str:
    """Control media playback. Action must be 'play_pause', 'next', or 'previous'."""
    import pyautogui

    a = (action or "").strip().lower().replace(" ", "_")
    keys = {
        "play_pause": "playpause", "play": "playpause", "pause": "playpause",
        "toggle": "playpause", "playpause": "playpause",
        "next": "nexttrack", "skip": "nexttrack", "next_track": "nexttrack",
        "previous": "prevtrack", "prev": "prevtrack", "back": "prevtrack",
        "previous_track": "prevtrack",
    }
    key = keys.get(a)
    if not key:
        return "Unknown media action. Use play_pause, next, or previous."
    try:
        pyautogui.press(key)
        return f"Media: {a.replace('_', ' ')} done."
    except Exception as exc:
        return f"Media control failed: {exc}"


def take_screenshot() -> str:
    """Take a screenshot of the main screen and save it to the Desktop."""
    try:
        import mss
        import mss.tools

        path = _desktop() / f"Buzz_Screenshot_{datetime.now():%Y%m%d_%H%M%S}.png"
        with mss.mss() as sct:
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            shot = sct.grab(monitor)
            mss.tools.to_png(shot.rgb, shot.size, output=str(path))
        return f"Screenshot saved to Desktop as {path.name}."
    except Exception as exc:
        return f"Could not take screenshot: {exc}"


def read_clipboard() -> str:
    """Read the text currently on the clipboard."""
    try:
        import pyperclip

        text = (pyperclip.paste() or "").strip()
        if not text:
            return "The clipboard is empty or has no text."
        return text if len(text) <= 2000 else text[:2000] + " ... (truncated)"
    except Exception as exc:
        return f"Could not read clipboard: {exc}"


def search_local_files(query: str) -> str:
    """Search file names in Desktop, Documents and Downloads. Returns up to the top 5 matches."""
    tokens = [t for t in re.split(r"\s+", (query or "").lower().strip()) if t]
    if not tokens:
        return "Please tell me what file name to search for."

    roots: list[Path] = []
    for name in ("Desktop", "Documents", "Downloads"):
        roots.extend(_known_dirs(name))

    matches: list[str] = []
    deadline = time.monotonic() + 5.0

    def walk():
        for root in roots:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [
                    d for d in dirnames if not d.startswith(".") and d.lower() not in _SKIP_DIRS
                ]
                for fname in filenames:
                    low = fname.lower()
                    if all(t in low for t in tokens):
                        yield os.path.join(dirpath, fname)
                if time.monotonic() > deadline:
                    return

    for path in walk():
        matches.append(path)
        if len(matches) >= 5:
            break

    if not matches:
        return f"No files matching '{query}' in Desktop, Documents or Downloads."
    return "Top matches:\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(matches, 1))


def get_system_stats() -> str:
    """Get battery percentage, charging status, CPU usage and RAM usage."""
    try:
        cpu = psutil.cpu_percent(interval=0.5)
        ram = psutil.virtual_memory().percent
        battery = psutil.sensors_battery()
        if battery is None:
            batt = "No battery detected"
        else:
            state = "charging" if battery.power_plugged else "not charging"
            batt = f"Battery {battery.percent:.0f} percent, {state}"
        return f"{batt}. CPU {cpu:.0f} percent. RAM {ram:.0f} percent."
    except Exception as exc:
        return f"Could not read system stats: {exc}"


def see_screen() -> str:
    """Look at the user's screen right now. Call this whenever the user asks you to see, read, or explain what is on their screen."""
    return "Screen captured and sent to you as an image. Describe what you see, briefly."


def capture_screen_jpeg() -> bytes:
    """Capture the main screen as JPEG bytes, resized to at most 1280 pixels wide."""
    import mss
    from PIL import Image

    with mss.mss() as sct:
        monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        shot = sct.grab(monitor)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    max_w = 1280
    if img.width > max_w:
        new_h = max(1, round(img.height * max_w / img.width))
        img = img.resize((max_w, new_h), Image.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80, optimize=True)
    return buf.getvalue()


TOOL_FUNCTIONS: dict[str, Callable] = {
    "open_anything": open_anything,
    "close_app": close_app,
    "set_volume": set_volume,
    "toggle_mute": toggle_mute,
    "set_brightness": set_brightness,
    "media_control": media_control,
    "take_screenshot": take_screenshot,
    "read_clipboard": read_clipboard,
    "search_local_files": search_local_files,
    "get_system_stats": get_system_stats,
    "see_screen": see_screen,
}
