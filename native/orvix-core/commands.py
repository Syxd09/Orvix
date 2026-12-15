"""ORVIX Deterministic Allowlisted Voice Command Router (Windows).

Security rule: Never execute arbitrary shell/PowerShell commands from speech.
Only fixed allowlisted actions, Win32 SendInput key chords, and validated
HTTPS URLs / known app executables are permitted.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import difflib
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import webbrowser

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_LCONTROL = 0xA2
VK_MENU = 0x12  # Alt
VK_ESCAPE = 0x1B
VK_PRIOR = 0x21  # Page Up
VK_NEXT = 0x22   # Page Down
VK_END = 0x23
VK_HOME = 0x24
VK_LEFT = 0x25
VK_RIGHT = 0x27
VK_LWIN = 0x5B
VK_F4 = 0x73
VK_F5 = 0x74
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF

WM_SYSCOMMAND = 0x0112
SC_MINIMIZE = 0xF020

KNOWN_SITES: dict[str, str] = {
    "gmail": "https://mail.google.com",
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "google": "https://www.google.com",
    "x": "https://x.com",
    "twitter": "https://x.com",
    "meet": "https://meet.new",
    "chatgpt": "https://chatgpt.com",
}

ALLOWLISTED_APPS: dict[str, list[str]] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "explorer": ["explorer.exe"],
    "terminal": ["wt.exe", "cmd.exe"],
    "chrome": ["chrome.exe"],
    "google chrome": ["chrome.exe"],
    "cursor": [
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\cursor\Cursor.exe"),
        "cursor.exe",
    ],
    "vs code": [
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"),
        "code.exe",
    ],
    "vscode": [
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"),
        "code.exe",
    ],
    "slack": [
        os.path.expandvars(r"%LOCALAPPDATA%\slack\slack.exe"),
        "slack.exe",
    ],
    "spotify": ["spotify.exe"],
    "discord": [
        os.path.expandvars(r"%LOCALAPPDATA%\Discord\Update.exe"),
        "discord.exe",
    ],
    "word": ["winword.exe"],
}


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


MAC_APPS: dict[str, str] = {
    "notepad": "Notes",
    "calculator": "Calculator",
    "explorer": "Finder",
    "terminal": "Terminal",
    "chrome": "Google Chrome",
    "google chrome": "Google Chrome",
    "cursor": "Cursor",
    "vs code": "Visual Studio Code",
    "vscode": "Visual Studio Code",
    "slack": "Slack",
    "spotify": "Spotify",
    "discord": "Discord",
    "word": "Microsoft Word",
}


def _mac_osascript(script: str) -> None:
    if sys.platform != "darwin":
        return
    subprocess.run(["osascript", "-e", script], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


EXTENDED_VKS = {
    VK_PRIOR,
    VK_NEXT,
    VK_END,
    VK_HOME,
    VK_LEFT,
    VK_RIGHT,
    VK_LWIN,
    VK_VOLUME_MUTE,
    VK_VOLUME_DOWN,
    VK_VOLUME_UP,
}


def _send_vk_chord(*vks: int) -> None:
    if os.name != "nt" or not vks:
        return
    u32 = ctypes.windll.user32
    u32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    u32.SendInput.restype = wintypes.UINT
    downs: list[_INPUT] = []
    ups: list[_INPUT] = []
    for vk in vks:
        scan = u32.MapVirtualKeyW(vk, 0)
        ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
        downs.append(_INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=ext, time=0, dwExtraInfo=0))))
    for vk in reversed(vks):
        scan = u32.MapVirtualKeyW(vk, 0)
        ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
        ups.append(_INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=ext | KEYEVENTF_KEYUP, time=0, dwExtraInfo=0))))
    arr_down = (_INPUT * len(downs))(*downs)
    u32.SendInput(len(downs), arr_down, ctypes.sizeof(_INPUT))
    if len(vks) > 1:
        time.sleep(0.05 if VK_TAB in vks else 0.025)
    arr_up = (_INPUT * len(ups))(*ups)
    u32.SendInput(len(ups), arr_up, ctypes.sizeof(_INPUT))


def _tap_vk(vk: int, times: int = 1) -> None:
    for _ in range(times):
        _send_vk_chord(vk)


def _launch_allowlisted_app(app_key: str) -> bool:
    if sys.platform == "darwin":
        mac_name = MAC_APPS.get(app_key)
        if not mac_name:
            return False
        res = subprocess.run(["open", "-a", mac_name], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return res.returncode == 0
    candidates = ALLOWLISTED_APPS.get(app_key)
    if not candidates:
        return False
    for target in candidates:
        resolved = target if os.path.isabs(target) else shutil.which(target)
        if not resolved:
            continue
        try:
            os.startfile(resolved)  # type: ignore[attr-defined]
            return True
        except OSError:
            continue
    return False


def _normalize_domain(raw: str) -> str | None:
    cleaned = raw.strip().lower()
    cleaned = re.sub(r"\s+dot\s+", ".", cleaned)
    cleaned = cleaned.replace(" ", "")
    if re.fullmatch(r"[a-z0-9-]{2,}(\.[a-z0-9-]+)*\.(com|org|net|io|dev|ai|app|co|in|edu|gov|me|tv|uk)", cleaned):
        return f"https://{cleaned}"
    return None


CANONICAL_COMMANDS: list[str] = [
    "send", "send it", "send that", "submit", "enter", "press enter", "new line", "new paragraph",
    "escape", "press escape", "tab", "press tab", "next field",
    "select all", "select everything", "unselect", "deselect", "clear selection",
    "cut", "cut that", "cut this", "copy", "copy that", "copy this",
    "paste", "paste it", "paste that", "paste this",
    "delete", "delete it", "delete that", "backspace",
    "delete the last word", "delete last word", "delete the line", "delete line", "start over",
    "new tab", "close tab", "next tab", "change tab", "switch tab", "previous tab", "reload", "refresh",
    "minimize this", "exit", "exit orvix", "quit orvix", "close orvix", "close this", "quit this",
    "show desktop", "switch window", "lock screen",
    "volume up", "volume down", "mute", "unmute", "start a meeting",
]


def _normalize_command_phrase(raw_text: str) -> str:
    norm = re.sub(r"[.!?,;:]+$", "", raw_text.strip().lower())
    norm = re.sub(r"\s+", " ", norm).strip()
    norm = re.sub(r"^(orvix|infina)\s+", "", norm).strip()
    return norm


def try_execute_command(raw_text: str) -> str | None:
    """If raw_text matches an allowlisted standalone command (exact or close phonetic match), execute it."""
    norm = _normalize_command_phrase(raw_text)
    if not norm:
        return None
    res = _execute_normalized_command(norm)
    if res is not None:
        return res
    # Speaker-independent fuzzy fallback for slight ASR mishearings (e.g. "volumes down", "selects all", "sends it")
    if len(norm.split()) <= 4:
        matches = difflib.get_close_matches(norm, CANONICAL_COMMANDS, n=1, cutoff=0.84)
        if matches:
            return _execute_normalized_command(matches[0])
    return None


def _execute_normalized_command(norm: str) -> str | None:

    # 1. Submit / Navigation / Editing
    if norm in ("send", "send it", "send that", "submit", "enter", "press enter", "hit enter", "new line"):
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to key code 36')
        else:
            _tap_vk(VK_RETURN)
        return f"key:enter ({norm})"
    if norm == "new paragraph":
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to repeat 2 times\nkey code 36\nend repeat')
        else:
            _tap_vk(VK_RETURN, 2)
        return "key:new_paragraph"
    if norm in ("press escape", "escape"):
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to key code 53')
        else:
            _tap_vk(VK_ESCAPE)
        return "key:escape"
    if norm in ("press tab", "tab", "next field"):
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to key code 48')
        else:
            _tap_vk(VK_TAB)
        return "key:tab"
    if norm in ("select all", "select everything", "select it all"):
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to keystroke "a" using command down')
        else:
            _send_vk_chord(VK_CONTROL, ord("A"))
        return "edit:select_all"
    if norm in ("unselect", "deselect", "unselect all", "deselect all", "clear selection"):
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to key code 124')
        else:
            _tap_vk(VK_RIGHT)
        return "edit:unselect"
    if norm in ("cut", "cut that", "cut this", "cut it"):
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to keystroke "x" using command down')
        else:
            _send_vk_chord(VK_CONTROL, ord("X"))
        return "edit:cut"
    if norm in ("copy", "copy that", "copy this", "copy it"):
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to keystroke "c" using command down')
        else:
            _send_vk_chord(VK_CONTROL, ord("C"))
        return "edit:copy"
    if norm in ("paste", "paste it", "paste that", "paste this"):
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to keystroke "v" using command down')
        else:
            _send_vk_chord(VK_CONTROL, ord("V"))
        return "edit:paste"
    if norm in ("select the line", "select line"):
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to key code 123 using command down\ntell application "System Events" to key code 124 using {command down, shift down}')
        else:
            _tap_vk(VK_HOME)
            _send_vk_chord(VK_SHIFT, VK_END)
        return "edit:select_line"
    if norm in ("select the last word", "select last word"):
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to key code 123 using {option down, shift down}')
        else:
            _send_vk_chord(VK_CONTROL, VK_SHIFT, VK_LEFT)
        return "edit:select_last_word"
    if norm == "backspace":
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to key code 51')
        else:
            _tap_vk(VK_BACK)
        return "edit:backspace"
    if norm in ("delete", "delete it", "delete that", "delete this", "erase", "delete the last word", "delete last word"):
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to key code 51 using option down')
        else:
            _send_vk_chord(VK_CONTROL, VK_BACK)
        return "edit:delete_last_word"
    if norm in ("delete the line", "delete line", "delete the whole line", "delete whole line"):
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to key code 123 using command down\ntell application "System Events" to key code 124 using {command down, shift down}\ntell application "System Events" to key code 51')
        else:
            _tap_vk(VK_HOME)
            _send_vk_chord(VK_SHIFT, VK_END)
            _tap_vk(VK_BACK)
        return "edit:delete_line"
    if norm == "start over":
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to keystroke "a" using command down\ntell application "System Events" to key code 51')
        else:
            _send_vk_chord(VK_CONTROL, ord("A"))
            _tap_vk(VK_BACK)
        return "edit:start_over"

    # 2. Modifier + key chords ("press command c", "press control v", "press shift a")
    m_mod = re.fullmatch(
        r"press\s+(command|control|ctrl|option|alt|shift)\s+([a-z0-9])", norm
    )
    if m_mod:
        mod_word, key_ch = m_mod.group(1), m_mod.group(2).upper()
        if sys.platform == "darwin":
            mac_mod = {
                "command": "command down",
                "control": "control down",
                "ctrl": "control down",
                "option": "option down",
                "alt": "option down",
                "shift": "shift down",
            }[mod_word]
            _mac_osascript(f'tell application "System Events" to keystroke "{key_ch.lower()}" using {mac_mod}')
            return f"chord:{mod_word}+{key_ch}"
        mod_vk = {
            "command": VK_CONTROL,
            "control": VK_CONTROL,
            "ctrl": VK_CONTROL,
            "option": VK_MENU,
            "alt": VK_MENU,
            "shift": VK_SHIFT,
        }[mod_word]
        _send_vk_chord(mod_vk, ord(key_ch))
        return f"chord:{mod_word}+{key_ch}"

    # 3. Browser Tabs / Window / Desktop / Lock
    if norm == "new tab":
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to keystroke "t" using command down')
        else:
            _send_vk_chord(VK_CONTROL, ord("T"))
        return "browser:new_tab"
    if norm == "close tab":
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to keystroke "w" using command down')
        else:
            _send_vk_chord(VK_CONTROL, ord("W"))
        return "browser:close_tab"
    if norm in ("next tab", "next tabs", "change tab", "change tabs", "switch tab", "switch tabs"):
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to key code 48 using control down')
        else:
            _send_vk_chord(VK_CONTROL, VK_NEXT)
        return "browser:next_tab"
    if norm in ("previous tab", "prev tab", "last tab", "back tab"):
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to key code 48 using {control down, shift down}')
        else:
            _send_vk_chord(VK_CONTROL, VK_PRIOR)
        return "browser:previous_tab"
    if norm in ("reload", "refresh"):
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to keystroke "r" using command down')
        else:
            _tap_vk(VK_F5)
        return "browser:reload"
    if norm == "minimize this":
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to keystroke "m" using command down')
        elif os.name == "nt":
            hwnd = ctypes.windll.user32.GetForegroundWindow()
            if hwnd:
                ctypes.windll.user32.SendMessageW(hwnd, WM_SYSCOMMAND, SC_MINIMIZE, 0)
        return "window:minimize"
    if norm in ("exit", "exit orvix", "quit orvix", "close orvix"):
        return "app:exit_orvix"
    if norm == "close this":
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to keystroke "w" using command down')
        else:
            _send_vk_chord(VK_MENU, VK_F4)
        return "window:close"
    if norm == "quit this":
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to keystroke "q" using command down')
        else:
            _send_vk_chord(VK_MENU, VK_F4)
        return "window:quit"
    if norm == "show desktop":
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to key code 103')
        else:
            _send_vk_chord(VK_LWIN, ord("D"))
        return "system:show_desktop"
    if norm == "switch window":
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to key code 48 using command down')
        else:
            _send_vk_chord(VK_MENU, VK_TAB)
        return "system:switch_window"
    if norm == "lock screen":
        if sys.platform == "darwin":
            _mac_osascript('tell application "System Events" to keystroke "q" using {command down, control down}')
        elif os.name == "nt":
            ctypes.windll.user32.LockWorkStation()
        return "system:lock_screen"

    # 4. Volume controls (each Windows VK_VOLUME step = 2 points; 5 steps = 10 points)
    if norm in ("volume up", "turn volume up", "turn up the volume", "increase volume", "raise volume", "raise the volume"):
        if sys.platform == "darwin":
            _mac_osascript('set volume output volume ((output volume of (get volume settings)) + 10)')
        else:
            _tap_vk(VK_VOLUME_UP, 5)
        return "audio:volume_up_10"
    if norm in ("volume down", "turn volume down", "turn down the volume", "decrease volume", "lower volume", "lower the volume", "volume lower"):
        if sys.platform == "darwin":
            _mac_osascript('set volume output volume ((output volume of (get volume settings)) - 10)')
        else:
            _tap_vk(VK_VOLUME_DOWN, 5)
        return "audio:volume_down_10"
    if norm in ("mute", "mute volume", "unmute", "unmute volume"):
        if sys.platform == "darwin":
            flag = "true" if norm.startswith("mute") else "false"
            _mac_osascript(f"set volume output muted {flag}")
        else:
            _tap_vk(VK_VOLUME_MUTE)
        return f"audio:{norm}"
    m_vol = re.fullmatch(r"volume\s+(\d{1,3})", norm)
    if m_vol:
        pct = max(0, min(100, int(m_vol.group(1))))
        if sys.platform == "darwin":
            _mac_osascript(f"set volume output volume {pct}")
        else:
            _tap_vk(VK_VOLUME_DOWN, 50)
            _tap_vk(VK_VOLUME_UP, round(pct / 2))
        return f"audio:volume_{pct}"

    # 5. Meetings, Websites, Allowlisted Apps
    if norm == "start a meeting":
        webbrowser.open("https://meet.new")
        return "web:meet.new"

    m_go = re.fullmatch(r"open chrome and go to (.+)", norm)
    if m_go:
        target = m_go.group(1).strip()
        url = KNOWN_SITES.get(target) or _normalize_domain(target)
        if url:
            webbrowser.open(url)
            return f"web:{url}"

    m_open = re.fullmatch(r"open (.+)", norm)
    if m_open:
        target = m_open.group(1).strip()
        if target in KNOWN_SITES:
            webbrowser.open(KNOWN_SITES[target])
            return f"web:{KNOWN_SITES[target]}"
        url = _normalize_domain(target)
        if url:
            webbrowser.open(url)
            return f"web:{url}"
        if _launch_allowlisted_app(target):
            return f"app:{target}"
        return None

    return None
