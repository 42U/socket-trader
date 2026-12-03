from __future__ import annotations

import sys

__version__ = "1.0.5rc7"

# `SocketTrader.exe --version` / `python SocketTrader.py --version`: answered
# before any import so installers and build checks get it in milliseconds.
if len(sys.argv) == 2 and sys.argv[1] in ("--version", "-V"):
    print(f"SocketTrader {__version__}")
    raise SystemExit(0)

# ---------- Window-close effect helper (Windows) ----------
# `python SocketTrader.py --fx-overlay <frame> <x> <y> <w> <h>` is the
# detached helper the trading process spawns when its console window is
# closed with the X: Windows hides the console BEFORE the process is told,
# so nothing drawn in the console at that point is ever seen. The helper
# is a bare popup window over the spot the console occupied, playing the
# CRT switch-off on the last snapshot the app took of itself — a dark
# panel when no snapshot exists (Windows Terminal hides the real console
# window from GetConsoleWindow). It runs before any heavy import so it is
# on screen within a fraction of a second, touches nothing but its own
# window, and exits. Not a trading path: every failure is swallowed.
if len(sys.argv) >= 7 and sys.argv[1] == "--fx-overlay" and sys.platform == "win32":
    def _fx_overlay_main(frame_path: str, x: int, y: int, w: int, h: int) -> None:
        import ctypes
        import ctypes.wintypes as wt
        import math
        import time
        import struct
        u32, g32, k32 = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32
        HWND, HDC, HBITMAP, HGDIOBJ = wt.HWND, wt.HDC, wt.HBITMAP, wt.HGDIOBJ
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        for fn, res, args in (
            (u32.DefWindowProcW, LRESULT, [HWND, wt.UINT, wt.WPARAM, wt.LPARAM]),
            (u32.CreateWindowExW, HWND, [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int,
                                         ctypes.c_int, ctypes.c_int, ctypes.c_int, HWND, wt.HMENU,
                                         wt.HINSTANCE, wt.LPVOID]),
            (u32.ShowWindow, wt.BOOL, [HWND, ctypes.c_int]),
            (u32.SetWindowPos, wt.BOOL, [HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                         ctypes.c_int, wt.UINT]),
            (u32.GetDC, HDC, [HWND]), (u32.ReleaseDC, ctypes.c_int, [HWND, HDC]),
            (u32.DestroyWindow, wt.BOOL, [HWND]),
            (u32.PeekMessageW, wt.BOOL, [ctypes.POINTER(wt.MSG), HWND, wt.UINT, wt.UINT, wt.UINT]),
            (u32.TranslateMessage, wt.BOOL, [ctypes.POINTER(wt.MSG)]),
            (u32.DispatchMessageW, LRESULT, [ctypes.POINTER(wt.MSG)]),
            (u32.FillRect, ctypes.c_int, [HDC, ctypes.POINTER(wt.RECT), wt.HBRUSH]),
            (g32.CreateCompatibleDC, HDC, [HDC]), (g32.DeleteDC, wt.BOOL, [HDC]),
            (g32.SelectObject, HGDIOBJ, [HDC, HGDIOBJ]), (g32.DeleteObject, wt.BOOL, [HGDIOBJ]),
            (g32.CreateSolidBrush, wt.HBRUSH, [wt.COLORREF]),
            (g32.SetStretchBltMode, ctypes.c_int, [HDC, ctypes.c_int]),
            (g32.StretchBlt, wt.BOOL, [HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.DWORD]),
            (g32.CreateDIBSection, HBITMAP, [HDC, wt.LPVOID, wt.UINT, ctypes.POINTER(wt.LPVOID),
                                             wt.HANDLE, wt.DWORD]),
            (k32.GetModuleHandleW, wt.HMODULE, [wt.LPCWSTR]),
        ):
            fn.restype, fn.argtypes = res, args

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                        ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                        ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                        ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                        ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                        ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]

        # The snapshot: a tiny private format — "STFX", width, height, then
        # top-down BGRA rows — or nothing (synthetic panel).
        fw = fh = 0
        pixels = b""
        try:
            with open(frame_path, "rb") as f:
                head = f.read(12)
                if head[:4] == b"STFX":
                    fw, fh = struct.unpack("<ii", head[4:12])
                    pixels = f.read(fw * fh * 4)
                    if len(pixels) != fw * fh * 4:
                        fw = fh = 0
        except OSError:
            fw = fh = 0

        proc = WNDPROC(lambda hw, m, wp, lp: u32.DefWindowProcW(hw, m, wp, lp))
        wc = WNDCLASSW()
        wc.style = 0
        wc.lpfnWndProc = proc
        wc.hInstance = k32.GetModuleHandleW(None)
        wc.hbrBackground = 0
        wc.lpszClassName = "SocketTraderFxOverlay"
        u32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
        u32.RegisterClassW(ctypes.byref(wc))
        WS_POPUP = 0x80000000
        WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x8, 0x80, 0x08000000
        hwnd = u32.CreateWindowExW(WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                                   "SocketTraderFxOverlay", "", WS_POPUP, x, y, w, h,
                                   None, None, wc.hInstance, None)
        if not hwnd:
            return
        u32.ShowWindow(hwnd, 8)            # SW_SHOWNA: visible, takes no focus
        hdc = u32.GetDC(hwnd)
        mem = g32.CreateCompatibleDC(hdc)
        hbm = None
        if fw and fh:
            bmi = BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.biWidth, bmi.biHeight = fw, -fh       # negative: top-down rows
            bmi.biPlanes, bmi.biBitCount = 1, 32
            bits = wt.LPVOID()
            hbm = g32.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
            if hbm and bits:
                ctypes.memmove(bits, pixels, len(pixels))
                g32.SelectObject(mem, hbm)
            else:
                hbm = None
        white = g32.CreateSolidBrush(0x00FFFFFF)
        dark = g32.CreateSolidBrush(0x00170F0B)          # COLORREF is BGR: #0b0f17
        glow = g32.CreateSolidBrush(0x0084BF2F)          # the app's green
        g32.SetStretchBltMode(hdc, 4)                    # HALFTONE
        HWND_TOPMOST = HWND(-1)
        SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x10, 0x40
        msg = wt.MSG()

        def pump():
            while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                u32.TranslateMessage(ctypes.byref(msg))
                u32.DispatchMessageW(ctypes.byref(msg))

        def rect(l, t, r, b):
            return wt.RECT(l, t, r, b)

        try:
            cy = y + h // 2
            frames_a, frames_b = 26, 18          # ~0.43 s squash, ~0.3 s line → dot
            for i in range(frames_a + 1):
                e = i / frames_a
                bh = max(3, int(h * (1 - e) ** 2.2))
                top = cy - bh // 2
                u32.SetWindowPos(hwnd, HWND_TOPMOST, x, top, w, bh, SWP_NOACTIVATE | SWP_SHOWWINDOW)
                if hbm:
                    g32.StretchBlt(hdc, 0, 0, w, bh, mem, 0, 0, fw, fh, 0x00CC0020)   # SRCCOPY
                else:
                    u32.FillRect(hdc, ctypes.byref(rect(0, 0, w, bh)), dark)
                    u32.FillRect(hdc, ctypes.byref(rect(0, bh // 2, w, bh // 2 + 1)), glow)
                edge = 1 + int(3 * e)
                u32.FillRect(hdc, ctypes.byref(rect(0, 0, w, edge)), white)
                u32.FillRect(hdc, ctypes.byref(rect(0, max(0, bh - edge), w, bh)), white)
                pump()
                time.sleep(1 / 60)
            for i in range(frames_b + 1):
                e = i / frames_b
                bw = max(6, int(w * (1 - e) ** 1.6))
                left = x + (w - bw) // 2
                u32.SetWindowPos(hwnd, HWND_TOPMOST, left, cy - 1, bw, 3, SWP_NOACTIVATE | SWP_SHOWWINDOW)
                u32.FillRect(hdc, ctypes.byref(rect(0, 0, bw, 3)), white)
                pump()
                time.sleep(1 / 60)
            u32.SetWindowPos(hwnd, HWND_TOPMOST, x + w // 2 - 3, cy - 3, 6, 6, SWP_NOACTIVATE | SWP_SHOWWINDOW)
            u32.FillRect(hdc, ctypes.byref(rect(0, 0, 6, 6)), white)
            pump()
            time.sleep(0.09)
        finally:
            for b in (white, dark, glow):
                g32.DeleteObject(b)
            if hbm:
                g32.DeleteObject(hbm)
            g32.DeleteDC(mem)
            u32.ReleaseDC(hwnd, hdc)
            u32.DestroyWindow(hwnd)

    try:
        _fx_overlay_main(sys.argv[2], *(int(v) for v in sys.argv[3:7]))
    except Exception:
        pass
    raise SystemExit(0)

import asyncio
import websockets
import json
import logging
import logging.handlers
import math
import shutil
import socket
import subprocess
import sys
import time
import tempfile
import random
import os
import re
import platform
import threading
import concurrent.futures
import http.server
import secrets
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict, deque
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pathlib import Path
from colorama import init, Fore, Style

# pip install pyfiglet colorama websockets
try:
    import pyfiglet
except ImportError:
    pyfiglet = None

# Official Anthropic SDK — optional; only needed when a per-account AI gate
# uses provider "anthropic" (pip install anthropic).
try:
    import anthropic
except ImportError:
    anthropic = None

IS_WINDOWS = platform.system() == "Windows"


def _detect_wsl() -> bool:
    """Return True if running under Windows Subsystem for Linux."""
    if IS_WINDOWS:
        return False
    if os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"):
        return True
    try:
        with open("/proc/version", "r") as f:
            return "microsoft" in f.read().lower()
    except OSError:
        return False


IS_WSL = _detect_wsl()

if IS_WINDOWS:
    # Windows 10+ handles ANSI natively — skip colorama conversion
    # so cursor-positioning sequences (\033[H, \033[s/u, \033[r) pass through
    init(convert=False)
    # Enable virtual terminal processing on Windows 10+
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)
    except Exception:
        pass
else:
    init()

# ---------- Data home ----------
# Every durable file — config (accounts, profiles, limits, session baseline),
# the P&L calendar archive, the signal log — lives in ONE directory, and it
# has to be the SAME directory whether SocketTrader is started from Windows
# Python or from WSL. Before this it was `Path.home()`, which is
# C:\Users\<you> on Windows and /home/<you> inside WSL: two unrelated
# installs that never saw each other's profiles or trading days, which is
# how the calendar came to show a different month in each. The Windows
# user profile folder is the shared home (NinjaTrader lives there too);
# from WSL it is reached through the DrvFs mount (/mnt/c/Users/<you>).
# Native Linux and macOS keep using the Unix home.
#
#   SOCKETTRADER_HOME=<dir>   overrides the resolution on any OS.
DATA_HOME_ENV = "SOCKETTRADER_HOME"
_data_home_note: str = ""      # how the data home was chosen (shown at startup)


def _run_quiet(args: list[str], timeout: float = 8.0) -> str | None:
    """stdout of a subprocess, trimmed; None on any failure. Used before the
    logger exists, so it must never raise. Decoded as UTF-8 first and the
    Windows code pages after — cmd.exe answers in the OEM code page, which
    matters the moment a user name has an accent in it."""
    try:
        result = subprocess.run(args, capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if result.returncode != 0:
        return None
    raw = result.stdout or b""
    for enc in ("utf-8", "cp1252", "cp850", "latin-1"):
        try:
            out = raw.decode(enc).strip()
            break
        except UnicodeDecodeError:
            continue
    else:
        return None
    return out or None


def win_system_exe(name: str) -> str | None:
    """Absolute path of a Windows system executable (cmd.exe, powershell.exe,
    wsl.exe) — never a bare name. A bare name is resolved through PATH,
    and these programs decide where the data home is and what the app
    trusts from it, so a planted copy earlier on PATH would own the trust
    root. On Windows the system folder comes from SystemRoot; from WSL it
    is the mounted Windows drive's System32. None when it is not there —
    the callers then fall back to the Linux home, never to PATH."""
    candidates: list[Path] = []
    if IS_WINDOWS:
        root = os.environ.get("SystemRoot") or r"C:\Windows"
        candidates.append(Path(root) / "System32" / name)
        candidates.append(Path(r"C:\Windows\System32") / name)
    elif IS_WSL:
        tails = ["Windows/System32/" + name]
        if name.lower() == "powershell.exe":
            tails = ["Windows/System32/WindowsPowerShell/v1.0/powershell.exe"]
        roots = [Path("/mnt")]
        try:
            # A custom automount root shows up as the parent of the drive dirs.
            for mnt in Path("/proc/mounts").read_text(encoding="utf-8", errors="ignore").splitlines():
                parts = mnt.split()
                if len(parts) >= 3 and parts[2] in ("9p", "drvfs") and len(Path(parts[1]).name) == 1:
                    roots.append(Path(parts[1]).parent)
        except OSError:
            pass
        for root in roots:
            for drive in "cdefgh":
                for tail in tails:
                    candidates.append(root / drive / tail)
    for c in candidates:
        try:
            if c.is_file():
                return str(c)
        except OSError:
            continue
    return None


def _wsl_windows_userprofile() -> Path | None:
    """The Windows %USERPROFILE% as a WSL path, or None when Windows interop
    is unavailable (cmd.exe/powershell.exe missing or disabled)."""
    cmd_exe, ps_exe = win_system_exe("cmd.exe"), win_system_exe("powershell.exe")
    attempts = []
    if cmd_exe:
        attempts.append([cmd_exe, "/c", "echo %USERPROFILE%"])
    if ps_exe:
        attempts.append([ps_exe, "-NoProfile", "-NonInteractive", "-Command",
                         "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                         "[Environment]::GetFolderPath('UserProfile')"])
    wslpath = next((w for w in ("/usr/bin/wslpath", "/bin/wslpath") if Path(w).exists()), None)
    for args in attempts:
        out = _run_quiet(args)
        if not out:
            continue
        win = out.splitlines()[-1].strip().strip('"')
        if not re.match(r"^[A-Za-z]:\\[^\r\n]*$", win):
            continue
        unix = _run_quiet([wslpath, "-u", win]) if wslpath else None
        if not unix:
            # wslpath missing: the default DrvFs layout (/mnt/<drive>/...).
            unix = "/mnt/" + win[0].lower() + win[2:].replace("\\", "/")
        try:
            p = Path(unix)
            if p.is_dir():
                return p
        except OSError:
            pass
        # A mis-decoded name (cmd.exe's code page) is not a directory; the
        # PowerShell attempt answers in UTF-8.
    return None


def resolve_data_home() -> Path:
    """Pick the directory every durable file lives in (see the note above)."""
    global _data_home_note
    override = (os.environ.get(DATA_HOME_ENV) or "").strip()
    if override:
        p = Path(override).expanduser()
        try:
            p.mkdir(parents=True, exist_ok=True)
            _data_home_note = f"{DATA_HOME_ENV}={p}"
            return p
        except OSError as exc:
            _data_home_note = f"{DATA_HOME_ENV}={p} unusable ({exc}) — using the home folder"
    if IS_WSL:
        win_home = _wsl_windows_userprofile()
        if win_home is not None:
            _data_home_note = f"shared with Windows ({win_home})"
            return win_home
        _data_home_note = ("WSL: could not find the Windows user folder — using the "
                           "Linux home; settings and P&L history will NOT be shared "
                           f"with Windows runs (set {DATA_HOME_ENV} to fix)")
    return Path.home()


DATA_HOME = resolve_data_home()

# ---------- Config persistence ----------
CONFIG_FILE = DATA_HOME / ".voidorigin_config.json"

paused = False
shutdown = asyncio.Event()
signal_count = 0
output_directory = None
active_account = None          # LEADER account: drives status bar / display and is always traded.
follower_accounts: list[str] = []  # FOLLOWERS that mimic the leader. Every signal fires on the
                                   # leader plus each follower. Empty = single-account mode.
roundrobin_accounts: list[str] = []  # ROUND-ROBIN pool: each entry signal goes to exactly ONE of
                                     # these, rotating randomly with no repeats until every pool
                                     # account has traded once. An account is a follower OR in the
                                     # pool, never both; the leader is always copy-traded.
_rr_remaining: list[str] = []   # accounts still owed a trade this round (shuffled)
_rr_last: str | None = None     # last account drawn — next round never starts with it
account_stops: dict[str, str] = {}  # account -> "hard" | "soft" once its session limit trips.
                                    # Absent = tradeable. NOT persisted (session-local lockout).
atm_strategy = "NQ_Med"        # ATM strategy template name (fallback)
follow_publisher_strategy = False  # If True, use the publisher's strategy per-signal when locally installed
atm_aliases: dict[str, str] = {}   # publisher strategy id -> local ATM template (or base name)
micro_mode = False             # If True, incoming instruments are translated to their CME micro (NQ→MNQ)
nt_port = 36973                # NinjaTrader AT Interface port (default 36973)
nt_host_override: str = ""     # Explicit NT host (empty = auto-detect local/WSL)
live_bridge_enabled = False    # If True, prefer the optional SocketTraderBridge AddOn
live_bridge_port = 36984       # Port the NinjaScript AddOn listens on (see addon/)
awaiting_directory_input = False
awaiting_user_input = False  # Block key handler during any input prompt

# ---------- Session state machine ----------
# States drive the status bar indicator in the pinned header.
# Add new states here as the system evolves.
SESSION_STATES = {
    "ready":        ("SESSION ACTIVE  ·  AWAITING SIGNALS",   None),
    "paused":       ("SESSION ACTIVE  ·  SIGNALS PAUSED",     "YELLOW"),
    "soft_stop":    ("SESSION ACTIVE  ·  STOP LIMIT HIT",     "RED"),
    "hard_stop":    ("SESSION ACTIVE  ·  HARD STOP — LOCKED", "RED"),
    "soft_target":  ("SESSION ACTIVE  ·  TARGET REACHED",     "GREEN"),
    "hard_target":  ("SESSION ACTIVE  ·  TARGET — LOCKED",    "GREEN"),
    "connecting":   ("CONNECTING TO SERVER",                   None),
    "reconnecting": ("CONNECTION LOST  ·  RECONNECTING",      "YELLOW"),
}
_session_state = "ready"

# Map state color names to colorama codes
_STATE_COLORS = {
    "YELLOW": Fore.LIGHTYELLOW_EX,
    "RED": Fore.RED,
    "GREEN": Fore.GREEN,
}


def set_session_state(state: str):
    """Update session state and refresh the header status bar."""
    global _session_state
    if state not in SESSION_STATES:
        return
    _session_state = state
    refresh_header_status()


def get_session_status_text() -> str:
    """Return the status text for the current session state, with color applied."""
    text, color_name = SESSION_STATES.get(_session_state, SESSION_STATES["ready"])
    if color_name and color_name in _STATE_COLORS:
        # Color the dynamic part (after the ·)
        parts = text.rsplit("·", 1)
        if len(parts) == 2:
            return parts[0] + "·" + _STATE_COLORS[color_name] + parts[1] + Fore.CYAN
    return text


_state_before_conn = "ready"  # header state to restore once the connection is back


def note_connection_down(reconnecting: bool = True):
    """Flip the header to a connection state, remembering what to restore.

    Repeated calls during one outage keep the original pre-outage state.
    """
    global _state_before_conn
    if _session_state not in ("connecting", "reconnecting"):
        _state_before_conn = _session_state
    set_session_state("reconnecting" if reconnecting else "connecting")


def note_connection_up():
    """Restore the pre-outage header state after a successful (re)connect.

    If something else moved the state mid-outage (a stop tripped, user
    paused), that newer state wins and is left untouched.
    """
    if _session_state in ("connecting", "reconnecting"):
        set_session_state(_state_before_conn)


# ---------- Risk management ----------
session_start_balances: dict[str, float] = {}   # account -> starting balance
session_current_balances: dict[str, float] = {}  # account -> latest polled CashValue (realized cash)
# Money that crossed the account boundary since the baseline (deposits
# positive, withdrawals negative). Subtracted out of every session P&L so a
# transfer is never read as a trading result — see session_pnl().
session_adjustments: dict[str, float] = {}      # account -> transferred since baseline
# NinjaTrader's RealizedPnL at the moment the baseline was taken, where it
# was known. The transfer identity for the session tile is measured from
# here; without it a mid-day "Reset P&L" was undone on the next poll, the
# whole day's realized reading as a withdrawal (see _pnl_reconcile).
session_realized_anchor: dict[str, float] = {}  # account -> realized at the baseline
session_contracts: set[str] = set()              # instruments traded this session
soft_stopped = False                              # True if soft stop triggered
hard_stopped = False                              # True if hard stop triggered
BALANCE_POLL_INTERVAL = 3                         # seconds between balance checks

# A NinjaTrader broker-connection outage zeroes every AccountItem while the
# ATI port and the bridge AddOn keep answering, so a $52k account suddenly
# reads $0.00 and session P&L swings to -$52k of phantom loss — enough to
# trip a session stop, and enough to poison the 4:20 PM baseline re-snapshot
# into +$52k of phantom profit after reconnect. A real balance cannot step to
# exactly $0.00 between two polls, so zero readings are quarantined: the last
# known balance is held (and shown as stale) until real data returns.
# Known limits, by design: (1) a session-long genuine zeroing (the firm
# liquidates the account intraday) is indistinguishable from an outage, so
# enforcement freezes on the held balance with sticky STALE alerts as the
# operator's signal — the 4:20 PM reset then drops the quarantined baseline
# entirely so the next real reading re-seeds it clean. (2) An account whose
# cash legitimately reads $0.00 gets no baseline and therefore no stop/
# target enforcement until it reads nonzero; balance_monitor raises a
# sticky warning when that account has limits configured.
BALANCE_ZERO_EPS = 0.005    # cents precision: |reading| below this is "zero"
_balance_suspect_since: dict[str, float] = {}   # account -> monotonic ts of first quarantined read
_no_baseline_warned: set[str] = set()           # limits-without-baseline already warned


def _suspect_zero_balance(account: str, value: float) -> bool:
    """True when a ~$0.00 reading contradicts a materially nonzero last-known
    balance — the signature of NT answering while its broker feed is down."""
    if abs(value) > BALANCE_ZERO_EPS:
        return False
    last = session_current_balances.get(account)
    if last is None:
        last = session_start_balances.get(account)
    return last is not None and abs(last) > BALANCE_ZERO_EPS


def _ingest_balance(account: str, value, source: str) -> bool:
    """Gate every polled/streamed balance before it enters
    session_current_balances; True when the reading was accepted.

    A rejected reading freezes the account at its last known balance so the
    P&L display, the stop/target enforcement and the 4:20 PM baseline
    re-snapshot all keep operating on real numbers through an outage.
    """
    try:
        v = float(value)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(v):
        return False
    if _suspect_zero_balance(account, v):
        if account not in _balance_suspect_since:
            _balance_suspect_since[account] = time.monotonic()
            last = session_current_balances.get(
                account, session_start_balances.get(account))
            logger.warning(
                f"BALANCE SUSPECT  {source} reported ${v:,.2f} for {account} "
                f"(last known ${last:,.2f}) — NinjaTrader connection likely "
                "down; holding last known balance")
            _dash_set_alert(
                Fore.YELLOW + f"  ⚠  NinjaTrader reports $0.00 for {account}"
                " — connection lost? Holding last known balance." +
                Style.RESET_ALL, sticky=True)
        return False
    started = _balance_suspect_since.pop(account, None)
    if started is not None:
        logger.info(f"BALANCE RESTORED  {source} {account} ${v:,.2f} "
                    f"after {time.monotonic() - started:.0f}s")
        _dash_set_alert(
            Fore.GREEN + f"  ✔  NinjaTrader balance feed restored for "
            f"{account} (${v:,.2f})." + Style.RESET_ALL)
    session_current_balances[account] = v
    return True


def _seed_start_balance(account: str, cash):
    """First real reading becomes the session baseline — never a ~$0.00 one.

    Seeding $0 while NT is disconnected would reconnect as pure phantom
    "profit"; a truly empty account loses nothing by having no baseline."""
    try:
        cash = float(cash)
    except (TypeError, ValueError):
        return
    if not math.isfinite(cash):
        return
    if account not in session_start_balances and abs(cash) > BALANCE_ZERO_EPS:
        session_start_balances[account] = cash
        # Anything transferred before this baseline is already inside it.
        session_adjustments.pop(account, None)
        _anchor_realized(account, cash)


def _anchor_realized(account: str, baseline: float) -> None:
    """Pin the session's realized anchor for a baseline just taken, so the
    transfer identity (cash − baseline == realized − anchor) reads zero at
    this instant: NinjaTrader's counter as last polled, less whatever the
    last polled cash already stood from the baseline (the leader's
    baseline is equity, a few seconds may separate the two readings).
    With no poll yet the day's own realized baseline stands in — it is
    seeded from this balance when the account is first observed."""
    prev = _pnl_prev.get(account) or {}
    r, c = prev.get("realized"), prev.get("cash")
    if isinstance(r, (int, float)) and math.isfinite(r):
        off = (c - baseline) if isinstance(c, (int, float)) and math.isfinite(c) else 0.0
        session_realized_anchor[account] = round(float(r) - off, 2)
    else:
        session_realized_anchor.pop(account, None)


def _held_balance(account: str, polled) -> float | None:
    """A fresh ATI reading for display, with outage artifacts substituted by
    the last known good balance (None only when nothing is known at all)."""
    try:
        v = float(polled)
    except (TypeError, ValueError):
        v = None
    if v is not None and math.isfinite(v) and not _suspect_zero_balance(account, v):
        return v
    held = session_current_balances.get(account)
    if held is None:
        held = session_start_balances.get(account)
    if held is None and v is not None and math.isfinite(v):
        held = v
    return held


def session_pnl(account: str, current: float | None = None,
                risk: bool = False) -> float | None:
    """One account's session P&L: the balance move since its baseline, less
    any money that crossed the account boundary. None without a baseline.

    A deposit is not profit and a withdrawal is not a loss. Netting them out
    matters most to balance_monitor's stop/target check: counted as P&L, a
    deposit pushes a real loss out of the stop's reach and can trip a profit
    target nobody earned, and a withdrawal trips a stop against a position
    that never lost anything.

    Transfers are identified in _pnl_observe against NinjaTrader's
    RealizedPnL, so with no such feed this is exactly the old subtraction —
    it can only ever remove money it has positive evidence about."""
    start = session_start_balances.get(account)
    if current is None:
        current = session_current_balances.get(account)
    if start is None or current is None:
        return None
    adj = session_adjustments.get(account, 0.0)
    if risk and adj < 0:
        # Asked on behalf of the stop check, where the two directions do
        # not cost the same. A deposit (adj > 0) held out of P&L only ever
        # makes the number worse, so it is safe to apply. A withdrawal
        # (adj < 0) makes it BETTER, and cash owed by a fill that has not
        # settled yet is indistinguishable from one — so a mis-read there
        # would hold a stop off a losing account. Refusing the flattering
        # direction costs at worst an early stop on a real withdrawal,
        # which is the failure worth having.
        adj = 0.0
    return current - start - adj

# Auto-reset: futures session ends ~4:15 PM ET, reset P&L at 4:20 PM ET
try:
    ET = ZoneInfo("America/New_York")  # Eastern Time (handles EST/EDT automatically)
except ZoneInfoNotFoundError as exc:  # pragma: no cover — host tzdata dependent
    # Windows ships no IANA time zone database, so zoneinfo needs the tzdata
    # package there. A fixed UTC offset would silently mis-time the 4:20 PM ET
    # session reset across DST changes, so fail loudly rather than trade to a
    # clock that is quietly an hour off half the year.
    raise SystemExit(
        "\n  SocketTrader needs the IANA time zone database to track the futures\n"
        "  session (America/New_York) — Windows does not ship one.\n\n"
        "  Fix:  pip install tzdata\n\n"
        f"  (zoneinfo reported: {exc})\n"
    )
SESSION_RESET_HOUR = 16
SESSION_RESET_MINUTE = 20
# If launching after the reset time, mark today as already reset so we don't
# fire retroactively — only trigger when the app is running across the boundary.
_now_et = datetime.now(ET)
_past_reset_on_start = ((_now_et.hour == 16 and _now_et.minute >= 20) or _now_et.hour > 16)
_last_auto_reset_date: str | None = _now_et.strftime("%Y-%m-%d") if _past_reset_on_start else None
SESSION_SAVE_INTERVAL = 10  # save session state every N balance polls (~30s)
_balance_poll_count = 0


def get_session_id(now_et: datetime | None = None) -> str | None:
    """Return the session close-date for the current active CME futures session.

    Schedule (all times ET):
      Sun 6 PM → Mon 4:20 PM   (session ID = Monday's date)
      Mon 6 PM → Tue 4:20 PM   (session ID = Tuesday's date)
      ...
      Thu 6 PM → Fri 4:20 PM   (session ID = Friday's date)
      Fri 4:20 PM → Sun 6 PM   = weekend, no active session
      Daily 4:20 PM – 6:00 PM  = maintenance gap (Mon–Thu)

    Returns None if outside active session hours.
    """
    if now_et is None:
        now_et = datetime.now(ET)
    wd = now_et.weekday()  # Mon=0 … Sun=6
    h, m = now_et.hour, now_et.minute

    past_close = (h > SESSION_RESET_HOUR or
                  (h == SESSION_RESET_HOUR and m >= SESSION_RESET_MINUTE))
    before_open = h < 18

    # Weekend: Fri 4:20 PM → Sun 6 PM
    if wd == 4 and past_close:          # Friday after close
        return None
    if wd == 5:                          # Saturday
        return None
    if wd == 6 and before_open:          # Sunday before 6 PM
        return None

    # Daily maintenance gap 4:20 PM – 6 PM (Mon–Thu)
    if past_close and before_open:
        return None

    # Active session — ID is the date of the session close
    if h >= 18:
        close_date = (now_et + timedelta(days=1)).date()
    else:
        close_date = now_et.date()
    return close_date.strftime("%Y-%m-%d")


def save_session_state():
    """Persist session P&L data to config for crash recovery.

    Note: lockout flags (hard_stopped/soft_stopped) are intentionally NOT
    persisted — exit-and-restart is one of the ways to clear a hard stop.
    """
    session_id = get_session_id()
    if not session_id or not session_start_balances:
        return
    cfg = load_config()
    cfg["session"] = {
        "id": session_id,
        "start_balances": dict(session_start_balances),
        # Without this a crash mid-session would resurrect the baseline but
        # not the transfer, and the deposit would read as profit again.
        "adjustments": dict(session_adjustments),
        "realized_anchor": dict(session_realized_anchor),
        "contracts": list(session_contracts),
        "signal_count": signal_count,
        "rr": {"pool": sorted(roundrobin_accounts),
               "remaining": list(_rr_remaining),
               "last": _rr_last},
    }
    save_config(cfg)


def clear_saved_session():
    """Remove persisted session data from config."""
    cfg = load_config()
    if "session" in cfg:
        del cfg["session"]
        save_config(cfg)


def restore_session_state() -> bool:
    """Restore session state from config if still in the same active session.

    Returns True if session was restored.
    """
    cfg = load_config()
    saved = cfg.get("session")
    if not saved:
        _clear_positive_stops()
        return False

    current_session = get_session_id()
    if current_session and saved.get("id") == current_session:
        global signal_count, _rr_remaining, _rr_last
        for name, bal in saved.get("start_balances", {}).items():
            # Same guard as every other baseline write: a persisted ~$0.00
            # (saved through an outage, possibly by an older build) must
            # not come back as the baseline — recovery would read as pure
            # phantom profit and trip targets. The account re-seeds from
            # its first real reading instead.
            try:
                bal = float(bal)
            except (TypeError, ValueError):
                continue
            if math.isfinite(bal) and abs(bal) > BALANCE_ZERO_EPS:
                session_start_balances[name] = bal
        for name, adj in (saved.get("adjustments") or {}).items():
            try:
                adj = float(adj)
            except (TypeError, ValueError):
                continue
            # Only where the baseline itself came back: an adjustment whose
            # baseline was refused would net against the wrong number.
            if math.isfinite(adj) and name in session_start_balances:
                session_adjustments[name] = adj
        for name, r in (saved.get("realized_anchor") or {}).items():
            try:
                r = float(r)
            except (TypeError, ValueError):
                continue
            if math.isfinite(r) and name in session_start_balances:
                session_realized_anchor[name] = r
        session_contracts.update(saved.get("contracts", []))
        signal_count = saved.get("signal_count", 0)
        # Resume the round-robin rotation only if the pool is unchanged —
        # a different pool starts a fresh round instead.
        rr_saved = saved.get("rr") or {}
        if rr_saved.get("pool") == sorted(roundrobin_accounts):
            _rr_remaining = [a for a in rr_saved.get("remaining", [])
                             if a in roundrobin_accounts]
            last = rr_saved.get("last")
            _rr_last = last if isinstance(last, str) else None
        return True

    # Different session or outside hours — clear stale data
    clear_saved_session()
    _clear_positive_stops()
    return False


def _clear_positive_stops():
    """Reset any positive stop limits to 0 — they are profit-protection
    limits that only make sense within the session that set them.
    Starting a new session with PnL at $0 would immediately trip them."""
    cfg = load_config()
    cleared = []
    for account, limits in cfg.get("account_limits", {}).items():
        if limits.get("stop", 0) > 0:
            old_stop = limits["stop"]
            limits["stop"] = 0
            cleared.append((account, old_stop))
            logger.info(f"RESET positive stop to 0 for {account} (new session)")
    if cleared:
        save_config(cfg)
        for account, old_stop in cleared:
            _dash_set_alert(
                Fore.YELLOW +
                f"  ⚠  Positive stop (${old_stop:+,.2f}) cleared for {account} — "
                f"new session. Press T to set a new limit." + Style.RESET_ALL,
                sticky=True)


def reset_session_pnl():
    """Re-snapshot all account balances and clear session state."""
    global soft_stopped, hard_stopped, signal_count, _last_auto_reset_date
    # Re-snapshot current balances as new starting point. A ~$0.00 current
    # must never become a baseline: it is either an outage artifact that
    # slipped in with no history to quarantine against (app booted while NT
    # was down) or an account that cannot trade anyway — and snapshotting
    # it makes the feed's recovery read as pure phantom profit, tripping
    # targets and pushing real losses out of the stop's reach. Dropping the
    # start instead leaves the account baseline-less until the next real
    # reading seeds one (balance_monitor's late-baseline path).
    #
    # An account still under zero-quarantine gets full amnesia instead of a
    # re-baseline: its held `current` is a stale pre-outage value, and
    # snapshotting it would hide whatever the zeros really meant (a firm
    # zeroing the account included) behind a frozen baseline for the whole
    # next session. Dropping both sides lets the first real post-outage
    # reading re-seed cleanly.
    for name in list(session_current_balances):
        if name in _balance_suspect_since:
            session_current_balances.pop(name)
            session_start_balances.pop(name, None)
            _balance_suspect_since.pop(name, None)
            logger.warning(
                f"RESET  {name} balance still quarantined — baseline dropped; "
                "it will re-seed from the next real reading")
            continue
        bal = session_current_balances[name]
        if abs(bal) > BALANCE_ZERO_EPS:
            session_start_balances[name] = bal
        else:
            session_start_balances.pop(name, None)
    # Every baseline just moved to the current balance, so whatever was
    # transferred before now sits inside it and must not be netted out twice.
    session_adjustments.clear()
    # And NinjaTrader's realized counter is read at the same instant, so
    # the transfer identity (cash − baseline == realized − anchor) starts
    # from here too. Last polled is at most a poll old, as the balance is.
    session_realized_anchor.clear()
    for name, sb in session_start_balances.items():
        _anchor_realized(name, sb)
    _no_baseline_warned.clear()
    session_contracts.clear()
    account_stops.clear()
    soft_stopped = False
    hard_stopped = False
    signal_count = 0
    _clear_positive_stops()
    set_session_state("ready")
    clear_saved_session()


# ---------- Input sanitization / validation ----------
MAX_SESSION_CONTRACTS = 50  # cap unique instruments per session
MAX_FIELD_LENGTH = 256      # max bytes per ATI field — prevent oversized payloads
MAX_SIGNAL_FIELDS = 20      # hard cap on semicolon-delimited fields
# A signal is the server's word, and the server can be wrong or taken over.
# Two limits of this app's own stand in front of every entry it would write:
# the largest quantity any one signal may carry (config
# "max_signal_contracts", 0 = no cap) and, when set, the only roots it may
# trade (config "allowed_roots", e.g. ["NQ", "MNQ"]). Per-account sizing
# and the profile's own max_contracts apply after these, as before; closes
# are never blocked by the allow-list — a close reduces exposure.
MAX_SIGNAL_CONTRACTS_DEFAULT = 25

# All valid NinjaTrader 8 ATI OIF commands
# CANCELALLORDERS and FLATTENEVERYTHING are deliberately NOT accepted from
# the wire. Per the NT8 OIF docs both act across EVERY account and broker
# connection on the NinjaTrader instance — the account field is not a
# parameter — so a publisher (or anyone who could speak as one) could
# flatten a discretionary account or strip every ATM stop on the machine
# with one 20-byte message. Nothing in this app writes them either: the
# manual flatten and the hard-stop flatten are per-account CLOSEPOSITIONs
# and per-order CANCELs (see fire_cancel_account_orders).
VALID_ATI_COMMANDS = {
    "PLACE", "CANCEL", "CHANGE", "CLOSEPOSITION",
    "CLOSESTRATEGY", "REVERSEPOSITION",
}
GLOBAL_ATI_COMMANDS = {"CANCELALLORDERS", "FLATTENEVERYTHING"}   # refused with their own reason
VALID_ACTIONS = {"BUY", "SELL"}
# Per NT8 docs (Commands and Valid Parameters) the stop type is
# STOPMARKET — NT rejects "STOP" ("holds invalid order type parameter").
VALID_ORDER_TYPES = {"MARKET", "LIMIT", "STOPMARKET", "STOPLIMIT"}
VALID_TIF = {"DAY", "GTC"}


def sanitize_ati(value: str) -> str:
    # NOTE: also strips C0/C1 control characters, not just the ATI field
    # separators. Account names arrive from the web API and are printed into
    # the pinned terminal header, where a bare ESC would let a stored name
    # repaint the live session status of a running trading app.
    """Strip characters that could break ATI line-based parsing or inject fields."""
    return "".join(
        ch for ch in value.replace(';', '')
        if ch.isprintable() or ch == ' ')


_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip_terminal_input(value: str) -> str:
    """Remove ANSI escape sequences and control chars from typed input.

    Arrow keys pressed at a cooked-mode prompt leak CSI sequences into the
    line buffer — one produced a garbage account_limits config key like
    '\\x1b[B\\x1b[B\\x1b[B6'. Applied to every read_line_raw result.
    """
    value = _ANSI_ESCAPE_RE.sub("", value)
    return "".join(c for c in value if c == "\t" or ord(c) >= 32)



def signal_contract_cap() -> int:
    """config "max_signal_contracts": the largest quantity one signal may
    carry; 0 (or junk) means no cap; unset means MAX_SIGNAL_CONTRACTS_DEFAULT."""
    raw = config_get("max_signal_contracts", MAX_SIGNAL_CONTRACTS_DEFAULT)
    try:
        cap = int(raw)
    except (TypeError, ValueError):
        return 0
    return cap if cap > 0 else 0


def allowed_signal_roots() -> frozenset:
    """config "allowed_roots": the only roots an entry may trade, upper-cased;
    empty (the default) means any root."""
    raw = config_get("allowed_roots", None)
    if isinstance(raw, str):
        raw = raw.split(",")
    if not isinstance(raw, (list, tuple, set)):
        return frozenset()
    return frozenset(_alias_root(str(r)).upper() for r in raw if str(r).strip())


def validate_signal(parts: list[str]) -> str | None:
    """Validate signal fields against NinjaTrader ATI OIF spec, then this
    app's own limits (max_signal_contracts, allowed_roots) on entries.

    Returns None if valid, or an error string describing the problem.
    """
    if not parts:
        return "empty signal"

    # Guard against oversized or malformed payloads
    if len(parts) > MAX_SIGNAL_FIELDS:
        return f"too many fields: {len(parts)} (max {MAX_SIGNAL_FIELDS})"
    for i, field in enumerate(parts):
        if len(field) > MAX_FIELD_LENGTH:
            return f"field {i} too long: {len(field)} bytes (max {MAX_FIELD_LENGTH})"

    cmd = parts[0].upper()
    if cmd in GLOBAL_ATI_COMMANDS:
        return (f"{cmd} refused: it acts on EVERY account and connection on this "
                "NinjaTrader, not on the managed accounts")
    if cmd not in VALID_ATI_COMMANDS:
        return f"unknown command: {cmd}"

    # Commands that require order fields: PLACE, REVERSEPOSITION
    if cmd in ("PLACE", "REVERSEPOSITION"):
        if len(parts) < 13:
            return f"{cmd} requires 13 fields, got {len(parts)}"
        action = parts[3].upper()
        if action not in VALID_ACTIONS:
            return f"invalid action: {action}"
        try:
            qty = int(parts[4])
            if qty <= 0:
                return f"invalid qty: {qty}"
        except ValueError:
            return f"non-numeric qty: {parts[4]}"
        cap = signal_contract_cap()
        if cap and qty > cap:
            return (f"qty {qty} is above max_signal_contracts ({cap}) — raise it in the config "
                    "if this size is intended")
        root = _alias_root(parts[2]).upper() if len(parts) > 2 else ""
        allowed = allowed_signal_roots()
        if allowed and root not in allowed:
            return (f"{root or parts[2] or '?'} is not in allowed_roots "
                    f"({', '.join(sorted(allowed))})")
        order_type = parts[5].upper()
        if order_type not in VALID_ORDER_TYPES:
            return f"invalid order type: {order_type}"
        tif = parts[8].upper()
        if tif and tif not in VALID_TIF:
            return f"invalid TIF: {tif}"

    elif cmd == "CLOSEPOSITION":
        if len(parts) < 3:
            return "CLOSEPOSITION requires account and instrument"

    elif cmd == "CHANGE":
        if len(parts) < 11 or not parts[10]:
            return "CHANGE requires order ID (field 10)"

    elif cmd == "CANCEL":
        if len(parts) < 11 or not parts[10]:
            return "CANCEL requires order ID (field 10)"

    elif cmd == "CLOSESTRATEGY":
        if len(parts) < 13 or not parts[12]:
            return "CLOSESTRATEGY requires strategy ID (field 12)"

    return None


# ---------- Signal confirmation ----------
# After a signal fires, we snapshot positions for that instrument and verify
# NinjaTrader processed it by checking if the position changed.
CONFIRM_TIMEOUT = 9  # seconds to wait for position change after signal
# A leg is only called MISSING by a complete state dump NinjaTrader was
# asked for at least CONFIRM_TIMEOUT after the order was written. Until one
# lands the leg stays pending; with none by this many seconds the verdict
# is "unverified" — which is what it is — never "no fill".
CONFIRM_GIVE_UP_S = 60
MAX_PENDING_CONFIRMS = 64  # cap to prevent unbounded growth (one entry per account per signal)
_pending_confirms: list[dict] = []  # [{signal, ts, pre_pos, instrument, id, action}]
_confirms_lock = __import__("threading").Lock()

# ---------- Logging ----------
LOG_FILE = DATA_HOME / ".voidorigin_signals.log"
LOG_MAX_BYTES = 5 * 1024 * 1024  # 5 MB per file
LOG_BACKUP_COUNT = 3             # keep 3 rotated copies (.log.1, .log.2, .log.3)
logger = logging.getLogger("sockettrader")
logger.setLevel(logging.INFO)


class _OwnerOnlyRotatingFileHandler(logging.handlers.RotatingFileHandler):
    """RotatingFileHandler that keeps the log owner-only across rollovers.

    Chmodding once at startup is not enough: every rollover creates a
    brand new file at the process umask, so the live log drifts back to
    world-readable while only the rotated copies stay 0600. This file
    carries account numbers, balances and per-trade P&L, so the mode is
    re-applied to each new file as it is opened.
    """

    def _secure(self):
        if IS_WINDOWS:
            return
        try:
            os.chmod(self.baseFilename, 0o600)
        except OSError:
            pass          # logging must never take the app down

    def _open(self):
        stream = super()._open()
        self._secure()
        return stream

    def doRollover(self):
        super().doRollover()
        self._secure()


_log_handler = _OwnerOnlyRotatingFileHandler(
    str(LOG_FILE), maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8"
)
_log_handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
logger.addHandler(_log_handler)
_log_handler._secure()

# ---------- Duplicate detection ----------
# Track recent signal IDs (the unique number at the end of each signal)
_recent_signal_ids: deque[str] = deque(maxlen=100)

# ---------- Post-reconnect replay guard ----------
# Observed 2026-08-07 04:21:58: after an unclean disconnect ("no close frame
# received") the server re-delivered the last signals on reconnect. The PLACE
# was caught by id dedup, but CLOSEPOSITION signals from the publisher carry
# NO signal id, so the replayed close fired again and flattened a live
# position opened 100s earlier. Defense: remember the exact text of recently
# fired signals; an ID-LESS signal that byte-matches one fired within
# REPLAY_LOOKBACK_S and arrives within REPLAY_GRACE_S of a (re)connect is a
# replay and is dropped. Outside the post-connect window identical closes
# always fire — a genuine re-close mid-session is never suppressed.
REPLAY_GRACE_S = 45        # how long after a (re)connect replays can arrive
REPLAY_LOOKBACK_S = 900    # how far back a fired signal can match
_MAX_FIRED_KEYS = 64
_recent_fired: dict[str, float] = {}   # canonical signal text -> monotonic ts
_last_connect_mono: float | None = None
REPLAY_STATE_KEY = "replay_guard"   # config key mirroring both memories to disk
_replay_dirty = False                # a memory changed since the last mirror write
_replay_save_last = 0.0              # monotonic time of the last mirror write
_REPLAY_SAVE_MIN_GAP_S = 1.0         # a signal flood drives at most one write a second


def _note_fired_signal(signal_text: str):
    """Remember a signal we actually dispatched (for the replay guard)."""
    global _replay_dirty
    _recent_fired[signal_text] = time.monotonic()
    while len(_recent_fired) > _MAX_FIRED_KEYS:
        _recent_fired.pop(next(iter(_recent_fired)))
    _replay_dirty = True


def note_connected():
    """Mark a successful (re)connect — starts the replay-guard window."""
    global _last_connect_mono
    _last_connect_mono = time.monotonic()


def _signal_root(signal_text: str) -> str:
    """Root of the instrument field of a wire signal ('' when there is none)."""
    parts = signal_text.split(";")
    return _alias_root(parts[2]).upper() if len(parts) > 2 and parts[2].strip() else ""


def _entry_fired_after(signal_text: str, fired_at: float) -> bool:
    """Did this app FIRE an entry (PLACE / REVERSEPOSITION) on the same root
    after `fired_at`? Then a close identical to one fired before has a new
    position to act on and is a real close, not a replay — a replayed entry
    is stopped by id dedup and never fired, so a replay leaves no such mark."""
    root = _signal_root(signal_text)
    if not root:
        return False
    for text, ts in list(_recent_fired.items()):
        if ts <= fired_at:
            continue
        cmd = text.split(";", 1)[0].upper()
        if cmd in ("PLACE", "REVERSEPOSITION") and _signal_root(text) == root:
            return True
    return False


def _is_idless_replay(signal_text: str) -> bool:
    """True when an id-less signal is a server replay of one already fired:
    the same text fired within REPLAY_LOOKBACK_S, arriving within
    REPLAY_GRACE_S of a (re)connect, with no entry of ours on that root
    fired in between (1.0.4: a publisher that closed, re-entered and closed
    again inside the window used to lose the second close)."""
    if _last_connect_mono is None:
        return False
    now = time.monotonic()
    if now - _last_connect_mono > REPLAY_GRACE_S:
        return False
    fired_at = _recent_fired.get(signal_text)
    if fired_at is None or now - fired_at > REPLAY_LOOKBACK_S:
        return False
    return not _entry_fired_after(signal_text, fired_at)


# Both memories above are process state, but the server replays its recent
# signals on EVERY connect — the first one after a restart included. On
# 2026-09-24 14:12:35 a restart two minutes after a Gooping entry re-fired
# it one second after CONNECTED (two accounts filled twice): the id had
# died with the old process. The memories are therefore mirrored into the
# config file — one write per processed signal, taken right before the
# receive loop blocks for the next message — and reloaded at boot.


def _note_signal_id(sig_id: str):
    """Remember a signal id we have seen (id dedup) and mark the mirror."""
    global _replay_dirty
    _recent_signal_ids.append(sig_id)
    _replay_dirty = True


def _persist_replay_guard():
    """Mirror both dedup memories to disk in one config write. Fired-text
    stamps are stored wall-clock (monotonic time dies with the process);
    rows past REPLAY_LOOKBACK_S can never match again and are left out."""
    global _replay_dirty, _replay_save_last
    cfg = load_config()
    if not cfg and CONFIG_FILE.exists():
        return      # unreadable config: never replace it with a mirror-only file
    now_mono, now_wall = time.monotonic(), time.time()
    cfg[REPLAY_STATE_KEY] = {
        "ids": list(_recent_signal_ids),
        "fired": [[text, now_wall - (now_mono - ts)]
                  for text, ts in _recent_fired.items()
                  if now_mono - ts <= REPLAY_LOOKBACK_S],
    }
    save_config(cfg)
    _replay_dirty = False
    _replay_save_last = now_mono


def _flush_replay_guard(force: bool = False):
    """Write the mirror only when something changed (a no-op most ticks)
    and at most once a second unless forced, so publisher-driven text can
    never turn the signal path into a disk-write loop. A throttled change
    is written on the next tick — the receive loop wakes at least once a
    second — or at once when a connection drop forces it."""
    if _replay_dirty and (force or time.monotonic() - _replay_save_last
                          >= _REPLAY_SAVE_MIN_GAP_S):
        _persist_replay_guard()


def _restore_replay_guard(cfg: dict | None = None):
    """Reload the dedup memories at boot so a restart inside the server's
    replay window drops the replay exactly as a running process would."""
    saved = (load_config() if cfg is None else cfg).get(REPLAY_STATE_KEY) or {}
    _recent_signal_ids.extend(str(i) for i in saved.get("ids") or [] if i)
    now_mono, now_wall = time.monotonic(), time.time()
    for row in saved.get("fired") or []:
        try:
            text, age = str(row[0]), now_wall - float(row[1])
        except (TypeError, ValueError, IndexError):
            continue
        if age <= REPLAY_LOOKBACK_S:
            # A stamp from the future (clock step, sub-ms rounding) is "now".
            _recent_fired[text] = now_mono - max(age, 0.0)


# The config file is read by several threads (the web server answering the
# dashboard's polls, the snapshot poller, the P&L tracker) and written by
# the asyncio loop (session baseline every ~30 s, the replay guard after
# every signal, profiles, limits). On Windows a rename over a file that any
# other handle has open fails with "Access is denied" — Python's open() does
# not share-for-delete — so every save that landed while another thread was
# mid-read was dropped on the floor: "Could not save config: ... .tmp",
# and the caller carried on believing it had saved. That is how a profile
# edited on Windows looked fine until the next restart. Linux renames over
# open files freely, which is why WSL never showed it.
#
# So: one lock around the file, an in-memory copy that every read is served
# from (the file is stat()ed — no handle — and re-read only when something
# else changed it on disk), a rename that retries through a transient
# Windows lock, and a save that REPORTS failure instead of printing and
# moving on. A refused save keeps the intended state in memory and is
# retried by the next save from anyone (config_flush_pending ticks it from
# the P&L tracker), so the file catches up instead of staying stale.
_cfg_lock = threading.RLock()
_cfg_cache: dict | None = None        # last good config, exactly as on disk (or as intended, see below)
_cfg_cache_path: str = ""             # the CONFIG_FILE the cache belongs to (tests redirect it)
_cfg_cache_stat: tuple | None = None  # (mtime_ns, size) the cache corresponds to
_cfg_unsaved = False                  # the cache holds a state the disk refused to take
_cfg_unreadable = False               # a file exists that could not be parsed, and no cache
_cfg_last_error = ""                  # last save failure, for the UI
_cfg_read_error = ""                  # last read failure logged (polls must not spam the log)
_cfg_overwrite_warned: tuple | None = None   # the external edit already warned about (retry runs every 2 s)
_cfg_disk_snapshot: dict | None = None  # the config as the DISK last had it (last good read or write): the base a pending save is diffed against
_cfg_last_save_failed = False         # the most recent save_config did not reach disk (any reason)
_cfg_writing = False                  # a rename is in flight: readers must not re-read the file mid-swap
_cfg_unreadable_next_try = 0.0        # monotonic: re-parse an unreadable file at most every 2 s
_cfg_disk_fail_count = 0
_cfg_gen = 0                          # bumped on every save_config; what the disk holds is _cfg_written_gen
_cfg_written_gen = 0
_cfg_write_lock = threading.Lock()    # serialises disk writes; held WITHOUT _cfg_lock so readers never wait on I/O
REPLACE_RETRIES = 10                  # × REPLACE_RETRY_S: how long a rename waits out a transient sharing lock
REPLACE_RETRY_S = 0.05                #   (0.5 s; a save that still fails is retried every 2 s off the loop thread)


def _cfg_stat() -> tuple | None:
    try:
        s = os.stat(CONFIG_FILE)
    except OSError:
        return None
    return (s.st_mtime_ns, s.st_size)


def _sanitize_cfg(cfg: dict) -> dict:
    """Self-heal: drop account_limits keys polluted with terminal control
    characters (arrow-key escapes captured before input stripping), and
    bring machine-specific values into this OS's form."""
    limits = cfg.get("account_limits")
    if isinstance(limits, dict):
        for key in [k for k in limits if any(ord(c) < 32 for c in k)]:
            del limits[key]
    _localize_cfg(cfg)
    return cfg


def load_config() -> dict:
    """The saved config, or an empty dict when there is none.

    Served from memory; the file is re-read only when it changed on disk
    (an edit by hand, or another process). A file that exists but cannot
    be read never turns into "{}" for a writer to save back over it: the
    last good copy is served instead, and if there is none, saves are
    refused until a read succeeds (see save_config)."""
    global _cfg_cache, _cfg_cache_path, _cfg_cache_stat, _cfg_unreadable, _cfg_read_error
    global _cfg_unreadable_next_try, _cfg_disk_snapshot
    with _cfg_lock:
        path = str(CONFIG_FILE)
        current = _cfg_stat()
        if _cfg_cache is not None and _cfg_cache_path == path:
            # While our own rename is in flight the file on disk is the
            # state being written; re-reading it here would hand a reader
            # the older copy and let it overwrite a newer in-memory save.
            if _cfg_unsaved or _cfg_writing or current == _cfg_cache_stat:
                return json.loads(json.dumps(_cfg_cache))
        if current is None:                       # no file
            _cfg_cache, _cfg_cache_path, _cfg_cache_stat = {}, path, None
            _cfg_disk_snapshot = {}
            _cfg_unreadable = False
            return {}
        if _cfg_unreadable and _cfg_cache_path == path and time.monotonic() < _cfg_unreadable_next_try:
            return {}                             # still unreadable a moment ago: do not re-parse per poll
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            if not isinstance(cfg, dict):
                raise ValueError("config root is not a JSON object")
        except (ValueError, OSError) as exc:
            # Logged on change only: this runs on every dashboard poll.
            if _cfg_cache is not None and _cfg_cache_path == path:
                msg = f"CONFIG  {CONFIG_FILE} unreadable ({exc}) — serving the last good copy"
                if msg != _cfg_read_error:
                    logger.warning(msg)
                    _cfg_read_error = msg
                return json.loads(json.dumps(_cfg_cache))
            msg = (f"CONFIG  {CONFIG_FILE} unreadable ({exc}) — saves are refused "
                   "until it can be read, so it is not overwritten")
            if msg != _cfg_read_error:
                logger.error(msg)
                _cfg_read_error = msg
            _cfg_unreadable = True
            _cfg_cache_path = path
            _cfg_unreadable_next_try = time.monotonic() + 2.0
            return {}
        if _cfg_read_error:
            logger.info(f"CONFIG  {CONFIG_FILE} readable again")
            _cfg_read_error = ""
        _cfg_unreadable = False
        _cfg_cache = _sanitize_cfg(cfg)
        _cfg_cache_path, _cfg_cache_stat = path, current
        _cfg_disk_snapshot = json.loads(json.dumps(_cfg_cache))
        return json.loads(json.dumps(_cfg_cache))


def config_get(key: str, default=None):
    """One config value (deep-copied), served from the same cache as
    load_config — without copying the whole config. The hot paths that
    read a single setting (get_account_limits for every account on every
    dashboard poll, the guard policies on every signal) used to pay a
    full JSON round-trip of the file each time."""
    with _cfg_lock:
        cfg = _cfg_cache
        path = str(CONFIG_FILE)
        if (cfg is None or _cfg_cache_path != path
                or (not _cfg_unsaved and _cfg_stat() != _cfg_cache_stat)):
            cfg = load_config()                  # (re)fills the cache; returns a copy
            return cfg.get(key, default)
        val = cfg.get(key, default)
        if isinstance(val, (dict, list)):
            return json.loads(json.dumps(val))
        return val


def cfg_port(value, default: int) -> int:
    """A TCP port from the config: 1–65535 as int, else `default`. A
    hand-edited `"nt_port": "36973"` or `"nt_port": "abc"` used to flow
    into socket calls as a string."""
    try:
        port = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return port if 1 <= port <= 65535 else default


def cfg_account_list(value, exclude: str = "") -> list[str]:
    """A list of account names from the config: strings only, trimmed,
    de-duplicated in order, `exclude` left out. A bare string is one
    account — `"follower_accounts": "Sim102"` used to iterate as six
    one-letter accounts."""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for a in value:
        name = sanitize_ati(str(a).strip()) if isinstance(a, (str, int)) else ""
        if name and name != exclude and name not in out:
            out.append(name)
    return out


def config_get_sub(key: str, sub: str, default=None):
    """One entry of a dict-valued setting (deep-copied) — account_limits
    for ONE account, without copying every account's row first."""
    with _cfg_lock:
        cfg = _cfg_cache
        path = str(CONFIG_FILE)
        if (cfg is None or _cfg_cache_path != path
                or (not _cfg_unsaved and _cfg_stat() != _cfg_cache_stat)):
            cfg = load_config()
        top = cfg.get(key)
        val = top.get(sub, default) if isinstance(top, dict) else default
        if isinstance(val, (dict, list)):
            return json.loads(json.dumps(val))
        return val


def _replace_file(tmp: str, dst: Path) -> None:
    """os.replace that waits out a transient Windows sharing lock (another
    process reading, Defender scanning the new file). The Windows drive
    seen from WSL (DrvFs) is subject to the same locks, so the retry is
    not keyed on the OS. Raises on final failure with the temp file
    removed — on any exit, an interrupt included."""
    try:
        for attempt in range(REPLACE_RETRIES):
            try:
                os.replace(tmp, dst)
                return
            except PermissionError:
                if attempt + 1 >= REPLACE_RETRIES:
                    raise
                time.sleep(REPLACE_RETRY_S)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _write_atomic(dst: Path, payload: str, prefix: str) -> None:
    """Write `payload` to `dst` atomically and privately; raises OSError."""
    fd, tmp = tempfile.mkstemp(dir=str(dst.parent), suffix=".tmp", prefix=prefix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
        if not IS_WINDOWS:
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass      # DrvFs (the Windows drive seen from WSL) ignores modes
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    _replace_file(tmp, dst)


def _save_failed_notice(what: str, exc: Exception) -> None:
    """Tell the operator a save was refused — on the dashboard's alert line
    when it is up, on the plain console before that. print() into the
    pinned layout is what used to scramble the screen."""
    text = f"  ✖  Could not save {what}: {exc}"
    try:
        if _controls_pinned:
            _dash_set_alert(Fore.RED + text + Style.RESET_ALL, sticky=True)
            return
    except Exception:
        pass
    print(Fore.RED + text + Style.RESET_ALL)


def save_config(cfg: dict) -> bool:
    """Persist config atomically. Returns True when it is on disk.

    On failure the intended state stays in memory (every later load_config
    sees it, and the next save from anyone writes it), the failure is
    logged and shown, and False is returned so the caller can say so."""
    global _cfg_cache, _cfg_cache_path, _cfg_gen, _cfg_last_error, _cfg_last_save_failed
    with _cfg_lock:
        path = str(CONFIG_FILE)
        if _cfg_unreadable and _cfg_stat() is not None:
            # Never replace a file we could not read with whatever a caller
            # built from the "{}" it was handed — that is a config wipe.
            msg = "existing config file is unreadable — fix or remove it first"
            if msg != _cfg_last_error:
                logger.error(f"CONFIG  save refused — {msg}")
                _save_failed_notice("config", OSError(msg))
                _cfg_last_error = msg
            _cfg_last_save_failed = True
            return False
        _cfg_cache = _sanitize_cfg(json.loads(json.dumps(cfg)))   # same healing as a read
        _cfg_cache_path = path
        _cfg_gen += 1
    return _cfg_write_latest()


def _cfg_merge_external(path: Path, now_stat: tuple) -> None:
    """Fold an external edit of the config file into the pending in-memory
    state before that state is written (caller holds both config locks).

    Base = the file as it is now. Over it go the top-level keys THIS app
    changed since the disk and the cache last agreed (_cfg_disk_snapshot):
    set keys are set, keys this app removed are removed. Everything else
    is taken from the file. The file not parsing falls back to the old
    behaviour (this app's state replaces it), said once per edit."""
    global _cfg_cache, _cfg_overwrite_warned
    try:
        with open(path, "r", encoding="utf-8") as f:
            disk = json.load(f)
        if not isinstance(disk, dict):
            raise ValueError("config root is not a JSON object")
    except (OSError, ValueError) as exc:
        if now_stat != _cfg_overwrite_warned:
            logger.warning(f"CONFIG  {path} was changed by something else while saves were "
                           f"refused and cannot be read ({exc}) — replacing it with this "
                           "app's state")
            _cfg_overwrite_warned = now_stat
        return
    disk = _sanitize_cfg(disk)
    base = _cfg_disk_snapshot if isinstance(_cfg_disk_snapshot, dict) else {}
    cache = _cfg_cache if isinstance(_cfg_cache, dict) else {}
    missing = object()
    ours = [k for k in set(cache) | set(base) if cache.get(k, missing) != base.get(k, missing)]
    merged = json.loads(json.dumps(disk))
    kept_theirs = [k for k in disk if k not in ours and disk.get(k) != cache.get(k, missing)]
    conflicts = []
    for k in ours:
        if k in disk and disk[k] != base.get(k, missing) and disk[k] != cache.get(k, missing):
            conflicts.append(k)
        if k in cache:
            merged[k] = json.loads(json.dumps(cache[k]))
        else:
            merged.pop(k, None)
    _cfg_cache = merged
    if now_stat != _cfg_overwrite_warned:
        logger.warning(
            f"CONFIG  {path} was changed by something else while saves were refused — "
            f"merged: this app's {sorted(ours) or 'nothing'} over the file's "
            f"{sorted(kept_theirs) or 'nothing'}"
            + (f"; both changed {sorted(conflicts)} — this app's version kept" if conflicts else ""))
        _cfg_overwrite_warned = now_stat


def _cfg_write_latest() -> bool:
    """Put the newest in-memory config on disk. True when the disk holds it.

    The write happens outside _cfg_lock, so a reader on the trading path
    (hedge_guard_mode, get_account_limits) is never parked behind a rename
    that is waiting out a file lock; _cfg_write_lock serialises writers,
    and every writer writes the NEWEST state — a save that queued behind
    another never puts an older copy on disk over a newer one."""
    global _cfg_cache_stat, _cfg_unsaved, _cfg_unreadable, _cfg_last_error
    global _cfg_disk_fail_count, _cfg_written_gen, _cfg_overwrite_warned
    global _cfg_last_save_failed, _cfg_writing, _cfg_cache, _cfg_disk_snapshot
    with _cfg_write_lock:
        with _cfg_lock:
            if _cfg_cache is None:
                return True
            if _cfg_gen == _cfg_written_gen and not _cfg_unsaved:
                return True                      # already on disk
            gen, path = _cfg_gen, Path(_cfg_cache_path)
            _cfg_writing = True
            now_stat = _cfg_stat()
            if (_cfg_unsaved and now_stat is not None and now_stat != _cfg_cache_stat
                    and str(CONFIG_FILE) == str(path)):
                # The file changed under us while saves were being refused:
                # another writer this process's lock does not cover (an
                # older build, the other OS with the lock overridden, an
                # edit by hand). Writing our whole cache over it would throw
                # that writer's changes away — the 2026-10-29 failure mode,
                # where the profiles a week of trading ran on existed in
                # one process's memory only. So: take the disk as the base
                # and lay THIS app's pending changes over it, key by key;
                # a key both sides changed goes to this app (the operator
                # set it here, and it is the state the UI shows).
                _cfg_merge_external(path, now_stat)
            payload = json.dumps(_cfg_cache, indent=2)
            written = json.loads(payload)
        try:
            _write_atomic(path, payload, ".voidorigin_")
        except OSError as exc:
            with _cfg_lock:
                _cfg_writing = False
                _cfg_unsaved = True
                _cfg_last_save_failed = True
                _cfg_disk_fail_count += 1
                msg = str(exc)
                if msg != _cfg_last_error:
                    logger.error(f"CONFIG  save failed: {exc} — kept in memory, will retry")
                    _save_failed_notice("config", exc)
                _cfg_last_error = msg
            return False
        with _cfg_lock:
            _cfg_written_gen = gen
            if str(CONFIG_FILE) == str(path):
                _cfg_cache_stat = _cfg_stat()
                _cfg_disk_snapshot = written
            _cfg_writing = False
            recovered = _cfg_unsaved
            if recovered:
                logger.info(f"CONFIG  save recovered after {_cfg_disk_fail_count} refusal(s)")
            _cfg_unsaved = False
            _cfg_unreadable = False
            _cfg_last_save_failed = False
            _cfg_last_error = ""
            _cfg_disk_fail_count = 0
            newer = _cfg_gen != gen
        if recovered:
            try:
                if _controls_pinned:
                    _dash_set_alert(Fore.GREEN + "  ✔  Config saves recovered — settings are on disk."
                                    + Style.RESET_ALL)
            except Exception:
                pass
    # A save landed while this one was writing: write again so the disk
    # ends on the newest state.
    return _cfg_write_latest() if newer else True


def config_flush_pending() -> bool:
    """Retry a save the disk refused earlier. True when nothing is pending."""
    with _cfg_lock:
        pending = _cfg_unsaved and _cfg_cache is not None
    return _cfg_write_latest() if pending else True


def config_save_warning() -> str:
    """Suffix for a UI message when the last save did not reach disk —
    whether it is being retried (a refused rename) or cannot be retried
    at all (the file on disk is unreadable and must be fixed by hand)."""
    with _cfg_lock:
        if _cfg_unsaved:
            return f"  ⚠  NOT written to disk yet ({_cfg_last_error}) — retrying"
        if _cfg_last_save_failed:
            return f"  ⚠  NOT saved ({_cfg_last_error})"
        return ""


# ---------- Machine-specific config values ----------
# The config is shared between Windows and WSL runs, but two of its values
# are only meaningful on the OS that wrote them: the NinjaTrader incoming
# folder (C:\Users\… vs /mnt/c/Users/…) and the explicit NinjaTrader host
# override (loopback on Windows, the WSL gateway address inside WSL). The
# folder is translated on load; the host override is remembered together
# with the OS that set it and ignored elsewhere (auto-detect takes over).
_WIN_DRIVE_RE = re.compile(r"^([A-Za-z]):[\\/](.*)$")
_WSL_MNT_RE = re.compile(r"^(?:/mnt)?/([a-zA-Z])(?:/(.*))?$")   # /mnt/c/… or a custom root's /c/…


def _wsl_mount_root() -> str:
    """Where WSL mounts Windows drives — "/mnt" unless the data home says
    otherwise (a custom automount root shows up in its own path)."""
    # as_posix-style: a WindowsPath (the test suite on windows-latest
    # exercises the WSL branch there) stringifies with backslashes.
    m = re.match(r"^(.*)/[a-zA-Z]/Users/", str(DATA_HOME).replace("\\", "/"))
    return m.group(1) if m else "/mnt"


def localize_path(raw) -> str:
    """A path from the shared config in this OS's form."""
    if not isinstance(raw, str) or not raw:
        return raw
    if IS_WSL:
        m = _WIN_DRIVE_RE.match(raw)
        if m:
            return f"{_wsl_mount_root()}/{m.group(1).lower()}/" + m.group(2).replace("\\", "/")
    if IS_WINDOWS:
        m = _WSL_MNT_RE.match(raw)
        if m:
            tail = (m.group(2) or "").replace("/", "\\")
            return f"{m.group(1).upper()}:\\{tail}"
    return raw


def _platform_tag() -> str:
    return "windows" if IS_WINDOWS else ("wsl" if IS_WSL else "posix")


def _localize_cfg(cfg: dict) -> None:
    out_dir = cfg.get("output_directory")
    if isinstance(out_dir, str) and out_dir:
        cfg["output_directory"] = localize_path(out_dir)


def effective_nt_host(cfg: dict) -> str:
    """The explicit NinjaTrader host override, or "" when it was set from
    the other OS (where it names a different machine) — the stored value
    itself is left alone so that OS keeps it."""
    host = str(cfg.get("nt_host", "") or "").strip()
    host_os = cfg.get("nt_host_os")
    if host and isinstance(host_os, str) and host_os and host_os != _platform_tag():
        return ""
    if host and not host_os and IS_WSL and host.lower() in ("127.0.0.1", "localhost", "::1"):
        # Untagged (set before the tag existed) loopback: it can only have
        # meant the Windows side's own NinjaTrader; inside WSL loopback is
        # the Linux VM, where nothing listens.
        return ""
    return host


# ---------- Micro contract conversion ----------
# CME micro equivalents keyed by full-size root symbol. Most micros take
# an "M" prefix (ES→MES, NQ→MNQ) but not all — Russell is M2K, silver is
# SIL — so translation is a lookup, never string surgery. The "micro_map"
# dict in the config file extends or overrides this table; mapping a root
# to itself (e.g. "GC": "GC") opts that symbol out of conversion.
MICRO_MAP = {
    "ES":  "MES",   # Micro E-mini S&P 500
    "NQ":  "MNQ",   # Micro E-mini Nasdaq-100
    "YM":  "MYM",   # Micro E-mini Dow
    "RTY": "M2K",   # Micro E-mini Russell 2000
    "GC":  "MGC",   # Micro Gold
    "SI":  "SIL",   # Micro Silver (1,000 oz)
    "HG":  "MHG",   # Micro Copper
    "CL":  "MCL",   # Micro WTI Crude Oil
    "NG":  "MNG",   # Micro Henry Hub Natural Gas
    "BTC": "MBT",   # Micro Bitcoin
    "ETH": "MET",   # Micro Ether
    "6E":  "M6E",   # E-micro EUR/USD
    "6A":  "M6A",   # E-micro AUD/USD
    "6B":  "M6B",   # E-micro GBP/USD
}
micro_map: dict[str, str] = dict(MICRO_MAP)  # active table: defaults + config overrides
_micro_unmapped_warned: set[str] = set()     # roots already warned about this run


def load_micro_map(cfg: dict) -> dict[str, str]:
    """Return the built-in micro table merged with config "micro_map" overrides."""
    merged = dict(MICRO_MAP)
    overrides = cfg.get("micro_map", {})
    if isinstance(overrides, dict):
        for root, micro in overrides.items():
            if isinstance(root, str) and isinstance(micro, str) and root.strip() and micro.strip():
                merged[root.strip().upper()] = micro.strip().upper()
    return merged


def to_micro_instrument(instrument: str) -> str:
    """Translate a full-size instrument to its micro: "NQ 06-26" → "MNQ 06-26".

    The expiry suffix is kept as-is — micros list the same contract months
    as their parent. Instruments already in micro form pass through
    unchanged, and a root with no known micro passes through with a
    one-time warning so the user notices they're still trading full size.
    """
    root, sep, rest = instrument.partition(" ")
    key = root.strip().upper()
    micro = micro_map.get(key)
    if micro:
        return micro + sep + rest
    if key and key not in micro_map.values() and key not in _micro_unmapped_warned:
        _micro_unmapped_warned.add(key)
        logger.warning(f"MICRO MODE  no micro equivalent for '{root}' — instrument sent unchanged")
        _dash_set_alert(
            Fore.YELLOW + f"  ⚠  Micro mode: no micro equivalent for {root} — sent full-size" + Style.RESET_ALL)
    return instrument


def toggle_micro_mode() -> bool:
    """Flip micro conversion on/off, persist it, and reload map overrides."""
    global micro_mode, micro_map
    micro_mode = not micro_mode
    cfg = load_config()
    cfg["micro_mode"] = micro_mode
    save_config(cfg)
    micro_map = load_micro_map(cfg)
    logger.info(f"MICRO MODE  {'ON' if micro_mode else 'OFF'}")
    return micro_mode


# ---------- Global strategy → symbol filter ----------
# One map — "GoldStrat only ever trades GC, NasdaqStrat only NQ" — applied
# to the WHOLE fan-out before any per-account leg exists, so it does not
# have to be repeated in every account's profile (the per-account
# scoped-rule pairs still work and compose on top). A listed strategy may
# only OPEN positions on its listed markets; strategies not listed are
# unrestricted. Exit priority holds: closes are never filtered, and a
# reversal for a filtered-out market is downgraded to a close for every
# account so the old position still exits.

strategy_symbols: dict[str, list[str]] = {}   # publisher strategy (lowercase) -> roots

# Publisher strategy names seen on the wire (field 11), most recent first.
# Feeds the clickable strategy pickers in the terminal and web filter
# editors so the user never has to transcribe a name from the log.
MAX_SEEN_STRATEGIES = 20
pub_strategies_seen: list[str] = []
_seen_dirty = False
_seen_save_last = 0.0
_SEEN_SAVE_INTERVAL = 5.0   # seconds between config writes from the signal path


def _flush_seen(force: bool = False):
    """Persist pub_strategies_seen to config ("strategies_seen").

    Throttled: at most one write per _SEEN_SAVE_INTERVAL, so a server
    spamming ever-new field-11 names cannot turn the signal path into a
    config-write loop. Later signals (exits included) flush what a burst
    left pending; a name lost to an exit mid-window costs only picker
    convenience. Best-effort — never breaks signal handling.
    """
    global _seen_dirty, _seen_save_last
    if not _seen_dirty:
        return
    now = time.monotonic()
    if not force and now - _seen_save_last < _SEEN_SAVE_INTERVAL:
        return
    _seen_save_last = now
    _seen_dirty = False
    try:
        cfg = load_config()
        cfg["strategies_seen"] = list(pub_strategies_seen)
        save_config(cfg)
    except OSError:
        pass


def _record_pub_strategy(name: str):
    """Remember a publisher strategy name for the filter pickers.

    Persisted only when a NEW name appears — strategies are few, so this
    almost never writes on the signal path — via the throttled _flush_seen.
    """
    name = sanitize_ati(name.strip())
    if not name:
        return
    if pub_strategies_seen and pub_strategies_seen[0] == name:
        _flush_seen()
        return
    is_new = name not in pub_strategies_seen
    if not is_new:
        pub_strategies_seen.remove(name)
    pub_strategies_seen.insert(0, name)
    del pub_strategies_seen[MAX_SEEN_STRATEGIES:]
    global _seen_dirty
    _seen_dirty = _seen_dirty or is_new
    _flush_seen()


def _known_roots() -> set[str]:
    """Every instrument root the app knows: catalog fulls + micros, plus
    any user-configured micro-map pairs."""
    roots: set[str] = set()
    for full, _desc, micro, _months, _group in FUTURES_CATALOG:
        roots.add(full)
        if micro:
            roots.add(micro)
    for k, v in micro_map.items():
        roots.add(k)
        if v:
            roots.add(v)
    return roots


def atm_base_key(name: str) -> str:
    """Identity key linking a publisher strategy name to its ATM template.

    The bundled templates carry instrument-prefixed PascalCase filenames
    (GC-MacroZoneB.xml) while publishers send snake_case ids
    (macro_zone_b); this collapses both — and MacroZoneB — to
    'macrozoneb' by stripping a leading '<known root>-' prefix and then
    normalizing away case and separators. Used so a filter keyed by the
    template name still catches the strategy on OTHER instruments, which
    is the whole point of the filter.
    """
    head, sep, tail = name.strip().partition("-")
    if sep and tail.strip() and head.strip().upper() in _known_roots():
        name = tail
    return _norm_atm_name(name)


def atm_root_prefix(name: str) -> str:
    """The '<known root>-' prefix a strategy name carries ('GC' for
    'GC-MacroZoneB'), or '' when it carries none ('macro_zone_b')."""
    head, sep, tail = name.strip().partition("-")
    if sep and tail.strip() and head.strip().upper() in _known_roots():
        return head.strip().upper()
    return ""


def strategy_names_match(key: str, wire: str) -> bool:
    """Does a filter key apply to a publisher strategy name?

    Exact (case-insensitive) first. Then by identity: names that collapse
    to the same `atm_base_key` are the same strategy — PROVIDED at most
    one of them carries an instrument prefix. 'GC-MacroZoneB' still
    catches 'macro_zone_b' (the template-to-wire link the filter was
    built for), but 'ES-ChopFade', 'GC-ChopFade' and 'NQ-ChopFade' are
    three strategies: a publisher that names its strategies per market
    (this user's whole template set) must be able to filter one without
    gagging the other two on their own markets (2026-11-03 review: a
    filter 'ES-ChopFade → ES' would have blocked NQ-ChopFade on NQ).
    """
    k, w = key.strip(), wire.strip()
    if not k or not w:
        return False
    if k.lower() == w.lower():
        return True
    kp, wp = atm_root_prefix(k), atm_root_prefix(w)
    if kp and wp and kp != wp:
        return False
    base = atm_base_key(k)
    return bool(base) and base == atm_base_key(w)


def load_strategy_symbols(cfg: dict) -> dict[str, list[str]]:
    """Sanitize the config "strategy_symbols" map.

    Keys are publisher strategy names (field 11 of the raw signal, matched
    case-insensitively); values are symbol roots — a list or a "GC, NQ"
    style string. Micro/full twins fold together at match time, so "GC"
    covers MGC. Entries that sanitize to nothing are dropped, which is
    also how the web editor removes one.
    """
    out: dict[str, list[str]] = {}
    raw = cfg.get("strategy_symbols")
    if not isinstance(raw, dict):
        return out
    for strat, syms in raw.items():
        name = sanitize_ati(str(strat).strip()).lower()
        if not name:
            continue
        if isinstance(syms, str):
            syms = syms.replace(",", " ").split()
        if not isinstance(syms, list):
            continue
        roots: list[str] = []
        for sym in syms:
            root = sanitize_ati(str(sym).strip().upper())
            if root and root not in roots:
                roots.append(root)
        if roots:
            out[name] = roots
    return out


def save_strategy_symbols():
    """Persist the active strategy → symbol map to config."""
    cfg = load_config()
    if strategy_symbols:
        cfg["strategy_symbols"] = {k: list(v) for k, v in strategy_symbols.items()}
    else:
        cfg.pop("strategy_symbols", None)
    save_config(cfg)
    logger.info(f"STRATEGY FILTERS SAVED  {strategy_symbols or 'none'}")


def strategy_filter_symbols(pub_strategy: str) -> list[str] | None:
    """Allowed roots for a publisher strategy, or None when unfiltered.

    A filter key matches the raw signal name exactly (lowercased — the
    legacy behavior), or by ATM-template identity: the key and the name
    collapse to the same `atm_base_key`, so a filter saved against the
    template 'GC-MacroZoneB' catches signals carrying 'macro_zone_b', and
    a config `atm_aliases` redirect (publisher id → template) is followed
    too. If several keys collapse onto one strategy (hand-edited config —
    both editors consolidate duplicates), their allowed lists union with
    the exact key's roots first, so the answer does not depend on which
    spelling the wire happens to use.
    """
    strat = (pub_strategy or "").strip()
    if not strat:
        return None
    exact = strategy_symbols.get(strat.lower())
    merged: list[str] = list(exact) if exact else []
    names = [strat]
    alias = atm_aliases.get(strat) or atm_aliases.get(strat.lower())
    if alias:
        names.append(alias)
    for key, roots in sorted(strategy_symbols.items()):
        if key != strat.lower() and any(strategy_names_match(key, n) for n in names):
            for root in roots:
                if root not in merged:
                    merged.append(root)
    return merged or None


def strategy_symbol_block(pub_strategy: str, instrument: str) -> str | None:
    """Why the global filter refuses this ENTRY, or None to allow it.

    Never blocks: strategies not in the map, signals with no publisher
    strategy name, and signals with no instrument. Exits are not routed
    through this at all — the caller only consults it for commands that
    open a position.
    """
    allowed = strategy_filter_symbols(pub_strategy)
    if not allowed:
        return None
    root = _instrument_root(instrument)
    if not root:
        return None
    if _symbol_matches(allowed, root):
        return None
    return f"strategy '{pub_strategy}' only trades {', '.join(allowed)}"


def to_full_instrument(instrument: str) -> str:
    """Translate a micro instrument back to full size: "MNQ 06-26" → "NQ 06-26".

    Reverse lookup of the active micro table; symbols a user opted out with a
    self-mapping ("GC": "GC") are excluded so they never flip. Instruments
    already full-size (or unknown) pass through unchanged.
    """
    root, sep, rest = instrument.partition(" ")
    key = root.strip().upper()
    reverse = {v: k for k, v in micro_map.items() if v != k}
    full = reverse.get(key)
    if full:
        return full + sep + rest
    return instrument


# ---------- Per-account trade profiles ----------
# Every copy-trade account (the leader included) can carry a *profile*: a
# default rule plus optional rules scoped by symbol and/or the publisher's
# strategy name (fields 2 and 11 of the incoming signal). A rule reshapes how
# THAT account trades a signal — contract size (micros/full), quantity,
# direction inversion, entry delay, staggered entry, ATM template override,
# and an optional AI gate — independently of the leader and of the global
# micro toggle. A profile can also carry `symbols_allowed`, an account-wide
# market filter: the account only ENTERS trades on those roots (micro/full
# twins included) and simply sits out signals for anything else, while still
# participating fully — copy or round-robin — in the markets it does trade.
#
# Hard safety principle: EXITS ARE NEVER BLOCKED, DELAYED, OR AI-GATED.
# CLOSEPOSITION / CLOSESTRATEGY / CANCEL always flow immediately; a
# REVERSEPOSITION that a rule won't take as a new entry is downgraded to a
# CLOSEPOSITION so the old position still exits. The only exception is
# CHANGE on an inverted account, which is dropped because the publisher's
# price levels are for the opposite side (the account's own ATM template
# manages its stops).
#
# A profile can also carry `prop: true` (plus optional `prop_flat_et` /
# `prop_cutoff_et` ET times), marking the account as a prop-firm funded or
# evaluation account. Prop accounts run under the close-before-open engine:
# one position at a time (a new entry first closes — and CONFIRMS closed —
# whatever the account holds in other markets), no opposite sides across
# accounts, no new entries near the close, and an automatic flatten before
# the firm's own 4:59 PM ET liquidation. See the prop section below.

DEFAULT_RULE = {
    "enabled": True,            # False blocks NEW entries only — exits still flow
    "size": "inherit",          # inherit (global micro toggle) | micros | full
    "qty_mode": "copy",         # copy | fixed | multiple
    "qty_value": 1.0,           # contracts (fixed) or multiplier (multiple)
    "max_contracts": 0,         # hard cap on any single entry; 0 = no cap
    "direction": "normal",      # normal | invert (fade the publisher)
    "delay_ms": 0,              # wait before entering (entries only)
    "delay_jitter_ms": 0,       # + random 0..N ms on top of delay_ms
    "stagger_entries": 1,       # split an entry into N tranches (1 = off)
    "stagger_interval_ms": 1000,  # pause between tranches
    "atm": "",                  # per-account ATM template ("" = session default)
    "ai": None,                 # AI gate config dict, or None (see AI section)
    "reset_verify": "inherit",  # inherit (global) | on | off — wait for PROOF the
                                # standing position cleared before an opposite-
                                # direction reset entry, instead of a blind settle
}

RULE_CLAMPS = {
    "qty_value": (0.0, 1000.0),
    "max_contracts": (0, 1000),
    "delay_ms": (0, 600_000),
    "delay_jitter_ms": (0, 600_000),
    "stagger_entries": (1, 10),
    "stagger_interval_ms": (0, 600_000),
}

account_profiles: dict[str, dict] = {}   # account -> {"default": rule, "rules": [rule...]}
_atm_override_warned: set[str] = set()   # missing ATM templates already warned about
_pub_atm_fallback_warned: set[str] = set()  # publisher ATM names already alerted about
_stagger_placed: dict[tuple[str, str], int] = {}  # (account, ati id) -> tranches placed
_MAX_STAGGER_KEYS = 512
_leg_tasks: set[asyncio.Task] = set()    # in-flight deferred legs (delay/AI/stagger)


def _coerce_ai(raw: dict) -> dict | None:
    """Sanitize an AI-gate config dict from disk/editor; None if unusable.

    The endpoint must be http/https and the key env var must look like an
    env var name: an AI gate makes an outbound request carrying an API key,
    so a malformed URL or a stray env name here would leak a secret to the
    wrong place. AI gates are configured from the terminal only — the web
    API refuses to set them (see _web_set_profiles).
    """
    provider = str(raw.get("provider", "")).strip().lower()
    if provider not in AI_PROVIDERS:
        return None
    defaults = AI_PROVIDERS[provider]
    try:
        timeout_ms = int(raw.get("timeout_ms", 8000))
    except (TypeError, ValueError):
        timeout_ms = 8000
    endpoint = str(raw.get("endpoint") or defaults["endpoint"]).strip()
    if endpoint:
        parsed = urllib.parse.urlparse(endpoint)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            logger.warning(f"AI GATE  rejected endpoint '{endpoint[:80]}' — need http(s) URL")
            return None
    key_env = str(raw.get("api_key_env") or defaults["key_env"]).strip()
    if key_env and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", key_env):
        logger.warning(f"AI GATE  rejected api_key_env '{key_env[:40]}'")
        return None
    return {
        "provider": provider,
        "model": str(raw.get("model") or defaults["model"]).strip(),
        "endpoint": endpoint,
        "api_key_env": key_env,
        "timeout_ms": max(1000, min(timeout_ms, 60_000)),
        "on_error": "allow" if str(raw.get("on_error", "skip")).lower() == "allow" else "skip",
        "instructions": str(raw.get("instructions", ""))[:2000],
    }


def _coerce_rule(raw: dict, scoped: bool = False) -> dict:
    """Sanitize one rule dict from disk/editor. Unknown keys are dropped,
    known keys are type-coerced and clamped; only keys present in `raw`
    appear in the result (absent = inherit)."""
    out: dict = {}
    if not isinstance(raw, dict):
        return out
    if scoped:
        for key in ("symbols", "strategies"):
            vals = raw.get(key)
            if isinstance(vals, str):
                vals = vals.replace(",", " ").split()
            if isinstance(vals, list):
                cleaned = [str(v).strip() for v in vals if str(v).strip()]
                if cleaned:
                    out[key] = cleaned
        if not out:
            # A scoped rule with no symbols and no strategies is not a rule,
            # it is a second default that shadows every rule after it — on
            # an ENTRIES-OFF profile with Entries ON it silently turns the
            # account back into "take everything" (1632306, 2026-11-03:
            # an ADD RULE saved before a strategy chip was picked, and the
            # account traded four strategies it was meant to ignore). It
            # coerces to nothing, like a rule with no keys at all: dropped
            # on load, refused by the editors, never matched.
            return out
    if "enabled" in raw:
        out["enabled"] = bool(raw["enabled"])
    size = str(raw.get("size", "")).strip().lower()
    if size in ("inherit", "micros", "full"):
        out["size"] = size
    qty_mode = str(raw.get("qty_mode", "")).strip().lower()
    if qty_mode in ("copy", "fixed", "multiple"):
        out["qty_mode"] = qty_mode
    if "qty_value" in raw:
        try:
            lo, hi = RULE_CLAMPS["qty_value"]
            out["qty_value"] = max(lo, min(float(raw["qty_value"]), hi))
        except (TypeError, ValueError):
            pass
    for key in ("max_contracts", "delay_ms", "delay_jitter_ms",
                "stagger_entries", "stagger_interval_ms"):
        if key in raw:
            try:
                lo, hi = RULE_CLAMPS[key]
                out[key] = max(lo, min(int(raw[key]), hi))
            except (TypeError, ValueError):
                pass
    direction = str(raw.get("direction", "")).strip().lower()
    if direction in ("normal", "invert"):
        out["direction"] = direction
    reset_verify = str(raw.get("reset_verify", "")).strip().lower()
    if reset_verify in ("inherit", "on", "off"):
        out["reset_verify"] = reset_verify
    if "atm" in raw and isinstance(raw["atm"], str):
        out["atm"] = sanitize_ati(raw["atm"].strip())
    if "ai" in raw:
        out["ai"] = _coerce_ai(raw["ai"]) if isinstance(raw["ai"], dict) else None
    return out


def rule_lacks_scope(raw) -> bool:
    """A scoped rule that carries settings but neither `symbols` nor
    `strategies` — the shape that matched every signal before 2026-11-03.
    False for junk that is not a rule at all (nothing to warn about)."""
    if not isinstance(raw, dict):
        return False
    for key in ("symbols", "strategies"):
        vals = raw.get(key)
        if isinstance(vals, str):
            vals = vals.replace(",", " ").split()
        if isinstance(vals, list) and any(str(v).strip() for v in vals):
            return False
    return any(k in raw for k in DEFAULT_RULE)


def scopeless_rules(raw_profiles: dict) -> list[tuple[str, int]]:
    """(account, 1-based rule number) of every scope-less rule in a raw
    profiles payload — what an editor must refuse to save."""
    out: list[tuple[str, int]] = []
    if not isinstance(raw_profiles, dict):
        return out
    for acct, prof in raw_profiles.items():
        rules = prof.get("rules") if isinstance(prof, dict) else None
        if not isinstance(rules, list):
            continue
        for i, rule in enumerate(rules, 1):
            if rule_lacks_scope(rule):
                out.append((str(acct), i))
    return out


def load_account_profiles(cfg: dict) -> dict[str, dict]:
    """Load and sanitize the "account_profiles" config section."""
    out: dict[str, dict] = {}
    raw = cfg.get("account_profiles")
    if not isinstance(raw, dict):
        return out
    for acct, prof in raw.items():
        if not isinstance(acct, str) or not acct.strip() or not isinstance(prof, dict):
            continue
        entry: dict = {}
        default = _coerce_rule(prof.get("default", {}))
        if default:
            entry["default"] = default
        rules = []
        raw_rules = prof.get("rules", [])
        if isinstance(raw_rules, list):
            for i, raw_rule in enumerate(raw_rules, 1):
                rule = _coerce_rule(raw_rule, scoped=True)
                if rule:
                    rules.append(rule)
                elif rule_lacks_scope(raw_rule):
                    logger.warning(
                        f"PROFILES  {acct}: scoped rule {i} has no symbols and no "
                        "strategies — it would apply to EVERY signal; dropped. Give it "
                        "a scope (or move its settings into the DEFAULT rule)")
        if rules:
            entry["rules"] = rules
        allowed = prof.get("symbols_allowed")
        if isinstance(allowed, str):
            allowed = allowed.replace(",", " ").split()
        if isinstance(allowed, list):
            cleaned = []
            for sym in allowed:
                name = str(sym).strip().upper()
                if name and name not in cleaned:
                    cleaned.append(name)
            if cleaned:
                entry["symbols_allowed"] = cleaned
        if prof.get("close_before_open"):
            entry["close_before_open"] = True
        if prof.get("prop"):
            entry["prop"] = True
            firm = str(prof.get("prop_firm", "")).strip().lower()
            if firm:
                entry["prop_firm"] = firm
                if firm not in PROP_FIRM_PRESETS:
                    logger.warning(
                        f"PROP  unknown firm '{firm}' for {acct} — using default "
                        "flat/cutoff times; set prop_flat_et explicitly")
            for key in ("prop_flat_et", "prop_cutoff_et"):
                raw_t = prof.get(key)
                if raw_t in (None, ""):
                    continue
                hm = _parse_prop_hhmm(raw_t)
                if hm is None:
                    logger.warning(
                        f"PROP  {acct} {key}='{raw_t}' rejected — expected 24h "
                        "ET 'HH:MM' between 12:00 and 17:59; using the firm preset")
                    continue
                entry[key] = f"{hm[0]:02d}:{hm[1]:02d}"
            preset = PROP_FIRM_PRESETS.get(
                firm, (PROP_FLAT_ET_DEFAULT, PROP_CUTOFF_ET_DEFAULT))
            eff_flat = _parse_hhmm(entry.get("prop_flat_et")) or preset[0]
            eff_cut = _parse_hhmm(entry.get("prop_cutoff_et")) or preset[1]
            if eff_cut >= eff_flat:
                logger.warning(
                    f"PROP  {acct} entry cutoff {eff_cut[0]:02d}:{eff_cut[1]:02d} is not "
                    f"before its flat time {eff_flat[0]:02d}:{eff_flat[1]:02d} — entries "
                    "could fire after the daily flatten already ran")
        if entry:
            out[acct.strip()] = entry
    return out


def save_account_profiles() -> bool:
    """Prune empty profiles and persist account_profiles to config.

    Returns True when the file took it. On False the profiles are still
    live in memory (and in the config cache, so the next successful save
    of anything carries them) — callers say so rather than claim a save."""
    global account_profiles
    pruned: dict[str, dict] = {}
    for acct, prof in account_profiles.items():
        entry: dict = {}
        if prof.get("default"):
            entry["default"] = prof["default"]
        rules = [r for r in prof.get("rules", []) if r]
        if rules:
            entry["rules"] = rules
        if prof.get("symbols_allowed"):
            entry["symbols_allowed"] = prof["symbols_allowed"]
        if prof.get("close_before_open"):
            entry["close_before_open"] = True
        if prof.get("prop"):
            entry["prop"] = True
            for key in ("prop_firm", "prop_flat_et", "prop_cutoff_et"):
                if prof.get(key):
                    entry[key] = prof[key]
        if entry:
            pruned[acct] = entry
    account_profiles = pruned
    cfg = load_config()
    if pruned:
        cfg["account_profiles"] = pruned
    else:
        cfg.pop("account_profiles", None)
    ok = save_config(cfg)
    if ok:
        logger.info(f"PROFILES SAVED  accounts={sorted(pruned)}")
        _profile_history_snapshot(pruned)
    else:
        logger.error(f"PROFILES NOT SAVED (disk refused)  accounts={sorted(pruned)}")
    log_profile_digest("saved" if ok else "in memory, NOT on disk")
    return ok


def log_profile_digest(why: str):
    """One log line per profiled account saying what it will actually do —
    entries, size, qty, direction and each scoped rule with its scope. A
    restart that loads an older profile set than the one that was trading
    (2026-10-29: the file held the Oct 16–23 profiles, the process that
    died had been trading the Oct 25 ones from memory) is then visible in
    the log at the minute it happened, instead of three signals later."""
    try:
        for acct in sorted(account_profiles):
            prof = account_profiles[acct]
            rules = []
            for i, r in enumerate(prof.get("rules", []), 1):
                scope = ",".join(r.get("strategies") or []) or "any"
                syms = ",".join(r.get("symbols") or [])
                flags = []
                if "enabled" in r:
                    flags.append("on" if r["enabled"] else "OFF")
                elif rule_never_enters(prof, r):
                    flags.append("NEVER-ENTERS")
                for k in ("size", "qty_mode", "qty_value", "direction", "atm"):
                    if k in r:
                        flags.append(f"{k}={r[k]}")
                rules.append(f"{i}:{scope}{('@' + syms) if syms else ''}[{' '.join(flags)}]")
            logger.info(f"PROFILE DIGEST ({why})  {acct}: {profile_summary(acct)}"
                        + (f"  rules: {' '.join(rules)}" if rules else ""))
    except Exception as exc:          # a log line must never break a save or a boot
        logger.warning(f"PROFILE DIGEST  could not be written: {exc}")


PROFILE_HISTORY_DIR_NAME = ".voidorigin_profile_history"
PROFILE_HISTORY_KEEP = 60


def _profile_history_snapshot(profiles: dict):
    """Keep a dated copy of every profile set that reached the disk, under
    <data home>/.voidorigin_profile_history/<stamp>.json, newest 60 kept.
    Nothing reads them automatically: they exist so an operator who finds
    the app running on a profile set from a week ago has every version
    that was ever saved to go back to, with no other copy anywhere else."""
    try:
        # Beside the config (= DATA_HOME in production; the tests redirect
        # CONFIG_FILE and must never write into a real data home).
        hist = Path(CONFIG_FILE).parent / PROFILE_HISTORY_DIR_NAME
        hist.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"saved": datetime.now().isoformat(timespec="seconds"),
                              "account_profiles": profiles}, indent=2, sort_keys=True)
        latest = sorted(hist.glob("*.json"))
        if latest:
            try:
                prev = json.loads(latest[-1].read_text(encoding="utf-8"))
                if prev.get("account_profiles") == json.loads(payload)["account_profiles"]:
                    return                      # unchanged — no new copy
            except (OSError, ValueError):
                pass
        # Second-resolution stamp plus a sequence, so two saves inside one
        # tick (Windows clocks tick every 15 ms) get two files that still
        # sort in save order instead of one overwriting the other.
        base = datetime.now().strftime("%Y%m%d-%H%M%S")
        taken = [int(p.stem[len(base) + 1:]) for p in hist.glob(f"{base}-??.json")
                 if p.stem[len(base) + 1:].isdigit()]
        n = min(max(taken, default=-1) + 1, 99)     # never a freed lower slot: order is the name
        _write_atomic(hist / f"{base}-{n:02d}.json", payload, ".voidorigin_")
        for old in sorted(hist.glob("*.json"))[:-PROFILE_HISTORY_KEEP]:
            try:
                old.unlink()
            except OSError:
                pass
    except Exception as exc:
        logger.warning(f"PROFILE HISTORY  snapshot not written: {exc}")


def _save_profiles_tty() -> bool:
    """save_account_profiles for the terminal editors: says so on refusal."""
    ok = save_account_profiles()
    if not ok:
        print(Fore.RED + f"  ✖  Profile NOT written to disk ({_cfg_last_error}) — it stays "
              "live in this session and the save is retried automatically." + Style.RESET_ALL)
    return ok


# ---------- Profile export / import ----------
# A profile is a self-contained recipe — default rule, scoped rules, symbol
# filter, prop settings — so a setup proven on one account should move to
# another account, or to another machine, without being retyped field by
# field. The export is a small self-describing JSON document; the import
# takes that document (or a bare entry in the config file's own shape),
# runs it through the same sanitizer as the config file, and replaces the
# target's profile whole: an import means "trade like that", not a merge.
# Risk limits (session target / stop) are per-account money settings, not
# part of a profile, and never travel with one.
PROFILE_EXPORT_KEY = "socket_trader_profile"   # envelope marker; its value is the format
PROFILE_EXPORT_FORMAT = 1
_PROFILE_KEYS = ("default", "rules", "symbols_allowed", "close_before_open",
                 "prop", "prop_firm", "prop_flat_et", "prop_cutoff_et")


def export_profile_data(account: str) -> dict:
    """Portable JSON document for one account's profile (a deep copy)."""
    return {
        PROFILE_EXPORT_KEY: PROFILE_EXPORT_FORMAT,
        "app_version": __version__,
        "exported_from": account,
        "exported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "profile": json.loads(json.dumps(account_profiles.get(account) or {})),
    }


def profile_export_path(account: str) -> Path:
    """Default export file: visible in the home folder, named for the account."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", account).strip("._") or "account"
    return DATA_HOME / f"SocketTrader-profile-{safe}.json"


def write_profile_export(account: str, path: Path) -> None:
    path.write_text(json.dumps(export_profile_data(account), indent=2) + "\n",
                    encoding="utf-8")


def _has_ai_config(raw) -> bool:
    """True when a profiles payload carries any AI gate config."""
    if isinstance(raw, dict):
        return any((k == "ai" and bool(v)) or _has_ai_config(v) for k, v in raw.items())
    if isinstance(raw, list):
        return any(_has_ai_config(v) for v in raw)
    return False


def profile_ai_gates(prof: dict) -> list[dict]:
    """Every AI gate a profile carries — default rule first, then scoped."""
    gates = []
    for rule in [prof.get("default", {})] + list(prof.get("rules", [])):
        if isinstance(rule, dict) and isinstance(rule.get("ai"), dict) and rule["ai"]:
            gates.append(rule["ai"])
    return gates


def parse_profile_import(data, account: str = "") -> tuple[dict | None, str]:
    """Pick the profile entry out of an import document.

    Accepts an export envelope ({"profile": {...}}), a bare profile in the
    config file's own shape, or — when `account` is given — a whole
    `account_profiles` map (a config file or a `.voidorigin_profile_history`
    copy) from which that account's own entry is taken. Returns
    (raw_profile, error); the raw profile still has to go through
    load_account_profiles.
    """
    if not isinstance(data, dict):
        return None, "a profile document is a JSON object"
    if isinstance(data.get("profile"), dict):
        fmt = data.get(PROFILE_EXPORT_KEY)
        if isinstance(fmt, int) and not isinstance(fmt, bool) and fmt > PROFILE_EXPORT_FORMAT:
            return None, (f"profile format {fmt} is newer than this app reads "
                          f"(format {PROFILE_EXPORT_FORMAT}) — update SocketTrader")
        return data["profile"], ""
    if isinstance(data.get("account_profiles"), dict):
        whole = data["account_profiles"]
        names = ", ".join(sorted(str(k) for k in whole)) or "none"
        if account and isinstance(whole.get(account), dict):
            return whole[account], ""
        if account:
            return None, (f"that file holds whole profile sets, but none for {account} "
                          f"(it has: {names}) — export the account's profile, or pick "
                          "a file that has it")
        return None, ("that is a whole config file, not one profile — export the "
                      f"account's profile instead (it holds profiles for: {names})")
    if not any(k in data for k in _PROFILE_KEYS):
        return None, ("no profile settings found — expected an exported profile or "
                      "an account_profiles entry (default, rules, symbols_allowed, prop…)")
    return data, ""


def import_profile(account: str, data, source: str = "the file") -> tuple[bool, str]:
    """Replace `account`'s profile with the profile in `data` and persist it.

    `data` is an export document or a bare profile entry, sanitized exactly
    like the config file. Whatever the account had before is replaced whole.
    """
    account = account.strip()
    if not account:
        return False, "account required"
    raw_profile, err = parse_profile_import(data, account)
    if err:
        return False, err
    cleaned = load_account_profiles({"account_profiles": {account: raw_profile}}).get(account)
    if not cleaned:
        return False, "nothing usable in that profile — every setting was empty or unrecognized"
    account_profiles[account] = cleaned
    save_account_profiles()
    logger.info(f"PROFILE IMPORTED  {account} <- {source}")
    return True, f"{account} ← {source}: {profile_summary(account)}" + config_save_warning()


def copy_profile(source: str, account: str) -> tuple[bool, str]:
    """Copy one account's profile onto another, AI gate included."""
    if source == account:
        return False, "pick a different account to copy from"
    if not account_profiles.get(source):
        return False, f"{source} has no profile to copy"
    return import_profile(account, export_profile_data(source), source=f"{source}'s profile")


def _instrument_root(instrument: str) -> str:
    return instrument.partition(" ")[0].strip().upper()


def _symbol_matches(rule_symbols: list[str], root: str) -> bool:
    """True when `root` matches any rule symbol or its micro/full twin.

    A rule written as ["NQ"] is meant to cover that market — it matches both
    NQ and MNQ regardless of the global micro toggle or per-account sizing.
    """
    if not root:
        return False
    reverse = {v: k for k, v in micro_map.items()}
    targets: set[str] = set()
    for sym in rule_symbols:
        key = str(sym).strip().upper()
        if not key:
            continue
        targets.add(key)
        if key in micro_map:
            targets.add(micro_map[key])
        if key in reverse:
            targets.add(reverse[key])
    return root in targets


def account_trades_symbol(account: str, instrument: str) -> bool:
    """Per-account symbol filter: does `account` trade this instrument at all?

    An account whose profile carries `symbols_allowed` (e.g. ["GC"]) only
    ENTERS trades on those markets — micro/full twins included, so "GC"
    covers MGC and "NQ" covers MNQ. An empty or absent filter trades
    everything. Signals without an instrument (CLOSESTRATEGY/CANCEL by id)
    pass — the filter gates entries, and exits are never blocked anyway.
    """
    allowed = account_profiles.get(account, {}).get("symbols_allowed") or []
    if not allowed:
        return True
    root = _instrument_root(instrument)
    if not root:
        return True
    return _symbol_matches(allowed, root)


# ---------- Prop-firm account mode ----------
# A profile with "prop": true marks a funded / evaluation account at a
# futures prop firm. Those firms ban configurations an ordinary broker
# account is free to run, and the violations that matter here are judged on
# the resulting positions — not intent — with account closure and profit
# forfeiture on the line. What the app enforces for prop accounts:
#
#   1. ONE POSITION AT A TIME (close-before-open). Before a new entry
#      fires, every position the account holds in a DIFFERENT market is
#      closed and the close is CONFIRMED against NinjaTrader. Two
#      strategies signalling two markets (a GC position, then an NQ entry)
#      would otherwise stack concurrent positions — within the letter of
#      most firms' rules when same-direction, but the user's chosen
#      safe-common-denominator policy, and the only shape that can never
#      drift into a correlated-hedge violation (Tradeify, for one, bans
#      opposing positions across an entire product GROUP — long ES /
#      short NQ counts).
#   2. NO OPPOSITE SIDES ACROSS ACCOUNTS. The hedge guard escalates to
#      `block` whenever a prop account is part of an opposite-entry
#      fan-out, and before a prop entry fires, any OTHER managed prop
#      account still holding the opposite side of that product group is
#      flattened first. Apex bans opposing positions "across multiple
#      accounts" on pain of closure; Topstep calls a hedge unappealable
#      "even if the overlap is brief or unintentional".
#   3. FLAT BY CLOSE. Firms auto-liquidate near the CME close and some
#      treat a held position as an outright breach (MyFundedFutures:
#      holding past 4:10 PM ET breaches the account). Prop accounts are
#      flattened at their flat-by-close time and new entries are refused
#      from the cutoff until the 18:00 ET Globex reopen (Friday's cutoff
#      holds through the weekend).
#
# Firm deadlines differ, so `prop_firm` picks safe defaults and
# `prop_flat_et` / `prop_cutoff_et` ("HH:MM" ET) override them. Times sit
# a couple of minutes AHEAD of each firm's own deadline so market closes
# fill before the firm's risk engine acts. See PROP_RULES.md for sources.

PROP_FLAT_ET_DEFAULT = (16, 57)     # ET flatten time when no firm preset applies
PROP_CUTOFF_ET_DEFAULT = (16, 55)   # ET entry cutoff when no firm preset applies
PROP_REOPEN_HOUR_ET = 18            # Globex reopen — prop entries allowed again
PROP_VERIFY_TRIES = 4               # close-before-open confirm polls (× FLATTEN_VERIFY_DELAY)

# firm -> (flat_et, cutoff_et). Aliases share one entry. Each flat time sits
# ahead of the firm's own deadline (breach or auto-liquidation) so our closes
# fill first; sources for every deadline are in PROP_RULES.md.
PROP_FIRM_PRESETS: dict[str, tuple[tuple[int, int], tuple[int, int]]] = {
    "apex":             ((16, 57), (16, 55)),  # Apex auto-liquidates 4:59 PM ET
    "topstep":          ((16, 5), (16, 2)),    # Topstep: flat 4:10, staff flatten 4:08 PM ET
    "mffu":             ((16, 7), (16, 5)),    # MFFU: held past 4:10 PM ET = breach
    "myfundedfutures":  ((16, 7), (16, 5)),
    "tpt":              ((16, 52), (16, 50)),  # TPT auto-closes 4:55 PM ET
    "takeprofittrader": ((16, 52), (16, 50)),
    "tradeify":         ((16, 57), (16, 55)),  # Tradeify auto-closes 4:59 PM ET
    "bulenox":          ((16, 57), (16, 55)),  # flat by 3:59 PM CT (= 4:59 PM ET)
    "elite":            ((16, 57), (16, 55)),  # ETF: 1 min before instrument close
    "etf":              ((16, 57), (16, 55)),
    "fundednext":       ((16, 57), (16, 55)),  # flat by end of trading day (5 PM ET)
    "alpha":            ((16, 17), (16, 15)),  # Alpha: closed before 4:20 PM ET
    "lucid":            ((16, 42), (16, 40)),  # Lucid auto-liquidates 4:45 PM ET
}


def is_prop_account(account: str) -> bool:
    """True when the account's profile carries "prop": true."""
    return bool(account_profiles.get(account, {}).get("prop"))


def closes_before_open(account: str) -> bool:
    """True when this account's ENTRIES run the close-before-open engine.

    Every prop account does. `close_before_open: true` opts an ORDINARY
    account into the same one-position-at-a-time entry behavior — the
    close-everything-then-place the publisher's server used to provide —
    without prop's time rules (no entry cutoff, no flat-by-close) and
    without being swept by other accounts' cross-account hedge preemption
    (that ban is a prop-firm rule, not theirs). Accounts with neither flag
    are never preemptively closed: multi-market / multi-direction trading.
    """
    prof = account_profiles.get(account, {})
    return bool(prof.get("prop") or prof.get("close_before_open"))


def multi_strategy_enabled() -> bool:
    """`multi_strategy: true` — coexist with a publisher running SEVERAL
    strategies whose entries arrive as stateless close-then-place pairs.

    Off (the default) every publisher CLOSEPOSITION flattens the whole
    instrument — correct for one strategy, but with two strategies sharing
    a market each entry's paired close tramples the other's just-opened
    position (open → closed 2s later → reopened; see 2026-08-31 01:10).
    On, closes are scoped to the strategy that sent them via the strategy
    ledger, same-direction entries stack (within `max_contracts`), and an
    opposite entry still resets the market first. Every unprovable or
    unattributable case falls back to the verbatim close — the flag never
    makes a close less likely to fire than the publisher intended unless
    the position provably belongs to a different live strategy.
    """
    return bool(config_get("multi_strategy", False))


def _parse_hhmm(raw) -> tuple[int, int] | None:
    """Parse an 'HH:MM' Eastern-time string; None when unusable."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(raw or "").strip())
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return (h, mi) if h < 24 and mi < 60 else None


def _parse_prop_hhmm(raw) -> tuple[int, int] | None:
    """Parse a prop flat/cutoff time: 24h ET 'HH:MM' between 12:00 and 17:59.

    Every firm's deadline sits between 16:00 and 17:00 ET, and an
    unbounded parse would read a 12h-style "4:55" as 4:55 AM — flattening
    overnight positions at dawn and leaving the real close uncovered.
    EVERY ingest point (config loader, terminal editor, the runtime
    getters below) must use this, never bare _parse_hhmm.
    """
    hm = _parse_hhmm(raw)
    return hm if hm is not None and 12 <= hm[0] < 18 else None


def _prop_preset(account: str) -> tuple[tuple[int, int], tuple[int, int]]:
    return _prop_preset_for(account_profiles.get(account, {}))


def _prop_preset_for(prof: dict) -> tuple[tuple[int, int], tuple[int, int]]:
    firm = str((prof or {}).get("prop_firm", "")).strip().lower()
    return PROP_FIRM_PRESETS.get(firm, (PROP_FLAT_ET_DEFAULT, PROP_CUTOFF_ET_DEFAULT))


def prop_flat_time(account: str) -> tuple[int, int]:
    """ET (hour, minute) this prop account is force-flattened at."""
    return _prop_flat_time_for(account_profiles.get(account, {}))


def _prop_flat_time_for(prof: dict) -> tuple[int, int]:
    return _parse_prop_hhmm((prof or {}).get("prop_flat_et")) or _prop_preset_for(prof)[0]


def prop_cutoff_time(account: str) -> tuple[int, int]:
    """ET (hour, minute) after which this prop account opens no new entry.

    Clamped to at least 2 minutes BEFORE the account's flat time: a custom
    flat time with a preset cutoff can otherwise invert the ordering, and
    an entry landing between the once-per-day flatten and a later cutoff
    would ride past the firm's deadline with nothing left to flatten it.
    """
    cut = (_parse_prop_hhmm(account_profiles.get(account, {}).get("prop_cutoff_et"))
           or _prop_preset(account)[1])
    fh, fm = prop_flat_time(account)
    latest = divmod(fh * 60 + fm - 2, 60)
    return min(cut, latest)


def _prop_entry_blocked_now(account: str, now_et: datetime | None = None) -> bool:
    """True inside the account's no-new-entries window around the close.

    Runs from the account's entry cutoff until the 18:00 ET Globex reopen.
    Friday's cutoff holds through the weekend until Sunday 18:00 ET. Exits
    are never blocked by this — it is consulted only for entry legs.
    """
    now = now_et or datetime.now(ET)
    wd = now.weekday()
    if wd == 5:                                   # Saturday
        return True
    if wd == 6:                                   # Sunday, pre-reopen
        return now.hour < PROP_REOPEN_HOUR_ET
    past_cutoff = (now.hour, now.minute) >= prop_cutoff_time(account)
    if wd == 4:                                   # Friday: closed into the weekend
        return past_cutoff
    return past_cutoff and now.hour < PROP_REOPEN_HOUR_ET


def _product_group(alias: str) -> str:
    """Correlation group for an instrument alias, per the futures catalog.

    Tradeify bans opposing positions across a whole product group (long ES
    against short NQ is a violation — both "Equity index"), so cross-account
    conflict checks match on this rather than on the bare underlying. An
    instrument the catalog doesn't know falls back to its own underlying
    root, which degrades to the same-market-only check.
    """
    root = _underlying_root(alias)
    for full, _desc, _micro, _months, group in FUTURES_CATALOG:
        if root == full:
            return group
    return root


def resolve_rule(account: str, instrument: str = "", pub_strategy: str = "") -> dict:
    """Effective rule for (account, signal): defaults ← account default ←
    first matching scoped rule. Scoped rules are evaluated in config order;
    a rule matches when its symbols AND strategies filters both pass (an
    empty filter passes everything)."""
    rule = dict(DEFAULT_RULE)
    prof = account_profiles.get(account)
    if not prof:
        return rule
    for key, val in prof.get("default", {}).items():
        if key in DEFAULT_RULE:
            rule[key] = val
    root = _instrument_root(instrument)
    strat = (pub_strategy or "").strip().lower()
    for scoped in prof.get("rules", []):
        symbols = scoped.get("symbols") or []
        strategies = scoped.get("strategies") or []
        if not symbols and not strategies:
            continue        # no scope = no rule (the loader drops these; belt and braces)
        if symbols and not _symbol_matches(symbols, root):
            continue
        if strategies and strat not in {str(s).strip().lower() for s in strategies}:
            continue
        for key, val in scoped.items():
            if key in DEFAULT_RULE:
                rule[key] = val
        break
    return rule


def explicit_rule_keys(account: str, instrument: str = "", pub_strategy: str = ""
                       ) -> set[str]:
    """Rule keys this account sets ITSELF for this signal, as opposed to
    inheriting. Mirrors resolve_rule's precedence: account default, then
    the first matching scoped rule."""
    prof = account_profiles.get(account)
    if not prof:
        return set()
    keys = {k for k in prof.get("default", {}) if k in DEFAULT_RULE}
    root = _instrument_root(instrument)
    strat = (pub_strategy or "").strip().lower()
    for scoped in prof.get("rules", []):
        symbols = scoped.get("symbols") or []
        strategies = scoped.get("strategies") or []
        if not symbols and not strategies:
            continue
        if symbols and not _symbol_matches(symbols, root):
            continue
        if strategies and strat not in {str(s).strip().lower() for s in strategies}:
            continue
        keys |= {k for k in scoped if k in DEFAULT_RULE}
        break
    return keys


def profiles_active() -> bool:
    return bool(account_profiles)


def _qty_label(rule: dict) -> str:
    if rule["qty_mode"] == "fixed":
        return f"fixed {int(rule['qty_value'])}"
    if rule["qty_mode"] == "multiple":
        return f"x{rule['qty_value']:g}"
    return "copy"


def rule_never_enters(prof: dict, rule: dict) -> bool:
    """A scoped rule that can never place an entry: the account's default
    says ENTRIES OFF and the rule leaves `enabled` to inherit. Such a rule
    still shapes exits and reversals, but a strategy listed in it is NOT
    traded — the trap behind "it has a Bhorgini rule, why didn't it take
    it": the editors default a new rule's Entries to INHERIT."""
    if not isinstance(rule, dict) or "enabled" in rule:
        return False
    return not {**DEFAULT_RULE, **(prof or {}).get("default", {})}.get("enabled", True)


def inert_rules(account: str) -> list[int]:
    """1-based positions of this account's rules that never enter."""
    prof = account_profiles.get(account) or {}
    return [i for i, r in enumerate(prof.get("rules", []), 1) if rule_never_enters(prof, r)]


def profile_summary(account: str) -> str:
    """One-line profile description for menus/status."""
    return describe_profile(account_profiles.get(account))


def describe_profile(prof: dict | None) -> str:
    """profile_summary for a profile dict that need not be installed — an
    import preview describes the file's profile with the same words the
    account list uses for the live one."""
    if not prof:
        return "default"
    base = {**DEFAULT_RULE, **prof.get("default", {})}
    bits: list[str] = []
    if prof.get("prop"):
        fh, fm = _prop_flat_time_for(prof)
        firm = prof.get("prop_firm", "")
        bits.append(f"PROP{f' {firm}' if firm else ''} flat {fh:02d}:{fm:02d}")
    elif prof.get("close_before_open"):
        bits.append("CLOSE-B4-OPEN")
    if prof.get("symbols_allowed"):
        bits.append(f"only {','.join(prof['symbols_allowed'])}")
    if not base["enabled"]:
        bits.append("ENTRIES OFF")
    if base["size"] != "inherit":
        bits.append(base["size"])
    if base["qty_mode"] != "copy":
        bits.append(_qty_label(base))
    if base["max_contracts"]:
        bits.append(f"cap {base['max_contracts']}")
    if base["direction"] == "invert":
        bits.append("INVERT")
    if base["delay_ms"] or base["delay_jitter_ms"]:
        jit = f"+~{base['delay_jitter_ms']}" if base["delay_jitter_ms"] else ""
        bits.append(f"delay {base['delay_ms']}{jit}ms")
    if base["stagger_entries"] > 1:
        bits.append(f"{base['stagger_entries']}×{base['stagger_interval_ms']}ms")
    if base["atm"]:
        bits.append(f"ATM:{base['atm']}")
    if base["ai"]:
        bits.append(f"AI:{base['ai']['provider']}")
    n_rules = len(prof.get("rules", []))
    if n_rules:
        bits.append(f"{n_rules} scoped rule{'s' if n_rules > 1 else ''}")
        inert = [i for i, r in enumerate(prof.get("rules", []), 1) if rule_never_enters(prof, r)]
        if inert:
            bits.append(f"⚠ {len(inert)} never enter{'s' if len(inert) == 1 else ''} "
                        "(Entries inherit OFF)")
    return " · ".join(bits) or "default"


def profile_import_preview(account: str, data) -> tuple[dict | None, str]:
    """What an import WOULD do, without doing it: the account's current
    setup, the file's, where and when the file came from, and the scoped
    strategies it carries. Shown in the confirm so a weeks-old export is
    recognisable before it replaces a live profile (2026-10-29 08:26: an
    entries-ON account was replaced by its Oct 16–23 export and sat out
    every signal for the rest of the session)."""
    account = (account or "").strip()
    if not account:
        return None, "account required"
    raw_profile, err = parse_profile_import(data, account)
    if err:
        return None, err
    cleaned = load_account_profiles({"account_profiles": {account: raw_profile}}).get(account)
    if not cleaned:
        return None, "nothing usable in that profile — every setting was empty or unrecognized"
    strategies: list[str] = []
    for r in cleaned.get("rules", []):
        for name in r.get("strategies") or []:
            if name not in strategies:
                strategies.append(name)
    meta = data if isinstance(data, dict) else {}
    return {
        "account": account,
        "current": profile_summary(account) if account_profiles.get(account) else "no profile (plain copy of the leader)",
        "incoming": describe_profile(cleaned),
        "incoming_strategies": strategies,
        "exported_from": str(meta.get("exported_from") or "") or None,
        "exported_at": str(meta.get("exported_at") or meta.get("saved") or "") or None,
        "app_version": str(meta.get("app_version") or "") or None,
    }, ""


def _flip_action(action: str) -> str:
    up = action.strip().upper()
    if up == "BUY":
        return "SELL"
    if up == "SELL":
        return "BUY"
    return action


def _apply_size(instrument: str, mode: str) -> str:
    if mode == "micros":
        return to_micro_instrument(instrument)
    if mode == "full":
        return to_full_instrument(instrument)
    return instrument


def _rule_qty(orig_qty: int, rule: dict) -> int:
    """Contracts this account should trade; 0 means skip the entry."""
    mode = rule["qty_mode"]
    if mode == "fixed":
        qty = int(rule["qty_value"])
    elif mode == "multiple":
        # round half up — round() banker's-rounds 0.5 down to 0
        qty = math.floor(orig_qty * float(rule["qty_value"]) + 0.5)
    else:
        qty = orig_qty
    cap = int(rule.get("max_contracts") or 0)
    if cap > 0:
        qty = min(qty, cap)
    return max(qty, 0)


def _apply_atm_override(parts: list[str], rule: dict):
    """Swap field 11 to the rule's ATM template when it exists locally."""
    name = rule.get("atm") or ""
    if not name or len(parts) < 12:
        return
    if validate_strategy(name):
        parts[11] = name
    elif name not in _atm_override_warned:
        _atm_override_warned.add(name)
        logger.warning(f"ATM OVERRIDE  template '{name}' not installed — using '{parts[11]}'")
        _dash_set_alert(
            Fore.YELLOW + f"  ⚠  Profile ATM '{name}' not found — using {parts[11]}" + Style.RESET_ALL)


def transform_signal_for_account(signal_text: str, account: str, rule: dict
                                 ) -> tuple[str | None, str | None, dict]:
    """Reshape one canonical signal for one account per its resolved rule.

    Returns (final_signal, skip_reason, meta). final_signal is None when the
    leg is skipped (reason set). meta carries the final instrument / action /
    qty and a human note when a command was downgraded. Exits always come
    back as a signal — never as a skip — except CHANGE on an inverted
    account (see module docstring).
    """
    parts = signal_text.split(";")
    cmd = parts[0].strip().upper() if parts else ""
    meta = {"instrument": "", "action": "", "qty": 0, "note": ""}

    if cmd == "CHANGE" and rule["direction"] == "invert":
        return None, "CHANGE dropped (inverted account)", meta

    if len(parts) >= 3 and parts[2]:
        parts[2] = _apply_size(parts[2], rule["size"])
        meta["instrument"] = parts[2]

    def _close_instead(why: str) -> tuple[str, None, dict]:
        instrument = parts[2] if len(parts) >= 3 else ""
        meta["note"] = f"downgraded to CLOSEPOSITION ({why})"
        close = f"CLOSEPOSITION;{parts[1] if len(parts) >= 2 else ''};{instrument};;;;;;;;;;"
        return _with_account(close, account), None, meta

    if cmd in ("PLACE", "REVERSEPOSITION"):
        order_type = parts[5].strip().upper() if len(parts) > 5 else ""
        inverted_nonmarket = (rule["direction"] == "invert"
                              and order_type not in ("", "MARKET"))
        try:
            orig_qty = int(parts[4])
        except (IndexError, ValueError):
            orig_qty = None
        qty = _rule_qty(orig_qty, rule) if orig_qty is not None else None

        symbol_ok = account_trades_symbol(
            account, parts[2] if len(parts) >= 3 else "")
        if cmd == "PLACE":
            if not symbol_ok:
                return None, f"symbol filtered ({_instrument_root(parts[2])})", meta
            if not rule["enabled"]:
                return None, "entries disabled", meta
            if inverted_nonmarket:
                return None, f"inverted {order_type} entry skipped", meta
            if qty is not None and qty < 1:
                return None, "sized to 0 contracts", meta
        else:  # REVERSEPOSITION — exit priority: never skip, downgrade instead
            if not symbol_ok:
                return _close_instead("symbol filtered")
            if not rule["enabled"]:
                return _close_instead("entries disabled")
            if inverted_nonmarket:
                return _close_instead("inverted non-market reversal")
            if qty is not None and qty < 1:
                return _close_instead("sized to 0 contracts")
            if is_prop_account(account) and _prop_entry_blocked_now(account):
                # A reversal OPENS the other side, and past the cutoff the
                # once-per-day flatten has fired or is about to — nothing
                # would re-flatten the fresh position before the firm's
                # deadline. The old position still exits.
                return _close_instead("prop flat-by-close window")

        if rule["direction"] == "invert" and len(parts) > 3:
            parts[3] = _flip_action(parts[3])
        if qty is not None:
            parts[4] = str(qty)
            meta["qty"] = qty
        _apply_atm_override(parts, rule)
        meta["action"] = parts[3] if len(parts) > 3 else ""

    return _with_account(";".join(parts), account), None, meta


def split_qty(total: int, tranches: int) -> list[int]:
    """Split contracts across tranches, front-loaded: 5 into 3 → [2, 2, 1]."""
    n = max(1, min(int(tranches), total))
    base, rem = divmod(total, n)
    return [base + 1 if i < rem else base for i in range(n)]


def _tranche_signal(signal_text: str, qty: int, tranche_idx: int) -> str:
    """Per-tranche copy of an entry: qty swapped; tranche 2+ gets ~T<k> id
    suffixes so NT never sees two orders sharing one instance-global id."""
    parts = signal_text.split(";")
    if len(parts) > 4 and parts[4]:
        parts[4] = str(qty)
    if tranche_idx > 0:
        for field in _ATI_GLOBAL_ID_FIELDS:
            if len(parts) > field and parts[field]:
                parts[field] = f"{parts[field]}~T{tranche_idx + 1}"
    return ";".join(parts)


def _record_stagger(signal_text: str, account: str, count: int):
    """Remember how many tranches an entry's ids were fanned into so a later
    CLOSESTRATEGY / CANCEL / CHANGE can target every tranche."""
    parts = signal_text.split(";")
    for field in _ATI_GLOBAL_ID_FIELDS:
        if len(parts) > field and parts[field]:
            _stagger_placed[(account, parts[field])] = count
    while len(_stagger_placed) > _MAX_STAGGER_KEYS:
        _stagger_placed.pop(next(iter(_stagger_placed)))


def _max_profile_stagger(account: str) -> int:
    """Largest stagger an account's profile can produce (restart fallback)."""
    prof = account_profiles.get(account)
    if not prof:
        return 1
    n = int(prof.get("default", {}).get("stagger_entries", 1) or 1)
    for rule in prof.get("rules", []):
        n = max(n, int(rule.get("stagger_entries", 1) or 1))
    return max(1, min(n, RULE_CLAMPS["stagger_entries"][1]))


def _expand_exit_ids(signal_text: str, account: str) -> list[str]:
    """Fan an id-targeted command (CLOSESTRATEGY/CANCEL/CHANGE) to every
    tranche this account placed under that id. Uses the recorded tranche
    count; falls back to the profile's max stagger after a restart. Extra
    variants targeting ids that never existed are rejected by NT harmlessly."""
    parts = signal_text.split(";")
    cmd = parts[0].strip().upper() if parts else ""
    id_field = 12 if cmd == "CLOSESTRATEGY" else 10
    base_id = parts[id_field] if len(parts) > id_field else ""
    if not base_id:
        return [signal_text]
    count = _stagger_placed.get((account, base_id))
    if count is None:
        count = _max_profile_stagger(account)
    if count <= 1:
        return [signal_text]
    out = [signal_text]
    for k in range(2, count + 1):
        variant = list(parts)
        for field in _ATI_GLOBAL_ID_FIELDS:
            if len(variant) > field and variant[field]:
                variant[field] = f"{variant[field]}~T{k}"
        out.append(";".join(variant))
    return out


def publisher_strategy_of(msg: str) -> str:
    """Publisher's ATM strategy name (field 11) from the raw ws message —
    extract_signal_string overwrites it, and profile rules scope on it."""
    try:
        data = json.loads(msg)
        parts = str(data.get("signal", "")).split(";")
        return sanitize_ati(parts[11].strip()) if len(parts) >= 12 else ""
    except (json.JSONDecodeError, TypeError, ValueError, AttributeError):
        return ""


def publisher_envelope_of(msg: str) -> dict:
    """Strategy attribution from the ws envelope, for multi-strategy mode.

    The publisher tags every event with its originating strategy OUTSIDE
    the ATI string — observed wire shapes (RAW ENVELOPE, 2026-08-31):
      entry: {"event": "entry",          "strategy": "bread_n_butter",
              "event_id": "ent:nq_bread_n_butter:...", "signal": "PLACE;..."}
      close: {"event": "close_position", "strategy": "bread_n_butter",
              "event_id": "ent:...:close", "signal": "CLOSEPOSITION;..."}
    The ATI string itself can't carry this: a CLOSEPOSITION has no
    strategy field, and field 11 of entries is overwritten with the local
    ATM template before anything downstream sees it. Returns {} when the
    envelope has no attribution — every consumer treats that as "smart
    close handling unavailable" and keeps verbatim behavior.
    """
    try:
        data = json.loads(msg)
        if not isinstance(data, dict):
            return {}
        strategy = sanitize_ati(str(data.get("strategy") or "").strip())
        if not strategy:
            return {}
        return {"strategy": strategy,
                "event": str(data.get("event") or "").strip(),
                "event_id": sanitize_ati(str(data.get("event_id") or "").strip())}
    except (json.JSONDecodeError, TypeError, ValueError, AttributeError):
        return {}


def skip_summary(skipped: list[tuple[str, str]]) -> str:
    """Every account that sat a signal out, grouped by reason — plus the
    accounts plan_signal_legs never even planned because a stop/target
    lock holds them. The old alert named the first three skipped legs and
    nothing else, so on 2026-10-29 it read "SimAI: entries disabled,
    Sim84651238: entries disabled, SimAlwaySummer: entries disabled" for a
    nine-account fan-out while the one entries-ON follower (Sim101) was
    missing from it entirely: it was under a soft lock, not skipped."""
    by_reason: dict[str, list[str]] = {}
    for acct, why in skipped:
        by_reason.setdefault(why or "skipped", []).append(acct)
    bits = [f"{why}: {', '.join(accts)}" for why, accts in by_reason.items()]
    locked = [f"{a} ({m} lock)" for a, m in account_stops.items() if a in target_accounts()]
    if locked:
        bits.append("locked: " + ", ".join(locked))
    return " · ".join(bits) or "no tradeable accounts"


def plan_signal_legs(signal_text: str, pub_strategy: str = "",
                     manual: bool = False, envelope: dict | None = None,
                     source: str = ""
                     ) -> tuple[list[dict], list[tuple[str, str]]]:
    """Resolve one canonical signal into per-account leg plans.

    Returns (plans, skipped). Each plan: account, rule, final signal, files
    to write now (exit-id fan-out included), deferred flag (delay/AI/stagger
    entries run as a background task), and display metadata. With no
    profiles configured every leg is an instant identical copy — the classic
    fan-out.

    `envelope` is publisher_envelope_of(raw ws message) — strategy
    attribution that only exists outside the ATI string. With
    multi_strategy mode on it lets a CLOSEPOSITION be scoped or skipped
    per account and same-direction entries stack; absent (manual/web
    paths, publishers without it) every leg keeps verbatim behavior.
    """
    plans: list[dict] = []
    skipped: list[tuple[str, str]] = []
    ms_on = multi_strategy_enabled() and not manual
    parts = signal_text.split(";")
    cmd = parts[0].strip().upper() if parts else ""
    # The command AS THE PUBLISHER SENT IT. Downgrades below (global
    # filter, hedge guard, per-account transform) rewrite `cmd` to
    # CLOSEPOSITION, but those closes carry REVERSAL exit intent — they
    # must flatten whatever the account holds, whoever opened it — so
    # smart-close scoping keys on this, never on the rewritten command.
    publisher_cmd = cmd
    instrument = parts[2] if len(parts) >= 3 else ""

    # Contract-month roll: a publisher still signalling an expiring or
    # expired month gets every entry rejected broker-side ("Liquidation
    # only, contract is about to be expired" — 2026-08-27 11:45:26), so
    # the month is corrected to the known front BEFORE the fan-out.
    # Exits are corrected too — a rolled entry lives in the NEW month, so
    # its closes must follow — while the ORIGINAL month is kept as extra
    # close legs below, so a position opened pre-roll in the old contract
    # can never be stranded. Rolls only move FORWARD on cataloged roots;
    # deliberate back-month signals and exotic contracts pass untouched.
    stale_month_instr = None
    if cmd in ("PLACE", "REVERSEPOSITION", "CLOSEPOSITION") and instrument:
        fixed, was = correct_contract_month(instrument)
        if was:
            parts[2] = fixed
            signal_text = ";".join(parts)
            instrument = fixed
            if cmd != "PLACE":
                stale_month_instr = was
            logger.warning(f"MONTH ROLL  {was} → {fixed}  cmd={cmd}")
            _dash_set_alert(Fore.YELLOW + f"  ↷  ROLLED {was} → {fixed} "
                            "(front month)" + Style.RESET_ALL)

    # Global strategy → symbol filter: gates the whole fan-out before any
    # leg — including the round-robin draw — exists. Entries for a
    # non-listed market are refused outright; a reversal is downgraded to
    # a close for every account so the old position still exits (NT
    # no-ops the close on accounts holding nothing). Pure exits never
    # reach this check.
    if cmd in ("PLACE", "REVERSEPOSITION"):
        why = strategy_symbol_block(pub_strategy, instrument)
        if why:
            if cmd == "PLACE":
                logger.info(f"GLOBAL FILTER  entry dropped — {why}  signal={signal_text}")
                return [], [("all accounts", why)]
            logger.info(f"GLOBAL FILTER  reversal downgraded to close — {why}")
            signal_text = (f"CLOSEPOSITION;{parts[1] if len(parts) >= 2 else ''};"
                           f"{instrument};;;;;;;;;;")
            parts = signal_text.split(";")
            cmd = "CLOSEPOSITION"

    # Which account gets which canonical signal. Copy-trade accounts always
    # get the signal as-is. Round-robin accounts rotate: entries go to ONE
    # pool member; exits fan to the whole pool (only the holder's position/
    # ids match — the rest are rejected by NT harmlessly). REVERSEPOSITION
    # sends the reversal to the rotation pick and a CLOSEPOSITION to every
    # other pool member, so whoever holds the old position still exits.
    # Per-account symbol filters compose with both: a filtered copy account
    # skips the entry in its transform below; a filtered pool account is
    # never drawn for that instrument (_rr_next passes over it, slot kept).
    legs: list[tuple[str, str, bool]] = [  # (account, canonical signal, is_rr_pick)
        (a, signal_text, False)
        for a in copy_trade_accounts() if a not in account_stops]
    rr_pick: str | None = None
    if roundrobin_accounts:
        if cmd == "PLACE":
            rr_pick = _rr_next(instrument, pub_strategy)
            if rr_pick:
                legs.append((rr_pick, signal_text, True))
        elif cmd == "REVERSEPOSITION":
            rr_pick = _rr_next(instrument, pub_strategy)
            synth_close = (f"CLOSEPOSITION;{parts[1] if len(parts) >= 2 else ''};"
                           f"{instrument};;;;;;;;;;")
            for a in _rr_pool():
                if a == rr_pick:
                    legs.append((a, signal_text, True))
                else:
                    logger.info(f"RR REVERSE  account={a}  gets close-only leg")
                    legs.append((a, synth_close, False))
        else:
            legs += [(a, signal_text, False) for a in _rr_pool()]
        if rr_pick:
            logger.info(f"ROUND-ROBIN  pick={rr_pick}  remaining={_rr_remaining}")

    # The LEADER'S direction is dominant: it is the reference account, so
    # when it fades the publisher the whole group fades with it. Accounts
    # that do not set `direction` themselves inherit the leader's — without
    # this, turning invert on for the leader alone would put every follower
    # on the opposite side of it. An account that DOES set its own
    # direction keeps it, and the hedge guard warns about the divergence.
    # Only a rule the leader actually TRADES carries that weight: a leader
    # rule switched off is not a view of the market, and its leftover
    # `invert` must not put a blank follower on the wrong side (SimTEST,
    # 2026-10-16 09:45: a LONG Bhorgini signal went SHORT because SimAI's
    # disabled Bhorgini rule still said invert).
    leader_direction = "normal"
    if active_account:
        leader_rule = resolve_rule(active_account, instrument, pub_strategy)
        if leader_rule.get("enabled", True):
            leader_direction = leader_rule["direction"]

    for account, canonical, is_rr_pick in legs:
        rule = resolve_rule(account, instrument, pub_strategy)
        if (account != active_account
                and "direction" not in explicit_rule_keys(account, instrument, pub_strategy)):
            if leader_direction != "normal" and rule["direction"] != leader_direction:
                logger.info(f"LEG DIRECTION  account={account}  {leader_direction} "
                            f"inherited from the leader's rule for {pub_strategy or 'this signal'}")
            rule["direction"] = leader_direction
        final, skip_reason, meta = transform_signal_for_account(canonical, account, rule)
        if final is None:
            skipped.append((account, skip_reason or "skipped"))
            logger.info(f"LEG SKIPPED  account={account}  reason={skip_reason}  signal={canonical}")
            if is_rr_pick:
                _rr_return(account)   # nothing was placed — don't burn the turn
            continue
        final_parts = final.split(";")
        final_cmd = final_parts[0].strip().upper() if final_parts else ""
        base_deferred = final_cmd == "PLACE" and (
            rule["delay_ms"] > 0 or rule["delay_jitter_ms"] > 0
            or rule["stagger_entries"] > 1 or bool(rule["ai"]))
        # A close-before-open account's entry (prop, or the opt-in flag)
        # ALWAYS runs as a background leg: it must first close-and-CONFIRM
        # whatever the account holds (see the prop section), and that
        # confirmation cannot sit on the signal intake path.
        prop = is_prop_account(account)
        cbo = closes_before_open(account)
        deferred = base_deferred or (cbo and final_cmd == "PLACE")
        files = [final]
        if final_cmd in ("CLOSESTRATEGY", "CANCEL", "CHANGE"):
            files = _expand_exit_ids(final, account)
        elif final_cmd == "CLOSEPOSITION" and len(final_parts) >= 3 and final_parts[2]:
            # Send the close for BOTH contract sizes. The exit's instrument
            # is recomputed from current state, but the position was opened
            # under whatever the rule said THEN — a strategy-scoped `size`
            # rule does not match an exit (exits carry no strategy name),
            # and the global micro toggle can flip mid-position. Either way
            # the close would address a contract the account is not holding.
            # NT no-ops the variant that is not held, exactly as the
            # existing alias fan-out relies on.
            twin = _apply_size(final_parts[2],
                               "full" if final_parts[2] != to_full_instrument(final_parts[2])
                               else "micros")
            if twin and twin != final_parts[2]:
                alt = list(final_parts)
                alt[2] = twin
                files.append(";".join(alt))
        if (stale_month_instr and " " in stale_month_instr
                and final_cmd in ("CLOSEPOSITION", "REVERSEPOSITION")
                and len(final_parts) >= 3 and final_parts[2]):
            # The exit's month was rolled forward, but a position opened
            # BEFORE the roll still sits in the old contract — send plain
            # closes for the old month too (both contract sizes, matching
            # the twin fan-out above). NT no-ops every variant the account
            # does not hold. Always CLOSEPOSITION, never a reversal: an
            # old-month reversal would open a fresh position in a dying
            # contract.
            old_tail = stale_month_instr.split(" ", 1)[1]
            leg_acct = final_parts[1] if len(final_parts) >= 2 else ""
            old_inst = f"{final_parts[2].split(' ', 1)[0]} {old_tail}"
            old_twin = _apply_size(old_inst,
                                   "full" if old_inst != to_full_instrument(old_inst)
                                   else "micros")
            for variant in (old_inst, old_twin):
                if not variant:
                    continue
                sig2 = f"CLOSEPOSITION;{leg_acct};{variant};;;;;;;;;;"
                if sig2 not in files:
                    files.append(sig2)

        # ---- Multi-strategy mode: per-account close scoping & stacking.
        # Everything below is provable-state-only: no fresh bridge book,
        # no envelope attribution, or any inconsistency → verbatim legs.
        reset_first = False
        if (ms_on and publisher_cmd == "CLOSEPOSITION"
                and final_cmd == "CLOSEPOSITION"
                and envelope and envelope.get("strategy")):
            verdict, scoped, why = _smart_close_decision(
                account, final_parts[2] if len(final_parts) >= 3 else "",
                (envelope.get("strategy", ""), pub_strategy))
            if verdict == "drop":
                skipped.append((account, f"smart close: {why}"))
                logger.info(f"SMART CLOSE  account={account}  suppressed — "
                            f"{why}  signal={final}")
                continue
            if verdict == "scope":
                files = scoped
                note = f"smart close: {why}"
                meta["note"] = f"{meta['note']}; {note}" if meta["note"] else note
                logger.info(
                    f"SMART CLOSE  account={account}  {why}  "
                    f"ids={[f.split(';')[12] for f in scoped]}")
            elif why not in ("no live book to prove state",
                             "sole holder — full close"):
                logger.info(f"SMART CLOSE  account={account}  pass-through — {why}")
        elif ms_on and final_cmd == "PLACE":
            inst = meta["instrument"] or (final_parts[2] if len(final_parts) >= 3 else "")
            exp = _account_root_exposure(account, inst) if inst else None
            if exp is not None and not exp["twin"]:
                side = 1 if (meta["action"] or "").strip().upper() == "BUY" else -1
                held = exp["shown"] if exp["shown"] else exp["inflight"]
                if held and (held > 0) == (side > 0):
                    # Same-direction stack. max_contracts (when set) is the
                    # AGGREGATE cap on the root: skip a full stack — a
                    # missed trade is recoverable, closing teammates'
                    # positions to make room is not what anyone asked —
                    # and resize an entry that only partly fits.
                    cap = int(rule["max_contracts"] or 0)
                    if cap > 0:
                        room = cap - max(abs(exp["shown"]), abs(exp["inflight"]))
                        if room <= 0:
                            skipped.append(
                                (account, f"stacked to max_contracts ({cap})"))
                            logger.info(f"STACK FULL  account={account}  "
                                        f"cap={cap}  entry skipped")
                            if is_rr_pick:
                                _rr_return(account)
                            continue
                        if meta["qty"] and meta["qty"] > room:
                            final_parts[4] = str(room)
                            final = ";".join(final_parts)
                            files = [final]
                            note = f"stack resized {meta['qty']}→{room} (max_contracts {cap})"
                            logger.info(f"STACK RESIZE  account={account}  {note}")
                            meta["qty"] = room
                            meta["note"] = (f"{meta['note']}; {note}"
                                            if meta["note"] else note)
                elif held and not cbo:
                    # Opposite side of a standing (teammate-strategy)
                    # position: its paired close was scoped away, so this
                    # entry restores the publisher's reset — full close
                    # first, settle, then place. Close-before-open
                    # accounts already do exactly this in their preempt.
                    reset_first = True
                    deferred = True

        if meta["note"]:
            logger.info(f"LEG NOTE  account={account}  {meta['note']}  signal={canonical}")
        plans.append({
            "account": account,
            "rule": rule,
            "signal": final,
            "files": files,
            "deferred": deferred,
            # The role this leg was planned for; a deferred leg checks it
            # before every write and aborts if the account was re-roled.
            "role": account_role(account),
            "command": final_cmd,
            "instrument": meta["instrument"] or (final_parts[2] if len(final_parts) >= 3 else ""),
            "action": meta["action"],
            "qty": meta["qty"],
            "note": meta["note"],
            "rr_pick": is_rr_pick,
            "manual": manual,
            # Which surface fired it, so the P&L calendar can tell a click
            # in the web UI from one in the terminal from a chart trade.
            "manual_source": source,
            "prop": prop,
            "cbo": cbo,
            "reset_first": reset_first,
            "strat_ident": ((envelope or {}).get("strategy", ""), pub_strategy),
            # Simple close-before-open entries (no delay/AI/stagger of
            # their own) are batched into ONE close-confirm-enter wave so
            # N accounts cost one snapshot and one confirmation instead
            # of N.
            "prop_group": cbo and final_cmd == "PLACE" and not base_deferred,
        })
    plans = apply_hedge_guard(plans, skipped)
    return plans, skipped


def _entry_direction_conflict(plans: list[dict]) -> dict[str, dict[str, list[str]]]:
    """Entry legs that would open OPPOSITE sides of one underlying.

    A per-account `direction: invert` that is not applied to every account
    makes this happen on every signal, deterministically: the publisher
    says BUY, the inverted account sells, the rest buy, and the group is
    hedged the moment both fill. Prop firms judge the resulting positions,
    not the intent — Apex bans opposing positions "across multiple
    accounts" on pain of account closure, and Topstep treats a hedge as
    unappealable "even if the overlap is brief or unintentional".

    Keyed by underlying root (micro and full-size fold together) so a long
    MNQ against a short NQ counts, which is how those firms read it.
    """
    by_root: dict[str, dict[str, list[str]]] = {}
    for p in plans:
        # REVERSEPOSITION is included: it OPENS a position, and its action
        # is flipped for inverted accounts, so it can hedge the group the
        # same way a PLACE can. apply_hedge_guard only ever drops PLACE
        # legs, so a reversal conflict warns without stranding a position.
        if p["command"] not in ("PLACE", "REVERSEPOSITION"):
            continue
        action = (p["action"] or "").strip().upper()
        if action not in ("BUY", "SELL"):
            continue
        root = _underlying_root(p["instrument"])
        if root:
            by_root.setdefault(root, {}).setdefault(action, []).append(p["account"])
    return {root: sides for root, sides in by_root.items() if len(sides) > 1}


def hedge_guard_mode() -> str:
    """warn (default) | block | off — how to treat a manufactured hedge.

    Defaults to `warn`, not `block`, because inverting one account against
    the others is a supported strategy (fading the leader) on ordinary
    broker accounts, and silently refusing to send orders someone has
    configured is the wrong default. When a PROP account is part of the
    conflict, apply_hedge_guard escalates to `block` regardless of this
    setting — for those accounts an opposite position across accounts is
    an account-closure event, not a strategy.
    """
    mode = str(config_get("hedge_guard", "warn")).strip().lower()
    return mode if mode in ("block", "warn", "off") else "warn"


def apply_hedge_guard(plans: list[dict], skipped: list[tuple[str, str]]
                      ) -> list[dict]:
    """Refuse an entry fan-out that would hedge the group against itself.

    Entries only. Exits and reversals are never blocked — stranding a live
    position is its own hazard, and the exit-priority rule that governs the
    rest of the app applies here too.
    """
    conflicts = _entry_direction_conflict(plans)
    if not conflicts:
        return plans
    detail = "; ".join(
        f"{root}: " + " vs ".join(f"{side} {','.join(accts)}"
                                  for side, accts in sorted(sides.items()))
        for root, sides in sorted(conflicts.items()))
    mode = hedge_guard_mode()
    # A prop account on either side of the conflict overrides warn/off:
    # the firms judge the resulting positions, and both sides of the
    # hedge count against whoever holds the prop account.
    prop_involved = sorted({
        a for sides in conflicts.values() for accts in sides.values()
        for a in accts if is_prop_account(a)})
    if prop_involved and mode != "block":
        logger.warning(
            f"HEDGE GUARD  '{mode}' escalated to block — prop account(s) "
            f"in conflict: {', '.join(prop_involved)}")
        mode = "block"
    logger.warning(f"HEDGE GUARD ({mode})  entry legs would open opposite sides — {detail}")
    if mode == "off":
        return plans
    if mode == "warn":
        _dash_set_alert(
            Fore.YELLOW + f"  ⚠  HEDGE WARNING — opposite entries: {detail}"
            + Style.RESET_ALL, sticky=True)
        return plans
    _dash_set_alert(
        Fore.RED + f"  ⛔  HEDGE BLOCKED — {detail}. "
        + (f"Prop account(s) {', '.join(prop_involved)} may not hedge."
           if prop_involved else "Check per-account 'direction: invert'.")
        + Style.RESET_ALL, sticky=True)
    for p in plans:
        if p["command"] == "PLACE":
            skipped.append((p["account"], "hedge guard: opposite entries across accounts"))
            if p.get("rr_pick"):
                _rr_return(p["account"])
        elif p["command"] == "REVERSEPOSITION":
            # Exit priority forbids dropping a reversal — the old position
            # must still exit — so only its OPENING half is stripped: the
            # leg is rewritten as a CLOSEPOSITION. Without this, blocked
            # reversal legs fired in full while the alert claimed the
            # hedge was prevented.
            base = _with_account(
                f"CLOSEPOSITION;;{p['instrument']};;;;;;;;;;", p["account"])
            files = [base]
            twin = _apply_size(
                p["instrument"],
                "full" if p["instrument"] != to_full_instrument(p["instrument"])
                else "micros")
            if twin and twin != p["instrument"]:
                alt = base.split(";")
                alt[2] = twin
                files.append(";".join(alt))
            note = "downgraded to CLOSEPOSITION (hedge blocked)"
            p.update(signal=base, files=files, command="CLOSEPOSITION",
                     action="", qty=0, deferred=False, prop_group=False,
                     note=f"{p['note']}; {note}" if p["note"] else note)
            logger.info(f"HEDGE GUARD  reversal downgraded to close  account={p['account']}")
    return [p for p in plans if p["command"] != "PLACE"]


def _note_contract(signal_text: str):
    """Track a leg's (possibly account-specific) instrument for the hard-stop
    close safety net."""
    parts = signal_text.split(";")
    if len(parts) >= 3 and parts[2] and len(session_contracts) < MAX_SESSION_CONTRACTS:
        session_contracts.add(parts[2])


def account_role(account: str) -> str:
    """'leader', 'follower', 'robin', or '' when this session does not
    manage the account."""
    if account and account == active_account:
        return "leader"
    if account in follower_accounts:
        return "follower"
    if account in roundrobin_accounts:
        return "robin"
    return ""


def _leg_blocked(account: str, manual: bool = False, role: str | None = None) -> str | None:
    """Why a pending leg must abort right now, or None to proceed.

    `manual` marks a leg the trader typed themselves: pause only mutes the
    publisher, never the trader (see the manual-trading section), so a
    manual leg ignores `paused` — every other gate still applies. Without
    this, routing prop entries through the deferred rail would silently
    swallow a deliberate manual order during pause while the ticket
    reported success.

    `role` is the account's role when the leg was planned: a publisher leg
    whose account has since been re-roled or dropped (Setup / the web
    page, mid-delay or mid-stagger) was planned for an account this
    session no longer trades that way, and does not write.
    """
    if shutdown.is_set():
        return "shutdown"
    if hard_stopped:
        return "session hard stop"
    if paused and not manual:
        return "signals paused"
    if account in account_stops:
        return "account stop/target hit"
    if role is not None and not manual:
        now_role = account_role(account)
        if now_role != role:
            return f"role changed ({role or 'unmanaged'} → {now_role or 'unmanaged'}) since the signal"
    if is_prop_account(account) and _prop_entry_blocked_now(account):
        return "prop entry cutoff (flat-by-close window)"
    return None


async def _interruptible_sleep(seconds: float, account: str,
                               manual: bool = False, role: str | None = None) -> bool:
    """Sleep in small steps, bailing early (False) if the leg gets blocked."""
    end = time.monotonic() + max(0.0, seconds)
    while True:
        if _leg_blocked(account, manual, role):
            return False
        remaining = end - time.monotonic()
        if remaining <= 0:
            return True
        await asyncio.sleep(min(0.25, remaining))


# ---------- Prop close-before-open engine ----------
# Every prop entry runs: snapshot NT → close what conflicts → CONFIRM the
# closes against NT → only then write the entry. All of it happens under
# ONE lock so two signals seconds apart cannot interleave (signal A's
# confirmed-flat check racing signal B's entry write is how a "one position
# at a time" account ends up holding two).

_prop_entry_lock: asyncio.Lock | None = None
_prop_lock_loop: asyncio.AbstractEventLoop | None = None


def _get_prop_lock() -> asyncio.Lock:
    """The one lock all prop entry work serializes under.

    Created lazily per running loop: asyncio.Lock binds to the loop that
    first awaits it, and the test suite runs each test in its own
    asyncio.run() loop.
    """
    global _prop_entry_lock, _prop_lock_loop
    loop = asyncio.get_running_loop()
    if _prop_entry_lock is None or _prop_lock_loop is not loop:
        _prop_entry_lock = asyncio.Lock()
        _prop_lock_loop = loop
    return _prop_entry_lock


# ---------- In-flight opens ----------
# An entry or reversal we WROTE but NinjaTrader has not yet shown as a
# position is invisible to a positions-only dump — a limit entry can work
# for minutes, and even a market fill lands a beat after the file write.
# A later signal's close-before-open would read that account as clear and
# stack a second market onto it. Every close-before-open account's opening
# write is therefore registered here and merged into the preemption dump
# as a pseudo-position until it ages out or a flatten kills it (flattening
# cancels the account's working orders, so the unfilled order dies too).

INFLIGHT_OPEN_TTL_S = 120.0   # covers write→fill→dump visibility for market
                              # orders with margin; a LIMIT entry older than
                              # this goes back to being invisible — documented
_inflight_opens: dict[tuple[str, str], dict] = {}   # (account, ROOT) -> row
_inflight_lock = threading.Lock()   # flatten paths run in worker threads


def _note_inflight_open(account: str, instrument: str, action: str,
                        qty: int = 1):
    """Record one opening write (PLACE / REVERSEPOSITION) as pending.

    A fresh same-direction row ACCUMULATES — multi-strategy stacking can
    write two entries on one root seconds apart, and the second signal's
    cap math must see both. An opposite-direction or stale row is
    replaced: the position it described is being flipped or is long past
    the write→fill window."""
    root = _alias_root(instrument).upper()
    if not account or not root:
        return
    try:
        signed = max(1, int(qty)) * (1 if (action or "").strip().upper() == "BUY" else -1)
    except (TypeError, ValueError):
        signed = 1 if (action or "").strip().upper() == "BUY" else -1
    with _inflight_lock:
        row = _inflight_opens.get((account, root))
        if (row is not None
                and time.monotonic() - row["ts"] <= INFLIGHT_OPEN_TTL_S
                and (row["qty"] > 0) == (signed > 0)):
            signed += row["qty"]
        _inflight_opens[(account, root)] = {
            "instrument": instrument, "qty": signed, "ts": time.monotonic()}


def _clear_inflight_opens(account: str, instrument: str | None = None):
    """Drop pending opens after a flatten — whole account, or one market."""
    with _inflight_lock:
        for key in list(_inflight_opens):
            if key[0] != account:
                continue
            if instrument is None or key[1] == _alias_root(instrument).upper():
                del _inflight_opens[key]


def _inflight_open_rows() -> list[tuple[str, str, int]]:
    """Fresh pending opens as (account, instrument, signed qty) rows,
    pruning entries past their TTL."""
    now = time.monotonic()
    rows: list[tuple[str, str, int]] = []
    with _inflight_lock:
        for key in list(_inflight_opens):
            row = _inflight_opens[key]
            if now - row["ts"] > INFLIGHT_OPEN_TTL_S:
                del _inflight_opens[key]
                continue
            rows.append((key[0], row["instrument"], row["qty"]))
    return rows


# ---------- Multi-strategy ledger ----------
# Which strategy opened what. In multi_strategy mode every entry WRITE is
# recorded here from the final per-account signal (real sized root, the
# per-account/per-tranche strategy id actually sent), so a publisher's
# stateless "CLOSEPOSITION NQ" from strategy X can be answered per
# account: scoped to X's own strategy ids, suppressed when X holds
# nothing here, or passed through verbatim the moment anything is
# unattributed. In-memory only — a restart empties it, which degrades to
# verbatim closes (fail-safe), never to a stranded position.

LEDGER_TTL_S = 18 * 3600      # one session; older rows are stale bookkeeping
_MAX_LEDGER_KEYS = 256
_MAX_LEDGER_ENTRIES = 12      # per (account, root) — publisher strategies are few
RESET_SETTLE_S = 1.5          # legacy (reset_verify off): close→entry gap on a
                              # clock, no proof — the entry can net against a
                              # close NinjaTrader has not filled yet
RESET_ESCALATE_S = 20.0       # a position still showing this long after a
                              # CLOSESTRATEGY, with no close working per NT's
                              # log, gets the plain close (closes filled 7–11 s
                              # after the command on the slowest day logged)
RESET_CLOSE_BUDGET_S = 60.0   # proof budget per reset; past it the entry is
                              # NOT placed, loudly (_reset_not_placed)
RESET_VERIFY_KEY = "reset_verify"   # config: "on" (default) | "off" — the global
                                    # default for the opposite-direction reset


def _reset_verify_policy() -> str:
    """Global default for how an opposite-direction reset paces its entry:
    'on' (default) writes the entry the moment NinjaTrader PROVES the standing
    position gone; 'off' keeps the legacy fixed RESET_SETTLE_S settle with no
    proof. Neither path ever writes the entry while a close may still be
    working; 'on' never writes it without proof of flat at all.
    Per-account/strategy rules override it (resolve_rule)."""
    return "off" if str(config_get(RESET_VERIFY_KEY, "on") or "on").lower() == "off" else "on"


def _reset_verify_on(rule: dict) -> bool:
    """Effective reset-verify decision for a leg: an explicit per-account or
    per-strategy on|off wins; 'inherit' (the default) defers to the global policy."""
    rv = str((rule or {}).get("reset_verify", "inherit")).strip().lower()
    if rv in ("on", "off"):
        return rv == "on"
    return _reset_verify_policy() == "on"
_strategy_ledger: dict[tuple[str, str], list[dict]] = {}  # (account, ROOT) -> rows
_ledger_lock = threading.Lock()   # entry writes run on the loop, flattens in threads


def _ledger_key(account: str, instrument: str) -> tuple[str, str]:
    return (account, _alias_root(instrument).upper())


def _ledger_fresh_rows(key: tuple[str, str]) -> list[dict]:
    """Rows under key still inside the TTL. Caller holds _ledger_lock."""
    now = time.monotonic()
    return [r for r in _strategy_ledger.get(key, [])
            if now - r["ts"] <= LEDGER_TTL_S]


def _ledger_note_entry(account: str, instrument: str, action: str, qty,
                       ident: tuple[str, str], sid: str, reset: bool = False):
    """Record one opening write. `ident` is (envelope slug, field-11 name)
    — both are kept because publishers have attributed by either. `sid` is
    the strategy id as written (per-account ~suffix, per-tranche ~T
    suffix included), the handle a scoped CLOSESTRATEGY targets later.
    `reset=True` (REVERSEPOSITION / a full reset) replaces the market's
    book — the flip just closed everything else this root held."""
    key = _ledger_key(account, instrument)
    if not key[0] or not key[1]:
        return
    try:
        q = max(1, int(qty))
    except (TypeError, ValueError):
        q = 1
    row = {"sid": sid or "",
           "slug": (ident[0] or "").strip().casefold(),
           "name": (ident[1] or "").strip().casefold(),
           "qty": q,
           "side": 1 if (action or "").strip().upper() == "BUY" else -1,
           "ts": time.monotonic()}
    with _ledger_lock:
        rows = [] if reset else _ledger_fresh_rows(key)
        rows.append(row)
        _strategy_ledger[key] = rows[-_MAX_LEDGER_ENTRIES:]
        while len(_strategy_ledger) > _MAX_LEDGER_KEYS:
            _strategy_ledger.pop(next(iter(_strategy_ledger)))


def _ledger_entries(account: str, instrument: str) -> list[dict]:
    with _ledger_lock:
        return list(_ledger_fresh_rows(_ledger_key(account, instrument)))


def _ledger_clear(account: str, instrument: str | None = None):
    """Forget attribution after a full flatten — whole account or one root."""
    with _ledger_lock:
        for key in list(_strategy_ledger):
            if key[0] != account:
                continue
            if instrument is None or key[1] == _alias_root(instrument).upper():
                del _strategy_ledger[key]


def _ledger_prune_sids(account: str, sids: set[str],
                       instrument: str | None = None):
    """Drop specific entries once a scoped/targeted close covers them."""
    with _ledger_lock:
        for key in list(_strategy_ledger):
            if key[0] != account:
                continue
            if instrument is not None and key[1] != _alias_root(instrument).upper():
                continue
            rows = [r for r in _ledger_fresh_rows(key) if r["sid"] not in sids]
            if rows:
                _strategy_ledger[key] = rows
            else:
                del _strategy_ledger[key]


# ---------- Closes in flight ----------
# Every close this process writes — a publisher's CLOSEPOSITION fanned out,
# a scoped CLOSESTRATEGY, a reset, a REVERSEPOSITION, a guard close, a
# bridge FLATTEN — may still be working for seconds: NinjaTrader cancels the
# bracket first and only then submits the close. A flip that arrives inside
# that window must wait for it, never write a second one (2026-10-16 02:50).
RESET_CLOSE_PENDING_S = 30.0
_closes_dispatched: dict[tuple[str, str], tuple[float, int | None, int | None, tuple]] = {}
# (account, ROOT) -> (wall clock, signed qty shown on the root when the close
# went out, signed qty the close targets, strategy ids it named)


def _root_qty(snap: dict | None, account: str, instrument: str) -> int | None:
    """Signed quantity a snapshot shows on (account, root), 0 for flat, None
    when the snapshot cannot vouch for the account. `instrument` may be a
    bare root ("NQ") or any spelling of the contract."""
    if not snap or account not in (snap.get("accounts") or {}):
        return None
    root = _alias_root(instrument).upper()
    return sum(p["qty"] for p in snap.get("positions") or []
               if p["account"] == account and _alias_root(p["instrument"]).upper() == root)


def _shown_qty(account: str, instrument: str) -> int | None:
    """What the freshest trusted read shows held on (account, root), or
    None when no read can vouch for the account right now."""
    return _root_qty(_bridge_snapshot() or _snap_latest_ok, account, instrument)


def _read_since(account: str, instrument: str, since: float) -> int | None:
    """Signed quantity the newest TRUSTED read taken after `since` shows on
    (account, root) — 0 for flat — or None when no such read exists yet."""
    root = _alias_root(instrument).upper()
    book = _bridge_book_after(since)
    if book is not None:
        entry = _book_entry_trusted(book, account)
        if entry is not None:
            return sum(q for inst, q in entry["positions"] if _alias_root(inst).upper() == root)
    snap = _snap_latest_ok
    if snap and snap.get("req_ts", 0.0) >= since + BRIDGE_VERIFY_MARGIN_S:
        q = _root_qty(snap, account, instrument)
        if q is not None:
            return q
    if _nt_flat_seen.get((account, root), 0.0) >= since:
        return 0            # NinjaTrader's own position line said Remove after the close
    return None


def _note_close_dispatched(account: str, root: str | None, shown: int | None = None,
                           targeted: int | None = None, sids: tuple = ()):
    """A close went out for (account, root). `shown` is what the book held
    on the root at that moment, `targeted` the signed quantity the close is
    meant to remove (the whole position for a plain close or a reversal, one
    strategy's lot for a scoped CLOSESTRATEGY), `sids` the ids it named."""
    if not account or not root:
        return
    _closes_dispatched[(account, root.upper())] = (time.time(), shown, targeted, tuple(sids))
    if len(_closes_dispatched) > 512:
        _closes_dispatched.pop(min(_closes_dispatched, key=lambda k: _closes_dispatched[k][0]), None)


def _close_pending(account: str, instrument: str, now: float | None = None) -> bool:
    """A close may still be working on (account, root): this process wrote
    one within RESET_CLOSE_PENDING_S that nothing since has PROVEN done, or
    NinjaTrader's log shows a Close order open there. Proof of done is a
    trusted read taken after the close that shows the root flat, or on the
    other side of what was held (a reversal's result), or down by at least
    what the close targeted (a scoped close landed) — all measured against a
    position that was actually on the book when the close went out; a flat
    read says nothing about a close written while the fill's position line
    had not landed. A CLOSESTRATEGY NinjaTrader answered "unknown strategy"
    for every id is done too: nothing was ever submitted. Silence never
    counts: a slow NinjaTrader logs the Close seconds after the file."""
    now = time.time() if now is None else now
    root = _alias_root(instrument).upper()
    rec = _closes_dispatched.get((account, root))
    if rec is not None:
        stamp, shown, targeted, sids = rec
        if now - stamp > RESET_CLOSE_PENDING_S:
            _closes_dispatched.pop((account, root), None)
        else:
            done = False
            read = _read_since(account, instrument, stamp)
            if read is not None and shown:
                if read == 0 or (read > 0) != (shown > 0):
                    done = True
                elif targeted and abs(read) <= abs(shown) - abs(targeted):
                    done = True
            if not done and sids and _nt_reported_unknown(list(sids), stamp):
                done = True
            if done:
                _closes_dispatched.pop((account, root), None)
            else:
                return True
    return _nt_close_in_flight(account, instrument, now - RESET_CLOSE_PENDING_S) is True


_PUBLISHER_ID_ROOT_RE = re.compile(r"^ent:([a-z]{1,4})_", re.I)


def _ledger_row_of_sid(account: str, sid: str) -> tuple[str, dict] | None:
    """(root, row) the ledger attributes a strategy id to, if it still does."""
    with _ledger_lock:
        for key, rows in _strategy_ledger.items():
            if key[0] != account:
                continue
            for r in rows:
                if r.get("sid") == sid:
                    return key[1], dict(r)
    return None


def _ledger_root_of_sid(account: str, sid: str) -> str | None:
    hit = _ledger_row_of_sid(account, sid)
    return hit[0] if hit else None


def _note_close_from_signal(signal_text: str):
    """Register the close a just-written OIF command implies, if any — on
    the root it targets, never account-wide. A CLOSESTRATEGY's root comes
    from the ledger (with that strategy's own lot as the target), else from
    the publisher's id convention (ent:<root>_<strategy>:…); an id neither
    knows registers nothing — NinjaTrader's log, when in view, still shows
    the Close it produces."""
    parts = signal_text.split(";")
    cmd = parts[0].strip().upper() if parts else ""
    acct = parts[1].strip() if len(parts) > 1 else ""
    if not acct:
        return
    if cmd in ("CLOSEPOSITION", "REVERSEPOSITION") and len(parts) > 2 and parts[2].strip():
        inst = parts[2].strip()
        shown = _shown_qty(acct, inst)
        _note_close_dispatched(acct, _alias_root(inst).upper(), shown, shown)
    elif cmd == "CLOSESTRATEGY" and len(parts) > 12 and parts[12].strip():
        sid = parts[12].strip()
        hit = _ledger_row_of_sid(acct, sid)
        if hit is not None:
            root, row = hit
            _note_close_dispatched(acct, root, _shown_qty(acct, root),
                                   row["qty"] * row["side"], (sid,))
            return
        m = _PUBLISHER_ID_ROOT_RE.match(sid)
        if m:
            root = m.group(1).upper()
            _note_close_dispatched(acct, root, _shown_qty(acct, root), None, (sid,))


def _ledger_prune_flat(account: str, root: str):
    """A root NinjaTrader shows flat has no live entries on it: drop its
    rows, keeping only writes young enough to still be in flight (an entry
    the dump has not shown yet). Brackets close positions without telling
    the ledger, so without this a reset fires CLOSESTRATEGY for every id
    since the session began — six "unknown strategy" files ahead of the
    live one on 2026-10-16 02:50."""
    key = (account, (root or "").upper())
    if _nt_entry_in_flight(account, root) is not False:
        return      # an entry may still be working here (or the log is out of view): rows stay
    now = time.monotonic()
    with _ledger_lock:
        rows = _strategy_ledger.get(key)
        if not rows:
            return
        keep = [r for r in rows if now - r["ts"] <= INFLIGHT_OPEN_TTL_S]
        if keep:
            _strategy_ledger[key] = keep
        else:
            del _strategy_ledger[key]


def _ident_matches(row: dict, ident: tuple[str, str]) -> bool:
    """True when a ledger row belongs to this strategy identity. Publishers
    attribute by envelope slug ("bread_n_butter") or by ATI field-11 name
    ("NQ-MacroZoneB", 2026-08-18 era) — either non-empty match counts."""
    given = {(s or "").strip().casefold() for s in ident} - {""}
    mine = {row.get("slug", ""), row.get("name", "")} - {""}
    return bool(given & mine)


def _ledger_note_file(plan: dict, sig: str):
    """Keep the ledger in step with one signal file the plan just wrote."""
    parts = sig.split(";")
    cmd = parts[0].strip().upper() if parts else ""
    account = plan.get("account", "")
    ident = plan.get("strat_ident") or ("", "")
    if cmd in ("PLACE", "REVERSEPOSITION") and len(parts) >= 13:
        _ledger_note_entry(account, parts[2], parts[3], parts[4], ident,
                           parts[12], reset=(cmd == "REVERSEPOSITION"))
        # The leg's part in the signal, for the trade log: the leader's
        # own entry carries no mark, a follower's is a copy of it, and a
        # round-robin pick is the rotation's one draw.
        role = ("round-robin" if plan.get("rr_pick")
                else "" if account == active_account else "follower")
        _pnl_note_open(account, parts[2], ident,
                       manual=bool(plan.get("manual")),
                       source=plan.get("manual_source") or "", role=role,
                       action=parts[3])
    elif cmd == "CLOSEPOSITION" and len(parts) >= 3 and parts[2]:
        _ledger_clear(account, parts[2])
        _pnl_note_close(account, parts[2])
    elif cmd == "CLOSESTRATEGY" and len(parts) >= 13 and parts[12]:
        _ledger_prune_sids(account, {parts[12]})


# ---------- Live-bridge book ----------
# The AddOn broadcasts a FULL state line — every account, every open
# position — on every account/position/price event plus a ~5s idle
# heartbeat (see addon/SocketTraderBridge.cs). live_bridge_task caches
# each line here, so when a signal lands the client already KNOWS whether
# any prop account holds anything: a fresh book that shows nothing to
# close lets the entry skip the pre-entry ATI snapshot and fire at once.
# The book is only ever trusted to prove that NEGATIVE. The moment it
# shows work to do — or cannot carry the weight (stale, disconnected, an
# account missing, an outage-shaped balance) — the authoritative ATI dump
# decides, and closes fire off THAT, never off the book.

BRIDGE_BOOK_FRESH_S = 10.0   # 2× the AddOn heartbeat: one late line survives
_bridge_book: dict | None = None   # {"ts": ..., "accounts": {name: {"cash", "positions"}}}


def _bridge_ingest_book(accts: list):
    """Cache one bridge line as the live book (fed by live_bridge_task).

    Every line is a complete dump, so the previous book is replaced
    wholesale — merging would resurrect closed positions. An account whose
    position rows don't parse is left OUT of the book entirely: the book's
    only job is proving "nothing to close", and a position we failed to
    read is exactly the one that must not vanish into an all-flat read.
    """
    global _bridge_book
    book: dict[str, dict] = {}
    for a in accts if isinstance(accts, list) else []:
        if not isinstance(a, dict):
            continue
        name = str(a.get("name") or "")
        if not name:
            continue
        positions: list[tuple[str, int]] = []
        avgs: dict[str, float] = {}
        # A missing/non-list positions field is UNKNOWN, not flat — the
        # account is dropped so the fast path cannot prove it clear.
        raw_pos = a.get("positions")
        rows_ok = isinstance(raw_pos, list)
        for p in raw_pos if rows_ok else []:
            inst = str(p.get("inst") or "").strip() if isinstance(p, dict) else ""
            try:
                qty = int(p.get("qty"))
            except (AttributeError, TypeError, ValueError):
                qty = 0
            if not inst or not qty:
                rows_ok = False
                break
            positions.append((inst, qty))
            try:
                avgs[inst] = float(p.get("avg"))
            except (TypeError, ValueError):
                pass
        if not rows_ok:
            continue

        def _num(key):
            try:
                v = float(a[key])
            except (KeyError, TypeError, ValueError):
                return None
            return v if math.isfinite(v) else None
        book[name] = {"cash": _num("cash"), "realized": _num("realized"),
                      "equity": _num("equity"), "positions": positions, "avg": avgs,
                      # The account's connection state as NinjaTrader reports it
                      # ("Connected", "Disconnected", …); "" from an AddOn build
                      # that predates the field.
                      "status": str(a.get("status") or "")}
    global _bridge_seq
    _bridge_seq += 1
    _bridge_book = {"ts": time.time(), "accounts": book, "seq": _bridge_seq}


_bridge_seq = 0


def _bridge_fresh() -> bool:
    """The AddOn is streaming and its newest line is younger than
    BRIDGE_BOOK_FRESH_S — the condition for reading NinjaTrader through it."""
    book = _bridge_book
    return bool(live_bridge_enabled and _live_bridge_connected and book
                and time.time() - book["ts"] <= BRIDGE_BOOK_FRESH_S)


def _bridge_snapshot() -> dict | None:
    """The live book in nt_snapshot's shape, for every reader that needs
    positions and balances: the dashboard, the P&L recorder, fill verdicts,
    an entry's pre-position read, the balance monitor. Positions, cash,
    realized P&L and average prices come straight from NinjaTrader's own
    account events, pushed by the AddOn on every change and every 5 s idle;
    working-order ids — the one thing the AddOn does not carry — are the
    newest complete ATI dump's. None unless the bridge is fresh.

    This is what lets the ATI dump stream slow to SNAPSHOT_INTERVAL_BRIDGED:
    NinjaTrader serialises every order of its session into that dump, so
    asking for it every second is the load that slowed its fills
    (2026-10-16: 192 KB dumps hitting the 10 s cap before a restart)."""
    if not _bridge_fresh():
        return None
    book = _bridge_book
    last = _snap_latest_ok or {}
    last_accounts = last.get("accounts") or {}
    if any(name not in book["accounts"] for name in last_accounts):
        return None     # a line that dropped an account the dump knows cannot stand in for the dump
    accounts: dict[str, dict] = {}
    rows: list[dict] = []
    for name, entry in book["accounts"].items():
        accounts[name] = {"cash": entry.get("cash"), "realized": entry.get("realized"),
                          "buying_power": (last_accounts.get(name) or {}).get("buying_power"),
                          "status": entry.get("status") or ""}
        avgs = entry.get("avg") or {}
        for inst, qty in entry["positions"]:
            rows.append({"account": name, "instrument": inst, "qty": qty,
                         "avg_price": avgs.get(inst)})
    return {"ok": True, "source": "bridge", "accounts": accounts, "positions": rows,
            "working": dict(last.get("working") or {}),
            "open_orders": dict(last.get("open_orders") or {}),
            "ts": book["ts"], "req_ts": book["ts"], "seq": ("bridge", book.get("seq")),
            "partial": False, "took": 0.0, "slow": False}


def _bridge_book_snapshot(plans: list[dict] | None = None) -> dict | None:
    """The live-bridge book as a preemption snapshot, or None when it
    cannot be trusted to prove an account flat.

    Trust requires ALL of: the bridge enabled, authenticated and
    streaming; the book younger than BRIDGE_BOOK_FRESH_S; and every
    account the preemption would consult — each managed prop account,
    plus every ENTERING account in `plans` (a `close_before_open` opt-in
    need not be prop) — present in the dump with a believable balance.
    A ~$0.00 cash against a known nonzero balance is NT answering while
    its broker feed is down (_suspect_zero_balance) — position rows from
    that state are exactly the ones that must not read as flat.
    """
    book = _bridge_book
    if not (live_bridge_enabled and _live_bridge_connected and book):
        return None
    age = time.time() - book["ts"]
    if age > BRIDGE_BOOK_FRESH_S:
        return None
    consulted: list[str] = [a for a in target_accounts() if is_prop_account(a)]
    consulted += [p["account"] for p in plans or []
                  if p["account"] not in consulted]
    rows: list[dict] = []
    for acct in consulted:
        entry = book["accounts"].get(acct)
        if entry is None:
            return None
        cash = entry["cash"]
        if cash is None or _suspect_zero_balance(acct, cash):
            return None
        rows.extend({"account": acct, "instrument": inst, "qty": qty,
                     "avg_price": None} for inst, qty in entry["positions"])
    return {"ok": True, "accounts": {}, "working": {}, "ts": book["ts"],
            "positions": rows, "age": age}


def _bridge_book_after(since: float) -> dict | None:
    """The live book as a POST-CLOSE witness for a flatten: the bridge
    enabled and streaming, the book fresh, and RECEIVED at least
    BRIDGE_VERIFY_MARGIN_S after `since` (the moment the closes went out),
    so the line was built by the AddOn after them. Both stamps are this
    machine's clock. None when it cannot be trusted for that."""
    book = _bridge_book
    if not (live_bridge_enabled and _live_bridge_connected and book):
        return None
    if book["ts"] < since + BRIDGE_VERIFY_MARGIN_S:
        return None
    if time.time() - book["ts"] > BRIDGE_BOOK_FRESH_S:
        return None
    return book


def _book_entry_trusted(book: dict, account: str) -> dict | None:
    """One account's book entry, or None when the book cannot vouch for it
    — absent from the dump, or a ~$0.00 balance against a known nonzero
    one (NT answering while its broker feed is down)."""
    entry = book["accounts"].get(account)
    if entry is None:
        return None
    cash = entry["cash"]
    if cash is None or _suspect_zero_balance(account, cash):
        return None
    return entry


def _bridge_book_shows_flat(accounts: list[str], since: float) -> bool:
    """True only when a trusted post-close book line shows every one of
    `accounts` holding nothing."""
    book = _bridge_book_after(since)
    if book is None:
        return False
    for acct in accounts:
        entry = _book_entry_trusted(book, acct)
        if entry is None or entry["positions"]:
            return False
    return True


def _bridge_book_shows_cleared(targets: set[tuple[str, str]], since: float) -> bool:
    """True only when a trusted post-close book line shows none of the
    (account, ROOT) targets still held — a KEPT same-market position on
    another root is not in the way."""
    book = _bridge_book_after(since)
    if book is None:
        return False
    for acct, root in targets:
        entry = _book_entry_trusted(book, acct)
        if entry is None:
            return False
        if any(_alias_root(inst).upper() == root for inst, _qty in entry["positions"]):
            return False
    return True


def _account_root_exposure(account: str, instrument: str) -> dict | None:
    """What one account holds on an instrument's root, per the live book.

    Returns {"shown": signed qty the bridge book shows for this exact
    root, "inflight": signed qty of fresh opening writes on it, "twin":
    signed micro/full-twin qty shown} — or None when the book cannot
    vouch for the account (bridge off/stale, account missing, or an
    outage-shaped ~$0 balance). Smart-close and stack decisions REQUIRE
    the book: without it an account's real state is unknowable in time,
    and every caller must fall back to verbatim close-then-place.

    For "is anything held" use shown, falling back to inflight only when
    the book shows nothing — a shown position IS the write, matured.
    For sizing a stack against a cap take max(|shown|, |inflight|):
    over-counting just after a fill only delays a stack; under-counting
    could breach a firm's contract cap.
    """
    book = _bridge_book
    if not (live_bridge_enabled and _live_bridge_connected and book):
        return None
    if time.time() - book["ts"] > BRIDGE_BOOK_FRESH_S:
        return None
    entry = book["accounts"].get(account)
    if entry is None:
        return None
    cash = entry["cash"]
    if cash is None or _suspect_zero_balance(account, cash):
        return None
    root = _alias_root(instrument).upper()
    under = _underlying_root(instrument)
    shown = twin = 0
    for inst, qty in entry["positions"]:
        if _alias_root(inst).upper() == root:
            shown += qty
        elif _underlying_root(inst) == under:
            twin += qty
    inflight = 0
    for acct, inst, qty in _inflight_open_rows():
        if acct == account and _alias_root(inst).upper() == root:
            inflight += qty
    return {"shown": shown, "inflight": inflight, "twin": twin}


def _smart_close_decision(account: str, instrument: str,
                          ident: tuple[str, str]) -> tuple[str, list[str], str]:
    """How one account honors a publisher CLOSEPOSITION in multi-strategy
    mode. Returns (verdict, files, why):
      "pass"  → send the close verbatim (files unused)
      "drop"  → nothing to do for this account
      "scope" → send `files` (CLOSESTRATEGY on the sender's OWN entry ids)
                instead — its contracts close and its ATM bracket dies,
                the other strategies' positions stand.

    Doctrine: the close fires verbatim unless the account's state is
    PROVEN — a fresh bridge book agreeing with the write ledger — to
    belong to identified strategies, and even then the sender still
    closes everything it owns. Restarts, bracket exits beyond the ledger,
    manual positions, twins and direction drift all land on "pass":
    trampling a teammate strategy costs churn, but suppressing a close
    that should have fired strands a live position.
    """
    exp = _account_root_exposure(account, instrument)
    if exp is None:
        return "pass", [], "no live book to prove state"
    if exp["twin"]:
        return "pass", [], "micro/full twin position held"
    held = exp["shown"] if exp["shown"] else exp["inflight"]
    rows = _ledger_entries(account, instrument)
    if not rows:
        if held:
            return "pass", [], "position not attributed to any strategy"
        return "drop", [], "flat — nothing to close"
    if not held:
        # Ledger rows with nothing held or in flight: ATM brackets took
        # everything out since. The close is a no-op; the rows are stale.
        _ledger_clear(account, instrument)
        return "drop", [], "flat — nothing to close"
    total = sum(r["qty"] * r["side"] for r in rows)
    if total == 0 or (held > 0) != (total > 0):
        return "pass", [], "held direction contradicts the ledger"
    if abs(held) > abs(total):
        return "pass", [], "more contracts held than attributed"
    own = [r for r in rows if _ident_matches(r, ident)]
    others = [r for r in rows if not _ident_matches(r, ident)]
    if not own:
        names = sorted({r["slug"] or r["name"] or "?" for r in others})
        return "drop", [], f"position belongs to {', '.join(names)}"
    if not others:
        return "pass", [], "sole holder — full close"
    if any(not r["sid"] for r in own):
        return "pass", [], "own entry carries no strategy id to scope by"
    files = [f"CLOSESTRATEGY;{sanitize_ati(account)};;;;;;;;;;;{r['sid']}"
             for r in own]
    _note_close_dispatched(account, _alias_root(instrument).upper(), held,
                           sum(r["qty"] * r["side"] for r in own),
                           tuple(r["sid"] for r in own))
    _ledger_prune_sids(account, {r["sid"] for r in own}, instrument)
    n = len(own)
    return "scope", files, f"scoped to {n} own entr{'y' if n == 1 else 'ies'}"


def _close_strategy_file(account: str, sid: str) -> str:
    """CLOSESTRATEGY by id: cancels the ATM's entry while it is still
    unfilled, or closes its position and cancels its bracket once it has
    filled — the one command that handles an entry on either side of its
    fill. Written the way the smart close writes it (raw id, as placed)."""
    return f"CLOSESTRATEGY;{sanitize_ati(account)};;;;;;;;;;;{sid}"


def _reset_close_files(account: str, instrument: str) -> list[str]:
    """Account-addressed CLOSEPOSITION files for a root — both contract
    sizes, mirroring the twin fan-out every planned close performs."""
    base = (f"CLOSEPOSITION;{sanitize_ati(account)};"
            f"{sanitize_ati(instrument)};;;;;;;;;;")
    files = [base]
    twin = _apply_size(instrument,
                       "full" if instrument != to_full_instrument(instrument)
                       else "micros")
    if twin and twin != instrument:
        alt = base.split(";")
        alt[2] = sanitize_ati(twin)
        files.append(";".join(alt))
    return files


def _prop_preempt_closures(plans: list[dict], snap: dict,
                           cross_account: bool = True,
                           exclude: set[str] = frozenset(),
                           entry_same_root: str = "close"
                           ) -> tuple[dict[str, list[str]], dict[str, bool]]:
    """What must CLOSE before these close-before-open entry legs may fire.

    Returns (to_close, keeps): to_close maps account -> position aliases to
    flatten; keeps flags accounts that RETAIN a position, so the flatten
    for them must stay scoped to the listed contracts (a whole-account
    flatten would also cancel the kept position's ATM bracket).

    Per held position of a close-before-open account (prop, or the
    `close_before_open` opt-in) that is ENTERING:
      - entry_same_root="close" (the ENTRY path): CLOSE EVERYTHING the
        account holds, the entry's own market included — an entry RESETS
        the account to the new signal, the close-then-place the publisher's
        server used to provide. Keeping the same market instead would let
        an opposite entry NET the position while both ATM brackets stay
        working (CLOSEPOSITION cancels an instrument's orders; a netting
        fill cancels nothing), and let a same-direction re-entry stack
        contracts past a firm's cap.
        ONE exception, multi_strategy mode: a held SAME-root SAME-direction
        position is KEPT when the account's `max_contracts` cap is set and
        the stack fits under it — several publisher strategies sharing a
        market each keep their own position instead of trampling each
        other's. The netting hazard cannot arise (same direction), the cap
        hazard is checked against the cap, and the micro/full twin still
        closes (different alias root — MFFU's named cap-evasion pattern).
        No cap configured, over cap, or opposite side → reset as ever.
      - entry_same_root="keep" (the REVERSAL-cleanup path): the entry's own
        root is KEPT — the reversal is flipping that position mid-flight,
        and closing it would flatten what should flip. Micro/full twins and
        every other market still close (a twin is the classic intra-account
        hedge one way and MFFU's named cap-evasion pattern the other).
    Per held position of a managed PROP account that is NOT entering
    (cross_account=True): CLOSE only when it sits on the OPPOSITE side of
    the entry's product group — opposing correlated positions across
    accounts is the ban every firm agrees on (Tradeify scopes it to whole
    product groups, so this matches groups, not bare symbols). Non-prop
    accounts are never swept cross-account: that ban is a prop-firm rule.
    """
    entering = {p["account"]: p for p in plans}
    pos_rows: dict[str, list[tuple[str, int]]] = {}
    for row in snap.get("positions", []):
        pos_rows.setdefault(row["account"], []).append((row["instrument"], row["qty"]))
    # Merge opening writes NT has not shown as positions yet: a just-written
    # entry or reversal must count as held, or a burst of signals seconds
    # apart stacks a second market onto the account (see In-flight opens).
    for acct, inst, qty in _inflight_open_rows():
        root = _alias_root(inst).upper()
        if any(_alias_root(i).upper() == root for i, _ in pos_rows.get(acct, [])):
            continue    # the real position already showed up — it wins
        pos_rows.setdefault(acct, []).append((inst, qty))
    group_sides = {(_product_group(p["instrument"]), (p["action"] or "").strip().upper())
                   for p in plans
                   if (p["action"] or "").strip().upper() in ("BUY", "SELL")}

    def opposite(qty: int, action: str) -> bool:
        return (qty > 0 and action == "SELL") or (qty < 0 and action == "BUY")

    # Multi-strategy stacking: which ENTERING accounts may keep a held
    # same-root same-direction position instead of resetting it. Requires
    # the mode on, a configured max_contracts cap, and the stack fitting
    # under it — sized against max(merged rows, raw in-flight writes), so
    # a burst where one entry is already shown and the next is still
    # in flight can't slip past the cap.
    stack_ok: dict[str, bool] = {}
    if entry_same_root == "close" and multi_strategy_enabled():
        inflight_rows = _inflight_open_rows()
        for acct, plan in entering.items():
            action = (plan.get("action") or "").strip().upper()
            try:
                cap = int((plan.get("rule") or {}).get("max_contracts") or 0)
                want_qty = max(0, int(plan.get("qty") or 0))
            except (TypeError, ValueError):
                continue
            if cap <= 0 or want_qty <= 0 or action not in ("BUY", "SELL"):
                continue
            root = _alias_root(plan.get("instrument") or "").upper()
            held = sum(q for i, q in pos_rows.get(acct, [])
                       if _alias_root(i).upper() == root)
            if held == 0 or opposite(held, action):
                continue
            inflight = sum(q for a2, i2, q in inflight_rows
                           if a2 == acct and _alias_root(i2).upper() == root)
            if max(abs(held), abs(inflight)) + want_qty <= cap:
                stack_ok[acct] = True

    to_close: dict[str, list[str]] = {}
    keeps: dict[str, bool] = {}
    for acct in target_accounts():
        plan = entering.get(acct)
        if plan is not None:
            if not closes_before_open(acct):
                continue    # plain accounts are never preemptively closed
        elif not is_prop_account(acct) or not cross_account or acct in exclude:
            # `exclude` names accounts with their OWN in-flight leg of the
            # same action — closing their position out from under a
            # reversal that is mid-fill would flatten what should flip.
            continue
        for alias, qty in pos_rows.get(acct, []):
            if plan is not None:
                # _alias_root on BOTH sides: the plan instrument is usually
                # the publisher's "ROOT MM-YY", but the web Rev path passes
                # whatever alias NT broadcast ("NQU26", "@NQ"), and a
                # mismatch here would flatten the very position the user
                # just reversed into.
                same_root = (_alias_root(alias).upper()
                             == _alias_root(plan["instrument"]).upper())
                if entry_same_root == "keep" and same_root:
                    keeps[acct] = True
                elif (same_root and stack_ok.get(acct)
                        and not opposite(qty, (plan.get("action") or "").strip().upper())):
                    # Multi-strategy stack: same market, same side, cap
                    # verified above — the entry ADDS to this position.
                    # The per-row side re-check keeps a stray opposite row
                    # (an old-month remnant sharing the root) closable.
                    keeps[acct] = True
                    logger.info(
                        f"STACK  account={acct}  keeping {alias} ({qty:+d}) — "
                        f"same-direction {plan.get('action')} entry adds to it")
                else:
                    to_close.setdefault(acct, []).append(alias)
            else:
                if any(_product_group(alias) == group and opposite(qty, action)
                       for group, action in group_sides):
                    to_close.setdefault(acct, []).append(alias)
                else:
                    keeps[acct] = True
    return to_close, keeps


def _prop_flatten_wave(to_close: dict[str, list[str]], keeps: dict[str, bool]):
    """Fire the closes for a prop preemption (blocking — call via to_thread).

    Leader-first, sequential — same load-bearing order as
    close_all_open_positions. An account keeping nothing is flattened
    whole (close_account_positions also cancels its working orders, so a
    resting entry can't refill after we close); an account that keeps a
    position gets targeted CLOSEPOSITIONs so the kept position's ATM
    bracket survives.
    """
    for acct in target_accounts():
        contracts = to_close.get(acct)
        if not contracts:
            continue
        if keeps.get(acct):
            for c in contracts:
                fire_close_position(acct, c)
                _clear_inflight_opens(acct, c)
            logger.info(f"PROP PREEMPT  account={acct}  targeted close={contracts}")
        else:
            closed = close_account_positions(acct)
            logger.info(f"PROP PREEMPT  account={acct}  flattened={closed}")


async def _prop_snapshot() -> dict | None:
    """One complete NT state dump requested now, or None when NT can't
    prove its state. "Now" is load-bearing: the guard must see a fill that
    landed a second ago, so a cached read is never enough here."""
    for _ in range(2):
        try:
            snap = await _snapshot_requested_after(time.time(), VERIFY_SNAPSHOT_WAIT)
        except Exception as exc:
            logger.error(f"PROP GUARD  snapshot failed: {exc}")
            continue
        if snap is not None and snap.get("ok"):
            return snap
        logger.warning("PROP GUARD  incomplete NT dump — retrying")
    return None


async def _prop_verify_cleared(to_close: dict[str, list[str]]) -> bool:
    """Confirm every preempted position is actually gone. Proof, not hope —
    same doctrine as verify_flat: an unverifiable state is NOT clear.

    Deliberately separate from verify_flat: this confirms specific
    (account, root) targets so a KEPT same-market position doesn't read as
    "still open", where verify_flat proves whole accounts flat. A change
    to either loop's dump-failure or retry semantics must be mirrored in
    the other."""
    targets = {(acct, _alias_root(c).upper())
               for acct, contracts in to_close.items() for c in contracts}
    gone, _remaining, _confirmed = await _watch_closed(
        lambda positions: [p for p in positions
                           if (p["account"], _alias_root(p["instrument"]).upper()) in targets],
        lambda since: _bridge_book_shows_cleared(targets, since),
        PROP_VERIFY_TRIES, (PROP_VERIFY_TRIES + 1) * FLATTEN_VERIFY_DELAY,
        "PROP VERIFY")
    return gone


def _reset_roots(instrument: str, twin: bool = True) -> set[str]:
    """The roots a reset must clear: the entry's own and, when the reset
    closes it, its micro/full twin — the pair _reset_close_files writes a
    plain close for."""
    roots = {_alias_root(instrument).upper()}
    if twin:
        alt = _apply_size(instrument,
                          "full" if instrument != to_full_instrument(instrument)
                          else "micros")
        if alt and alt != instrument:
            roots.add(_alias_root(alt).upper())
    return roots


async def _reset_watch(account: str, instrument: str, twin: bool = True
                       ) -> tuple[bool, list[dict], bool]:
    """Watch NinjaTrader after a reset's close went out, until the entry's
    root (and its twin) is PROVEN gone — same proof-not-hope doctrine as
    _prop_verify_cleared and verify_flat. Returns _watch_closed's
    (gone, remaining, confirmed): `confirmed` False means no complete
    post-close dump ever arrived, and an unverifiable state is NOT flat."""
    target = {(account, root) for root in _reset_roots(instrument, twin)}
    return await _watch_closed(
        lambda positions: [p for p in positions
                           if (p["account"], _alias_root(p["instrument"]).upper()) in target],
        lambda since: _bridge_book_shows_cleared(target, since),
        FLATTEN_VERIFY_TRIES, (FLATTEN_VERIFY_TRIES + 1) * FLATTEN_VERIFY_DELAY,
        "RESET VERIFY")


def _reset_write_close(account: str, instrument: str, close_twin: bool = True
                       ) -> tuple[list[str], float]:
    """Write ONE close for what (account, root) holds and keep the books in
    step: CLOSESTRATEGY per ledger id when the position is attributed (it
    cancels an unfilled entry, closes a filled one bracket and all), else
    the plain CLOSEPOSITION pair. A micro/full twin the book shows, which
    no strategy id covers, gets its own plain close alongside when
    `close_twin`. Returns (ids written, wall clock)."""
    sids = list(dict.fromkeys(
        r["sid"] for r in _ledger_entries(account, instrument) if r.get("sid")))
    written = time.time()
    if sids:
        for sid in sids:
            write_signal_to_file(_close_strategy_file(account, sid))
        exp = _account_root_exposure(account, instrument)
        if close_twin and exp and exp["twin"]:
            for sig in _reset_close_files(account, instrument)[1:]:
                write_signal_to_file(sig)
        logger.info(f"RESET  account={account}  closing {instrument} before "
                    f"opposite-direction entry  strategies={sids}")
    else:
        for sig in (_reset_close_files(account, instrument) if close_twin
                    else _reset_close_files(account, instrument)[:1]):
            write_signal_to_file(sig)
        logger.info(f"RESET  account={account}  closing {instrument} before "
                    f"opposite-direction entry  (nothing attributed — plain close)")
    # The recorder must know this position is leaving before the entry
    # is staged on the same root (_pnl_note_open).
    _pnl_note_close(account, instrument)
    _ledger_clear(account, instrument)
    _clear_inflight_opens(account, instrument)
    return sids, written


FLIP_INFLIGHT_YOUNG_S = 30.0   # an opening write younger than this may still be unfilled


def _flip_mode(account: str, instrument: str) -> tuple[str, str, int]:
    """How to flip (account, root) for an opposite-direction entry.

    "reverse": one REVERSEPOSITION. NinjaTrader cancels the standing ATM's
    bracket, submits the new entry and the close together, and submits the
    new ATM's bracket BEFORE the new position exists (SimTEST 2026-10-16
    09:34 and 09:38: Stop1 submitted 1.5 s before the long opened; the
    reversed-away strategy answers "unknown strategy" afterwards, so a late
    publisher close for it cannot cover against the new side). One command,
    nothing for a second close to collide with, no proof wait.

    "sequence": CLOSESTRATEGY → proof of flat → PLACE (_reset_close_standing).
    Needed when the standing entry may still be UNFILLED: a REVERSEPOSITION
    over a flat book only places the entry, the old one then fills, and the
    netted-flat account is left with two live ATMs (the Oct 8 orphans).

    Returns (mode, why, twin): `twin` is the signed micro/full-twin quantity
    the book shows, which a reverse must close separately."""
    root = _alias_root(instrument).upper()
    exp = _account_root_exposure(account, instrument)
    if exp is not None:
        shown, inflight, twin = exp["shown"], exp["inflight"], exp["twin"]
    else:
        shown = _pre_position(account, instrument)
        inflight = sum(q for a, i, q in _inflight_open_rows()
                       if a == account and _alias_root(i).upper() == root)
        twin = 0
    if _close_pending(account, instrument):
        return "sequence", "a close is already in flight on this root", twin
    if not shown:
        return "sequence", "nothing shown held — the standing entry may be unfilled", twin
    if _nt_entry_in_flight(account, instrument):
        return "sequence", "NinjaTrader's log shows an entry still working", twin
    if abs(inflight) > abs(shown):
        return "sequence", f"more written ({inflight:+d}) than shown ({shown:+d})", twin
    return "reverse", f"position {shown:+d} filled and quiet", twin


def _flip_signal(signal_text: str) -> str:
    """The REVERSEPOSITION twin of an entry's PLACE: same fields, NinjaTrader
    does the close and the open as one."""
    parts = signal_text.split(";")
    if parts and parts[0].strip().upper() == "PLACE":
        parts[0] = "REVERSEPOSITION"
    return ";".join(parts)


def _reset_not_placed(account: str, instrument: str, what: str = "RESET"):
    """The close went out but NinjaTrader never proved the market flat: say
    so loudly and place nothing — an opposite order onto an unproven book
    is how a netted-flat account ends up with orphan brackets."""
    logger.error(f"{what}  account={account}  {instrument} never confirmed flat "
                 f"within {RESET_CLOSE_BUDGET_S:.0f}s — entry NOT placed")
    _dash_set_alert(
        Fore.RED + Style.BRIGHT +
        f"  ⛔  {what} — closed {instrument} on {account} but NinjaTrader never "
        "confirmed it flat; the opposite entry was NOT placed. Check NinjaTrader."
        + Style.RESET_ALL, sticky=True)


async def _reset_close_standing(account: str, instrument: str,
                                close_twin: bool = True) -> bool:
    """Close what (account, root) holds before an opposite-direction entry
    and wait for NinjaTrader to PROVE it flat: one close command, then the
    watch, then — the caller's job — the entry, the moment flat shows.
    Returns True once flat is proven, False when RESET_CLOSE_BUDGET_S ran
    out without proof — and then the caller places NOTHING (_reset_not_placed).
    A close already in flight on the root (this process wrote one within
    RESET_CLOSE_PENDING_S, or NinjaTrader's log shows a Close working) is
    waited for instead of being joined by another.

    Why one command at a time: NinjaTrader's CLOSESTRATEGY is not atomic.
    It cancels the ATM's bracket first, waits for those cancels to be
    acknowledged, and only then submits its close — 2.4 s on the live log,
    2.9 s on the SimTEST repro, with NinjaTrader filling in under a second.
    v0.20.2 wrote a CLOSEPOSITION right behind it as a fallback; NinjaTrader
    read that file inside the cancel window, found the position still open
    (a position's quantity only changes on FILL, and CLOSEPOSITION does not
    look for a close already working) and submitted a second close. Both
    filled, and a 1-lot short became a 1-lot naked long under the new entry
    (SimAlwaySummer, 2026-10-16 02:50:01–02:50:13, pos -1→2; one contract
    still open with no bracket after the ATM's stop took the other at
    03:01:50). So the plain close follows a CLOSESTRATEGY only when no close
    can be in flight: NinjaTrader's log answered "unknown strategy" for
    every id, or the position is still showing RESET_ESCALATE_S later and
    NinjaTrader's log — in view — shows no Close order working; with the log
    out of view there is no evidence and no second close, ever. Flat is not
    flat while the log shows an Entry still working on the root, either: a
    cancelled entry can still fill. A CLOSESTRATEGY can also lose to its own entry's fill
    (Sim101, 2026-10-14 06:23: the cancel was processed at :01.252, the
    market entry filled at :02.868) — that is the still-showing case, and
    the plain close takes it out before the entry goes."""
    if _close_pending(account, instrument):
        # The publisher's own close, a flatten, a flip seconds ago: a close is
        # already working here. Writing another is the double close.
        sids, written, pending = [], time.time(), True
        logger.info(f"RESET  account={account}  {instrument} already has a close in "
                    "flight — waiting for flat, writing nothing")
        _pnl_note_close(account, instrument)
        _ledger_clear(account, instrument)
        _clear_inflight_opens(account, instrument)
    else:
        sids, written = _reset_write_close(account, instrument, close_twin)
        pending = False
    escalated = not sids and not pending   # a plain close already went out: last resort used
    while True:
        gone, remaining, confirmed = await _reset_watch(account, instrument, close_twin)
        if gone and _nt_entry_in_flight(account, instrument):
            # Flat on the book, but NinjaTrader still has an entry working
            # on this root; it can fill after the cancel (2026-10-14 06:23).
            gone = False
        if gone:
            return True
        elapsed = time.time() - written
        if elapsed >= RESET_CLOSE_BUDGET_S:
            return False
        if escalated:
            continue
        if sids and _nt_reported_unknown(sids, written):
            why = "NinjaTrader knew none of those ids"
        elif confirmed and remaining:
            if elapsed < RESET_ESCALATE_S:
                continue
            if _nt_close_in_flight(account, instrument, written) is not False:
                continue      # a close IS working, or the log is not in view: no blind second close
            why = "no close is working per NinjaTrader's log"
        else:
            continue                          # silence: nothing to act on yet
        for sig in (_reset_close_files(account, instrument) if close_twin
                    else _reset_close_files(account, instrument)[:1]):
            write_signal_to_file(sig)
        escalated = True
        logger.warning(f"RESET  account={account}  {instrument} still open — {why}; "
                       "plain close written")


def _prop_withhold(plans: list[dict], why: str):
    """Refuse prop entries loudly: log, sticky alert, round-robin refund."""
    accounts = ", ".join(p["account"] for p in plans)
    logger.error(f"PROP GUARD  entry withheld  accounts={accounts}  reason={why}")
    _dash_set_alert(
        Fore.RED + Style.BRIGHT +
        f"  ⛔  PROP GUARD — entry withheld for {accounts}: {why}. "
        "Check NinjaTrader before trading on." + Style.RESET_ALL, sticky=True)
    for p in plans:
        if p.get("rr_pick"):
            _rr_return(p["account"])


async def _prop_clear_for_entry(plans: list[dict]) -> tuple[bool, bool]:
    """Close-before-open for prop entry legs.

    Returns (clear_to_enter, closed_anything). Callers hold
    _get_prop_lock(), so nothing else can interleave between this
    confirmation and the entry writes that follow it — and they use
    closed_anything to alarm loudly if the entry then never fires, because
    a position destroyed for an entry that was withheld must not vanish
    into an info-level log line.
    """
    # Fast path: with the live bridge streaming, the book is already in
    # hand when the signal lands. A fresh book that shows nothing to close
    # clears the entry without the pre-entry ATI round-trip. It only ever
    # proves that negative — anything to close, or an untrustworthy book,
    # falls through to the authoritative dump, and closes fire off that.
    book = _bridge_book_snapshot(plans)
    if book is not None:
        book_close, _ = _prop_preempt_closures(plans, book)
        if not book_close:
            logger.info(
                f"PROP FAST PATH  bridge book ({book['age']:.1f}s old) shows "
                f"nothing to close — entering  "
                f"accounts={[p['account'] for p in plans]}")
            return True, False
        logger.info("PROP FAST PATH  bridge book shows positions to clear — "
                    "confirming against a fresh ATI dump")
    snap = await _prop_snapshot()
    if snap is None:
        _prop_withhold(plans, "NinjaTrader would not prove its position state")
        return False, False
    to_close, keeps = _prop_preempt_closures(plans, snap)
    if not to_close:
        return True, False
    detail = "; ".join(f"{a}: {', '.join(c)}" for a, c in sorted(to_close.items()))
    logger.info(f"PROP PREEMPT  closing before entry — {detail}")
    _dash_set_alert(
        Fore.CYAN + f"  ⏳  PROP one-trade rule — closing {detail} before entry"
        + Style.RESET_ALL)
    await asyncio.to_thread(_prop_flatten_wave, to_close, keeps)
    if await _prop_verify_cleared(to_close):
        return True, True
    logger.warning(f"PROP PREEMPT  close unconfirmed — retrying  {detail}")
    await asyncio.to_thread(_prop_flatten_wave, to_close, keeps)
    if await _prop_verify_cleared(to_close):
        return True, True
    _prop_withhold(plans, f"could not confirm close of {detail}")
    return False, True


def _prop_alert_closed_without_entry(accounts: str, why: str):
    """Positions were preempted but no entry followed — say so, loudly."""
    logger.error(f"PROP GUARD  closed without entry  accounts={accounts}  reason={why}")
    _dash_set_alert(
        Fore.RED + Style.BRIGHT +
        f"  ⛔  PROP — positions were closed for an entry that was then "
        f"withheld ({why}) on {accounts}. The account(s) are FLAT with no "
        "entry placed." + Style.RESET_ALL, sticky=True)


async def _run_prop_group(plans: list[dict], sig_id: str | None = None):
    """One signal's simple prop entry legs as a single close-confirm-enter
    wave: one snapshot, one flatten pass, one confirmation, then
    leader-first writes — so five prop accounts land together instead of
    serializing five confirmations."""
    try:
        async with _get_prop_lock():
            live = []
            for p in plans:
                reason = _leg_blocked(p["account"], p.get("manual", False), p.get("role"))
                if reason:
                    logger.info(f"LEG ABORTED  account={p['account']}  reason={reason}")
                    if p.get("rr_pick"):
                        _rr_return(p["account"])
                else:
                    live.append(p)
            if not live:
                return
            ok, closed_any = await _prop_clear_for_entry(live)
            if not ok:
                return
            order = {a: i for i, a in enumerate(target_accounts())}
            placed: list[str] = []
            last_reason = ""
            for plan in sorted(live, key=lambda p: order.get(p["account"], len(order))):
                reason = _leg_blocked(plan["account"], plan.get("manual", False), plan.get("role"))
                if reason:
                    last_reason = reason
                    logger.info(f"LEG ABORTED  account={plan['account']}  reason={reason}")
                    if plan.get("rr_pick"):
                        _rr_return(plan["account"])
                    continue
                if await _write_entry_tranches(plan, [plan["qty"]], sig_id, quiet=True):
                    placed.append(plan["account"])
            not_placed = [p["account"] for p in live
                          if p["account"] not in placed]
            if closed_any and not_placed:
                # The confirmation window can cross the entry cutoff, or a
                # write can fail — either way positions died for an entry
                # that never happened, which must not be silent. This wins
                # the alert slot even when OTHER accounts placed: a green
                # banner over a destroyed position is the worst outcome.
                _prop_alert_closed_without_entry(
                    ", ".join(not_placed), last_reason or "entry write failed")
                if placed:
                    logger.info(f"PROP GROUP  placed={placed} while withheld={not_placed}")
            elif placed:
                _dash_set_alert(
                    Fore.GREEN + f"  ✔  PROP entry placed → {', '.join(placed)}"
                    + Style.RESET_ALL)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.error(f"prop group error  accounts={[p['account'] for p in plans]}  error={exc}")


async def _prop_reversal_cleanup(plans: list[dict], cross_account: bool = True,
                                 exclude: set[str] = frozenset()):
    """After REVERSEPOSITION legs fire on prop accounts, close every OTHER
    market they still hold, plus any other managed prop account left on
    the opposite side of the product group (the cross-account hedge the
    PLACE path sweeps — a reversal must not be the one opening path that
    leaves it standing). The reversals themselves are never delayed —
    exit priority — so this trails them instead of gating them.

    `exclude` carries the accounts whose own reversal leg of this same
    signal is in flight: their position is about to flip on its own, and
    sweeping it mid-fill would flatten what should reverse. Accounts whose
    leg was downgraded to a close, or who got no leg at all, are NOT
    excluded — they are exactly the ones a standing opposite position can
    survive on. One task covers the whole fan-out: one snapshot, one
    flatten wave, one confirmation."""
    try:
        async with _get_prop_lock():
            snap = await _prop_snapshot()
            if snap is None:
                accounts = ", ".join(p["account"] for p in plans)
                logger.warning(f"PROP REVERSAL CLEANUP  no NT state for {accounts}")
                return
            to_close, keeps = _prop_preempt_closures(plans, snap,
                                                     cross_account=cross_account,
                                                     exclude=exclude,
                                                     entry_same_root="keep")
            if not to_close:
                return
            detail = "; ".join(f"{a}: {', '.join(c)}" for a, c in sorted(to_close.items()))
            logger.info(f"PROP REVERSAL CLEANUP  {detail}")
            await asyncio.to_thread(_prop_flatten_wave, to_close, keeps)
            if not await _prop_verify_cleared(to_close):
                _dash_set_alert(
                    Fore.RED + Style.BRIGHT +
                    f"  ⛔  PROP — could not confirm close of {detail} after a "
                    "reversal. Close it in NinjaTrader now." + Style.RESET_ALL,
                    sticky=True)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.error(f"prop reversal cleanup error  "
                     f"accounts={[p['account'] for p in plans]}  error={exc}")


_prop_autoflat_done: dict[str, str] = {}   # account -> ET date already flattened
_prop_flat_task: asyncio.Task | None = None  # in-flight flat-by-close sweep
PROP_FLAT_WINDOW_MIN = 30                  # fire within this window past flat time


async def _check_prop_flat_by_close(now_et: datetime):
    """Flatten prop accounts at their flat-by-close time.

    balance_monitor calls this every poll. Firms auto-liquidate at their
    own deadline and some (MFFU) treat a position held past it as an
    account breach — closing on our side first keeps the record clean.
    Runs once per account per trading day, inside a bounded window so a
    late app start doesn't flatten the NEXT session's positions.
    """
    if now_et.weekday() >= 5:
        return
    today = now_et.strftime("%Y-%m-%d")
    minutes_now = now_et.hour * 60 + now_et.minute
    for acct in target_accounts():
        if not is_prop_account(acct) or _prop_autoflat_done.get(acct) == today:
            continue
        fh, fm = prop_flat_time(acct)
        start = fh * 60 + fm
        if not (start <= minutes_now < start + PROP_FLAT_WINDOW_MIN):
            continue
        _prop_autoflat_done[acct] = today
        # No exemption for accounts in account_stops: their stop/target
        # flatten SHOULD have left them flat, but _trip_account's close can
        # fail unconfirmed and never be looked at again — the close window
        # is the last chance to catch that before the firm's deadline. A
        # genuinely flat stopped account costs one quiet verification.
        # A flat account gets a quiet log line, not a "flattened" alert —
        # close_account_positions returns session-contract safety-net names
        # even when nothing was open, so its return value can't be the
        # evidence. A quick position query decides; when it reads empty,
        # verify_flat still has to PROVE it (an empty read can also mean
        # the query failed, and NT being unreachable at the close is
        # exactly when a stuck position must raise an alarm, not silence).
        # Per-account try: this runs as an unawaited background task, and
        # one account's error must neither kill the other accounts' sweeps
        # nor vanish unraised.
        try:
            try:
                pre = await asyncio.to_thread(_positions_now, acct, BALANCE_POLL_INTERVAL)
            except Exception:
                pre = {}
            if not pre and await verify_flat([acct]) == []:
                logger.info(f"PROP FLAT-BY-CLOSE  account={acct}  already flat")
                continue
            closed = await asyncio.to_thread(close_account_positions, acct)
            still = await verify_flat([acct])
            if still:
                await asyncio.to_thread(close_account_positions, acct)   # one retry
                still = await verify_flat([acct])
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error(f"PROP FLAT-BY-CLOSE  account={acct}  error={exc}")
            still = [{"account": acct, "instrument": "UNVERIFIED",
                      "qty": 0, "avg_price": None}]
            pre, closed = {}, []
        if still:
            detail = ", ".join(
                p["instrument"] if p["instrument"] == "UNVERIFIED"
                else f"{p['qty']:+d} {p['instrument']}" for p in still)
            logger.error(f"PROP FLAT-BY-CLOSE FAILED  account={acct}  still open: {detail}")
            _dash_set_alert(
                Fore.RED + Style.BRIGHT +
                f"  ⛔  {acct} NOT FLAT AT THE CLOSE ({detail}) — close it in "
                "NinjaTrader NOW before the firm's deadline." + Style.RESET_ALL,
                sticky=True)
        else:
            had = sorted(pre) or closed
            logger.info(f"PROP FLAT-BY-CLOSE  account={acct}  closed={had}")
            _dash_set_alert(
                Fore.CYAN + f"  🕔  PROP flat-by-close — {acct} flattened "
                f"({', '.join(had) or 'confirmed'})" + Style.RESET_ALL)


async def execute_plans(plans: list[dict], sig_id: str | None = None) -> list[str]:
    """Write instant legs now; launch deferred legs (delay/AI/stagger) and
    prop close-before-open waves as background tasks. Returns the accounts
    whose files were written NOW — deferred accounts report via alerts/log
    when they land."""
    written: list[str] = []
    prop_reversals: list[dict] = []
    group = [p for p in plans if p.get("prop_group")]
    if group:
        for p in group:
            p.setdefault("role", account_role(p["account"]))
        task = asyncio.create_task(_run_prop_group(group, sig_id))
        _leg_tasks.add(task)
        task.add_done_callback(_leg_tasks.discard)
    for plan in plans:
        if plan.get("prop_group"):
            continue     # riding the close-confirm-enter wave above
        if plan["deferred"]:
            plan.setdefault("role", account_role(plan["account"]))
            task = asyncio.create_task(_run_deferred_leg(plan, sig_id))
            _leg_tasks.add(task)
            task.add_done_callback(_leg_tasks.discard)
            continue
        account = plan["account"]
        wrote_any = False
        for sig in plan["files"]:
            try:
                res = write_signal_to_file(sig)
            except Exception as exc:
                res = None
                logger.error(f"DISPATCH FAIL  account={account}  error={exc!r}")
            if res:
                wrote_any = True
                _note_contract(sig)
                _ledger_note_file(plan, sig)
            else:
                logger.error(f"DISPATCH FAIL  account={account}  result=None")
                _dash_set_alert(
                    Fore.RED + f"  ✖  Copy-trade write failed for {account}" + Style.RESET_ALL)
        if wrote_any:
            written.append(account)
            if plan["command"] == "PLACE":
                _record_stagger(plan["signal"], account, 1)
                # Until NT shows the fill, the write itself is the only
                # record — a same-root signal seconds later needs it for
                # exposure/stack math on EVERY account type.
                _note_inflight_open(account, plan["instrument"], plan["action"],
                                    plan.get("qty") or 1)
            elif plan["command"] == "REVERSEPOSITION":
                # A reversal OPENS the other side; until NT shows the
                # flipped position it must still count as held.
                _note_inflight_open(account, plan["instrument"], plan["action"],
                                    plan.get("qty") or 1)
                if plan.get("prop"):
                    prop_reversals.append(plan)
    if written:
        # The dashboard's next read should show the fill as soon as
        # NinjaTrader does — start the stream's next dump now.
        _snapshot_nudge()
    if prop_reversals:
        # The reversals were never delayed (exit priority); now one task
        # sweeps every other market the reversing prop accounts hold AND
        # any other prop account left opposite the new side — excluding
        # only accounts whose own reversal leg is mid-flight.
        reversing = {p["account"] for p in plans
                     if p["command"] == "REVERSEPOSITION"}
        task = asyncio.create_task(_prop_reversal_cleanup(
            prop_reversals, cross_account=True, exclude=reversing))
        _leg_tasks.add(task)
        task.add_done_callback(_leg_tasks.discard)
    return written


async def _run_deferred_leg(plan: dict, sig_id: str | None = None):
    """Background execution of one account's entry: delay → AI gate →
    staggered tranche writes, re-checking stops/pause before every write."""
    account, rule = plan["account"], plan["rule"]
    label = f"[{account}] " if len(target_accounts()) > 1 else ""
    try:
        manual = plan.get("manual", False)
        role = plan.get("role", account_role(account))
        if plan.get("reset_first"):
            # Opposite-direction entry over a standing position (a
            # teammate strategy's, or one the ledger never wrote): the
            # publisher's reset semantics — close the market, then open the
            # other way. A FILLED, quiet position flips as ONE
            # REVERSEPOSITION (the first tranche below); anything that may
            # still be in flight takes the sequenced path: one close, PROOF
            # of flat, then the entry — and no entry at all without that
            # proof. NinjaTrader is never assumed to keep pace with the
            # files; that assumption put two closes into one 1-lot short.
            mode, why, twin = await asyncio.to_thread(_flip_mode, account, plan["instrument"])
            if mode == "reverse":
                plan = {**plan, "flip": True, "flip_twin": True}
                logger.info(f"RESET  account={account}  {plan['instrument']} flips as "
                            f"REVERSEPOSITION  ({why})")
            elif _reset_verify_on(rule):
                logger.info(f"RESET  account={account}  {plan['instrument']} takes the "
                            f"sequenced close  ({why})")
                flat = await _reset_close_standing(account, plan["instrument"])
                if not flat:
                    _reset_not_placed(account, plan["instrument"])
                    if plan.get("rr_pick"):
                        _rr_return(account)
                    return
            else:
                # Legacy: a fixed settle, no proof. The entry can net against
                # a close NinjaTrader has not filled yet (Oct 8).
                _reset_write_close(account, plan["instrument"])
                if not await _interruptible_sleep(RESET_SETTLE_S, account, manual, role):
                    logger.info(f"LEG ABORTED  account={account}  during=reset settle")
                    return
            if _leg_blocked(account, manual, role):
                logger.info(f"LEG ABORTED  account={account}  during=reset verify")
                return
        delay_s = (rule["delay_ms"]
                   + (random.uniform(0, rule["delay_jitter_ms"]) if rule["delay_jitter_ms"] else 0)
                   ) / 1000.0
        if delay_s > 0 and not await _interruptible_sleep(delay_s, account, manual, role):
            logger.info(f"LEG ABORTED  account={account}  during=delay  reason={_leg_blocked(account, manual, role)}")
            return
        reason = _leg_blocked(account, manual, role)
        if reason:
            logger.info(f"LEG ABORTED  account={account}  reason={reason}")
            return

        qty = plan["qty"]
        if rule["ai"]:
            verdict = await asyncio.to_thread(ai_consult, rule["ai"], _ai_context(plan))
            if verdict.get("error"):
                policy = rule["ai"].get("on_error", "skip")
                logger.warning(f"AI GATE ERROR  account={account}  policy={policy}  error={verdict['error']}")
                if policy != "allow":
                    _dash_set_alert(
                        Fore.YELLOW + f"  ⚠  {label}AI gate error — entry skipped "
                        f"({verdict['error'][:50]})" + Style.RESET_ALL)
                    return
            elif verdict["decision"] == "skip":
                _dash_set_alert(
                    Fore.YELLOW + f"  ⚠  {label}AI vetoed entry: "
                    f"{(verdict.get('reason') or 'no reason')[:60]}" + Style.RESET_ALL)
                logger.info(f"AI VETO  account={account}  reason={verdict.get('reason')}  signal={plan['signal']}")
                return
            else:
                ai_qty = verdict.get("qty")
                if isinstance(ai_qty, int) and 0 < ai_qty < qty:
                    logger.info(f"AI RESIZE  account={account}  {qty} → {ai_qty} contracts")
                    qty = ai_qty

        tranches = split_qty(qty, rule["stagger_entries"]) if qty >= 1 else [qty]
        if plan.get("cbo"):
            # Close-before-open, then write — all under the prop lock so no
            # other prop entry can slip between the confirmation and the
            # writes (the whole tranche run stays inside for the same
            # reason: a later signal must not flatten a half-placed entry
            # and then race its own entry against our remaining tranches).
            async with _get_prop_lock():
                ok, closed_any = await _prop_clear_for_entry([plan])
                if not ok:
                    if plan.get("rr_pick"):
                        _rr_return(account)
                    return
                reason = _leg_blocked(account, manual, role)
                if reason:
                    logger.info(f"LEG ABORTED  account={account}  reason={reason}")
                    if plan.get("rr_pick"):
                        _rr_return(account)
                    if closed_any:
                        _prop_alert_closed_without_entry(account, reason)
                    return
                placed = await _write_entry_tranches(plan, tranches, sig_id)
                if not placed and closed_any:
                    _prop_alert_closed_without_entry(account, "entry write failed")
        else:
            await _write_entry_tranches(plan, tranches, sig_id)
    except asyncio.CancelledError:
        logger.info(f"LEG CANCELLED  account={account}")
        raise
    except Exception as exc:
        logger.error(f"deferred leg error  account={account}  error={exc}")


async def _write_entry_tranches(plan: dict, tranches: list[int],
                                sig_id: str | None, quiet: bool = False) -> int:
    """Write one entry's tranche files — the shared tail of every deferred
    leg, re-checking stops/pause before every write. Returns the number of
    tranches written. `quiet` suppresses the per-account success alert
    (the prop group prints one summary line instead of N)."""
    account, rule = plan["account"], plan["rule"]
    manual = plan.get("manual", False)
    role = plan.get("role")          # None for a plan that never went through execute_plans
    label = f"[{account}] " if len(target_accounts()) > 1 else ""
    interval_s = rule["stagger_interval_ms"] / 1000.0
    placed = 0
    for i, tranche_qty in enumerate(tranches):
        if i > 0 and interval_s > 0 and not await _interruptible_sleep(interval_s, account, manual, role):
            logger.info(f"LEG ABORTED  account={account}  during=stagger {i + 1}/{len(tranches)}  "
                        f"reason={_leg_blocked(account, manual, role)}")
            break
        reason = _leg_blocked(account, manual, role)
        if reason:
            logger.info(f"LEG ABORTED  account={account}  at tranche {i + 1}/{len(tranches)}  reason={reason}")
            break
        sig = _tranche_signal(plan["signal"], tranche_qty, i)
        first = (i == 0)    # the first tranche carries this account's fill check
        pre_pos = 0
        if first:
            pre_pos = await asyncio.to_thread(
                _pre_position, account, plan["instrument"])
            if plan.get("flip"):
                # Decided again HERE, not when the leg started: a delay or
                # AI gate may have passed, and a close may have gone out.
                mode, why, _twin = await asyncio.to_thread(
                    _flip_mode, account, plan["instrument"])
                if mode == "reverse":
                    # NinjaTrader closes the standing position and opens
                    # this one as a single REVERSEPOSITION. The recorder is
                    # told the old position is leaving first; a micro/full
                    # twin the reverse cannot touch gets a plain close.
                    sig = _flip_signal(sig)
                    _pnl_note_close(account, plan["instrument"])
                    if plan.get("flip_twin") and _twin:
                        for close_sig in _reset_close_files(account, plan["instrument"])[1:]:
                            write_signal_to_file(close_sig)
                else:
                    logger.info(f"RESET  account={account}  {plan['instrument']} no longer "
                                f"flips as one command ({why}) — sequenced close instead")
                    if not await _reset_close_standing(account, plan["instrument"]):
                        _reset_not_placed(account, plan["instrument"])
                        break
        path = write_signal_to_file(sig)
        if not path:
            logger.error(f"LEG WRITE FAIL  account={account}  tranche={i + 1}  signal={sig}")
            _dash_set_alert(
                Fore.RED + f"  ✖  {label}entry write failed" + Style.RESET_ALL)
            break
        placed += 1
        _note_contract(sig)
        _ledger_note_file(plan, sig)
        # Count this write as held until NT shows it — a positions-only
        # dump would otherwise let the next signal stack a second market
        # onto a close-before-open account before the fill lands, and
        # exposure/stack math needs it on every account type.
        _note_inflight_open(account, plan["instrument"], plan["action"],
                            tranche_qty)
        if first:
            # What the book should show once every tranche fills: a reset
            # starts from flat whatever the pre-read said (it may predate
            # the close). More than this is contracts nobody placed.
            sign = 1 if (plan["action"] or "").strip().upper() == "BUY" else -1
            # A pre-read that may predate a close in flight says nothing
            # about where this entry lands: start from flat then.
            rec = _closes_dispatched.get((account, _alias_root(plan["instrument"]).upper()))
            whole = (rec is not None and _close_pending(account, plan["instrument"])
                     and rec[2] in (None, pre_pos))
            base = 0 if plan.get("reset_first") or whole else pre_pos
            add_pending_confirm(sig, sig_id, plan["instrument"], plan["action"], pre_pos,
                                account=account, expect=base + sign * sum(tranches),
                                delta=sign * sum(tranches))
    if placed:
        _record_stagger(plan["signal"], account, placed)
        if not quiet:
            detail = f" {placed}/{len(tranches)} tranches" if len(tranches) > 1 else ""
            timing = f" after {rule['delay_ms']}ms" if rule["delay_ms"] else ""
            _dash_set_alert(
                Fore.GREEN + f"  ✔  {label}entry placed{detail}{timing}" + Style.RESET_ALL)
        logger.info(
            f"LEG DONE  account={account}  tranches={placed}/{len(tranches)}  "
            f"qty={sum(tranches)}  signal={plan['signal']}")
    return placed


# ---------- AI signal gate ----------
# A rule may route new entries through an AI before they fire. The model
# receives the proposed order plus session context and must answer with a
# strict JSON verdict: allow / skip, an optional DOWNWARD contract resize,
# and a short reason. Exits never pass through the gate. On any error or
# timeout the rule's on_error policy decides (default: skip — fail closed).

AI_PROVIDERS = {
    "anthropic": {"model": "claude-opus-5", "key_env": "ANTHROPIC_API_KEY",
                  "endpoint": ""},
    "openai":    {"model": "gpt-4o-mini", "key_env": "OPENAI_API_KEY",
                  "endpoint": "https://api.openai.com/v1/chat/completions"},
    "ollama":    {"model": "llama3.2", "key_env": "",
                  "endpoint": "http://localhost:11434/api/chat"},
    "custom":    {"model": "", "key_env": "",
                  "endpoint": ""},  # any OpenAI-compatible /chat/completions
}

AI_GATE_SYSTEM = (
    "You are a pre-trade risk gate for automated futures copy-trading. You "
    "receive one proposed order and the account's session context. Decide "
    "whether THIS account should take the trade right now.\n\n"
    "Respond with ONLY a JSON object, no prose:\n"
    '{"decision": "allow" or "skip", "qty": <integer or null>, '
    '"reason": "<one short sentence>"}\n\n'
    "- \"allow\" places the order; \"skip\" drops it for this account only.\n"
    "- \"qty\" may REDUCE the contract count; it can never increase it. "
    "Use null to keep the proposed size.\n"
    "- Exits are never routed through you; you only gate new entries.\n"
    "- If the context is ambiguous or concerning, prefer \"skip\"."
)

AI_DECISION_SCHEMA = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": ["allow", "skip"]},
        "qty": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
        "reason": {"type": "string"},
    },
    "required": ["decision", "qty", "reason"],
    "additionalProperties": False,
}


def _ai_context(plan: dict) -> dict:
    """Compact JSON context handed to the gate model (runs in a thread)."""
    now = datetime.now(ET)
    account = plan["account"]
    sig_parts = plan["signal"].split(";")
    ctx = {
        "time_et": now.strftime("%Y-%m-%d %H:%M:%S"),
        "weekday": now.strftime("%A"),
        "account": account,
        "command": plan["command"],
        "instrument": plan["instrument"],
        "action": plan["action"],
        "contracts": plan["qty"],
        "atm_strategy": sig_parts[11] if len(sig_parts) >= 12 else "",
        "signals_this_session": signal_count,
    }
    start = session_start_balances.get(account)
    current = session_current_balances.get(account)
    if start is not None and current is not None:
        ctx["session_pnl_usd"] = round(session_pnl(account, current), 2)
    try:
        positions = query_nt_positions(account, nt_port)
        ctx["open_position_this_instrument"] = positions.get(plan["instrument"], 0)
        if positions:
            ctx["open_positions"] = positions
    except Exception:
        pass
    return ctx


def _ai_parse_decision(text: str) -> dict:
    """Parse the model's JSON verdict; tolerate prose around the object."""
    obj = None
    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            try:
                obj = json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                pass
    if not isinstance(obj, dict):
        raise ValueError(f"unparseable AI response: {text[:120]!r}")
    decision = str(obj.get("decision", "")).strip().lower()
    if decision not in ("allow", "skip"):
        raise ValueError(f"bad decision {obj.get('decision')!r}")
    qty = obj.get("qty")
    if isinstance(qty, bool) or not isinstance(qty, (int, float)) or int(qty) < 1:
        qty = None
    else:
        qty = int(qty)
    return {"decision": decision, "qty": qty,
            "reason": str(obj.get("reason", ""))[:300]}


def _ai_http_json(url: str, payload: dict, headers: dict, timeout_s: float) -> dict:
    """POST JSON, return parsed JSON. Raises on HTTP/network errors."""
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {exc.code}: {body or exc.reason}") from exc


def _ai_call_anthropic(ai_cfg: dict, system_prompt: str, user_payload: str,
                       timeout_s: float) -> str:
    """Consult Claude via the official SDK. Structured output keeps the
    verdict machine-parseable; falls back to plain prompting on SDKs or
    models that don't support it."""
    if anthropic is None:
        raise RuntimeError("anthropic SDK not installed — pip install anthropic")
    key = os.environ.get(ai_cfg.get("api_key_env") or "ANTHROPIC_API_KEY")
    kwargs: dict = {"timeout": timeout_s, "max_retries": 0}
    if key:
        kwargs["api_key"] = key
    client = anthropic.Anthropic(**kwargs)
    request = dict(
        model=ai_cfg.get("model") or AI_PROVIDERS["anthropic"]["model"],
        max_tokens=2048,  # hard cap covers thinking + the small JSON verdict
        system=system_prompt,
        messages=[{"role": "user", "content": user_payload}],
    )
    try:
        resp = client.messages.create(
            **request,
            output_config={"format": {"type": "json_schema",
                                      "schema": AI_DECISION_SCHEMA}})
    except TypeError:
        # SDK predates output_config — the prompt already demands JSON
        resp = client.messages.create(**request)
    except anthropic.BadRequestError:
        # model doesn't support structured outputs — plain prompting
        resp = client.messages.create(**request)
    if getattr(resp, "stop_reason", None) == "refusal":
        raise RuntimeError("model refused the request")
    for block in resp.content:
        if getattr(block, "type", "") == "text":
            return block.text
    raise RuntimeError("no text block in model response")


def _ai_call_openai_compat(ai_cfg: dict, system_prompt: str, user_payload: str,
                           timeout_s: float) -> str:
    """OpenAI or any OpenAI-compatible /v1/chat/completions endpoint
    (LM Studio, vLLM, llama.cpp server, LocalAI, ...)."""
    url = ai_cfg.get("endpoint") or AI_PROVIDERS["openai"]["endpoint"]
    if not url:
        raise RuntimeError("no endpoint configured")
    headers = {}
    key_env = ai_cfg.get("api_key_env")
    key = os.environ.get(key_env) if key_env else None
    if key:
        headers["Authorization"] = f"Bearer {key}"
    body = {
        "model": ai_cfg.get("model") or AI_PROVIDERS["openai"]["model"],
        "messages": [{"role": "system", "content": system_prompt},
                     {"role": "user", "content": user_payload}],
        "max_tokens": 512,
    }
    data = _ai_http_json(url, body, headers, timeout_s)
    return data["choices"][0]["message"]["content"]


def _ai_call_ollama(ai_cfg: dict, system_prompt: str, user_payload: str,
                    timeout_s: float) -> str:
    """Local Ollama chat endpoint with JSON-constrained output."""
    url = ai_cfg.get("endpoint") or AI_PROVIDERS["ollama"]["endpoint"]
    body = {
        "model": ai_cfg.get("model") or AI_PROVIDERS["ollama"]["model"],
        "messages": [{"role": "system", "content": system_prompt},
                     {"role": "user", "content": user_payload}],
        "stream": False,
        "format": "json",
        "options": {"temperature": 0},
    }
    data = _ai_http_json(url, body, {}, timeout_s)
    return data["message"]["content"]


def ai_consult(ai_cfg: dict, ctx: dict) -> dict:
    """Ask the configured AI whether to take an entry. Never raises.

    Returns {"decision", "qty", "reason"} on success or {"decision": "skip",
    "error": ...} on any failure — the caller applies the rule's on_error
    policy. Runs synchronously; call via asyncio.to_thread.
    """
    system_prompt = AI_GATE_SYSTEM
    instructions = ai_cfg.get("instructions") or ""
    if instructions:
        system_prompt += "\n\nAccount owner's guidance:\n" + instructions
    user_payload = json.dumps(ctx, indent=2)
    timeout_s = ai_cfg.get("timeout_ms", 8000) / 1000.0
    provider = ai_cfg.get("provider", "")
    started = time.time()
    try:
        if provider == "anthropic":
            text = _ai_call_anthropic(ai_cfg, system_prompt, user_payload, timeout_s)
        elif provider == "ollama":
            text = _ai_call_ollama(ai_cfg, system_prompt, user_payload, timeout_s)
        elif provider in ("openai", "custom"):
            text = _ai_call_openai_compat(ai_cfg, system_prompt, user_payload, timeout_s)
        else:
            return {"decision": "skip", "error": f"unknown provider {provider!r}"}
        verdict = _ai_parse_decision(text)
        latency_ms = int((time.time() - started) * 1000)
        logger.info(
            f"AI GATE  provider={provider}  model={ai_cfg.get('model')}  "
            f"decision={verdict['decision']}  qty={verdict['qty']}  "
            f"latency={latency_ms}ms  reason={verdict['reason'][:120]}")
        return verdict
    except Exception as exc:
        return {"decision": "skip",
                "error": f"{type(exc).__name__}: {str(exc)[:160]}"}


# ---------- Strategy template helpers ----------
def _nt_base() -> Path | None:
    """Return the NinjaTrader 8 root directory (parent of incoming/)."""
    if output_directory:
        return Path(output_directory).parent
    return None


ATM_LIST_TTL_S = 5.0
_atm_list_cache: tuple[float, str, list[str]] = (0.0, "", [])


def list_atm_strategies() -> list[str]:
    """ATM strategy template names from the NinjaTrader directory.

    Cached for ATM_LIST_TTL_S: the dashboard asks on every 1.5 s poll, and
    on a OneDrive-hosted NinjaTrader folder a directory listing is not
    free. A template installed in between shows up within the TTL."""
    global _atm_list_cache
    base = _nt_base()
    if not base:
        return []
    now = time.monotonic()
    ts, key, names = _atm_list_cache
    if key == str(base) and now - ts < ATM_LIST_TTL_S:
        return list(names)
    atm_dir = base / "templates" / "AtmStrategy"
    try:
        names = sorted(p.stem for p in atm_dir.glob("*.xml")) if atm_dir.is_dir() else []
    except OSError:
        names = []
    _atm_list_cache = (now, str(base), names)
    return list(names)


def validate_strategy(name: str) -> bool:
    """Check if a strategy template exists in AtmStrategy."""
    base = _nt_base()
    if not base:
        return False
    return (base / "templates" / "AtmStrategy" / f"{name}.xml").exists()


def _norm_atm_name(name: str) -> str:
    """Case/separator-insensitive key: 'macro_zone_b' → 'macrozoneb'."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def resolve_publisher_atm(pub_strategy: str, instrument: str = "") -> str | None:
    """Best installed ATM template for a publisher strategy name, or None.

    Publishers put their internal strategy id in field 11 (e.g.
    'macro_zone_b') while the bundled templates carry instrument-prefixed
    PascalCase filenames (GC-MacroZoneB.xml), so an exact filename check
    alone misses every one and the signal silently falls back to the
    session default — sizing stops/targets for the wrong market. Matching
    stays deterministic: exact name, then config `atm_aliases`, then a
    normalized comparison ignoring case and separators, preferring the
    signal instrument's '<root>-<name>' template over a bare match. No
    fuzzy matching — a wrong ATM on a live order is worse than the
    fallback.
    """
    pub = pub_strategy.strip()
    if not pub:
        return None
    if validate_strategy(pub):
        return pub
    root_key = ""
    if instrument:
        root_key = _norm_atm_name(_instrument_root(to_full_instrument(instrument)))
    by_norm: dict[str, str] = {}
    for tmpl in list_atm_strategies():
        by_norm.setdefault(_norm_atm_name(tmpl), tmpl)
    for name in (atm_aliases.get(pub) or atm_aliases.get(pub.lower()), pub):
        if not name:
            continue
        if name != pub and validate_strategy(name):
            return name
        key = _norm_atm_name(name)
        for candidate in ((root_key + key if root_key else ""), key):
            if candidate and candidate in by_norm:
                return by_norm[candidate]
    return None


def strategy_filter_choices(templates: list[str] | None = None) -> list[dict]:
    """Clickable strategy names for the filter editors.

    Installed ATM templates lead — the naming convention filters key on —
    then publisher names seen on the wire that don't collapse onto an
    installed template (directly or through an `atm_aliases` redirect),
    then existing filter keys not otherwise covered, so a saved filter is
    always editable even if its template was deleted. Each entry:
    {"name", "kind": "atm"|"seen"|"filter", "base": atm_base_key(name),
    "full": the full normalized name, "prefixed": carries a '<root>-'}.
    Pass `templates` when the caller already globbed the ATM directory
    (web_state does, twice a second) to avoid a second disk scan.
    """
    # Identity is the FULL normalized name: 'ES-ChopFade', 'GC-ChopFade'
    # and 'NQ-ChopFade' are three choices (three strategies, three
    # templates), not one — a picker that folded them onto the first
    # offered no way to filter the other two (2026-11-03 review). A name
    # without an instrument prefix still covers every prefixed spelling of
    # its base, which is what strategy_names_match does at match time.
    out: list[dict] = []
    covered: list[str] = []

    def entry(name: str, kind: str) -> dict:
        return {"name": name, "kind": kind, "base": atm_base_key(name),
                "full": _norm_atm_name(name), "prefixed": bool(atm_root_prefix(name))}

    def is_covered(name: str) -> bool:
        return any(strategy_names_match(c, name) for c in covered)

    for tmpl in (templates if templates is not None else list_atm_strategies()):
        if is_covered(tmpl):
            continue
        out.append(entry(tmpl, "atm"))
        covered.append(tmpl)
    for pub in pub_strategies_seen:
        alias = atm_aliases.get(pub) or atm_aliases.get(pub.lower())
        if is_covered(pub) or (alias and is_covered(alias)):
            continue
        out.append(entry(pub, "seen"))
        covered.append(pub)
    for key in sorted(strategy_symbols):
        if is_covered(key):
            continue
        out.append(entry(key, "filter"))
        covered.append(key)
    return out


def is_trade_ready() -> bool:
    """Check all requirements for signals to fire."""
    if not output_directory or not Path(output_directory).is_dir():
        return False
    if not active_account:
        return False
    if not validate_strategy(atm_strategy):
        return False
    return True


# ---------- Copy-trade account fan-out ----------
def _dedup_accounts(*groups: list) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for group in groups:
        for a in group:
            if a and a not in seen:
                seen.add(a)
                out.append(a)
    return out


def copy_trade_accounts() -> list[str]:
    """The always-trade set: the leader first, then each follower.

    The leader (active_account) is always traded. Followers mimic it. The
    list is de-duplicated with the leader kept first, so a follower that
    also names the leader can't get two order files for one signal. With no
    followers this is just [leader] — classic single-account mode.
    """
    return _dedup_accounts([active_account], follower_accounts)


def target_accounts() -> list[str]:
    """Every account this session manages: leader, followers, and the
    round-robin pool. Risk limits, session locks, and flatten-all act on
    all of them; per-signal dispatch is decided in plan_signal_legs."""
    return _dedup_accounts([active_account], follower_accounts, roundrobin_accounts)


def sanitize_roundrobin(raw, leader: str | None, followers: list[str]) -> list[str]:
    """Clean a round-robin account list: strings only, no leader, no overlap
    with followers (copy-trade wins a conflict), de-duplicated in order."""
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for a in raw:
        if not isinstance(a, str):
            continue
        name = a.strip()
        if name and name != leader and name not in followers and name not in seen:
            seen.add(name)
            out.append(name)
    return out


def _rr_pool() -> list[str]:
    """Round-robin members currently allowed to trade (not stopped out)."""
    return [a for a in roundrobin_accounts if a not in account_stops]


def _rr_eligible(account: str, instrument: str, pub_strategy: str = "") -> bool:
    """Could this pool account actually take an entry on this instrument?

    Checks the STRUCTURAL reasons a leg would be dropped — the symbol
    filter and `entries: off` — so a permanently dead account is passed
    over at draw time instead of being handed the turn and skipped, which
    would make the pool miss the trade on every rotation. Per-signal
    reasons (an AI veto, sizing to zero on a small order) can't be known
    here; those return the slot afterwards via _rr_return().
    """
    if not account_trades_symbol(account, instrument):
        return False
    return bool(resolve_rule(account, instrument, pub_strategy)["enabled"])


def _rr_next(instrument: str = "", pub_strategy: str = "") -> str | None:
    """Draw the next round-robin account for an entry on `instrument`.

    Random without repeats inside a round: a shuffled round of the pool is
    consumed one account per entry signal; a fresh round never starts with
    the account that just traded, so two consecutive signals never hit the
    same account (pool size > 1). Locked accounts (session stop/target)
    forfeit their slot when reached. An account whose symbol filter
    excludes this instrument is passed over but KEEPS its slot — it is
    still owed a trade on a market it does accept, and the entry goes to
    the next eligible account instead. When no remaining slot can take
    this instrument, the pool members not already owed a slot are shuffled
    in as a fresh round. Returns None when no pool member trades this
    instrument (copy-trade legs are unaffected).
    """
    global _rr_last
    pool = _rr_pool()
    eligible = {a for a in pool if _rr_eligible(a, instrument, pub_strategy)}
    if not eligible:
        return None
    for _ in range(2):  # pass 2 runs after the top-up below, which
        i = 0           # guarantees an eligible slot exists
        while i < len(_rr_remaining):
            account = _rr_remaining[i]
            if account not in pool:          # locked/removed — forfeits slot
                _rr_remaining.pop(i)
                continue
            if account not in eligible:      # symbol-filtered — keeps slot
                i += 1
                continue
            _rr_remaining.pop(i)
            _rr_last = account
            return account
        fresh = [a for a in pool if a not in _rr_remaining]
        if not fresh:
            return None
        random.shuffle(fresh)
        if not _rr_remaining and len(fresh) > 1 and _rr_last and fresh[0] == _rr_last:
            swap = random.randrange(1, len(fresh))
            fresh[0], fresh[swap] = fresh[swap], fresh[0]
        _rr_remaining.extend(fresh)
    return None


def _rr_return(account: str):
    """Put a drawn round-robin slot back at the head of the round.

    _rr_next() pops the account and stamps _rr_last BEFORE the leg is
    transformed, so anything that drops it afterwards — entries disabled,
    sized to zero, an AI veto, the hedge guard — consumed the turn with no
    order placed. Round-robin sends an entry to exactly ONE pool member, so
    a burnt slot means the pool misses that trade entirely, not merely that
    the rotation is unfair.
    """
    global _rr_last
    if not account:
        return
    if account not in _rr_remaining:
        _rr_remaining.insert(0, account)
    _rr_last = None          # it never traded, so it must not be avoided next
    logger.info(f"ROUND-ROBIN  slot returned to {account} (leg not placed)")


def _rr_reset_rotation():
    """Restart the rotation (pool membership changed)."""
    global _rr_remaining, _rr_last
    _rr_remaining = []
    _rr_last = None


def tradeable_accounts() -> list[str]:
    """Target accounts not currently locked out by a hit stop/target."""
    return [a for a in target_accounts() if a not in account_stops]


def session_hard_locked() -> bool:
    """True when every target account is hard-stopped (session fully locked)."""
    tgt = target_accounts()
    return bool(tgt) and all(account_stops.get(a) == "hard" for a in tgt)


# ---------- NinjaTrader incoming folder detection ----------
_NT_USER_SKIP = {"Public", "Default", "Default User", "All Users", "desktop.ini"}
_NT_SCAN_SKIP = {
    "Windows", "WinSxS", "Program Files", "Program Files (x86)",
    "$RECYCLE.BIN", "System Volume Information", "ProgramData",
    "AppData", "Recovery", "PerfLogs", "MSOCache",
    "node_modules", ".git", ".cache",
}


def _run_cmd(args: list[str], timeout: float = 6.0) -> str | None:
    """Run a subprocess and return trimmed stdout, or None on any failure."""
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    out = (result.stdout or "").strip()
    return out or None


def _windows_to_wsl_path(win_path: str) -> str | None:
    """Convert a Windows path to a WSL (/mnt/...) path via wslpath."""
    wslpath = next((w for w in ("/usr/bin/wslpath", "/bin/wslpath") if Path(w).exists()), None)
    return _run_cmd([wslpath, "-u", win_path]) if wslpath else None


def _query_windows_docs_folder() -> str | None:
    """Ask Windows for the actual MyDocuments folder via PowerShell.

    Returns a filesystem path usable from the current OS (native path on
    Windows, /mnt/... path under WSL), or None if PowerShell is unavailable.
    Handles Windows folder redirection, OneDrive, and OneDrive-Corporate.
    """
    if not (IS_WINDOWS or IS_WSL):
        return None
    ps_exe = win_system_exe("powershell.exe")
    if not ps_exe:
        return None
    win_path = _run_cmd([
        ps_exe, "-NoProfile", "-NonInteractive", "-Command",
        "[Environment]::GetFolderPath('MyDocuments')",
    ])
    if not win_path:
        return None
    if IS_WINDOWS:
        return win_path
    return _windows_to_wsl_path(win_path)


def _find_nt_incoming_candidates_windows() -> list[Path]:
    """Candidate NinjaTrader 8 incoming paths on native Windows."""
    home = Path.home()
    cands: list[Path] = []

    # Ask Windows for the real Documents folder (handles redirection)
    docs = _query_windows_docs_folder()
    if docs:
        cands.append(Path(docs) / "NinjaTrader 8" / "incoming")

    cands.extend([
        home / "Documents" / "NinjaTrader 8" / "incoming",
        home / "OneDrive" / "Documents" / "NinjaTrader 8" / "incoming",
        home / "NinjaTrader 8" / "incoming",
    ])

    # OneDrive-Corporate: "OneDrive - <tenant>"
    try:
        for onedrive_dir in home.glob("OneDrive - */Documents"):
            cands.append(onedrive_dir / "NinjaTrader 8" / "incoming")
    except OSError:
        pass

    for drive_letter in "CDEFGH":
        cands.append(Path(f"{drive_letter}:/NinjaTrader 8/incoming"))
        cands.append(Path(f"{drive_letter}:/Documents/NinjaTrader 8/incoming"))
    return cands


def _find_nt_incoming_candidates_wsl() -> list[Path]:
    """Candidate NinjaTrader 8 incoming paths when running under WSL.

    Scans /mnt/<letter>/Users/<user>/.../NinjaTrader 8/incoming across all
    mounted Windows drives, plus any path Windows reports for MyDocuments.
    """
    cands: list[Path] = []

    # Ask Windows directly (handles redirection + OneDrive-Corporate cleanly)
    docs = _query_windows_docs_folder()
    if docs:
        cands.append(Path(docs) / "NinjaTrader 8" / "incoming")

    mnt = Path("/mnt")
    if not mnt.is_dir():
        return cands

    try:
        drives = [p for p in mnt.iterdir() if p.is_dir() and len(p.name) == 1]
    except OSError:
        return cands

    for drive in drives:
        users = drive / "Users"
        try:
            if users.is_dir():
                for user_dir in users.iterdir():
                    if not user_dir.is_dir() or user_dir.name in _NT_USER_SKIP:
                        continue
                    cands.append(user_dir / "Documents" / "NinjaTrader 8" / "incoming")
                    cands.append(user_dir / "OneDrive" / "Documents" / "NinjaTrader 8" / "incoming")
                    cands.append(user_dir / "NinjaTrader 8" / "incoming")
                    try:
                        for onedrive_dir in user_dir.glob("OneDrive - */Documents"):
                            cands.append(onedrive_dir / "NinjaTrader 8" / "incoming")
                    except OSError:
                        pass
        except OSError:
            pass
        # Drive-root variants
        cands.append(drive / "NinjaTrader 8" / "incoming")
        cands.append(drive / "Documents" / "NinjaTrader 8" / "incoming")
    return cands


def _shallow_scan_for_nt(roots: list[Path], max_depth: int = 4, time_budget: float = 3.0) -> str | None:
    """Time-bounded BFS for `NinjaTrader 8/incoming` under the given roots.

    Skips system and cache directories. Intended as a last-resort fallback
    when the candidate list misses a custom install location.
    """
    deadline = time.monotonic() + time_budget
    for root in roots:
        try:
            if not root.is_dir():
                continue
        except OSError:
            continue
        queue: list[tuple[Path, int]] = [(root, 0)]
        while queue:
            if time.monotonic() > deadline:
                return None
            current, depth = queue.pop(0)
            try:
                children = list(current.iterdir())
            except (OSError, PermissionError):
                continue
            for child in children:
                if time.monotonic() > deadline:
                    return None
                try:
                    if not child.is_dir():
                        continue
                except OSError:
                    continue
                if child.name in _NT_SCAN_SKIP:
                    continue
                if child.name == "NinjaTrader 8":
                    incoming = child / "incoming"
                    try:
                        if incoming.is_dir():
                            return str(incoming.resolve())
                    except OSError:
                        pass
                    continue
                if depth + 1 <= max_depth:
                    queue.append((child, depth + 1))
    return None


def _scan_roots() -> list[Path]:
    """Roots to feed into the shallow scan fallback."""
    if IS_WINDOWS:
        roots = [Path.home()]
        for d in "CDEFGH":
            roots.append(Path(f"{d}:/"))
        return roots
    if IS_WSL:
        mnt = Path("/mnt")
        roots: list[Path] = []
        if mnt.is_dir():
            try:
                for p in mnt.iterdir():
                    if p.is_dir() and len(p.name) == 1:
                        users = p / "Users"
                        if users.is_dir():
                            roots.append(users)
                        else:
                            roots.append(p)
            except OSError:
                pass
        return roots
    return []


def find_ninjatrader_incoming(deep_scan: bool = True) -> str | None:
    """Search known locations for NinjaTrader 8\\incoming on Windows or WSL.

    If the fast candidate list misses and `deep_scan` is True, falls back to
    a time-bounded shallow scan under likely roots.
    """
    if IS_WINDOWS:
        candidates = _find_nt_incoming_candidates_windows()
    elif IS_WSL:
        candidates = _find_nt_incoming_candidates_wsl()
    else:
        return None

    # Dedupe while preserving order
    seen: set[str] = set()
    ordered: list[Path] = []
    for path in candidates:
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        ordered.append(path)

    for path in ordered:
        try:
            if path.is_dir():
                return str(path.resolve())
        except OSError:
            continue

    if deep_scan:
        found = _shallow_scan_for_nt(_scan_roots())
        if found:
            return found

    return None


def detect_or_ask_directory(cfg: dict) -> str | None:
    """Determine the output directory from config, auto-detect, or user input."""
    # If already saved in config, verify it still exists
    saved = cfg.get("output_directory")
    if saved and Path(saved).is_dir():
        return saved

    if IS_WINDOWS or IS_WSL:
        env_label = "WSL" if IS_WSL else "Windows"
        print(Fore.CYAN + f"\n  🔍  Searching for NinjaTrader 8 incoming folder ({env_label})..." + Style.RESET_ALL)
        found = find_ninjatrader_incoming()
        if found:
            print(Fore.GREEN + f"  ✔  Found: {found}" + Style.RESET_ALL)
            confirm = input(Fore.WHITE + "  Use this path? [Y/n] " + Style.RESET_ALL).strip()
            if confirm.lower() != "n":
                return found
        else:
            print(Fore.YELLOW + "  ⚠  Could not auto-detect NinjaTrader 8 incoming folder." + Style.RESET_ALL)

    # Native Linux or no auto-detect match: ask the user
    if IS_WINDOWS or IS_WSL:
        print(Fore.CYAN + "\n  Enter the NinjaTrader 8 incoming folder path manually:" + Style.RESET_ALL)
    else:
        print(Fore.CYAN + "\n┌─ LINUX DETECTED ─────────────────────────────────────┐" + Style.RESET_ALL)
        print(Fore.CYAN + "│  Enter the path to your signal output folder.        │" + Style.RESET_ALL)
        print(Fore.CYAN + "│  (NinjaTrader incoming folder or any target dir)      │" + Style.RESET_ALL)
        print(Fore.CYAN + "└──────────────────────────────────────────────────────┘" + Style.RESET_ALL)

    while True:
        raw = input(Fore.WHITE + "  PATH ▸ " + Style.RESET_ALL).strip().strip('"').strip("'")
        if not raw:
            print(Fore.YELLOW + "  ↩  No directory set. Press S → 5 after connecting to set one." + Style.RESET_ALL)
            return None
        path = Path(raw)
        if path.is_dir():
            return str(path.resolve())
        answer = input(Fore.YELLOW + f"  ⚠  '{raw}' does not exist. Create it? [y/N] " + Style.RESET_ALL).strip()
        if answer.lower() == "y":
            try:
                path.mkdir(parents=True, exist_ok=True)
                return str(path.resolve())
            except OSError as exc:
                print(Fore.RED + f"  ✖  Could not create: {exc}" + Style.RESET_ALL)
        else:
            print(Fore.YELLOW + "  Try again or press ENTER to skip." + Style.RESET_ALL)


_nt_host_cache: dict[int, str] = {}


def _wsl_windows_host_ip() -> str | None:
    """Return the Windows host IP as seen from WSL (the default gateway).

    On WSL2 classic NAT networking this is the vEthernet (WSL) adapter IP
    Windows services should be reachable on. Returns None if unavailable.
    """
    out = _run_cmd(["ip", "route", "show", "default"], timeout=1.0)
    if out:
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[0] == "default" and parts[1] == "via":
                ip = parts[2]
                if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                    return ip
    # Fallback: parse /proc/net/route (hex, little-endian, col 2 = gateway)
    try:
        with open("/proc/net/route") as f:
            next(f)  # skip header
            for line in f:
                cols = line.split()
                if len(cols) >= 3 and cols[1] == "00000000":  # destination 0.0.0.0
                    gw_hex = cols[2]
                    if len(gw_hex) == 8 and gw_hex != "00000000":
                        ip = ".".join(str(int(gw_hex[i:i+2], 16)) for i in (6, 4, 2, 0))
                        if not ip.startswith("127.") and not ip.startswith("169.254."):
                            return ip
    except (OSError, ValueError, StopIteration):
        pass
    return None


def _nt_host_candidates() -> list[str]:
    """Return ATI host candidates in preference order."""
    # Explicit user override always wins — used when NinjaTrader runs on a
    # different machine on the LAN and auto-detection can't reach it.
    if nt_host_override:
        return [nt_host_override]
    if IS_WINDOWS:
        return ["127.0.0.1"]
    if IS_WSL:
        # 127.0.0.1 reaches Windows under WSL2 mirrored networking.
        # The default gateway is the Windows host IP under classic NAT.
        # resolv.conf nameserver is a legacy fallback (pre-systemd-resolved).
        cands = ["127.0.0.1"]
        gw = _wsl_windows_host_ip()
        if gw and gw not in cands:
            cands.append(gw)
        try:
            with open("/etc/resolv.conf") as f:
                for line in f:
                    if line.strip().startswith("nameserver"):
                        ip = line.split()[1]
                        # Skip stub resolver (127.0.0.53) and link-local
                        if (ip
                                and not ip.startswith("127.")
                                and not ip.startswith("169.254.")
                                and ip not in cands):
                            cands.append(ip)
                        break
        except OSError:
            pass
        return cands
    return ["127.0.0.1"]


def _probe_host(host: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect((host, port))
        return True
    except OSError:
        return False


def invalidate_nt_host_cache() -> None:
    """Clear the cached ATI host (call after port/network changes)."""
    _nt_host_cache.clear()


BRIDGE_TOKEN_FILE = "SocketTraderBridge.token"


def bridge_token() -> str:
    """The shared secret guarding the AddOn socket, creating it if absent.

    Kept in config AND written next to NinjaTrader's user data, because the
    two processes have no other channel: SocketTrader owns the value, the
    AddOn reads the file at startup. Without this the socket would stream
    account balances and accept a FLATTEN from anyone who could reach the
    port — and it cannot be loopback-only, since SocketTrader usually runs
    under WSL and connects across the host's NAT subnet.
    """
    cfg = load_config()
    token = str(cfg.get("live_bridge_token") or "").strip()
    if not token:
        token = secrets.token_urlsafe(32)
        cfg["live_bridge_token"] = token
        save_config(cfg)
        logger.info("live bridge token generated")
    return token


_BRIDGE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_\-]{16,128}$")


def write_bridge_token(token: str | None = None) -> Path | None:
    """Publish the token where the AddOn reads it. Returns the path written.

    The file is what the AddOn trusts, so when one is already there with a
    different secret it is ADOPTED into this config rather than replaced:
    a NinjaTrader folder shared between two machines (OneDrive) would
    otherwise have each SocketTrader overwrite the other's token at every
    start and knock the other's bridge offline. Delete the file to rotate.
    """
    token = token or bridge_token()
    base = _nt_base()
    if not base:
        return None
    path = Path(base) / BRIDGE_TOKEN_FILE
    try:
        existing = path.read_text(encoding="utf-8").strip() if path.exists() else None
        # The token this config last put in (or took from) the file. A file
        # that still holds it while the config says otherwise is a rotation
        # by the operator: write the new one. A file holding something else
        # was written by another SocketTrader: take it.
        published = str(config_get("live_bridge_token_published") or "")
        if (existing and existing != token and existing != published
                and _BRIDGE_TOKEN_RE.match(existing)):
            cfg = load_config()
            cfg["live_bridge_token"] = existing
            cfg["live_bridge_token_published"] = existing
            save_config(cfg)
            logger.info(f"live bridge token adopted from {path} (another SocketTrader "
                        "shares this NinjaTrader folder, or the file predates this config)")
            return path
        if existing != token:
            # Atomic + private, mirroring save_config: a truncating in-place
            # write can be read as empty by the AddOn mid-update, which
            # fails it closed until NinjaTrader restarts.
            fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".sttoken")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(token)
                try:
                    os.chmod(tmp, 0o600)
                except OSError:
                    pass          # DrvFs/NTFS ignores POSIX modes
                os.replace(tmp, path)
            except OSError:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
            logger.info(f"live bridge token written → {path} "
                        "(restart or recompile the AddOn to pick it up)")
        if published != token:
            cfg = load_config()
            cfg["live_bridge_token_published"] = token
            save_config(cfg)
        return path
    except OSError as exc:
        logger.error(f"could not write bridge token to {path}: {exc}")
        return None


BRIDGE_PORT_FILE = "SocketTraderBridge.port"


def write_bridge_port(port: int | None = None) -> Path | None:
    """Tell the AddOn which port to listen on: it reads this file next to
    the token when it starts (falls back to its built-in 36984 without
    one), so moving the bridge off a port NinjaTrader's own ATI occupies
    is a SocketTrader setting, not a source edit on every machine."""
    port = int(live_bridge_port if port is None else port)
    base = _nt_base()
    if not base or not (1 <= port <= 65535):
        return None
    path = Path(base) / BRIDGE_PORT_FILE
    try:
        if path.exists() and path.read_text(encoding="utf-8").strip() == str(port):
            return path
        _write_atomic(path, f"{port}\n", ".stport")
        logger.info(f"live bridge port written → {path} ({port}; the AddOn reads it when "
                    "NinjaTrader starts or the AddOn is recompiled)")
        return path
    except OSError as exc:
        logger.error(f"could not write bridge port to {path}: {exc}")
        return None


BRIDGE_BIND_FILE = "SocketTraderBridge.bind"


def bridge_bind_mode() -> str:
    """What the AddOn should bind: 'loopback' when this app talks to
    NinjaTrader on 127.0.0.1 (native Windows), 'any' when it reaches it
    over a network path — WSL's NAT subnet, or an nt_host on the LAN. The
    socket streams balances and takes a FLATTEN, so it is not offered to
    the network unless this app needs it to be."""
    if IS_WSL:
        return "any"
    host = (nt_host_override or "").strip().lower()
    if host and host not in ("127.0.0.1", "localhost", "::1"):
        return "any"
    return "loopback"


def write_bridge_bind(mode: str | None = None) -> Path | None:
    """Tell the AddOn whether to bind 127.0.0.1 or all interfaces (it reads
    SocketTraderBridge.bind next to the token when it starts; without the
    file it binds 127.0.0.1)."""
    mode = mode or bridge_bind_mode()
    base = _nt_base()
    if not base or mode not in ("any", "loopback"):
        return None
    path = Path(base) / BRIDGE_BIND_FILE
    try:
        if path.exists() and path.read_text(encoding="utf-8").strip() == mode:
            return path
        _write_atomic(path, f"{mode}\n", ".stbind")
        logger.info(f"live bridge bind written → {path} ({mode}; the AddOn reads it when "
                    "NinjaTrader starts or the AddOn is recompiled)")
        return path
    except OSError as exc:
        logger.error(f"could not write bridge bind to {path}: {exc}")
        return None


def publish_bridge_files() -> None:
    """Everything the AddOn reads from NinjaTrader's folder — token, port,
    bind — written in one go. Called on every start with the live monitor
    on, when the AddOn is installed, and when the port is changed."""
    write_bridge_token()
    write_bridge_port()
    write_bridge_bind()


def bridge_startup(cfg: dict) -> None:
    """Load the live-monitor settings from the config, THEN publish the
    AddOn's files. Until 1.0.4 main() wrote the files before it had read
    the NinjaTrader folder and the port from the config: on a normal start
    the writes were skipped without a word (no folder known yet — the
    token file on the operator's PC was dated five days back), and when
    they did run they carried the built-in port, not the configured one."""
    global live_bridge_enabled, live_bridge_port, nt_host_override, output_directory
    if cfg.get("output_directory"):
        output_directory = cfg["output_directory"]
    live_bridge_enabled = bool(cfg.get("live_bridge_enabled", False))
    live_bridge_port = cfg_port(cfg.get("live_bridge_port", 36984), 36984)
    nt_host_override = effective_nt_host(cfg)
    if live_bridge_enabled:
        publish_bridge_files()


def bridge_auth_line() -> bytes:
    """The first line every bridge client must send."""
    return (json.dumps({"auth": bridge_token()}) + "\n").encode("utf-8")


def probe_live_bridge(host: str, port: int, timeout: float = 2.5) -> bool:
    """Probe the optional SocketTraderBridge AddOn. See _probe_live_bridge_detail."""
    ok, _reason = _probe_live_bridge_detail(host, port, timeout)
    return ok


def _probe_live_bridge_detail(host: str, port: int, timeout: float = 2.5) -> tuple[bool, str]:
    """Probe the AddOn and return (ok, reason).

    Success = TCP connect + at least one newline-delimited JSON line that
    parses and carries an 'accounts' field. On failure, `reason` is a
    short human-readable string (ConnectionRefused / Timeout / BadJSON /
    MissingField / etc.) so the caller can surface it to the user.
    """
    s = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect((host, port))
    except ConnectionRefusedError:
        return False, "connection refused (nothing listening)"
    except socket.timeout:
        return False, "TCP connect timed out"
    except OSError as e:
        return False, f"connect error: {e}"
    try:
        # The AddOn now speaks only to authenticated peers and sends
        # nothing until it has seen the token.
        s.sendall(bridge_auth_line())
    except OSError as e:
        return False, f"auth send failed: {e}"
    try:
        buf = b""
        while b"\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                return False, "socket closed before any data"
            buf += chunk
    except socket.timeout:
        return False, "socket accepted but no data arrived (timeout)"
    except OSError as e:
        # 10053/10054 right after our auth line: something answered on
        # the port and hung up on JSON it did not expect — NinjaTrader's
        # own ATI server when it is set to this port (nt_port), or another
        # program. The AddOn itself closes a bad token quietly (EOF).
        hint = ""
        if port == nt_port:
            hint = (f" — port {port} is NinjaTrader's ATI port in this config; the AddOn "
                    "needs a different one (Setup → 9 → 4, then recompile the AddOn)")
        elif getattr(e, "winerror", None) in (10053, 10054):
            hint = " — something other than the AddOn answers on this port"
        return False, f"read error: {e}{hint}"
    finally:
        try:
            if s is not None:
                s.close()
        except OSError:
            pass
    line = buf.split(b"\n", 1)[0].decode("utf-8", errors="ignore")
    try:
        obj = json.loads(line)
    except (ValueError, json.JSONDecodeError):
        preview = line[:60].replace("\n", " ")
        return False, f"response is not JSON: {preview!r}"
    if not isinstance(obj, dict) or "accounts" not in obj:
        return False, "JSON missing 'accounts' field (wrong port?)"
    return True, "ok"


def _nt_host(port: int = 36973) -> str:
    """Return the correct host for NinjaTrader ATI (handles WSL).

    If the user set `nt_host` in config, use it unconditionally — no probe,
    no cache. Otherwise probe each auto-detected candidate on first call
    per port and cache the first that accepts a connection. If no candidate
    responds, return the first candidate without caching so a later call
    can retry.
    """
    if nt_host_override:
        return nt_host_override
    cached = _nt_host_cache.get(port)
    if cached is not None:
        return cached
    candidates = _nt_host_candidates()
    for host in candidates:
        if _probe_host(host, port):
            _nt_host_cache[port] = host
            return host
    return candidates[0] if candidates else "127.0.0.1"


# NinjaTrader ends every state dump with this marker. It does NOT close the
# socket afterwards, so the marker is the only reliable end-of-response
# signal — waiting for silence is not one.
_ATI_END = (b"ATI\x00True\x00", b"ATI\x00False\x00")


def ati_response_complete(text: str) -> bool:
    """True when an ATI response carries NinjaTrader's end-of-dump marker."""
    return text.endswith(("ATI\x00True\x00", "ATI\x00False\x00"))


def _query_ati(command: str, port: int = 36973, timeout: float = 2.0,
               stall: float | None = None) -> str:
    """Send a command to NinjaTrader ATI and return the raw response text.

    Reads until NT's end-of-dump marker rather than until the stream goes
    quiet. The old "stop after 250ms of silence" rule silently truncated
    the ~10KB dump whenever NT paused mid-send — measured gaps of 300ms
    are normal — and a truncated dump does not fail loudly: it parses fine
    and simply comes back missing whatever had not arrived yet. That made
    accounts and positions blink in and out of existence.

    `timeout` caps the whole exchange; `stall` (default: the same value,
    so plain callers behave as before) is the longest silence tolerated
    between two chunks. The shared snapshot stream passes a long cap with
    a short stall: a dump that is still arriving is read to its end
    instead of being cut at a fixed wall and re-requested — the live log
    shows 40–70 KB dumps cut at 3.0 s through the busiest hours, and each
    retry added one more stream to the congestion that caused it — while
    a NinjaTrader that has gone quiet is given up on quickly.

    A response without the marker is returned anyway (callers may still
    want a partial), but is logged so truncation is never silent.
    """
    stall = timeout if stall is None else min(stall, timeout)
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    started = time.monotonic()
    deadline = started + timeout
    last_rx = started
    buf = b""
    try:
        # A connect that does not complete within one stall window is a
        # NinjaTrader that is not answering — no reason to hold the caller
        # for the whole cap.
        s.settimeout(stall)
        s.connect((_nt_host(port), port))
        s.sendall(f"{command}\n".encode())
        while True:
            now = time.monotonic()
            remaining = min(deadline - now, last_rx + stall - now)
            if remaining <= 0:
                break
            s.settimeout(min(remaining, 0.5))
            try:
                chunk = s.recv(65536)
            except socket.timeout:
                continue          # a pause is not the end — only the marker is
            if not chunk:
                break             # NT closed the connection
            buf += chunk
            last_rx = time.monotonic()
            if buf.endswith(_ATI_END):
                break
    except Exception:
        return ""
    finally:
        s.close()
    text = buf.decode("utf-8", errors="ignore")
    if text and not ati_response_complete(text):
        elapsed = time.monotonic() - started
        why = "stalled" if elapsed < timeout - 0.05 else "hit the cap"
        logger.warning(f"ATI TRUNCATED  command={command}  got={len(text)} bytes "
                       f"without end marker after {elapsed:.1f}s ({why}; "
                       f"cap {timeout}s, stall {stall}s)")
    return text


def _parse_ati_fields(text: str) -> list[tuple[str, str, str]]:
    """Parse NT ATI state-dump into a list of (field, key, value) triples.

    Wire format repeats `<Field>|<Key>\\x00<Value>\\x00` where Key is an
    account name, instrument+account, or an order UUID depending on Field.
    Value may be any string (signed integer, decimal, pipe-joined UUIDs,
    status text, or empty). We don't coerce to float here — callers that
    want numeric fields do their own parsing.
    """
    return [(m.group(1), m.group(2), m.group(3))
            for m in re.finditer(r"([A-Za-z][A-Za-z0-9_]+)\|([^\x00]*)\x00([^\x00]*)", text)]


def query_nt_accounts(port: int = 36973, timeout: float = 3.0) -> list[dict]:
    """Query NinjaTrader ATI for connected accounts with cash balances.

    Returns list of dicts: [{"name": "Sim101", "cash": 27462.14}, ...]

    Only CashValue (realized cash) is returned — NT's TCP ATI doesn't push
    a live-equity field on typical installs, so session risk is enforced
    on realized cash deltas from completed trades. Per-trade risk is
    handled by NinjaTrader's own ATM stop/target.
    """
    text = _query_ati("ACCOUNTS", port, timeout)
    if not text:
        return []
    cash_by_account: dict[str, float] = {}
    for field, key, val in _parse_ati_fields(text):
        if field != "CashValue" or not key:
            continue
        try:
            cash_by_account[key] = float(val)
        except ValueError:
            pass
    return [{"name": n, "cash": v} for n, v in cash_by_account.items()]


def _query_ati_complete(command: str, port: int, timeout: float = 2.0) -> str:
    """_query_ati with one retry when the end-of-dump marker is missing.

    A short dump parses cleanly and simply lacks whatever had not arrived,
    so a position or a working order can silently not exist. The risk paths
    that cancel orders and close positions must not act on that.
    """
    text = _query_ati(command, port, timeout)
    if text and not ati_response_complete(text):
        text = _query_ati(command, port, timeout)
    return text


def query_nt_positions(account: str, port: int = 36973) -> dict[str, int]:
    """Query NinjaTrader ATI for open positions on an account.

    Returns dict of instrument -> signed quantity (positive = long,
    negative = short). Flat positions are omitted.

    NT broadcasts the same position under multiple aliases (e.g.
    "NQ JUN26", "@NQ", "NQM26", "NQ M6"); we dedupe by preferring the
    first alias that contains a space (the human-readable "ROOT MONTHYY"
    form) since NT accepts that format back in PLACE / CLOSEPOSITION.
    """
    text = _query_ati_complete("POSITIONS", port)
    if not text:
        return {}
    logger.debug(f"ATI POSITIONS raw ({len(text)} bytes): {repr(text[:500])}")

    # NT pushes MarketPosition|<instrument>|<account>\x00<signed_int>
    # The <instrument>|<account> is one captured group; we need to split
    # off the trailing |<account> suffix to get just the instrument alias.
    suffix = f"|{account}"
    aliases: dict[str, int] = {}  # alias -> signed qty
    for field, key, val in _parse_ati_fields(text):
        if field != "MarketPosition" or not key.endswith(suffix):
            continue
        alias = key[:-len(suffix)]
        if not alias:
            continue
        try:
            qty = int(val)
        except ValueError:
            continue
        if qty == 0:
            continue
        aliases[alias] = qty

    # Dedupe: group aliases by (qty, sign) and pick a friendly representative
    # for each distinct position. This is imperfect if the user holds two
    # different instruments with identical signed qty, so also split by the
    # alias's leading "root" token to keep NQ and ES distinct.
    def root_of(alias: str) -> str:
        s = alias.strip().lstrip("@")
        if " " in s:
            return s.split()[0]
        # Continuous-contract code like "NQM26" — strip trailing
        # <month_code><1-2 digit year>. Month codes: FGHJKMNQUVXZ.
        m = re.match(r"^([A-Za-z0-9]+?)[FGHJKMNQUVXZ]\d{1,2}$", s)
        return m.group(1) if m else s
    by_root_qty: dict[tuple[str, int], list[str]] = {}
    for alias, qty in aliases.items():
        by_root_qty.setdefault((root_of(alias), qty), []).append(alias)
    result: dict[str, int] = {}
    for (root, qty), names in by_root_qty.items():
        spaced = [n for n in names if " " in n and not n.startswith("@")]
        result[(spaced or names)[0]] = qty
    logger.debug(f"ATI POSITIONS parsed: {result}")
    return result


def _alias_root(alias: str) -> str:
    """Root symbol of an NT instrument alias ("NQ SEP26"/"@NQ"/"NQU26" -> NQ)."""
    s = alias.strip().lstrip("@")
    if " " in s:
        return s.split()[0]
    m = re.match(r"^([A-Za-z0-9]+?)[FGHJKMNQUVXZ]\d{1,2}$", s)
    return m.group(1) if m else s


def _underlying_root(alias: str) -> str:
    """Underlying market for an NT instrument alias, micro folded into full.

    Handles every alias shape NinjaTrader broadcasts — "MNQ 09-26",
    "MNQ SEP26", "MNQU26", "@MNQ" — because to_full_instrument alone only
    understands the spaced form. That gap made the hedge and sync checks
    blind to a micro position whenever NT reported it as a continuous
    code, which is exactly when a cross-account hedge would go unseen.
    """
    root = _alias_root(alias).upper()
    reverse = {v: k for k, v in micro_map.items() if v != k}
    return reverse.get(root, root)


def _pick_alias(names: list[str]) -> str:
    """Prefer the human "ROOT MONYY" alias — NT accepts that form back."""
    spaced = [n for n in names if " " in n and not n.startswith("@")]
    return (spaced or names)[0]


def nt_snapshot(port: int | None = None, timeout: float = 3.0,
                retry: bool = True, stall: float | None = None) -> dict:
    """One ATI state dump parsed into everything the UI needs.

    NinjaTrader answers ACCOUNTS / POSITIONS / ORDERS with the *same* full
    state dump, so a single request yields every account's cash, realized
    P&L and buying power, every open position with its average entry, and
    each account's working orders (count in `working`, ids in
    `open_orders`). Polling one snapshot beats the old per-account
    queries: one socket round-trip instead of N.

    `req_ts` is the wall clock at the moment the request went out: the
    dump describes NinjaTrader at that instant or later, which is what a
    verifier means by "a state read taken after the closes were written".
    """
    req_ts = time.time()
    # One retry on a truncated dump: a partial response parses cleanly and
    # would otherwise look like accounts and positions having disappeared.
    # The shared snapshot stream passes retry=False — its next tick IS the
    # retry, without doubling the load on a NinjaTrader that is already
    # too slow to finish one dump.
    text = _query_ati("ACCOUNTS", port or nt_port, timeout, stall)
    if retry and text and not ati_response_complete(text):
        text = _query_ati("ACCOUNTS", port or nt_port, timeout, stall)
    complete = bool(text) and ati_response_complete(text)
    snap: dict = {"ok": complete, "accounts": {}, "positions": [],
                  "working": {}, "open_orders": {}, "ts": time.time(),
                  "req_ts": req_ts, "partial": bool(text) and not complete}
    if not text:
        return snap

    accounts: dict[str, dict] = {}
    pos_qty: dict[str, dict[str, int]] = {}    # account -> alias -> qty
    pos_price: dict[str, dict[str, float]] = {}
    order_ids: dict[str, list[str]] = {}
    order_status: dict[str, str] = {}

    def acct(name: str) -> dict:
        return accounts.setdefault(
            name, {"cash": None, "realized": None, "buying_power": None})

    for field, key, val in _parse_ati_fields(text):
        if not key:
            continue  # NT emits a blank-key aggregate row; skip it
        if field in ("CashValue", "RealizedPnL", "BuyingPower"):
            try:
                num = float(val)
            except ValueError:
                continue
            slot = {"CashValue": "cash", "RealizedPnL": "realized",
                    "BuyingPower": "buying_power"}[field]
            acct(key)[slot] = num
        elif field in ("MarketPosition", "AvgEntryPrice") and "|" in key:
            alias, _, account = key.rpartition("|")
            if not alias or not account:
                continue
            acct(account)
            try:
                num = float(val)
            except ValueError:
                continue
            if field == "MarketPosition":
                if num:
                    pos_qty.setdefault(account, {})[alias] = int(num)
            else:
                pos_price.setdefault(account, {})[alias] = num
        elif field == "Orders":
            order_ids[key] = [o for o in val.split("|") if o]
        elif field == "OrderStatus":
            order_status[key] = val

    for account, aliases in pos_qty.items():
        grouped: dict[tuple[str, int], list[str]] = {}
        for alias, qty in aliases.items():
            grouped.setdefault((_alias_root(alias), qty), []).append(alias)
        for (_root, qty), names in grouped.items():
            chosen = _pick_alias(names)
            price = None
            for n in names:
                if pos_price.get(account, {}).get(n):
                    price = pos_price[account][n]
                    break
            snap["positions"].append({
                "account": account, "instrument": chosen, "qty": qty,
                "avg_price": price})

    for account, ids in order_ids.items():
        if account:
            open_ids = [oid for oid in ids
                        if order_status.get(oid) in OPEN_ORDER_STATES]
            snap["working"][account] = len(open_ids)
            snap["open_orders"][account] = open_ids

    snap["accounts"] = accounts
    snap["positions"].sort(key=lambda p: (p["account"], p["instrument"]))
    return snap


# ---------- Shared NinjaTrader snapshot stream ----------
# Every consumer of NinjaTrader's state — the web dashboard, the P&L
# tracker, the balance monitor, fill confirmation, flattens and their
# verification — used to take its own ATI dump. That is four to five
# overlapping 40–70 KB streams a second through the busiest hours, and
# the live log shows what it cost: dumps cut at the 3 s wall 169 times in
# six days, each cut followed by a retry that added one more stream, and
# a web click that had to wait for a dump of its own before an order file
# was written (a close-all took 3 s to reach its first CLOSEPOSITION).
#
# One daemon thread now takes dumps back-to-back, never two at once, and
# publishes each with the time its request went out. Readers pick the
# freshness they need:
#   snapshot_cached(max_age)  — the latest, if requested within max_age
#   snapshot_after(t)         — block for one requested at or after t (a
#                               verifier's "read taken after the closes")
# Both fall back to the direct per-caller query when the stream is not
# running (the terminal tools, the test suite), so nothing below depends
# on it for correctness — only for speed and for keeping NinjaTrader's
# ATI down to a single stream.
SNAPSHOT_INTERVAL = 1.0        # seconds from one request to the next when nobody is waiting
SNAPSHOT_INTERVAL_BRIDGED = 10.0   # … while the live bridge carries positions and balances;
                                   # config "snapshot_interval_bridged" overrides
SNAPSHOT_MIN_GAP = 0.25        # breathing room after a slow dump before the next one
SNAPSHOT_TIMEOUT = 10.0        # wall-clock cap on one dump …
SNAPSHOT_STALL = 2.0           # … and the silence that ends one early (see _query_ati)
SNAPSHOT_DOWN_BACKOFF = 2.0    # NinjaTrader unreachable: how long before asking again
# A NinjaTrader that needs seconds to answer one dump is one that is also
# late filling orders and placing ATM brackets: Oct 8 the dumps ran to
# 145 KB and were cut off at the cap all afternoon, market fills landed
# 4–27 s late, and three stops were rejected "below the market" — the
# positions ran naked. Past this many seconds per dump (or a dump cut
# off) the stream waits SNAPSHOT_SLOW_FACTOR times the dump's own length
# before asking again, capped, and routine readers take the newest dump
# instead of nudging for a fresher one: the one load here that is ours to
# shed. A flatten still nudges.
SNAPSHOT_SLOW_S = 3.0
SNAPSHOT_SLOW_FACTOR = 2.0
SNAPSHOT_SLOW_MAX_PAUSE_S = 30.0
SNAPSHOT_FIRST_WAIT = 3.0      # the first dashboard poll waits this long for a first dump
# A terminal menu opens on whatever the stream already has (the bridged
# dump interval is 10 s) instead of opening a dump of its own: with a
# NinjaTrader that takes seconds to serialise its session, that direct
# dump was the pause between a keypress and the menu appearing.
MENU_SNAPSHOT_MAX_AGE = 15.0

_snap_cond = threading.Condition()
_snap_latest: dict | None = None      # newest snapshot, complete or not
_snap_latest_ok: dict | None = None   # newest COMPLETE snapshot (end marker seen)
_snap_seq = 0
_snap_thread: threading.Thread | None = None
_snap_stop = threading.Event()
_snap_wake = threading.Event()        # a reader wants the next dump now


def snapshot_poller_running() -> bool:
    return _snap_thread is not None and _snap_thread.is_alive()


def _snapshot_interval() -> float:
    """How long the stream rests between dumps nobody is waiting for: the
    bridged interval while the AddOn is streaming fresh state (a nudge —
    an entry write, a flatten, a proof watch — still starts a dump at
    once), the plain one otherwise."""
    if not _bridge_fresh():
        return SNAPSHOT_INTERVAL
    try:
        v = float(config_get("snapshot_interval_bridged", SNAPSHOT_INTERVAL_BRIDGED))
    except (TypeError, ValueError):
        v = SNAPSHOT_INTERVAL_BRIDGED
    return max(SNAPSHOT_INTERVAL, v)


def _snapshot_nudge():
    """Ask the stream for its next dump now (no-op without the stream)."""
    _snap_wake.set()


def _snapshot_publish(snap: dict):
    global _snap_latest, _snap_latest_ok, _snap_seq
    with _snap_cond:
        _snap_seq += 1
        snap["seq"] = _snap_seq
        _snap_latest = snap
        if snap.get("ok"):
            _snap_latest_ok = snap
        _snap_cond.notify_all()


def _snapshot_poller_loop(stop: threading.Event, wake: threading.Event):
    """One generation of the stream. `stop` and `wake` are THIS thread's
    own events (see start_snapshot_poller), so a stop is final for it."""
    was_slow = False
    while not stop.is_set():
        req = time.time()
        try:
            snap = nt_snapshot(nt_port, timeout=SNAPSHOT_TIMEOUT, retry=False,
                               stall=SNAPSHOT_STALL)
        except Exception as exc:
            logger.error(f"SNAPSHOT STREAM  dump failed: {exc}")
            snap = {"ok": False, "accounts": {}, "positions": [], "working": {},
                    "open_orders": {}, "ts": time.time(), "partial": False}
        snap["req_ts"] = req
        done = time.time()
        took = done - req
        down = not snap.get("accounts") and not snap.get("ok")
        slow = not down and (took >= SNAPSHOT_SLOW_S or bool(snap.get("partial")))
        snap["took"] = took
        snap["slow"] = slow
        if stop.is_set():
            break                 # stopped mid-dump: never publish over a reset
        _snapshot_publish(snap)
        if down:
            pause = SNAPSHOT_DOWN_BACKOFF      # nothing came back — NT is down
        elif slow:
            pause = min(SNAPSHOT_SLOW_MAX_PAUSE_S,
                        max(SNAPSHOT_SLOW_S, SNAPSHOT_SLOW_FACTOR * took))
        else:
            pause = max(req + _snapshot_interval() - done, SNAPSHOT_MIN_GAP)
        if slow != was_slow:
            if slow:
                logger.warning(f"SNAPSHOT STREAM  NinjaTrader is slow: dump took {took:.1f}s"
                               f"{' and was cut off' if snap.get('partial') else ''} — "
                               f"backing off to one dump every ~{took + pause:.0f}s")
            else:
                logger.info(f"SNAPSHOT STREAM  NinjaTrader recovered: dump took "
                            f"{took:.1f}s — normal pace")
            was_slow = slow
        if wake.wait(pause):
            wake.clear()


def start_snapshot_poller():
    """Start the shared stream (idempotent)."""
    global _snap_thread, _snap_stop, _snap_wake
    if snapshot_poller_running():
        return
    # Fresh events for this generation. stop_snapshot_poller never waits
    # out a dump in flight, so a thread from an earlier start can still be
    # inside a slow NinjaTrader read when the next start comes. It keeps
    # its own, already-set, stop event: it can neither be revived here nor
    # publish into this stream when its dump finally returns. Clearing one
    # shared event did both — a stop-then-start woke the stopped poller,
    # and two pollers then ran, the old one publishing a foreign dump over
    # the new stream (which is how CI read a position-less snapshot on a
    # flatten and closed nothing).
    _snap_stop = threading.Event()
    _snap_wake = threading.Event()
    _snap_thread = threading.Thread(target=_snapshot_poller_loop,
                                    args=(_snap_stop, _snap_wake),
                                    name="nt-snapshot", daemon=True)
    _snap_thread.start()


def stop_snapshot_poller():
    global _snap_thread, _snap_latest, _snap_latest_ok
    _snap_stop.set()
    _snap_wake.set()
    with _snap_cond:
        _snap_cond.notify_all()
    t = _snap_thread
    _snap_thread = None
    if t is not None:
        t.join(timeout=0.5)     # never waits out a dump in flight — daemon thread
    _snap_latest = None
    _snap_latest_ok = None


def snapshot_cached(max_age: float) -> dict | None:
    """The newest snapshot if its request went out within `max_age`
    seconds (age is measured from the request, the conservative end),
    else None."""
    snap = _snap_latest
    if snap is None or time.time() - snap["req_ts"] > max_age:
        return None
    return snap


def snapshot_after(after: float, timeout: float) -> dict | None:
    """Block (thread-side) for a snapshot whose request went out at or
    after wall-clock `after`, nudging the stream to start one now.
    Returns None when the stream stops or `timeout` passes first."""
    deadline = time.monotonic() + timeout
    with _snap_cond:
        while True:
            snap = _snap_latest
            if snap is not None and snap["req_ts"] >= after:
                return snap
            if _snap_stop.is_set() or not snapshot_poller_running():
                return None
            _snap_wake.set()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            _snap_cond.wait(min(remaining, 0.5))


def _snapshot_positions(snap: dict, account: str) -> dict[str, int]:
    """One account's positions from a snapshot, in query_nt_positions'
    shape (alias → signed qty)."""
    return {p["instrument"]: p["qty"] for p in snap.get("positions") or []
            if p["account"] == account and p["qty"]}


def _position_qty(positions: dict[str, int], instrument: str) -> int:
    """Signed quantity held on `instrument`, whatever alias NinjaTrader
    chose to report it under.

    Orders name the contract the OIF way ("MNQ 12-26"); the state dump
    prefers "MNQ DEC26". Six days of the live log show every fill
    confirmation arriving through the balance-delta path and none through
    the position delta — this exact mismatch — so the lookup folds both
    spellings onto the OIF form before comparing."""
    if instrument in positions:
        return positions[instrument]
    want = _nt_contract_aliases(instrument)[:1]
    if not want:
        return 0
    for alias, qty in positions.items():
        if _nt_contract_aliases(alias)[:1] == want:
            return qty
    return 0


def _stream_snapshot(max_age: float, wait: float, what: str,
                     urgent: bool = False) -> dict | None:
    """The stream's freshest snapshot for a periodic reader: one requested
    within `max_age`, waiting up to `wait` for it, else the newest there
    is (logged with its age). None only when the stream is not running.

    A reader NEVER opens a dump of its own while the stream runs: a
    NinjaTrader too slow to finish one dump is the one case where a second
    stream is exactly wrong — the harness reproduced 4 concurrent dumps
    and 18 cut-off reads from that fallback before it was removed.

    While NinjaTrader is slow (SNAPSHOT_SLOW_S) a routine reader takes the
    newest dump as it is: waiting here nudges the stream for a fresher
    one, and that nudge is the load slowing NinjaTrader's fills. An
    `urgent` reader — a flatten — still gets the nudge and the wait."""
    if not snapshot_poller_running():
        return None
    latest = _snap_latest
    if latest is not None and latest.get("slow") and not urgent:
        return latest
    snap = snapshot_after(time.time() - max_age, wait)
    if snap is None:
        snap = _snap_latest
        if snap is None:
            # Running, but no dump has landed yet — start-up under a slow
            # NinjaTrader. An empty read, exactly what a failed query gave
            # before; the harness caught the alternative (a direct query)
            # opening three extra streams against a NinjaTrader that was
            # already too slow to finish its first.
            logger.warning(f"{what}  the stream has no dump yet — reading nothing")
            return _empty_snapshot()
        logger.warning(f"{what}  no snapshot younger than {max_age + wait:.0f}s "
                       f"— reading one {time.time() - snap['req_ts']:.1f}s old")
    return snap


def _empty_snapshot() -> dict:
    now = time.time()
    return {"ok": False, "partial": False, "accounts": {}, "positions": [],
            "working": {}, "open_orders": {}, "ts": now, "req_ts": now}


def _positions_now(account: str, max_age: float) -> dict[str, int]:
    """One account's positions: from the shared stream when it is running,
    else one direct ATI query — the pre-stream path, which the tests
    drive."""
    snap = _stream_snapshot(max_age, max_age, "POSITIONS")
    if snap is not None:
        return _snapshot_positions(snap, account)
    return query_nt_positions(account, nt_port)


def _accounts_now(max_age: float) -> list[dict]:
    """Every account's CashValue, in query_nt_accounts' shape, from the
    shared stream when it is running, else one direct ATI query."""
    snap = _bridge_snapshot() or _stream_snapshot(max_age, max_age, "BALANCES")
    if snap is not None:
        return [{"name": name, "cash": info["cash"]}
                for name, info in snap["accounts"].items()
                if isinstance(info.get("cash"), (int, float))]
    return query_nt_accounts(nt_port)


def _pre_snapshot(what: str) -> dict | None:
    """The dump an entry's pre-position is read from while the stream runs:
    the newest COMPLETE one while recent, else the newest at all. A partial
    dump can simply lack a position, so a cut-off read under congestion
    must not mint a false "FILLED" from a 0 it never held."""
    bridged = _bridge_snapshot()
    if bridged is not None:
        return bridged
    snap = _snap_latest_ok
    if snap is None or time.time() - snap["req_ts"] > 5.0:
        snap = _snap_latest
    if snap is not None:
        age = time.time() - snap["req_ts"]
        if age > 5.0:
            logger.warning(f"PRE-POSITION  newest snapshot is {age:.1f}s old "
                           f"(NinjaTrader slow?) — confirming {what} against it anyway")
    return snap


def _pre_position(account: str, instrument: str) -> int:
    """One account's position before an entry write, for fill confirmation.

    Never costs the order a dump: with the stream running, the newest
    snapshot is already in hand and, having been requested before the
    write, is pre-fill by construction — the same reading the old blocking
    query returned 0.3–4 s later. Without the stream, one direct query as
    before; any failure reads as 0, as it always did."""
    if snapshot_poller_running():
        snap = _pre_snapshot(f"{instrument} on {account}")
        return 0 if snap is None else _position_qty(_snapshot_positions(snap, account), instrument)
    try:
        return _position_qty(query_nt_positions(account, nt_port), instrument)
    except Exception:
        return 0


def _pre_positions(plans: list[dict]) -> dict[str, int]:
    """Pre-write position of every INSTANT leg in `plans`, keyed by account
    — the input to one fill confirmation per written account. With the
    stream running every account is read from the same dump already in
    hand, so ten accounts cost exactly what one did."""
    legs = [(p["account"], p["instrument"]) for p in plans
            if not p["deferred"] and not p.get("prop_group")]
    if not legs:
        return {}
    if snapshot_poller_running():
        snap = _pre_snapshot(f"{legs[0][1]} on {len(legs)} account(s)")
        if snap is None:
            return {}
        return {acct: _position_qty(_snapshot_positions(snap, acct), instr)
                for acct, instr in legs}
    return {acct: _pre_position(acct, instr) for acct, instr in legs}


def _register_confirms(plans: list[dict], written: list[str], sig_id: str | None,
                       pre: dict[str, int]):
    """One fill confirmation per instant leg that was written — on every
    account, not only the leader. Deferred and prop-wave legs register
    inside their own tasks when their write lands."""
    for p in plans:
        if p["deferred"] or p.get("prop_group") or p["account"] not in written:
            continue
        add_pending_confirm(p["signal"], sig_id, p["instrument"], p["action"],
                            pre.get(p["account"], 0), account=p["account"])


FLATTEN_SNAPSHOT_MAX_AGE = 5.0   # a flatten acts on a snapshot at most this old …
FLATTEN_SNAPSHOT_WAIT = 2.0      # … waiting this long for a newer one before using the newest anyway


def _flatten_snapshot() -> dict | None:
    """The state a flatten works from — which orders to cancel by id and
    which instruments to close by file.

    From the shared stream: a snapshot requested within
    FLATTEN_SNAPSHOT_MAX_AGE, waiting up to FLATTEN_SNAPSHOT_WAIT for one;
    past that the newest available, logged with its age, because the
    closes matter more than a perfect inventory (the bridge's Flatten()
    needs no inventory at all, CLOSEPOSITION cancels the instrument's
    working orders itself, and session_contracts backstops the file path).
    None without the stream, and the callers query directly as before."""
    return _stream_snapshot(FLATTEN_SNAPSHOT_MAX_AGE, FLATTEN_SNAPSHOT_WAIT, "FLATTEN",
                            urgent=True)


# ---------- Futures instrument catalog ----------
# The web ticket needs something to click BEFORE anything has traded, so the
# picker is driven by this catalog rather than by session history. Month sets
# are the actively-quoted cycles per product family: "HMUZ" = Mar/Jun/Sep/Dec
# (quarterly), "ALL" = every calendar month. Contracts are rendered in the
# "ROOT MM-YY" form the OIF signals use (e.g. "NQ 09-26").
MONTH_CODES = {1: "F", 2: "G", 3: "H", 4: "J", 5: "K", 6: "M",
               7: "N", 8: "Q", 9: "U", 10: "V", 11: "X", 12: "Z"}
QUARTERLY = (3, 6, 9, 12)

FUTURES_CATALOG = [
    # root, description, micro root, active months, group
    ("ES",  "E-mini S&P 500",      "MES", QUARTERLY,            "Equity index"),
    ("NQ",  "E-mini Nasdaq-100",   "MNQ", QUARTERLY,            "Equity index"),
    ("YM",  "E-mini Dow",          "MYM", QUARTERLY,            "Equity index"),
    ("RTY", "E-mini Russell 2000", "M2K", QUARTERLY,            "Equity index"),
    ("CL",  "WTI Crude Oil",       "MCL", "ALL",                "Energy"),
    ("NG",  "Natural Gas",         "",    "ALL",                "Energy"),
    ("RB",  "RBOB Gasoline",       "",    "ALL",                "Energy"),
    ("GC",  "Gold",                "MGC", (2, 4, 6, 8, 10, 12), "Metals"),
    ("SI",  "Silver",              "SIL", (3, 5, 7, 9, 12),     "Metals"),
    ("HG",  "Copper",              "MHG", (3, 5, 7, 9, 12),     "Metals"),
    ("PL",  "Platinum",            "",    (1, 4, 7, 10),        "Metals"),
    ("ZB",  "30-Year T-Bond",      "",    QUARTERLY,            "Rates"),
    ("ZN",  "10-Year T-Note",      "",    QUARTERLY,            "Rates"),
    ("ZF",  "5-Year T-Note",       "",    QUARTERLY,            "Rates"),
    ("ZT",  "2-Year T-Note",       "",    QUARTERLY,            "Rates"),
    ("6E",  "Euro FX",             "M6E", QUARTERLY,            "FX"),
    ("6B",  "British Pound",       "M6B", QUARTERLY,            "FX"),
    ("6J",  "Japanese Yen",        "",    QUARTERLY,            "FX"),
    ("6A",  "Australian Dollar",   "M6A", QUARTERLY,            "FX"),
    ("6C",  "Canadian Dollar",     "",    QUARTERLY,            "FX"),
    ("ZC",  "Corn",                "",    (3, 5, 7, 9, 12),     "Ags"),
    ("ZS",  "Soybeans",            "",    (1, 3, 5, 7, 8, 9, 11), "Ags"),
    ("ZW",  "Wheat",               "",    (3, 5, 7, 9, 12),     "Ags"),
    ("BTC", "Bitcoin",             "MBT", "ALL",                "Crypto"),
    ("ETH", "Ether",               "MET", "ALL",                "Crypto"),
]


def _active_months(spec) -> tuple[int, ...]:
    return tuple(range(1, 13)) if spec == "ALL" else tuple(spec)


def _roll_cutoff(group: str, year: int, month: int) -> datetime:
    """ET moment after which contract (year, month) is stale for NEW entries.

    Approximates when brokers stop accepting fresh positions, not when the
    exchange delists: physically delivered metals/ags go liquidation-only
    near first notice, which falls at the END of the month BEFORE the
    delivery month (see 2026-08-27: SIL 09-26 rejected "Liquidation only,
    contract is about to be expired"). Energy expires around the 20th of
    the month before its delivery month. Financials trade well into the
    contract month — NT's own rollover is ~8 days before the 3rd Friday.
    Deliberately conservative toward rolling EARLY: the next contract is
    tradeable a little sooner, while the old one hard-rejects.
    """
    if group in ("Metals", "Ags"):
        return datetime(year, month, 1, tzinfo=ET) - timedelta(days=7)
    if group == "Energy":
        py, pm = (year - 1, 12) if month == 1 else (year, month - 1)
        return datetime(py, pm, 13, tzinfo=ET)
    return datetime(year, month, 11, tzinfo=ET)


def contract_months(root_spec, now: datetime | None = None, count: int = 3,
                    group: str = "") -> list[tuple[int, int]]:
    """The next `count` (year, month) contracts for a month cycle.

    Contracts past their family's roll cutoff (_roll_cutoff) are excluded,
    so the web picker and the signal-path month correction share one
    calendar. This is a best-effort calendar, not an exchange one — the
    bridge's NT-reported front months override it where available, and the
    ticket always accepts a typed contract for anything unusual.
    """
    now = now or datetime.now(ET)
    if now.tzinfo is None:
        now = now.replace(tzinfo=ET)
    months = _active_months(root_spec)
    out: list[tuple[int, int]] = []
    year, month = now.year, now.month
    for _ in range(40):
        if month in months and now < _roll_cutoff(group, year, month):
            out.append((year, month))
            if len(out) >= count:
                break
        month += 1
        if month > 12:
            month, year = 1, year + 1
    return out


def instrument_catalog(now: datetime | None = None) -> list[dict]:
    """Clickable instruments for the web ticket: root, name, and live
    contract codes, with the micro twin when the product has one."""
    out = []
    for root, name, micro, months, group in FUTURES_CATALOG:
        codes = [f"{root} {m:02d}-{str(y)[-2:]}"
                 for y, m in contract_months(months, now, group=group)]
        if not codes:
            continue
        out.append({"root": root, "name": name, "micro": micro,
                    "group": group, "contracts": codes})
    return out


# ---------- Front months (contract expiry roll) ----------
# Root → "MM-YY" of the contract NinjaTrader itself considers current, as
# reported by the SocketTraderBridge AddOn (its instrument DB applies NT's
# rollover schedule). Synced on every bridge connect and once per ET day,
# and cached in config so a session without NT still has the last known
# fronts. The signal path never queries anything: correct_contract_month
# is a pure lookup against this map with the calendar as fallback.
front_months: dict[str, str] = {}
_front_months_date = ""          # ET date of the last successful bridge sync
_front_months_attempt_date = ""  # ET date of the last attempt (bounds retries)
_front_months_syncing = False

_CONTRACT_FORM_RE = re.compile(r"^([A-Za-z0-9]{1,6}) (\d{2})-(\d{2})$")
_MMYY_RE = re.compile(r"^\d{2}-\d{2}$")


def _catalog_row(root: str) -> tuple | None:
    """Catalog row for a full OR micro root, else None."""
    r = (root or "").strip().upper()
    for row in FUTURES_CATALOG:
        if r == row[0] or (row[2] and r == row[2]):
            return row
    return None


def front_contract(root: str, now: datetime | None = None) -> str | None:
    """Calendar-computed front 'MM-YY' for a cataloged root, else None."""
    row = _catalog_row(root)
    if not row:
        return None
    got = contract_months(row[3], now, count=1, group=row[4])
    if not got:
        return None
    y, m = got[0]
    return f"{m:02d}-{str(y)[-2:]}"


def expected_contract(root: str, now: datetime | None = None) -> str | None:
    """Front 'MM-YY' for a root: the LATER of calendar and NT-reported.

    NT rolls financials early by volume — follow it. A cached NT month
    older than the calendar front is a stale cache (NT unreachable across
    a roll) — the calendar wins there, so the map can only fail toward
    the newer, still-tradeable contract.
    """
    row = _catalog_row(root)
    if not row:
        return None
    cal = front_contract(root, now)
    r = (root or "").strip().upper()
    seen = front_months.get(r) or front_months.get(row[0]) or (
        front_months.get(row[2]) if row[2] else None)
    if seen and not _MMYY_RE.fullmatch(str(seen)):
        seen = None

    def key(tail: str) -> tuple[int, int]:
        mm, yy = tail.split("-")
        return (int(yy), int(mm))

    cands = [c for c in (cal, seen) if c]
    return max(cands, key=key) if cands else None


def correct_contract_month(instrument: str, now: datetime | None = None
                           ) -> tuple[str, str | None]:
    """('SIL 12-26', 'SIL 09-26') when the month was stale, else (input, None).

    Only 'ROOT MM-YY' instruments with a cataloged root are considered —
    typed or exotic contracts pass through untouched. Rolls only ever move
    FORWARD: a month at or beyond the known front (a deliberate back-month
    trade) is left alone.
    """
    m = _CONTRACT_FORM_RE.match((instrument or "").strip())
    if not m:
        return instrument, None
    root, mm, yy = m.group(1), m.group(2), m.group(3)
    exp = expected_contract(root, now)
    if not exp:
        return instrument, None
    exp_mm, exp_yy = exp.split("-")
    if (int(yy), int(mm)) >= (int(exp_yy), int(exp_mm)):
        return instrument, None
    return f"{root} {exp}", instrument


def load_front_months(cfg: dict):
    """Load the cached NT-reported front months from config."""
    global _front_months_date
    front_months.clear()
    raw = cfg.get("front_months")
    if isinstance(raw, dict):
        for root, tail in raw.items():
            r = str(root).strip().upper()
            t = str(tail).strip()
            if _catalog_row(r) and _MMYY_RE.fullmatch(t):
                front_months[r] = t
    _front_months_date = str(cfg.get("front_months_date") or "")


def _save_front_months():
    cfg = load_config()
    if front_months:
        cfg["front_months"] = dict(front_months)
        cfg["front_months_date"] = _front_months_date
    else:
        cfg.pop("front_months", None)
        cfg.pop("front_months_date", None)
    save_config(cfg)


def refresh_front_months() -> int:
    """Ask the AddOn for NT's current contract per catalog root (blocking).

    Sends every full and micro root in one command; the AddOn resolves
    each through Instrument.GetInstrument, which applies NT's rollover
    schedule. Returns how many roots were accepted. Older AddOn builds
    without the command refuse it — that leaves the calendar fallback in
    charge, logged once.
    """
    global _front_months_date
    roots: list[str] = []
    for row in FUTURES_CATALOG:
        roots.append(row[0])
        if row[2]:
            roots.append(row[2])
    ack = _bridge_roundtrip({"cmd": "front_months", "roots": ",".join(roots)},
                            timeout=6.0)
    if not ack:
        return 0
    if not ack.get("ack"):
        logger.info("FRONT MONTHS  AddOn refused the query — probably an "
                    "older build; calendar fallback stays in charge. "
                    "Recompile the AddOn to enable NT-synced rolls.")
        return 0
    months = ack.get("months")
    if not isinstance(months, dict):
        return 0
    updated = 0
    rolled: list[str] = []
    for root, tail in months.items():
        r = str(root).strip().upper()
        t = str(tail).strip()
        if not (_catalog_row(r) and _MMYY_RE.fullmatch(t)):
            continue
        if front_months.get(r) != t:
            rolled.append(f"{r} {front_months.get(r) or '—'}→{t}")
        front_months[r] = t
        updated += 1
    if updated:
        _front_months_date = datetime.now(ET).strftime("%Y-%m-%d")
        _save_front_months()
        logger.info(f"FRONT MONTHS  {updated} roots synced from NT"
                    + (f"  changed: {', '.join(rolled[:8])}" if rolled else ""))
    return updated


async def _front_months_sync():
    """Background bridge sync, at most one in flight, one attempt per day
    plus one per bridge (re)connect."""
    global _front_months_syncing, _front_months_attempt_date
    if _front_months_syncing:
        return
    _front_months_syncing = True
    _front_months_attempt_date = datetime.now(ET).strftime("%Y-%m-%d")
    try:
        await asyncio.to_thread(refresh_front_months)
    except Exception as exc:
        logger.warning(f"front-month sync failed: {exc}")
    finally:
        _front_months_syncing = False


DEFAULT_ACCOUNT = "Sim101"


def ask_account(cfg: dict) -> str:
    """Get NinjaTrader account name from config or prompt user.

    On first run, queries ATI for accounts or prompts manually. The
    recommended default is Sim101 — if present in the detected list it is
    pre-selected, and if ATI is unreachable pressing ENTER uses Sim101.
    """
    saved = cfg.get("account")
    if saved:
        return saved

    # First run — try to auto-detect accounts from NinjaTrader ATI
    accounts = query_nt_accounts(nt_port)
    if accounts:
        names = [a["name"] for a in accounts]
        default_idx = names.index(DEFAULT_ACCOUNT) + 1 if DEFAULT_ACCOUNT in names else 1
        default_name = accounts[default_idx - 1]["name"]
        print(Fore.CYAN + "\n┌─ NINJATRADER ACCOUNTS (auto-detected) ────────────────┐" + Style.RESET_ALL)
        for i, a in enumerate(accounts, 1):
            star = "★" if i == default_idx else " "
            line = f"{i}. {star} {a['name']}  (${a['cash']:,.2f})"
            print(Fore.CYAN + f"│  {line.ljust(54)}│" + Style.RESET_ALL)
        print(Fore.CYAN + "└───────────────────────────────────────────────────────┘" + Style.RESET_ALL)
        if len(accounts) == 1:
            print(Fore.GREEN + f"  ✔  Auto-selected: {default_name}" + Style.RESET_ALL)
            return default_name
        while True:
            choice = input(
                Fore.WHITE + f"  SELECT # [ENTER = {default_name}] ▸ " + Style.RESET_ALL
            ).strip()
            if not choice:
                return default_name
            if choice.isdigit() and 1 <= int(choice) <= len(accounts):
                return accounts[int(choice) - 1]["name"]
            print(Fore.YELLOW + f"  ⚠  Enter 1-{len(accounts)} or press ENTER for default." + Style.RESET_ALL)

    # ATI not available — manual entry with Sim101 default
    print(Fore.CYAN + "\n┌─ NINJATRADER ACCOUNT ─────────────────────────────────┐" + Style.RESET_ALL)
    print(Fore.CYAN + "│  NinjaTrader ATI unreachable — enter account name.    │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  This replaces the Sim account in incoming signals.   │" + Style.RESET_ALL)
    default_line = f"Press ENTER for default: {DEFAULT_ACCOUNT}"
    print(Fore.CYAN + f"│  {default_line.ljust(54)}│" + Style.RESET_ALL)
    print(Fore.CYAN + "└───────────────────────────────────────────────────────┘" + Style.RESET_ALL)

    if IS_WSL:
        tried = ", ".join(_nt_host_candidates()) or "127.0.0.1"
        print(Fore.YELLOW + f"  💡  WSL: tried {tried} on port {nt_port}." + Style.RESET_ALL)
        print(Fore.YELLOW + "      If NinjaTrader is running, allow inbound TCP " + str(nt_port) + " in" + Style.RESET_ALL)
        print(Fore.YELLOW + "      Windows Firewall for the WSL profile/subnet, then re-run setup." + Style.RESET_ALL)

    acct = input(Fore.WHITE + f"  ACCOUNT [{DEFAULT_ACCOUNT}] ▸ " + Style.RESET_ALL).strip()
    return acct or DEFAULT_ACCOUNT


def ask_token(cfg: dict, force: bool = False) -> str:
    """Get connection token from config or prompt user."""
    saved = cfg.get("token")
    if saved and not force:
        return saved

    if force:
        print(Fore.YELLOW + "\n  ⚠  Authentication failed. Please re-enter token." + Style.RESET_ALL)
    else:
        print(Fore.CYAN + "\n┌─ AUTHENTICATION ─────────────────────────────────────┐" + Style.RESET_ALL)
        print(Fore.CYAN + "│  Enter your connection token.                        │" + Style.RESET_ALL)
        print(Fore.CYAN + "└──────────────────────────────────────────────────────┘" + Style.RESET_ALL)

    while True:
        tk = input(Fore.WHITE + "  TOKEN ▸ " + Style.RESET_ALL).strip()
        if tk:
            return tk
        print(Fore.YELLOW + "  ⚠  Token cannot be empty." + Style.RESET_ALL)


def ask_server(cfg: dict) -> tuple[str, str]:
    """Get WebSocket server URL from config or prompt user.

    Returns (url, name) tuple.
    """
    saved = cfg.get("ws_host")
    if saved:
        # Find matching name in servers list
        for s in cfg.get("servers", []):
            if s.get("url") == saved:
                return saved, s.get("name", "Default")
        return saved, "Default"

    print(Fore.CYAN + "\n┌─ SERVER ─────────────────────────────────────────────┐" + Style.RESET_ALL)
    print(Fore.CYAN + "│  Enter the WebSocket server URL.                     │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  Example: ws://host:8420/ws  or  wss://host:8420/ws  │" + Style.RESET_ALL)
    print(Fore.CYAN + "└──────────────────────────────────────────────────────┘" + Style.RESET_ALL)

    while True:
        url = input(Fore.WHITE + "  URL ▸ " + Style.RESET_ALL).strip()
        if url and (url.startswith("ws://") or url.startswith("wss://")):
            break
        print(Fore.YELLOW + "  ⚠  URL must start with ws:// or wss://" + Style.RESET_ALL)

    name = input(Fore.WHITE + "  NAME (optional) ▸ " + Style.RESET_ALL).strip()
    if not name:
        name = "Default"
    return url, name


# ---------- Cross-platform keyboard helpers ----------
_kb_stop = False  # Set True to unblock get_key threads

if os.name == "nt":  # Windows
    import msvcrt

    def get_key():
        """Non-blocking poll so the thread can exit when _kb_stop is set."""
        while not _kb_stop:
            if msvcrt.kbhit():
                ch = msvcrt.getch()
                if ch in (b"\x00", b"\xe0"):
                    # Special key — read scan code
                    if msvcrt.kbhit():
                        sc = msvcrt.getch()
                        if sc == b"H":
                            return "UP"
                        elif sc == b"P":
                            return "DOWN"
                        continue  # ignore other special keys
                return ch.decode("utf-8", errors="ignore")
            time.sleep(0.05)
        return ""

    def read_line_raw():
        return strip_terminal_input(input().strip())

else:  # POSIX
    import termios
    import tty
    import select

    _saved_termios = None

    def _ensure_raw():
        """Set terminal to raw mode once, saving original settings."""
        global _saved_termios
        fd = sys.stdin.fileno()
        if _saved_termios is None:
            _saved_termios = termios.tcgetattr(fd)
        tty.setraw(fd)

    def _restore_termios():
        """Restore original terminal settings."""
        if _saved_termios is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, _saved_termios)

    def get_key():
        fd = sys.stdin.fileno()
        _ensure_raw()
        try:
            while not _kb_stop:
                ready, _, _ = select.select([fd], [], [], 0.1)
                if ready:
                    ch = os.read(fd, 1).decode("utf-8", errors="ignore")
                    if ch == "\x1b":
                        # Escape sequence — bytes arrive together, no wait needed
                        ready2, _, _ = select.select([fd], [], [], 0.01)
                        if ready2:
                            ch2 = os.read(fd, 1).decode("utf-8", errors="ignore")
                            if ch2 == "[":
                                ready3, _, _ = select.select([fd], [], [], 0.01)
                                if ready3:
                                    ch3 = os.read(fd, 1).decode("utf-8", errors="ignore")
                                    if ch3 == "A":
                                        return "UP"
                                    elif ch3 == "B":
                                        return "DOWN"
                        return ch  # bare Escape
                    return ch
        finally:
            _restore_termios()
        return ""

    def read_line_raw():
        _restore_termios()  # Need cooked mode for readline
        try:
            line = sys.stdin.readline()
        finally:
            pass  # get_key will re-enter raw mode when called
        return strip_terminal_input(line.strip())


# ---------- Terminal helpers ----------
def term_width():
    return max(shutil.get_terminal_size().columns, 60)


def term_height():
    return max(shutil.get_terminal_size().lines, 10)


def clear():
    sys.stdout.write("\033[2J\033[H")
    sys.stdout.flush()


def move_to(row, col=1):
    sys.stdout.write(f"\033[{row};{col}H")
    sys.stdout.flush()


def hide_cursor():
    sys.stdout.write("\033[?25l")
    sys.stdout.flush()


def show_cursor():
    sys.stdout.write("\033[?25h")
    sys.stdout.flush()


# ---------- Pinned controls bar ----------
_controls_pinned = False
_header_lines = 0  # Number of lines the pinned header occupies
_status_bar_row = 0  # Terminal row where the status bar starts
CONTROLS_TEXT = "O=ORDER  P=PAUSE  B=BAL  T=LIMITS  C=CLOSE  R=RECONN  S=SETUP  U=UPDATE  ⇧X=EXIT"


def _build_controls_line():
    """Build the controls bar text with account info on the right, truncated to terminal width."""
    left = f"  {CONTROLS_TEXT}"
    # Build account info
    acct_info = ""
    acct_info_colored = ""
    if active_account:
        # Leader label; copy-trading appends "+N" for the follower count.
        lead = active_account + (f"+{len(follower_accounts)}" if follower_accounts else "")
        start = session_start_balances.get(active_account)
        current = session_current_balances.get(active_account)
        # A quarantined feed (NT outage) freezes `current`; say so instead
        # of letting a frozen number read as live.
        stale = "  ⚠ stale" if active_account in _balance_suspect_since else ""
        stale_colored = (Fore.YELLOW + stale + Fore.CYAN + Style.DIM) if stale else ""
        if start is not None and current is not None:
            pnl = session_pnl(active_account, current)
            pnl_color = Fore.GREEN if pnl >= 0 else Fore.RED
            acct_info = f"{lead}: ${current:,.2f} (${pnl:+,.2f}){stale}"
            acct_info_colored = f"{lead}: ${current:,.2f} (" + pnl_color + f"${pnl:+,.2f}" + Fore.CYAN + Style.DIM + ")" + stale_colored
        elif current is not None:
            acct_info = f"{lead}: ${current:,.2f}{stale}"
            acct_info_colored = acct_info if not stale else f"{lead}: ${current:,.2f}" + stale_colored
        elif start is not None:
            acct_info = f"{lead}: ${start:,.2f}"
            acct_info_colored = acct_info
        else:
            acct_info = lead
            acct_info_colored = acct_info
    if not acct_info:
        acct_info = "NO ACCOUNT SET"
        acct_info_colored = acct_info
    width = term_width()
    # If controls + account info won't fit, truncate controls
    min_gap = 2
    avail_for_left = width - len(acct_info) - min_gap - 2  # 2 for trailing spaces
    if len(left) > avail_for_left > 20:
        left = left[:avail_for_left]
    gap = max(min_gap, width - len(left) - len(acct_info) - 2)
    return f"{Fore.CYAN}{Style.DIM}{left}{' ' * gap}{acct_info_colored}  {Style.RESET_ALL}"


def pin_layout():
    """Pin header at top and controls bar at bottom using scroll regions."""
    global _controls_pinned, _header_lines, _status_bar_row
    rows = term_height()

    # Draw header at the top (rows 1 through _header_lines)
    # Header content: compact banner + header box + blank + status_bar
    width = term_width()
    if pyfiglet:
        # Use compact font for pinned header to save vertical space
        for font in ["small", "standard", "big"]:
            try:
                # width=1000 prevents pyfiglet from wrapping the word onto
                # multiple "lines" when its default 80-col width is exceeded
                art = pyfiglet.figlet_format("VOIDORIGIN", font=font, width=1000)
                if max(len(l) for l in art.splitlines()) <= width:
                    break
            except Exception:
                continue
        else:
            art = "V O I D O R I G I N"
        banner_text = "\n".join(line.center(width) for line in art.rstrip("\n").splitlines())
    else:
        banner_text = "V O I D O R I G I N".center(width)
    header_text = build_header()
    pre_sb = banner_text + "\n" + header_text + "\n"
    _status_bar_row = len(pre_sb.splitlines()) + 1  # row where status bar starts
    sb = status_bar(get_session_status_text())
    header_content = pre_sb + "\n" + sb

    header_parts = header_content.splitlines()
    _header_lines = len(header_parts) + 1  # +1 for blank line after

    # Draw header
    sys.stdout.write("\033[1;1H")  # Move to top
    for i, line in enumerate(header_parts):
        sys.stdout.write(f"\033[{i + 1};1H\033[K{Fore.GREEN}{line}{Style.RESET_ALL}")

    # Set scroll region: after header, before footer
    scroll_top = _header_lines + 1
    scroll_bottom = rows - 1
    sys.stdout.write(f"\033[{scroll_top};{scroll_bottom}r")

    # Draw controls bar on last row
    sys.stdout.write(f"\033[{rows};1H")
    sys.stdout.write(f"\033[K{_build_controls_line()}")

    # Move cursor to start of scroll region
    sys.stdout.write(f"\033[{scroll_top};1H")
    sys.stdout.flush()
    _controls_pinned = True
    _dash_redraw_all()


def unpin_layout():
    """Remove pinned header/footer and restore normal scrolling."""
    global _controls_pinned
    sys.stdout.write("\033[r")
    sys.stdout.flush()
    _controls_pinned = False


def refresh_controls():
    """Redraw the pinned controls bar without disrupting scroll region."""
    if not _controls_pinned:
        return
    rows = term_height()
    # Save cursor, jump outside scroll region to last row, redraw, restore
    sys.stdout.write("\033[s")                          # save cursor
    sys.stdout.write(f"\033[{rows};1H")                 # move to last row
    sys.stdout.write(f"\033[K{_build_controls_line()}")  # clear line + draw
    sys.stdout.write("\033[u")                          # restore cursor
    sys.stdout.flush()


def refresh_header_status():
    """Redraw the status bar in the pinned header without touching scroll content."""
    if not _controls_pinned or _status_bar_row == 0:
        return
    sb_lines = status_bar(get_session_status_text()).splitlines()
    sys.stdout.write("\033[s")  # save cursor
    for i, line in enumerate(sb_lines):
        sys.stdout.write(f"\033[{_status_bar_row + i};1H\033[K{Fore.GREEN}{line}{Style.RESET_ALL}")
    sys.stdout.write("\033[u")  # restore cursor
    sys.stdout.flush()


# ---------- Dashboard layout ----------
# Fixed-row dashboard within the scroll region.  Row offsets are relative
# to scroll_top (= _header_lines + 1).  Content updates in-place via
# cursor positioning — no scrolling.
DASH_ROW_HEARTBEAT = 0       # connection / heartbeat status
DASH_ROW_SEP1 = 1            # ─── separator ───
DASH_SIGNAL_START = 2        # first signal row (newest at top)
DASH_SIGNAL_COUNT = 5        # visible signal slots
DASH_ROW_SEP2 = 7            # ─── separator ───  (SIGNAL_START + COUNT)
DASH_ROW_MOTD = 8            # server MOTD / maintenance notices
DASH_ROW_ALERT = 9           # system alerts / fill confirmations

_signal_buffer: deque[str] = deque(maxlen=DASH_SIGNAL_COUNT)
_motd_text = ""
_heartbeat_text = ""
_server_name = ""
_menu_active = False

# Alert row model: alerts are one-shot EVENTS, not states. Each is stamped
# with the time it happened so it stays truthful after the moment passes;
# ongoing conditions (connected/reconnecting/paused/stopped) belong on the
# heartbeat row and header status bar, which are actively maintained.
ALERT_EVENT = "event"  # default: one-shot occurrences (errors, fills, user actions)
ALERT_CONN = "conn"    # connection lifecycle — cleared as a group on reconnect
ALERT_TTL = 300        # seconds a non-sticky alert lives; swept on server heartbeats
_alert_text = ""
_alert_kind = ""       # kind of the alert currently shown ("" = row empty)
_alert_sticky = False  # sticky alerts (lockouts, setup gaps) never auto-expire
_alert_ts = 0.0        # when the current alert was posted


def _dash_write(row_offset: int, text: str):
    """Write text to a fixed dashboard row (no scroll, no newline)."""
    if _menu_active or not _controls_pinned:
        return
    abs_row = _header_lines + 1 + row_offset
    sys.stdout.write(f"\033[s\033[{abs_row};1H\033[K{text}\033[u")
    sys.stdout.flush()


def _dash_separator(row_offset: int):
    """Draw a dim separator line."""
    width = term_width()
    _dash_write(row_offset,
                Fore.CYAN + Style.DIM + f"  {'─' * (width - 4)}" + Style.RESET_ALL)


def _dash_add_signal(text: str):
    """Add a formatted signal line to the rolling buffer and redraw."""
    _signal_buffer.append(text)
    _web_note("signal", text)
    _redraw_signals()


def _dash_write_many(rows: list[tuple[int, str]]):
    """Several fixed rows in ONE console write: each write+flush is a
    round-trip to the console host, and on Windows that is the slow part
    of redrawing, not the text."""
    if _menu_active or not _controls_pinned or not rows:
        return
    out = ["\033[s"]
    for row_offset, text in rows:
        out.append(f"\033[{_header_lines + 1 + row_offset};1H\033[K{text}")
    out.append("\033[u")
    sys.stdout.write("".join(out))
    sys.stdout.flush()


def _redraw_signals():
    """Redraw signal rows (newest at top)."""
    buf = list(_signal_buffer)
    rows = []
    for i in range(DASH_SIGNAL_COUNT):
        idx = len(buf) - 1 - i
        rows.append((DASH_SIGNAL_START + i, buf[idx] if 0 <= idx < len(buf) else ""))
    _dash_write_many(rows)


def _dash_set_heartbeat(text: str):
    """Update the heartbeat / connection status line."""
    global _heartbeat_text
    _heartbeat_text = text
    _dash_write(DASH_ROW_HEARTBEAT, text)


def _dash_set_motd(text: str):
    """Update the MOTD / server-message line."""
    global _motd_text
    _motd_text = text
    _dash_write(DASH_ROW_MOTD, text)


def _dash_set_alert(text: str, kind: str = ALERT_EVENT, sticky: bool = False,
                    stamp: bool = True):
    """Update the alert / status line.

    Non-empty alerts get a dim [HH:MM:SS] stamp (unless stamp=False for
    animation frames) and expire after ALERT_TTL unless sticky.
    """
    global _alert_text, _alert_kind, _alert_sticky, _alert_ts
    if text and stamp:
        _web_note("alert", text)
        text = f"  {Style.DIM}[{time.strftime('%H:%M:%S')}]{Style.RESET_ALL}" + text
    _alert_text = text
    _alert_kind = kind if text else ""
    _alert_sticky = sticky and bool(text)
    _alert_ts = time.time()
    _dash_write(DASH_ROW_ALERT, text)


def _dash_clear_alert(kind: str | None = None):
    """Clear the alert row — with kind given, only if the current alert is that kind."""
    if kind is not None and _alert_kind != kind:
        return
    _dash_set_alert("")


def _dash_expire_alert():
    """Drop a stale non-sticky alert; called on each server heartbeat."""
    if _alert_text and not _alert_sticky and time.time() - _alert_ts > ALERT_TTL:
        _dash_set_alert("")


def _dash_redraw_all():
    """Redraw entire dashboard (after menu exit or resize) — one write."""
    sep = Fore.CYAN + Style.DIM + f"  {'─' * (term_width() - 4)}" + Style.RESET_ALL
    buf = list(_signal_buffer)
    rows = [(DASH_ROW_HEARTBEAT, _heartbeat_text), (DASH_ROW_SEP1, sep)]
    for i in range(DASH_SIGNAL_COUNT):
        idx = len(buf) - 1 - i
        rows.append((DASH_SIGNAL_START + i, buf[idx] if 0 <= idx < len(buf) else ""))
    rows += [(DASH_ROW_SEP2, sep), (DASH_ROW_MOTD, _motd_text), (DASH_ROW_ALERT, _alert_text)]
    _dash_write_many(rows)


def _dash_enter_menu():
    """Clear dashboard for menu overlay."""
    global _menu_active
    _menu_active = True
    if _controls_pinned:
        rows = term_height()
        scroll_top = _header_lines + 1
        scroll_bottom = rows - 1
        for r in range(scroll_top, scroll_bottom + 1):
            sys.stdout.write(f"\033[{r};1H\033[K")
        move_to(scroll_top)
        sys.stdout.flush()


def _dash_exit_menu():
    """Restore dashboard after menu overlay."""
    global _menu_active
    _menu_active = False
    if _controls_pinned:
        rows = term_height()
        scroll_top = _header_lines + 1
        scroll_bottom = rows - 1
        for r in range(scroll_top, scroll_bottom + 1):
            sys.stdout.write(f"\033[{r};1H\033[K")
        sys.stdout.flush()
    _dash_redraw_all()


# ---------- Dynamic ASCII banner ----------
def build_banner():
    width = term_width()
    if pyfiglet:
        for font in ["block", "banner3-D", "banner3", "doom", "larry3d", "big", "standard", "small"]:
            try:
                art = pyfiglet.figlet_format("VOIDORIGIN", font=font, width=1000)
                if max(len(l) for l in art.splitlines()) <= width:
                    break
            except Exception:
                continue
        else:
            art = pyfiglet.figlet_format("VOIDORIGIN", font="small", width=1000)
    else:
        art = "V O I D O R I G I N"
    return "\n".join(line.center(width) for line in art.splitlines())


# ---------- Box helpers ----------
def hline(width, left="╔", mid="═", right="╗"):
    return f"{left}{mid * (width - 2)}{right}"


def row(text, width, pad="║"):
    inner = width - 2
    return f"{pad}{text[:inner].center(inner)}{pad}"


def build_header():
    width = term_width()
    subtitle = "LINK ESTABLISHED  ·  SIGNAL BUS ACTIVE  ·  NODE AUTHORIZED"

    lines = [
        hline(width, "╔", "═", "╗"),
        row(f"SOCKET TRADER  v{__version__}", width),
        row(subtitle, width),
        hline(width, "╚", "═", "╝"),
    ]
    return "\n".join(lines)


# ---------- ANSI helpers ----------
_ANSI_ESCAPE = re.compile(r'\033\[[0-9;]*m')


def visible_len(s: str) -> int:
    return len(_ANSI_ESCAPE.sub('', s))


def status_bar(text):
    width = term_width()
    inner = width - 2
    dir_indicator = Fore.GREEN + "● TRADE READY" + Fore.CYAN if is_trade_ready() else Fore.RED + "● NOT READY" + Fore.CYAN
    content = f"{text}  ·  {dir_indicator}"
    if micro_mode:
        content += f"  ·  {Fore.LIGHTMAGENTA_EX}◆ MICROS{Fore.CYAN}"
    if profiles_active():
        content += f"  ·  {Fore.LIGHTCYAN_EX}◆ PROFILES{Fore.CYAN}"
    vis = visible_len(content)
    total_pad = max(0, inner - vis)
    left_pad = total_pad // 2
    right_pad = total_pad - left_pad
    return (
        f"{Fore.CYAN}┌{'─'*(width-2)}┐\n"
        f"│{' '*left_pad}{content}{' '*right_pad}{Fore.CYAN}│\n"
        f"└{'─'*(width-2)}┘{Style.RESET_ALL}"
    )


# ---------- Boot / scanline ----------
GLITCH_CHARS = "▓▒░█▄▀■□▪▫◆◇○●"


def glitch_line(text, intensity=0.15):
    return "".join(random.choice(GLITCH_CHARS) if ch.strip() and random.random() < intensity else ch for ch in text)


async def boot_sequence():
    hide_cursor()
    clear()
    # Animated banner
    banner_lines = build_banner().splitlines()
    for line in banner_lines:
        sys.stdout.write(Fore.GREEN + Style.DIM + glitch_line(line, 0.25) + "\n" + Style.RESET_ALL)
        sys.stdout.flush()
        await asyncio.sleep(0.06)
    await asyncio.sleep(0.5)
    # Clear and pin the full layout (header + scroll region + footer)
    clear()
    pin_layout()
    # Reset cursor to column 0 — Windows terminals can drift after centered text
    sys.stdout.write("\r\033[K")
    sys.stdout.flush()
    show_cursor()


# ---------- Animated signal pulse ----------
async def signal_pulse(label="SIGNAL RECEIVED"):
    _dash_set_alert(Fore.GREEN + f"  ● {label}" + Style.RESET_ALL, stamp=False)
    await asyncio.sleep(0.4)
    _dash_set_alert("")


# ---------- Pause indicator ----------
# ---------- Open / close effects ----------
# A second of "digital rain" when the trading window opens and a CRT
# switch-off when it closes. Pure ANSI, one write per frame, nothing
# touched but the screen; skipped when stdout is not a terminal, when the
# config says `"fx": false`, and in the test suite. Glyphs are plain ASCII
# so a console with a raster font never shows boxes.
FX_KEY = "fx"
FX_RAIN_S = 1.1
FX_TV_S = 0.45
_FX_GLYPHS = "01ABCDEFGHJKLMNPQRSTUVWXYZ23456789$#@%&+=*<>/\\|"


def fx_enabled() -> bool:
    try:
        if not sys.stdout.isatty():
            return False
    except (AttributeError, ValueError):
        return False
    return bool(config_get(FX_KEY, True))


def fx_matrix_rain(seconds: float = FX_RAIN_S, fps: int = 24) -> None:
    """Columns of glyphs falling down the whole terminal, bright heads and
    dim tails, thinning out over the last third so the banner can land."""
    if not fx_enabled():
        return
    cols, rows = term_width(), term_height()
    rng = random.Random()
    heads = [rng.randint(-rows, rows) for _ in range(cols)]   # some streams already mid-screen
    speed = [rng.choice((1, 1, 2)) for _ in range(cols)]
    tail = max(4, rows // 3)
    frames = max(1, int(seconds * fps))
    hide_cursor()
    try:
        sys.stdout.write("\033[2J")
        styles = (Style.BRIGHT + Fore.WHITE, Style.BRIGHT + Fore.GREEN, Style.DIM + Fore.GREEN)
        for f in range(frames):
            fade = f / frames
            # cell = (style index, glyph); 0 = blank. Colour codes are
            # emitted only where the style changes along a row, so a frame
            # is a few KB, not a code per cell — the console, not Python,
            # is the slow part on Windows.
            grid = [[None] * cols for _ in range(rows)]
            for c in range(cols):
                h = heads[c]
                for k in range(tail):
                    r = h - k
                    if 0 <= r < rows and rng.random() > fade * 0.9:
                        grid[r][c] = (0 if k == 0 else 1 if k < 3 else 2, rng.choice(_FX_GLYPHS))
                heads[c] = h + speed[c]
                if heads[c] - tail > rows:
                    heads[c] = rng.randint(-rows // 2, 0)
            lines = []
            for row in grid:
                cur = None
                parts = []
                for cell in row:
                    if cell is None:
                        parts.append(" ")
                        continue
                    if cell[0] != cur:
                        parts.append(styles[cell[0]])
                        cur = cell[0]
                    parts.append(cell[1])
                lines.append("".join(parts).rstrip() + Style.RESET_ALL)
            sys.stdout.write("\033[H" + "\n".join(lines))
            sys.stdout.flush()
            time.sleep(1.0 / fps)
    except (OSError, ValueError):
        pass
    finally:
        sys.stdout.write(Style.RESET_ALL + "\033[2J\033[H")
        sys.stdout.flush()
        show_cursor()


def fx_tv_off(seconds: float = FX_TV_S) -> None:
    """The old-television switch-off: the picture collapses to a bright
    horizontal line, the line shrinks to a dot, the dot goes out."""
    if not fx_enabled():
        return
    cols, rows = term_width(), term_height()
    mid = max(1, rows // 2)
    steps_v = max(4, min(14, mid))
    steps_h = max(6, min(18, cols // 6))
    per = seconds / (steps_v + steps_h + 2)
    hide_cursor()
    try:
        # Vertical collapse: black bands close in from top and bottom,
        # the picture squeezed between them, a white edge where they meet.
        for i in range(steps_v + 1):
            top = int(mid * i / steps_v)
            bot = rows - int((rows - mid) * i / steps_v)
            out = []
            for r in range(1, rows + 1):
                if r < top or r > bot:
                    out.append(f"\033[{r};1H\033[K")
                elif r == top or r == bot:
                    out.append(f"\033[{r};1H" + Style.BRIGHT + Fore.WHITE + "─" * cols + Style.RESET_ALL)
            sys.stdout.write("".join(out))
            sys.stdout.flush()
            time.sleep(per)
        # Horizontal collapse of the remaining line to a dot.
        for i in range(steps_h + 1):
            half = int((cols // 2) * (1 - i / steps_h))
            left = max(1, cols // 2 - half)
            line = ("░" * half + "█" * max(1, half // 2)) if half else "•"
            line = line[:cols]
            sys.stdout.write(f"\033[{mid};1H\033[K\033[{mid};{left}H" + Style.BRIGHT + Fore.WHITE
                             + line + Style.RESET_ALL)
            sys.stdout.flush()
            time.sleep(per)
        time.sleep(per * 2)
    except (OSError, ValueError):
        pass
    finally:
        sys.stdout.write(Style.RESET_ALL + "\033[2J\033[H")
        sys.stdout.flush()
        show_cursor()


# ---- Closing with the X (Windows) ----
# Windows hides the console the instant the X is clicked, then gives the
# process a few seconds in a console-control callback before killing it.
# Two things happen in that callback: the orderly part of shutdown that
# the normal exit path does and an X-close used to skip (final P&L save,
# replay-guard mirror, instance lock release), and the switch-off effect —
# handed to a detached helper process with the last known position of our
# own window, because nothing we draw in the hidden console is ever seen.
FX_SNAPSHOT_EVERY_S = 1.5
_fx_frame: tuple[tuple[int, int, int, int], int, int, bytes] | None = None   # (rect, w, h, BGRA); w=h=0, b"" = position only
_fx_frame_lock = threading.Lock()
_fx_ctrl_handler = None            # kept referenced: a collected callback crashes the process
_fx_closed_once = False


def _fx_console_rect() -> tuple[tuple[int, int, int, int], int, int, bytes] | None:
    """Where our console window is right now — and nothing more.

    Until 1.0.0 this took a picture of the window every 1.5 s with
    PrintWindow, which asks the console host (conhost) to render itself
    for us. conhost renders under its console lock — the same lock every
    WriteConsole from the trading loop needs — and on 2026-10-29 21:48:58
    that render never returned: a Remote Desktop connection was switching
    the session's display at that moment, the console host sat inside our
    paint request, and the trading loop froze on its next dashboard write
    for the rest of the night ("this seems to happen when I remote in").
    The effect is cosmetic; the trading loop is not. So this reads the
    window rectangle only (win32k state, no message to conhost, no GDI),
    and the switch-off helper draws its panel at that spot. Returns None
    under Windows Terminal (the process's console window is not the
    visible one) and whenever the window is hidden or minimised."""
    import ctypes
    import ctypes.wintypes as wt
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    k32.GetConsoleWindow.restype = wt.HWND
    u32.IsWindowVisible.argtypes = [wt.HWND]
    u32.IsIconic.argtypes = [wt.HWND]
    u32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
    hwnd = k32.GetConsoleWindow()
    if not hwnd or not u32.IsWindowVisible(hwnd) or u32.IsIconic(hwnd):
        return None
    r = wt.RECT()
    if not u32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    w, h = r.right - r.left, r.bottom - r.top
    if w < 40 or h < 40:
        return None
    return ((r.left, r.top, w, h), 0, 0, b"")


def _fx_snapshot_loop(stop: threading.Event) -> None:
    global _fx_frame
    while not stop.wait(FX_SNAPSHOT_EVERY_S):
        try:
            frame = _fx_console_rect()
        except Exception:
            frame = None
        if frame is not None:
            with _fx_frame_lock:
                _fx_frame = frame


def _fx_spawn_overlay() -> None:
    """Hand the last window snapshot to the detached helper (see the top of
    the file). Without a snapshot the helper draws a dark panel where the
    console was, or screen-centre if even that is unknown."""
    import ctypes
    with _fx_frame_lock:
        frame = _fx_frame
    path = Path(tempfile.gettempdir()) / f"sockettrader_fx_{os.getpid()}.bin"
    if frame is not None and not frame[3]:
        # Position only (the normal case now): the helper draws its panel there.
        (x, y, w, h) = frame[0]
        path = Path("-")
    elif frame is not None:
        (x, y, w, h), fw, fh, px = frame
        try:
            with open(path, "wb") as f:
                f.write(b"STFX" + fw.to_bytes(4, "little", signed=True)
                        + fh.to_bytes(4, "little", signed=True) + px)
        except OSError:
            path = Path("-")
    else:
        path = Path("-")
        try:
            u32 = ctypes.windll.user32
            sw, sh = u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)
        except Exception:
            sw, sh = 1920, 1080
        w, h = int(sw * 0.6), int(sh * 0.6)
        x, y = (sw - w) // 2, (sh - h) // 2
    exe = Path(sys.executable)
    args = ["--fx-overlay", str(path), str(x), str(y), str(w), str(h)]
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    if FROZEN:
        # SocketTrader.exe re-launches itself; it is a console build, so
        # the helper must be told not to open a console of its own.
        cmd = [str(exe)] + args
        flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        pythonw = exe.with_name("pythonw.exe")
        cmd = [str(pythonw if pythonw.exists() else exe), str(Path(__file__).resolve())] + args
        if not pythonw.exists():
            flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(cmd, creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _fx_on_console_close(overlay: bool = True) -> None:
    """The console-control callback's work. Order matters: the record first
    (the helper is cosmetic), each step on its own so one failure cannot
    take the others with it. Must finish well inside Windows' ~5 s grace."""
    global _fx_closed_once
    if _fx_closed_once:
        return
    _fx_closed_once = True
    for step in (lambda: _pnl_save(force=True),
                 lambda: _flush_replay_guard(force=True),
                 config_flush_pending,
                 release_instance_lock,
                 lambda: logger.info("SESSION END  (console window closed)")):
        try:
            step()
        except Exception:
            pass
    try:
        if overlay and fx_enabled():
            _fx_spawn_overlay()
    except Exception:
        pass


APP_USER_MODEL_ID = "VoidOrigin.SocketTrader"   # must match the installer's shortcut stamp
_app_mutex_handle = None                         # held for the process lifetime (see below)


def _hold_app_mutex() -> None:
    """Create the named mutex the Setup.exe installer looks for (its
    AppMutex): while SocketTrader runs, an upgrade asks the operator to
    close it instead of failing half-way on a locked SocketTrader.exe.
    Nothing else reads it; the instance lock is what keeps two
    SocketTraders apart."""
    global _app_mutex_handle
    if not IS_WINDOWS or _app_mutex_handle:
        return
    try:
        import ctypes
        import ctypes.wintypes as wt
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.restype = wt.HANDLE
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
        _app_mutex_handle = k32.CreateMutexW(None, False, APP_USER_MODEL_ID) or None
    except Exception:
        _app_mutex_handle = None


def disable_console_quick_edit() -> None:
    """Windows console QuickEdit: a left-click in the window starts a text
    selection and PAUSES every write to the console until Esc/Enter — and
    this app writes its dashboard many times a second from the trading
    loop, so one stray click froze trading for nine hours (2026-10-29
    21:48:58 → 07:xx) while the web page kept showing cached state. Off
    by default, as in every console trading tool; `"console_quick_edit":
    true` in the config keeps it. Text can still be copied via the window
    menu (Edit → Mark). Windows Terminal selects without pausing anyway."""
    if not IS_WINDOWS or config_get("console_quick_edit", False):
        return
    try:
        import ctypes
        import ctypes.wintypes as wt
        k32 = ctypes.windll.kernel32
        k32.GetStdHandle.restype = wt.HANDLE
        h = k32.GetStdHandle(-10)                  # STD_INPUT_HANDLE
        mode = wt.DWORD()
        if not h or not k32.GetConsoleMode(h, ctypes.byref(mode)):
            return
        ENABLE_QUICK_EDIT_MODE, ENABLE_EXTENDED_FLAGS = 0x0040, 0x0080
        wanted = (mode.value | ENABLE_EXTENDED_FLAGS) & ~ENABLE_QUICK_EDIT_MODE
        if wanted != mode.value and k32.SetConsoleMode(h, wanted):
            logger.info("CONSOLE  QuickEdit mode disabled for this window (a click can no "
                        "longer pause the trading loop)")
    except Exception as exc:
        logger.info(f"CONSOLE  QuickEdit not changed ({exc})")


def apply_windows_app_identity() -> None:
    """Make the console window look like ours on Windows: our title, our
    icon in the title bar and taskbar, and the App ID the installer puts
    on the shortcut — so a direct `py SocketTrader.py` is grouped and
    pinned like the shortcut launch. The console window belongs to the
    console host, not to this process, so the icon is set on that window
    with WM_SETICON. Cosmetic: every failure is ignored."""
    if not IS_WINDOWS:
        return
    try:
        import ctypes
        import ctypes.wintypes as wt
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        except Exception:
            pass
        ctypes.windll.kernel32.SetConsoleTitleW(f"SocketTrader {__version__}")
        ico = SCRIPT_DIR / "images" / "sockettrader.ico"
        k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
        k32.GetConsoleWindow.restype = wt.HWND
        hwnd = k32.GetConsoleWindow()
        if not hwnd or not ico.is_file():
            return
        u32.LoadImageW.restype = wt.HANDLE
        u32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
        u32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        IMAGE_ICON, LR_LOADFROMFILE, WM_SETICON = 1, 0x10, 0x80
        for which, size in ((1, 32), (0, 16)):          # ICON_BIG, ICON_SMALL
            hicon = u32.LoadImageW(None, str(ico), IMAGE_ICON, size, size, LR_LOADFROMFILE)
            if hicon:
                u32.SendMessageW(hwnd, WM_SETICON, which, hicon)
    except Exception:
        pass


# ---------- Updates: "a newer SocketTrader is on GitHub" ----------
# The installed app (SocketTrader.exe from SocketTrader-Setup-<ver>.exe)
# asks GitHub's releases API for the latest release once at start-up and
# every few hours after that, and says so in the alert line and the web
# header when it is newer than this build. Updating is the operator's
# call: U in the terminal or the UPDATE button on the web page downloads
# the installer AND its published SHA-256, refuses the file unless the
# hash matches, then hands over to it — the app stops cleanly (P&L saved,
# lock released), the silent installer replaces the files in place, and
# the new version is started again. A script install (SocketTrader.py)
# gets the notice but is pointed at its checkout instead. "update_check":
# false in the config turns the check off (it is the only outbound
# request the app makes that is not the signal server or NinjaTrader).
UPDATE_REPO = "42U/socket-trader"
UPDATE_API_URL = f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest"
# Asset URLs come from GitHub's JSON; only this repo's release downloads
# (https, github.com) are ever fetched, whatever the document says.
UPDATE_DOWNLOAD_PREFIX = f"https://github.com/{UPDATE_REPO}/releases/download/"
UPDATE_CHECK_DELAY_S = 20.0          # after start-up, once the session is on its feet
UPDATE_CHECK_INTERVAL_S = 6 * 3600
UPDATE_HTTP_TIMEOUT_S = 8.0
UPDATE_MAX_SETUP_BYTES = 400 * 1024 * 1024
_update_info: dict | None = None     # the newer release, once seen (see parse_release)
_update_last_check = 0.0
_update_last_error = ""
_update_in_progress = False


def version_key(text: str) -> tuple:
    """Orderable form of a version string: numeric parts, then a final
    release above a pre-release of the same numbers (1.0.0 > 1.0.0rc2 >
    1.0.0rc1 > 0.23.0). Tolerates a leading 'v' and junk after the numbers."""
    m = re.match(r"^\s*[vV]?(\d+(?:\.\d+)*)(.*)$", text or "")
    if not m:
        return ((), 0, "")
    nums = tuple(int(x) for x in m.group(1).split("."))
    nums = nums + (0,) * (4 - len(nums))
    suffix = m.group(2).strip().lower().lstrip(".-_")
    return (nums, 0 if suffix else 1, suffix)


def is_newer_version(candidate: str, current: str) -> bool:
    return version_key(candidate) > version_key(current)


def parse_release(doc) -> dict | None:
    """The parts of a GitHub release document the updater uses, or None
    when it is not a usable release (draft, no tag)."""
    if not isinstance(doc, dict) or doc.get("draft"):
        return None
    tag = str(doc.get("tag_name") or "").strip()
    version = tag.lstrip("vV")
    if not version or not re.match(r"^\d", version):
        return None
    assets = [a for a in (doc.get("assets") or []) if isinstance(a, dict)]
    setup = next((a for a in assets
                  if re.match(r"^SocketTrader-Setup-[^/\\]+\.exe$", str(a.get("name") or ""))), None)
    sha = None
    if setup:
        sha = next((a for a in assets if a.get("name") == f"{setup.get('name')}.sha256"), None)
    return {
        "version": version,
        "tag": tag,
        "url": str(doc.get("html_url") or f"https://github.com/{UPDATE_REPO}/releases"),
        "prerelease": bool(doc.get("prerelease")),
        "published_at": str(doc.get("published_at") or ""),
        "setup_name": (setup or {}).get("name"),
        "setup_url": (setup or {}).get("browser_download_url"),
        "setup_size": (setup or {}).get("size"),
        "sha_url": (sha or {}).get("browser_download_url"),
    }


def _http_get(url: str, max_bytes: int, accept: str = "*/*") -> bytes:
    import urllib.request
    req = urllib.request.Request(url, headers={
        "User-Agent": f"SocketTrader/{__version__}",
        "Accept": accept,
    })
    with urllib.request.urlopen(req, timeout=UPDATE_HTTP_TIMEOUT_S) as resp:
        out = bytearray()
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            out += chunk
            if len(out) > max_bytes:
                raise OSError(f"{url} is larger than {max_bytes // (1024 * 1024)} MB")
        return bytes(out)


def update_check_enabled() -> bool:
    return bool(config_get("update_check", True))


def check_for_update(force: bool = False) -> dict | None:
    """Ask GitHub for the latest release (blocking; call off the loop).
    Remembers a newer release in _update_info and says so once."""
    global _update_info, _update_last_check, _update_last_error
    if not force and not update_check_enabled():
        return None
    _update_last_check = time.time()
    try:
        doc = json.loads(_http_get(UPDATE_API_URL, 2 * 1024 * 1024,
                                   "application/vnd.github+json").decode("utf-8"))
        rel = parse_release(doc)
    except Exception as exc:               # offline, rate-limited, odd JSON: never a failure of ours
        _update_last_error = f"{type(exc).__name__}: {exc}"
        logger.info(f"UPDATE CHECK  unavailable — {_update_last_error}")
        return None
    _update_last_error = ""
    if not rel:
        return None
    if not is_newer_version(rel["version"], __version__):
        logger.info(f"UPDATE CHECK  this is the latest ({__version__}; GitHub has {rel['version']})")
        return None
    first = not _update_info or _update_info.get("version") != rel["version"]
    _update_info = rel
    if first:
        how = ("press U (or UPDATE on the web page) to install" if FROZEN and IS_WINDOWS
               else "update the checkout and re-run install.bat")
        logger.info(f"UPDATE AVAILABLE  v{rel['version']} ({rel['url']}) — {how}")
        _dash_set_alert(Fore.CYAN + f"  ⬆  SocketTrader v{rel['version']} is available — {how}"
                        + Style.RESET_ALL, sticky=True)
    return rel


async def update_check_task():
    """Start-up check, then every UPDATE_CHECK_INTERVAL_S."""
    await asyncio.sleep(UPDATE_CHECK_DELAY_S)
    while not shutdown.is_set():
        try:
            await asyncio.to_thread(check_for_update)
        except Exception as exc:
            logger.info(f"UPDATE CHECK  error — {exc}")
        try:
            await asyncio.wait_for(shutdown.wait(), timeout=UPDATE_CHECK_INTERVAL_S)
        except asyncio.TimeoutError:
            pass


def _verify_sha256(payload: bytes, sha_text: str, name: str) -> bool:
    """`sha_text` is the published `<hex>  <name>` line (or a bare hex)."""
    import hashlib
    first = (sha_text or "").strip().split()
    if not first:
        return False
    want = first[0].lower()
    if len(first) > 1 and first[1].strip("*") != name:
        return False
    return hashlib.sha256(payload).hexdigest() == want


def download_update(rel: dict) -> tuple[Path | None, str]:
    """Fetch the release's installer into %TEMP%, verified against its
    published SHA-256. Returns (path, "") or (None, reason)."""
    if not rel or not rel.get("setup_url"):
        return None, "that release has no SocketTrader-Setup-*.exe attached"
    if not rel.get("sha_url"):
        return None, "that release has no .sha256 for its installer — not installing an unverified file"
    name = str(rel["setup_name"])
    if not re.match(r"^SocketTrader-Setup-[A-Za-z0-9._-]+\.exe$", name):
        return None, f"unexpected installer name {name!r}"
    for url in (rel["setup_url"], rel["sha_url"]):
        if not str(url).startswith(UPDATE_DOWNLOAD_PREFIX):
            return None, f"refusing to download from {str(url)[:120]!r} — not this repo's GitHub releases"
    try:
        payload = _http_get(str(rel["setup_url"]), UPDATE_MAX_SETUP_BYTES, "application/octet-stream")
        sha_text = _http_get(str(rel["sha_url"]), 4096).decode("utf-8", errors="replace")
    except Exception as exc:
        return None, f"download failed — {type(exc).__name__}: {exc}"
    if not _verify_sha256(payload, sha_text, name):
        return None, "the installer's SHA-256 does not match the published one — NOT installing it"
    dest = Path(tempfile.gettempdir()) / name
    try:
        dest.write_bytes(payload)
    except OSError as exc:
        return None, f"could not write {dest}: {exc}"
    return dest, ""


UPDATE_RESULT_NAME = "SocketTrader-update-result.txt"   # "<exit code> <setup name> <setup log>"
UPDATE_HISTORY_NAME = "SocketTrader-update.log"          # one line per attempt, for the operator
# Inno Setup's exit codes (Setup Exit Codes in its help), in operator terms.
SETUP_EXIT_CODES = {
    1: "Setup failed to initialize — usually its running-app check: another SocketTrader "
       "window was still open (one saying \"already running\" counts)",
    2: "Setup was cancelled before it started installing",
    3: "a fatal error while preparing to install",
    4: "a fatal error while installing (its log says which file)",
    5: "the install was aborted part-way",
    6: "Setup was terminated from outside",
    7: "Setup could not proceed (files still in use — a SocketTrader.exe was still running)",
    8: "Setup could not proceed and Windows needs a restart first",
}


def _update_result_path() -> Path:
    return Path(tempfile.gettempdir()) / UPDATE_RESULT_NAME


def _launch_installer_after_exit(setup: Path) -> str:
    """Hand over to the installer from a cmd.exe window of its own that
    waits for THIS process to be gone first (the installer's AppMutex
    check would otherwise see the app still running), runs Setup silently
    with a log, records the exit code where the next start can read it
    (UPDATE_RESULT_NAME) and starts SocketTrader again — the new one when
    Setup succeeded, the old one when it did not, so the operator is never
    left with nothing running. Returns the script path.

    2026-10-30 15:46: the first version of this ran detached with no
    window and no log. Setup quit without installing and the only trace
    was the script still sitting in %TEMP%; the exit code went to a window
    that did not exist, `timeout` and `pause` cannot work without a
    console, and the old version was not restarted. Hence: a visible
    window, Setup's /LOG, the result file, and a restart either way."""
    exe = Path(sys.executable).resolve()
    temp = Path(tempfile.gettempdir())
    pid = os.getpid()
    script = temp / f"SocketTrader-update-{pid}.cmd"
    setup_log = temp / (setup.stem + ".log")
    result = temp / UPDATE_RESULT_NAME
    history = temp / UPDATE_HISTORY_NAME
    lines = [
        "@echo off",
        "title SocketTrader update",
        "echo Waiting for SocketTrader to close...",
        ":wait",
        # ping is the sleep: `timeout` refuses to run without a console
        # on its stdin, and this window's input is not always one.
        f"tasklist /FI \"PID eq {pid}\" 2>nul | find \"{pid}\" >nul && (ping -n 2 127.0.0.1 >nul & goto wait)",
        "ping -n 3 127.0.0.1 >nul",
        f"echo Installing {setup.name} ...",
        # `call`, so control returns here whatever Setup is (an .exe, or a
        # .cmd stub in the test suite — a batch run without call never comes back).
        f"call \"{setup}\" /SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /LOG=\"{setup_log}\"",
        "set CODE=%errorlevel%",
        # Redirection first: "exit code 0>> file" would read as handle 0.
        f">> \"{history}\" echo %DATE% %TIME%  {setup.name}  exit code %CODE%",
        f"> \"{result}\" echo %CODE% {setup.name} \"{setup_log}\"",
        "if not \"%CODE%\"==\"0\" (",
        "  echo.",
        # Quoted: a ")" or "&" in the path would otherwise end the block.
        f"  echo Setup failed with exit code %CODE%. Its log: \"{setup_log}\"",
        "  echo Starting the installed SocketTrader again...",
        f"  start \"\" \"{exe}\"",
        "  echo Press any key to close this window.",
        "  pause >nul",
        "  exit /b %CODE%",
        ")",
        "echo Setup finished. Starting SocketTrader...",
        f"start \"\" \"{exe}\"",
        # Self-delete without cmd's "The batch file cannot be found." (and
        # its exit code 1): the empty goto ends the batch context first.
        "(goto) 2>nul & del \"%~f0\"",
    ]
    # Bytes, not text mode: text mode on Windows turns \r\n into \r\r\n.
    script.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
    flags = 0
    for name in ("CREATE_NEW_CONSOLE", "CREATE_NEW_PROCESS_GROUP"):
        flags |= getattr(subprocess, name, 0)
    cmd_exe = win_system_exe("cmd.exe") or "cmd.exe"
    subprocess.Popen([cmd_exe, "/c", str(script)], creationflags=flags, close_fds=True,
                     cwd=str(script.parent))
    return str(script)


def report_last_update_attempt() -> str:
    """At start-up: say what the previous U / UPDATE did. The handover
    script leaves UPDATE_RESULT_NAME in %TEMP% ("<exit code> <setup name>
    <setup log>"); it is reported once (logged, and in the alert line when
    it failed) and removed. Returns the line logged, "" when there was
    nothing to report."""
    path = _update_result_path()
    try:
        raw = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    try:
        path.unlink()
    except OSError:
        pass
    parts = raw.split(None, 2)
    if len(parts) < 2 or not parts[0].lstrip("-").isdigit():
        line = f"UPDATE  unreadable result left by the last attempt ({raw[:80]!r}) — ignored"
        logger.warning(line)
        return line
    code = int(parts[0])
    setup_name = parts[1]
    setup_log = parts[2].strip().strip('"') if len(parts) > 2 else ""
    m = re.search(r"SocketTrader-Setup-(.+?)\.exe$", setup_name)
    target = m.group(1) if m else "?"
    where = f" — Setup's log: {setup_log}" if setup_log else ""
    if code == 0 and target == __version__:
        line = f"UPDATE  installed v{target}{where}"
        logger.info(line)
        return line
    if code == 0:
        line = (f"UPDATE  Setup reported success for v{target} but this is v{__version__} — "
                f"run the Setup by hand{where}")
        logger.warning(line)
    else:
        why = SETUP_EXIT_CODES.get(code, "an exit code Setup does not document")
        line = (f"UPDATE  the last attempt to install v{target} FAILED — Setup exit code {code}: "
                f"{why}{where}. This is still v{__version__}; run the Setup by hand or press U again.")
        logger.error(line)
    _dash_set_alert(Fore.RED + f"  ⬆  last update failed (Setup exit code {code}) — see the log"
                    + Style.RESET_ALL, sticky=True)
    return line


def install_update() -> tuple[bool, str]:
    """U / the web UPDATE button: download, verify, hand over, stop.
    Blocking (network); run off the loop. Returns (handed_over, message)."""
    global _update_in_progress
    if not (FROZEN and IS_WINDOWS):
        return False, ("this is a script install — update it from its checkout "
                       "(git pull or a fresh download) and re-run install.bat")
    if _update_in_progress:
        return False, "an update is already in progress"
    rel = _update_info or check_for_update(force=True)
    if rel and not rel.get("setup_url"):
        # The release was seen before its files were attached — publishing
        # creates the release, the build attaches the installer two to
        # three minutes later (2026-10-30 22:14:46: "no Setup attached" on
        # a release that had one by then). Look once more before saying no.
        rel = check_for_update(force=True) or rel
    if not rel:
        return False, (f"no newer release than v{__version__} on GitHub"
                       + (f" (last check: {_update_last_error})" if _update_last_error else ""))
    _update_in_progress = True
    try:
        setup, why = download_update(rel)
        if not setup:
            return False, why
        logger.info(f"UPDATE  verified {setup.name} ({setup.stat().st_size // 1024} KB) — "
                    "stopping for the installer")
        _launch_installer_after_exit(setup)
        _dash_set_alert(Fore.CYAN + f"  ⬆  Installing v{rel['version']} — SocketTrader restarts itself."
                        + Style.RESET_ALL, sticky=True)
        # The orderly exit path: pause_indicator sees the flag, main tears
        # everything down (P&L saved, config flushed, lock released). From
        # the web button the answer must leave before the server stops, so
        # the flag is set a second later on the loop.
        loop = _web_loop
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(loop.call_later, 1.0, shutdown.set)
        else:
            shutdown.set()
        return True, f"installing v{rel['version']} — SocketTrader will restart"
    finally:
        _update_in_progress = False


def update_state() -> dict | None:
    """What the web header shows; None when this is the latest."""
    if not _update_info:
        return None
    return {"version": _update_info["version"], "url": _update_info["url"],
            "installable": bool(FROZEN and IS_WINDOWS and _update_info.get("setup_url")),
            "prerelease": _update_info.get("prerelease", False)}


def _hold_window_open(note: str) -> None:
    """A start-up refusal in the installed app otherwise flashes a console
    for a frame and vanishes (2026-10-29 11:42 and 12:14: two double-clicks
    on the shortcut while SocketTrader was running, and nothing to read).
    When this is its own window, wait for a key; piped or scripted runs
    return at once."""
    try:
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            return
        print(Fore.YELLOW + f"  {note}  Press any key…" + Style.RESET_ALL, flush=True)
        if IS_WINDOWS:
            import msvcrt
            msvcrt.getch()
        else:
            sys.stdin.readline()
    except Exception:
        pass


def install_console_close_handler() -> None:
    """Windows only: react to the console window's X (and logoff/shutdown)."""
    global _fx_ctrl_handler
    if not IS_WINDOWS:
        return
    try:
        import ctypes
        import ctypes.wintypes as wt
        HANDLER = ctypes.WINFUNCTYPE(wt.BOOL, wt.DWORD)

        def handler(event):
            if event in (0, 1):               # Ctrl+C / Ctrl+Break: Python's own handling
                return False
            if event in (2, 5, 6):            # CLOSE, LOGOFF, SHUTDOWN
                # The record is saved on all three; the switch-off overlay
                # only when the operator closed the window — at logoff or
                # shutdown there is no desktop left to draw it on, and a
                # helper process started then only delays the session end.
                _fx_on_console_close(overlay=(event == 2))
                return True
            return False

        _fx_ctrl_handler = HANDLER(handler)
        ctypes.windll.kernel32.SetConsoleCtrlHandler(_fx_ctrl_handler, True)
        if fx_enabled():
            stop = threading.Event()
            threading.Thread(target=_fx_snapshot_loop, args=(stop,), name="fx-snapshot",
                             daemon=True).start()
    except Exception as exc:
        logger.warning(f"console close handler not installed ({exc})")


PAUSE_FRAMES = [
    "⏸  SIGNAL OUTPUT PAUSED    ",
    "⏸  SIGNAL OUTPUT PAUSED  · ",
    "⏸  SIGNAL OUTPUT PAUSED  ··",
    "⏸  SIGNAL OUTPUT PAUSED  ··· ",
]


_loop_last_tick = 0.0          # wall clock of the main loop's last turn (see loop_stalled_seconds)
LOOP_STALL_AFTER_S = 15.0


def loop_stalled_seconds() -> float:
    """How long the trading loop has gone without a turn — 0 while it is
    alive or before it started. Read from the web thread: on 2026-10-29 the
    loop froze at 21:48:58 (a click into the console window: Windows
    QuickEdit pauses every write to it) while the web server thread kept
    answering from cached state, so the dashboard looked healthy for nine
    hours of missed signals. The web header now goes red instead."""
    if not _loop_last_tick:
        return 0.0
    age = time.time() - _loop_last_tick
    return age if age >= LOOP_STALL_AFTER_S else 0.0


async def pause_indicator():
    global _loop_last_tick
    i = 0
    while not shutdown.is_set():
        _loop_last_tick = time.time()
        if paused and not awaiting_user_input:
            # Use MOTD line so it doesn't overwrite alerts
            _dash_set_motd(
                Fore.YELLOW + "  " + PAUSE_FRAMES[i % len(PAUSE_FRAMES)] + Style.RESET_ALL)
            i += 1
            await asyncio.sleep(0.35)
        else:
            if i > 0:
                _dash_set_motd("")  # clear pause text on resume
            i = 0
            await asyncio.sleep(0.1)


# ---------- Directory prompt ----------
async def prompt_directory():
    global output_directory, awaiting_directory_input, awaiting_user_input
    awaiting_directory_input = True
    awaiting_user_input = True
    show_cursor()
    print(Fore.CYAN + "\n┌─ SET OUTPUT DIRECTORY ──────────────────────────┐" + Style.RESET_ALL)
    print(Fore.CYAN + "│  Paste the directory path where files will go.  │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  Press ENTER to keep current.                    │" + Style.RESET_ALL)
    if output_directory:
        print(Fore.CYAN + f"│  Current: {output_directory[:39].ljust(39)}│" + Style.RESET_ALL)
    print(Fore.CYAN + "└─────────────────────────────────────────────────┘" + Style.RESET_ALL)
    sys.stdout.write(Fore.WHITE + "  PATH ▸ " + Style.RESET_ALL)
    sys.stdout.flush()
    raw_path = await asyncio.to_thread(read_line_raw)

    if raw_path == "":
        print(Fore.YELLOW + "  ↩  No change — keeping current directory." + Style.RESET_ALL)
    else:
        path = Path(raw_path.strip('"').strip("'"))
        if path.is_dir():
            output_directory = str(path.resolve())
            print(Fore.GREEN + f"  ✔  Output directory set → {output_directory}" + Style.RESET_ALL)
        else:
            sys.stdout.write(Fore.YELLOW + f"  ⚠  Directory does not exist. Create? [y/N] " + Style.RESET_ALL)
            sys.stdout.flush()
            answer = await asyncio.to_thread(read_line_raw)
            if answer.lower() == "y":
                try:
                    path.mkdir(parents=True, exist_ok=True)
                    output_directory = str(path.resolve())
                    print(Fore.GREEN + f"  ✔  Created & set → {output_directory}" + Style.RESET_ALL)
                except Exception as exc:
                    print(Fore.RED + f"  ✖  Could not create directory: {exc}" + Style.RESET_ALL)
            else:
                print(Fore.YELLOW + "  ↩  Directory unchanged." + Style.RESET_ALL)

    # Save updated directory to config
    if output_directory:
        cfg = load_config()
        cfg["output_directory"] = output_directory
        save_config(cfg)

    awaiting_directory_input = False
    awaiting_user_input = False


# ---------- Copy-trade account selection ----------
def _account_option_line(index: int, account: dict, leader: str | None, followers: list[str],
                         robins: list[str] | None = None) -> str:
    name = account["name"]
    if name == leader:
        marker = " ◀ LEADER"
    elif name in followers:
        marker = " ＋ FOLLOWER"
    elif robins and name in robins:
        marker = " ⟳ ROBIN"
    else:
        marker = ""
    return f"{index}. {name}  (${account['cash']:,.2f}){marker}"


def _account_menu_rows(accounts: list[dict], leader: str | None, followers: list[str],
                       robins: list[str] | None = None) -> tuple[list[str], int]:
    """Return printable account rows and content width for the account picker."""
    rows = [_account_option_line(i, a, leader, followers, robins) for i, a in enumerate(accounts, 1)]
    if not rows:
        return [], 49

    available = max(term_width() - 4, 49)  # left border + two-space indent + right border
    if len(rows) <= 9 or available < 74:
        width = min(max(49, max(len(r) for r in rows)), available)
        return [r[:width] for r in rows], width

    gap = "  "
    col_width = max(34, min(44, (available - len(gap)) // 2))
    split_at = (len(rows) + 1) // 2
    rendered: list[str] = []
    for i in range(split_at):
        left = rows[i][:col_width].ljust(col_width)
        right = rows[i + split_at][:col_width] if i + split_at < len(rows) else ""
        rendered.append(f"{left}{gap}{right[:col_width]}")
    return rendered, (col_width * 2) + len(gap)


def _print_account_menu(accounts: list[dict], leader: str | None, followers: list[str],
                        robins: list[str] | None = None) -> None:
    rows, width = _account_menu_rows(accounts, leader, followers, robins)
    title = "─ ACCOUNTS — LEADER · FOLLOWERS · ROUND-ROBIN "
    top = f"┌{title}{'─' * max(0, width + 2 - len(title))}┐"
    out = [Fore.CYAN + "\n" + top + Style.RESET_ALL]
    if rows:
        for line in rows:
            out.append(Fore.CYAN + f"│  {line[:width].ljust(width)}│" + Style.RESET_ALL)
    else:
        out.append(Fore.CYAN + f"│  {'NinjaTrader ATI unreachable — enter names.'.ljust(width)}│" + Style.RESET_ALL)
    out.append(Fore.CYAN + f"│  {'Leader + followers copy every signal.'.ljust(width)}│" + Style.RESET_ALL)
    out.append(Fore.CYAN + f"│  {'Round-robin: each entry rotates to ONE pool account.'.ljust(width)[:width]}│" + Style.RESET_ALL)
    out.append(Fore.CYAN + f"│  {'Pick with numbers/names, the word all, or ENTER=none.'.ljust(width)[:width]}│" + Style.RESET_ALL)
    out.append(Fore.CYAN + f"└{'─' * (width + 2)}┘" + Style.RESET_ALL)
    sys.stdout.write("\n".join(out) + "\n")      # one console write, not one per account
    sys.stdout.flush()


def _parse_follower_tokens(raw: str, names: list[str], leader: str) -> list[str]:
    """Parse a follower selection string into account names.

    Accepts space/comma-separated 1-based indexes into `names`, the word
    'all' (every account except the leader), or literal account names.
    The leader is always excluded and the result is de-duplicated in the
    order given.
    """
    raw = raw.strip()
    if not raw:
        return []
    if raw.lower() == "all":
        return [n for n in names if n != leader]
    picked: list[str] = []
    seen: set[str] = set()
    for tok in raw.replace(",", " ").split():
        name = None
        if tok.isdigit() and 1 <= int(tok) <= len(names):
            name = names[int(tok) - 1]
        elif tok in names:
            name = tok
        else:
            name = tok  # allow a manually-typed account name not in the ATI list
        if name and name != leader and name not in seen:
            seen.add(name)
            picked.append(name)
    return picked


async def prompt_accounts():
    """Select the LEADER, the FOLLOWERS that copy it, and the ROUND-ROBIN pool.

    Leader + followers fire on every signal (classic copy trading). The
    round-robin pool receives each ENTRY on exactly one member, rotating
    randomly with no repeats until the whole pool has traded a round; exits
    fan to the whole pool. An account is a follower or in the pool — never
    both. ENTER everywhere keeps the classic single-account flow unchanged.
    """
    global active_account, follower_accounts, roundrobin_accounts, awaiting_user_input
    awaiting_user_input = True
    show_cursor()
    accounts = await asyncio.to_thread(_accounts_now, MENU_SNAPSHOT_MAX_AGE)
    names = [a["name"] for a in accounts]

    _print_account_menu(accounts, active_account, follower_accounts, roundrobin_accounts)

    # --- Leader ---
    sys.stdout.write(Fore.WHITE + f"  LEADER [{active_account or 'none'}] ▸ " + Style.RESET_ALL)
    sys.stdout.flush()
    raw = (await asyncio.to_thread(read_line_raw)).strip()
    if raw:
        if raw.isdigit() and names and 1 <= int(raw) <= len(names):
            active_account = names[int(raw) - 1]
        else:
            active_account = raw

    # --- Followers (copy trade) ---
    sys.stdout.write(
        Fore.WHITE + "  FOLLOWERS — copy trade (numbers/names, 'all', ENTER=none) ▸ " + Style.RESET_ALL)
    sys.stdout.flush()
    raw_f = await asyncio.to_thread(read_line_raw)
    follower_accounts = _parse_follower_tokens(raw_f, names, active_account)

    # --- Round-robin pool ---
    sys.stdout.write(
        Fore.WHITE + "  ROUND-ROBIN pool (numbers/names, 'all', ENTER=none) ▸ " + Style.RESET_ALL)
    sys.stdout.flush()
    raw_rr = await asyncio.to_thread(read_line_raw)
    rr_tokens = _parse_follower_tokens(raw_rr, names, active_account)
    overlap = [a for a in rr_tokens if a in follower_accounts]
    roundrobin_accounts = sanitize_roundrobin(rr_tokens, active_account, follower_accounts)
    if overlap and raw_rr.strip().lower() != "all":
        print(Fore.YELLOW + "  ⚠  Copy-trade and round-robin are exclusive — kept as "
              f"followers: {', '.join(overlap)}" + Style.RESET_ALL)
    _rr_reset_rotation()

    cfg = load_config()
    cfg["account"] = active_account
    cfg["follower_accounts"] = follower_accounts
    cfg["roundrobin_accounts"] = roundrobin_accounts
    save_config(cfg)

    if follower_accounts or roundrobin_accounts:
        parts_desc = []
        if follower_accounts:
            parts_desc.append(f"{len(follower_accounts)} copy ({', '.join(follower_accounts)})")
        if roundrobin_accounts:
            parts_desc.append(f"{len(roundrobin_accounts)} round-robin ({', '.join(roundrobin_accounts)})")
        print(Fore.GREEN + f"  ✔  Leader {active_account}  +  {'  ·  '.join(parts_desc)}"
              + Style.RESET_ALL)
    else:
        print(Fore.GREEN + f"  ✔  Single account → {active_account}" + Style.RESET_ALL)
    logger.info(f"ACCOUNTS SET  leader={active_account}  followers={follower_accounts}  "
                f"roundrobin={roundrobin_accounts}")
    print()
    awaiting_user_input = False


# ---------- Port prompt ----------
async def prompt_port():
    global nt_port, awaiting_user_input
    awaiting_user_input = True
    show_cursor()
    print(Fore.CYAN + "\n┌─ NINJATRADER AT INTERFACE PORT ───────────────────┐" + Style.RESET_ALL)
    print(Fore.CYAN + "│  Enter NinjaTrader AT Interface server port.      │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  Press ENTER to keep current.                     │" + Style.RESET_ALL)
    print(Fore.CYAN + f"│  Current: {str(nt_port).ljust(39)}│" + Style.RESET_ALL)
    print(Fore.CYAN + "└───────────────────────────────────────────────────┘" + Style.RESET_ALL)
    sys.stdout.write(Fore.WHITE + "  PORT ▸ " + Style.RESET_ALL)
    sys.stdout.flush()
    raw = await asyncio.to_thread(read_line_raw)

    if raw == "":
        print(Fore.YELLOW + "  ↩  No change — keeping current port." + Style.RESET_ALL)
    else:
        try:
            port = int(raw.strip())
            if 1 <= port <= 65535:
                nt_port = port
                cfg = load_config()
                cfg["nt_port"] = nt_port
                save_config(cfg)
                invalidate_nt_host_cache()
                print(Fore.GREEN + f"  ✔  Port set → {nt_port}" + Style.RESET_ALL)
            else:
                print(Fore.RED + "  ✖  Port must be between 1 and 65535." + Style.RESET_ALL)
        except ValueError:
            print(Fore.RED + "  ✖  Invalid port number." + Style.RESET_ALL)

    print()
    awaiting_user_input = False


# ---------- ATM Strategy prompt ----------
def _strategy_option_line(index: int, name: str, current: str) -> str:
    marker = " ◀" if name == current else ""
    return f"{index}. {name}{marker}"


def _strategy_page_size() -> int:
    reserved = _header_lines + 10 if _controls_pinned else 10
    return max(6, term_height() - reserved)


def _strategy_menu_rows(available: list[str], current: str, page: int = 0) -> tuple[list[str], int, int, int]:
    """Return printable strategy rows, width, current page, and page count."""
    if not available:
        return [], 49, 0, 1

    available_width = max(term_width() - 4, 49)
    max_index_len = len(str(len(available))) + 2  # "83. "
    longest_name = max([len(n) for n in available] + [len(current)])
    min_col_width = max(18, min(34, max_index_len + min(longest_name, 24) + 2))
    columns = max(1, min(4, (available_width + 2) // (min_col_width + 2)))
    col_width = min(34, (available_width - (columns - 1) * 2) // columns)
    page_rows = _strategy_page_size()
    page_size = max(1, page_rows * columns)
    page_count = max(1, (len(available) + page_size - 1) // page_size)
    page = max(0, min(page, page_count - 1))

    start = page * page_size
    items = [
        _strategy_option_line(start + offset + 1, name, current)[:col_width]
        for offset, name in enumerate(available[start:start + page_size])
    ]
    rendered: list[str] = []
    for row_idx in range(page_rows):
        cells = []
        for col_idx in range(columns):
            item_idx = (col_idx * page_rows) + row_idx
            if item_idx < len(items):
                cells.append(items[item_idx].ljust(col_width))
        if cells:
            rendered.append("  ".join(cells).rstrip())
    width = max(49, min(available_width, (col_width * columns) + ((columns - 1) * 2)))
    return rendered, width, page, page_count


def _print_strategy_menu(available: list[str], current: str, follow_mode: bool, page: int = 0) -> tuple[int, int]:
    rows, width, page, page_count = _strategy_menu_rows(available, current, page)
    mode_label = "FOLLOW PUBLISHER" if follow_mode else "LOCKED (override)"
    title = "─ ATM STRATEGY TEMPLATE "
    top = f"┌{title}{'─' * max(0, width + 2 - len(title))}┐"
    print(Fore.CYAN + "\n" + top + Style.RESET_ALL)
    print(Fore.CYAN + f"│  {('Mode: ' + mode_label).ljust(width)}│" + Style.RESET_ALL)
    print(Fore.CYAN + f"│  {('Fallback: ' + current).ljust(width)[:width]}│" + Style.RESET_ALL)
    if available:
        print(Fore.CYAN + f"│  {('Templates: ' + str(len(available)) + ' · Page ' + str(page + 1) + '/' + str(page_count)).ljust(width)}│" + Style.RESET_ALL)
        for line in rows:
            print(Fore.CYAN + f"│  {line[:width].ljust(width)}│" + Style.RESET_ALL)
        hint = "#/name=set · N/P=page · T=mode · ENTER=keep"
        print(Fore.CYAN + f"│  {hint.ljust(width)[:width]}│" + Style.RESET_ALL)
    else:
        print(Fore.CYAN + f"│  {'No templates found in AtmStrategy directory.'.ljust(width)}│" + Style.RESET_ALL)
        print(Fore.CYAN + f"│  {'Type a strategy name manually.'.ljust(width)}│" + Style.RESET_ALL)
        print(Fore.CYAN + f"│  {'T=mode · ENTER=keep'.ljust(width)}│" + Style.RESET_ALL)
    print(Fore.CYAN + f"└{'─' * (width + 2)}┘" + Style.RESET_ALL)
    return page, page_count


async def prompt_strategy():
    global atm_strategy, follow_publisher_strategy, awaiting_user_input
    awaiting_user_input = True
    show_cursor()
    available = list_atm_strategies()

    cfg = load_config()
    page = 0
    while True:
        page, page_count = _print_strategy_menu(available, atm_strategy, follow_publisher_strategy, page)
        sys.stdout.write(Fore.WHITE + "  STRATEGY ▸ " + Style.RESET_ALL)
        sys.stdout.flush()
        raw = await asyncio.to_thread(read_line_raw)
        choice = raw.strip()

        if choice.lower() in {"n", "next"} and page_count > 1:
            page = (page + 1) % page_count
            _dash_enter_menu()
            continue
        if choice.lower() in {"p", "prev", "previous"} and page_count > 1:
            page = (page - 1) % page_count
            _dash_enter_menu()
            continue
        break

    if choice == "":
        print(Fore.YELLOW + "  ↩  No change — keeping current strategy." + Style.RESET_ALL)
    elif choice.lower() == "q":
        print(Fore.YELLOW + "  ↩  Cancelled." + Style.RESET_ALL)
    elif choice.lower() == "t":
        follow_publisher_strategy = not follow_publisher_strategy
        cfg["follow_publisher_strategy"] = follow_publisher_strategy
        save_config(cfg)
        new_label = "FOLLOW PUBLISHER" if follow_publisher_strategy else "LOCKED (override)"
        _dash_set_alert(Fore.GREEN + f"  ✔  Strategy mode → {new_label}  ·  Fallback: {atm_strategy}" + Style.RESET_ALL)
        print(Fore.GREEN + f"  ✔  Mode → {new_label}  ·  Fallback: {atm_strategy}" + Style.RESET_ALL)
        logger.info(f"STRATEGY MODE  follow_publisher={follow_publisher_strategy}  fallback={atm_strategy}")
    elif available and choice.isdigit() and 1 <= int(choice) <= len(available):
        atm_strategy = available[int(choice) - 1]
        cfg["atm_strategy"] = atm_strategy
        save_config(cfg)
        print(Fore.GREEN + f"  ✔  Fallback strategy set → {atm_strategy}" + Style.RESET_ALL)
    else:
        if validate_strategy(choice):
            atm_strategy = choice
            cfg["atm_strategy"] = atm_strategy
            save_config(cfg)
            print(Fore.GREEN + f"  ✔  Fallback strategy set → {atm_strategy}" + Style.RESET_ALL)
        else:
            print(Fore.RED + f"  ✖  '{choice}' not found in templates/AtmStrategy/." + Style.RESET_ALL)
            print(Fore.YELLOW + f"  ↩  Keeping current: {atm_strategy}" + Style.RESET_ALL)

    print()
    awaiting_user_input = False


# ---------- Per-account profiles editor ----------
_PROF_INNER = 56  # inner width of profile editor boxes

_SIZE_LABELS = {"inherit": "inherit global micros toggle",
                "micros": "micros", "full": "full-size"}


def _prof_box(title: str, lines: list[str], footer: list[str] | None = None):
    """Draw a profile-editor box in the house style."""
    top = f"┌─ {title} "
    out = [Fore.CYAN + "\n\r\033[K" + top + "─" * max(0, _PROF_INNER + 3 - len(top)) + "┐" + Style.RESET_ALL]
    for line in lines:
        out.append(Fore.CYAN + f"\r\033[K│  {line[:_PROF_INNER].ljust(_PROF_INNER)}│" + Style.RESET_ALL)
    for line in footer or []:
        out.append(Fore.CYAN + "\r\033[K│  " + Style.DIM
                   + line[:_PROF_INNER].ljust(_PROF_INNER) + Style.NORMAL + "│" + Style.RESET_ALL)
    out.append(Fore.CYAN + "\r\033[K└" + "─" * (_PROF_INNER + 2) + "┘" + Style.RESET_ALL)
    # One write: a box is a dozen lines, a line-at-a-time print is a dozen
    # console round-trips, and on Windows that is what a menu "feels" like.
    sys.stdout.write("\n".join(out) + "\n")
    sys.stdout.flush()


async def _ask_line(prompt: str) -> str:
    sys.stdout.write(Fore.WHITE + f"  {prompt} ▸ " + Style.RESET_ALL)
    sys.stdout.flush()
    return (await asyncio.to_thread(read_line_raw)).strip()


async def _ask_int(prompt: str, current: int, lo: int, hi: int) -> int:
    """Integer prompt with ENTER=keep and range clamping."""
    raw = await _ask_line(f"{prompt} (current: {current})")
    if not raw:
        return current
    try:
        val = int(float(raw))
    except ValueError:
        print(Fore.YELLOW + "  ⚠  Not a number — keeping current." + Style.RESET_ALL)
        return current
    if val < lo or val > hi:
        clamped = max(lo, min(val, hi))
        print(Fore.YELLOW + f"  ⚠  Clamped to {clamped} (allowed {lo}-{hi})." + Style.RESET_ALL)
        return clamped
    return val


async def _edit_rule_scope(rule: dict):
    """Prompt for a scoped rule's symbol / publisher-strategy filters."""
    raw = await _ask_line("SYMBOLS it applies to, e.g. 'NQ ES' (ENTER = any)")
    symbols = [t.upper() for t in raw.replace(",", " ").split() if t.strip()]
    if symbols:
        rule["symbols"] = symbols
    else:
        rule.pop("symbols", None)
    raw = await _ask_line("PUBLISHER STRATEGIES, e.g. 'NQ_Med' (ENTER = any)")
    strategies = [t for t in raw.replace(",", " ").split() if t.strip()]
    if strategies:
        rule["strategies"] = strategies
    else:
        rule.pop("strategies", None)


async def _edit_ai_gate(rule: dict):
    """Configure (or clear) a rule's AI entry gate."""
    current = rule.get("ai")
    cur_label = current["provider"] if current else "off"
    raw = (await _ask_line(
        f"AI PROVIDER [off/anthropic/openai/ollama/custom] (current: {cur_label})")).lower()
    if not raw:
        return
    if raw in ("off", "none", "0"):
        rule["ai"] = None
        print(Fore.GREEN + "  ✔  AI gate off." + Style.RESET_ALL)
        return
    if raw not in AI_PROVIDERS:
        print(Fore.YELLOW + "  ⚠  Unknown provider — unchanged." + Style.RESET_ALL)
        return
    defaults = AI_PROVIDERS[raw]
    base = current if current and current.get("provider") == raw else {}
    model = (await _ask_line(
        f"MODEL (ENTER = {base.get('model') or defaults['model'] or 'required'})")
        or base.get("model") or defaults["model"])
    endpoint = base.get("endpoint") or defaults["endpoint"]
    if raw in ("ollama", "custom"):
        endpoint = (await _ask_line(
            f"ENDPOINT URL (ENTER = {endpoint or 'required'})") or endpoint)
    key_env = base.get("api_key_env") or defaults["key_env"]
    if raw != "ollama":
        key_env = (await _ask_line(
            f"API KEY ENV VAR (ENTER = {key_env or 'none'})") or key_env)
    timeout_ms = await _ask_int("TIMEOUT ms", int(base.get("timeout_ms", 8000)), 1000, 60_000)
    on_error_raw = (await _ask_line(
        f"IF AI UNREACHABLE [skip/allow] (current: {base.get('on_error', 'skip')})")).lower()
    if on_error_raw.startswith("a"):
        on_error = "allow"
    elif on_error_raw.startswith("s"):
        on_error = "skip"
    else:
        on_error = base.get("on_error", "skip")
    instructions = (await _ask_line("EXTRA GUIDANCE for the model (ENTER = keep/none)")
                    or base.get("instructions", ""))
    ai_cfg = _coerce_ai({"provider": raw, "model": model, "endpoint": endpoint,
                         "api_key_env": key_env, "timeout_ms": timeout_ms,
                         "on_error": on_error, "instructions": instructions})
    if not ai_cfg or (raw == "custom" and not ai_cfg["endpoint"]):
        print(Fore.YELLOW + "  ⚠  Incomplete AI config — gate unchanged." + Style.RESET_ALL)
        return
    rule["ai"] = ai_cfg
    if raw == "anthropic" and anthropic is None:
        print(Fore.YELLOW + "  ⚠  anthropic SDK not installed — run: pip install anthropic" + Style.RESET_ALL)
    if ai_cfg["api_key_env"] and not os.environ.get(ai_cfg["api_key_env"]):
        print(Fore.YELLOW + f"  ⚠  ${ai_cfg['api_key_env']} is not set in this environment." + Style.RESET_ALL)
    print(Fore.GREEN + f"  ✔  AI gate → {raw} · {ai_cfg['model'] or 'default model'} · "
          f"on error: {ai_cfg['on_error']}" + Style.RESET_ALL)


async def _edit_rule_menu(rule: dict, title: str, scoped: bool):
    """Edit one rule dict in place. Keys absent from `rule` inherit (from
    the account default, then app defaults) and show without a '*'."""
    field_keys = {1: ("enabled",), 2: ("size",),
                  3: ("qty_mode", "qty_value", "max_contracts"),
                  4: ("direction",), 5: ("delay_ms", "delay_jitter_ms"),
                  6: ("stagger_entries", "stagger_interval_ms"),
                  7: ("atm",), 8: ("ai",), 9: ("reset_verify",)}
    while True:
        eff = {**DEFAULT_RULE, **{k: v for k, v in rule.items() if k in DEFAULT_RULE}}

        def mark(*keys):
            return "*" if any(k in rule for k in keys) else " "

        if eff["delay_ms"] or eff["delay_jitter_ms"]:
            delay_label = f"{eff['delay_ms']}ms" + (
                f" + 0..{eff['delay_jitter_ms']}ms jitter" if eff["delay_jitter_ms"] else "")
        else:
            delay_label = "off"
        stagger_label = ("off" if eff["stagger_entries"] <= 1 else
                         f"{eff['stagger_entries']} tranches × {eff['stagger_interval_ms']}ms")
        qty_label = _qty_label(eff) + (
            f" · cap {eff['max_contracts']}" if eff["max_contracts"] else "")
        ai = eff["ai"]
        ai_label = "off" if not ai else f"{ai['provider']} · {ai['model'] or 'default'}"
        rv_label = {"on": "on — wait for proof flat",
                    "off": "off — blind settle",
                    "inherit": "inherit (global)"}.get(eff["reset_verify"], eff["reset_verify"])
        lines = [
            f"1.{mark('enabled')} Entries       {'on' if eff['enabled'] else 'OFF — exits only'}",
            f"2.{mark('size')} Size          {_SIZE_LABELS[eff['size']]}",
            f"3.{mark('qty_mode', 'qty_value', 'max_contracts')} Contracts     {qty_label}",
            f"4.{mark('direction')} Direction     {'INVERTED' if eff['direction'] == 'invert' else 'normal'}",
            f"5.{mark('delay_ms', 'delay_jitter_ms')} Entry delay   {delay_label}",
            f"6.{mark('stagger_entries', 'stagger_interval_ms')} Stagger       {stagger_label}",
            f"7.{mark('atm')} ATM override  {eff['atm'] or 'inherit'}",
            f"8.{mark('ai')} AI gate       {ai_label}",
            f"9.{mark('reset_verify')} Reset verify  {rv_label}",
        ]
        if scoped:
            scope = (f"{', '.join(rule.get('symbols', [])) or 'any symbol'} · "
                     f"{', '.join(rule.get('strategies', [])) or 'any strategy'}")
            lines.append(f"10. Scope         {scope[:40]}")
        _prof_box(title, lines, [
            "* = set here · number = edit · -number = reset field",
            "Exits are never blocked, delayed, or AI-gated.",
            "ENTER = done",
        ])
        raw = (await _ask_line("FIELD")).lower()
        if raw in ("", "q"):
            return
        reset = raw.startswith("-")
        num = raw.lstrip("-")
        if not num.isdigit():
            continue
        n = int(num)
        if reset:
            for key in field_keys.get(n, ()):
                rule.pop(key, None)
            continue
        if n == 1:
            rule["enabled"] = not eff["enabled"]
            if not rule["enabled"]:
                print(Fore.YELLOW + "  ⚠  New entries blocked for this scope — exits still flow."
                      + Style.RESET_ALL)
        elif n == 2:
            raw_s = (await _ask_line("SIZE [i]nherit / [m]icros / [f]ull")).lower()
            if raw_s.startswith("i"):
                rule["size"] = "inherit"
            elif raw_s.startswith("m"):
                rule["size"] = "micros"
            elif raw_s.startswith("f"):
                rule["size"] = "full"
            elif raw_s:
                print(Fore.YELLOW + "  ⚠  Unknown size — unchanged." + Style.RESET_ALL)
        elif n == 3:
            raw_q = (await _ask_line(
                "CONTRACTS ('copy', fixed count '2', or multiplier 'x0.5')"
            )).lower().replace(" ", "")
            if raw_q == "copy":
                rule["qty_mode"] = "copy"
                rule.pop("qty_value", None)
            elif raw_q and (raw_q.startswith("x") or raw_q.endswith("x")):
                try:
                    mult = float(raw_q.strip("x"))
                    rule["qty_mode"] = "multiple"
                    rule["qty_value"] = max(0.0, min(mult, RULE_CLAMPS["qty_value"][1]))
                except ValueError:
                    print(Fore.YELLOW + "  ⚠  Invalid multiplier — unchanged." + Style.RESET_ALL)
            elif raw_q:
                try:
                    fixed = int(raw_q)
                    rule["qty_mode"] = "fixed"
                    rule["qty_value"] = float(max(0, min(fixed, 1000)))
                except ValueError:
                    print(Fore.YELLOW + "  ⚠  Invalid count — unchanged." + Style.RESET_ALL)
            cap = await _ask_int("MAX CONTRACTS hard cap (0 = none)",
                                 eff["max_contracts"], *RULE_CLAMPS["max_contracts"])
            if cap != eff["max_contracts"] or "max_contracts" in rule:
                rule["max_contracts"] = cap
        elif n == 4:
            rule["direction"] = "invert" if eff["direction"] == "normal" else "normal"
            if rule["direction"] == "invert":
                print(Fore.YELLOW + "  ⚠  INVERTED — BUY↔SELL flipped. Non-market entries are"
                      + Style.RESET_ALL)
                print(Fore.YELLOW + "     skipped and publisher CHANGE orders are dropped."
                      + Style.RESET_ALL)
        elif n == 5:
            rule["delay_ms"] = await _ask_int(
                "DELAY ms before entries (0 = off)", eff["delay_ms"], *RULE_CLAMPS["delay_ms"])
            rule["delay_jitter_ms"] = await _ask_int(
                "RANDOM JITTER ms on top (0 = off)", eff["delay_jitter_ms"],
                *RULE_CLAMPS["delay_jitter_ms"])
        elif n == 6:
            rule["stagger_entries"] = await _ask_int(
                "TRANCHES per entry (1 = off, max 10)", eff["stagger_entries"],
                *RULE_CLAMPS["stagger_entries"])
            if rule["stagger_entries"] > 1:
                rule["stagger_interval_ms"] = await _ask_int(
                    "INTERVAL ms between tranches", eff["stagger_interval_ms"],
                    *RULE_CLAMPS["stagger_interval_ms"])
        elif n == 7:
            available = list_atm_strategies()
            if available:
                shown = ", ".join(available[:8]) + (" …" if len(available) > 8 else "")
                print(Fore.CYAN + f"\r\033[K  Installed: {shown}" + Style.RESET_ALL)
            name = await _ask_line("ATM TEMPLATE (ENTER = inherit session strategy)")
            if not name:
                rule.pop("atm", None)
            else:
                rule["atm"] = sanitize_ati(name)
                if not validate_strategy(rule["atm"]):
                    print(Fore.YELLOW + f"  ⚠  '{rule['atm']}' not in templates/AtmStrategy — "
                          "legs fall back to the session strategy until installed."
                          + Style.RESET_ALL)
        elif n == 8:
            await _edit_ai_gate(rule)
        elif n == 9:
            raw_v = (await _ask_line("RESET VERIFY [i]nherit / [o]n / o[f]f")).lower().strip()
            if raw_v.startswith("i"):
                rule["reset_verify"] = "inherit"
            elif raw_v.startswith("o"):
                rule["reset_verify"] = "on"
            elif raw_v.startswith("f"):
                rule["reset_verify"] = "off"
            elif raw_v:
                print(Fore.YELLOW + "  ⚠  Unknown — unchanged." + Style.RESET_ALL)
        elif n == 10 and scoped:
            await _edit_rule_scope(rule)


async def _edit_scoped_rules(account: str):
    """List / add / edit / delete an account's scoped rules."""
    while True:
        prof = account_profiles.setdefault(account, {})
        rules = prof.setdefault("rules", [])
        lines = []
        inert = False
        for i, r in enumerate(rules, 1):
            scope = (f"{','.join(r.get('symbols', [])) or 'any sym'} · "
                     f"{','.join(r.get('strategies', [])) or 'any strat'}")
            overrides = ", ".join(k for k in r if k in DEFAULT_RULE) or "no overrides"
            mark = ""
            if rule_never_enters(prof, r):
                inert = True
                mark = "  ⚠ never enters"
            lines.append(f"{i}. [{scope[:26]}]  {overrides[:24]}{mark}")
        if not rules:
            lines.append("No scoped rules — the DEFAULT rule covers everything.")
        hints = [
            "First matching rule wins and overrides the default rule.",
            "A = add · number = edit · D number = delete · ENTER = back",
        ]
        if inert:
            hints.insert(0, "⚠ never enters: default is ENTRIES OFF and the rule's Entries is "
                            "INHERIT — set it ON to trade those strategies.")
        _prof_box(f"SCOPED RULES — {account}", lines, hints)
        raw = (await _ask_line("RULES")).lower()
        if raw in ("", "q"):
            if not rules:
                prof.pop("rules", None)
            _save_profiles_tty()
            return
        if raw == "a":
            rule: dict = {}
            await _edit_rule_scope(rule)
            if not rule.get("symbols") and not rule.get("strategies"):
                # ENTER on both scope prompts: that is the DEFAULT rule, and
                # a scoped rule without a scope would apply to every signal.
                print(Fore.YELLOW + "  ⚠  A scoped rule needs symbols or strategies — "
                      "for every signal, edit the DEFAULT rule instead. Nothing added."
                      + Style.RESET_ALL)
                continue
            await _edit_rule_menu(rule, f"NEW RULE — {account}", scoped=True)
            if rule.get("symbols") or rule.get("strategies"):
                rules.append(rule)
                print(Fore.GREEN + "  ✔  Rule added." + Style.RESET_ALL)
                if rule_never_enters(prof, rule):
                    print(Fore.YELLOW + "  ⚠  This rule never enters: the account default is "
                          "ENTRIES OFF and the rule's Entries is INHERIT. Edit it and set "
                          "Entries ON if it should trade." + Style.RESET_ALL)
            else:
                print(Fore.YELLOW + "  ⚠  Rule has no symbols or strategies — not added."
                      + Style.RESET_ALL)
            _save_profiles_tty()
        elif raw.startswith("d") and raw[1:].strip().isdigit():
            idx = int(raw[1:].strip())
            if 1 <= idx <= len(rules):
                rules.pop(idx - 1)
                print(Fore.GREEN + f"  ✔  Rule {idx} deleted." + Style.RESET_ALL)
            _save_profiles_tty()
        elif raw.isdigit() and 1 <= int(raw) <= len(rules):
            rule = rules[int(raw) - 1]
            await _edit_rule_menu(rule, f"RULE {raw} — {account}", scoped=True)
            if not rule.get("symbols") and not rule.get("strategies"):
                rules.remove(rule)
                print(Fore.YELLOW + f"  ⚠  Rule {raw} lost its symbols and strategies — a rule "
                      "with no scope would apply to every signal, so it was deleted. Add it "
                      "again with a scope, or use the DEFAULT rule." + Style.RESET_ALL)
            _save_profiles_tty()


async def _export_profile_prompt(account: str):
    """E on the profile screen: write this profile to a JSON file that I
    imports onto any account — here or on another machine."""
    if not account_profiles.get(account):
        print(Fore.YELLOW + f"  ⚠  {account} has no profile to export — it trades the "
              "plain copy." + Style.RESET_ALL)
        return
    default = profile_export_path(account)
    raw = (await _ask_line(f"FILE (ENTER = {default})")).strip("\"'")
    path = Path(raw).expanduser() if raw else default
    if path.is_dir():
        path = path / default.name
    if path.exists():
        confirm = (await _ask_line(f"{path.name} exists — overwrite? [y/N]")).lower()
        if confirm != "y":
            return
    try:
        write_profile_export(account, path)
    except OSError as exc:
        print(Fore.RED + f"  ✖  Could not write {path}: {exc}" + Style.RESET_ALL)
        return
    print(Fore.GREEN + f"  ✔  Exported {account}'s profile to {path}" + Style.RESET_ALL)
    print(Fore.GREEN + "     I on any account's profile screen imports it — here or on "
          "another machine." + Style.RESET_ALL)
    if profile_ai_gates(account_profiles[account]):
        print(Fore.YELLOW + "  ⚠  The file includes the AI gate (its endpoint and the "
              "key env var's name — never the key itself)." + Style.RESET_ALL)


async def _import_profile_prompt(account: str):
    """I on the profile screen: replace this profile with a copy of another
    account's, or with a file written by E — here or on another machine."""
    sources = [a for a in sorted(account_profiles) if a != account and account_profiles[a]]
    lines = ["Replace this account's profile with a copy of another",
             "account's, or with a file exported earlier (E).", ""]
    for i, name in enumerate(sources, 1):
        lines.append(f"{i}. {name[:13].ljust(13)} {profile_summary(name)[:38]}")
    if not sources:
        lines.append("No other account has a profile to copy.")
    _prof_box(f"IMPORT — {account}", lines, [
        "ACCOUNT number or name, or the path of a .json file",
        "ENTER = back"])
    raw = (await _ask_line("SOURCE")).strip("\"'")
    if not raw:
        return
    if raw.isdigit() and 1 <= int(raw) <= len(sources):
        raw = sources[int(raw) - 1]
    if raw == account:
        print(Fore.YELLOW + "  ⚠  That is this account." + Style.RESET_ALL)
        return
    if raw in sources:
        data, label = export_profile_data(raw), f"{raw}'s profile"
    else:
        path = Path(raw).expanduser()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except OSError as exc:
            print(Fore.RED + f"  ✖  Could not read {path}: {exc}" + Style.RESET_ALL)
            return
        except ValueError as exc:
            print(Fore.RED + f"  ✖  {path.name} is not valid JSON: {exc}" + Style.RESET_ALL)
            return
        label = path.name
    info, err = profile_import_preview(account, data)
    if err:
        print(Fore.YELLOW + f"  ⚠  {err}" + Style.RESET_ALL)
        return
    origin = ""
    if raw not in sources:
        bits = ([f"exported from {info['exported_from']}"] if info.get("exported_from") else [])
        if info.get("exported_at"):
            bits.append(f"on {info['exported_at']}")
        if info.get("app_version"):
            bits.append(f"(v{info['app_version']})")
        origin = " ".join(bits) or "origin unknown"
    print(Fore.CYAN + f"  NOW:  {info['current']}" + Style.RESET_ALL)
    print(Fore.CYAN + f"  FILE: {info['incoming']}" + Style.RESET_ALL)
    if info.get("incoming_strategies"):
        print(Fore.CYAN + f"        strategies: {', '.join(info['incoming_strategies'])}" + Style.RESET_ALL)
    if origin:
        print(Fore.CYAN + f"        {origin}" + Style.RESET_ALL)
    if account_profiles.get(account):
        confirm = (await _ask_line(
            f"Replace {account}'s current profile with {label}? [y/N]")).lower()
        if confirm != "y":
            return
    if raw not in sources and _has_ai_config(data):
        # A gate names an outbound endpoint and the environment variable
        # whose value is sent to it as a bearer token. From a FILE that is
        # an exfiltration recipe unless the operator wanted exactly that,
        # so it is shown and must be accepted; the default drops it.
        prof_raw, _err = parse_profile_import(data, account)
        gates = profile_ai_gates(prof_raw if isinstance(prof_raw, dict) else {})
        for gate in gates:
            print(Fore.YELLOW + f"  ⚠  The file carries an AI gate: {gate.get('provider')} · "
                  f"{gate.get('model') or 'default model'} → "
                  f"{gate.get('endpoint') or 'provider default endpoint'}"
                  + (f" · sends ${gate['api_key_env']}" if gate.get('api_key_env') else "")
                  + Style.RESET_ALL)
        keep = (await _ask_line("Keep the AI gate and send that key there? [y/N]")).lower()
        if keep != "y":
            data = _strip_ai_config(data)
            print(Fore.GREEN + "  ✔  Importing without the AI gate." + Style.RESET_ALL)
    ok, msg = import_profile(account, data, source=label)
    if not ok:
        print(Fore.YELLOW + f"  ⚠  {msg}" + Style.RESET_ALL)
        return
    print(Fore.GREEN + f"  ✔  {msg}" + Style.RESET_ALL)
    for gate in profile_ai_gates(account_profiles[account]):
        where = gate.get("endpoint") or "provider default endpoint"
        key = f" · key from ${gate['api_key_env']}" if gate.get("api_key_env") else ""
        print(Fore.YELLOW + f"  ⚠  AI gate came along: {gate.get('provider')} · "
              f"{gate.get('model') or 'default model'} → {where}{key}" + Style.RESET_ALL)


async def _edit_account_profile(account: str):
    while True:
        prof_now = account_profiles.get(account, {})
        n_rules = len(prof_now.get("rules", []))
        allowed = prof_now.get("symbols_allowed", [])
        sym_label = ", ".join(allowed) if allowed else "all symbols"
        if prof_now.get("prop"):
            fh, fm = prop_flat_time(account)
            ch, cm = prop_cutoff_time(account)
            firm = prof_now.get("prop_firm", "")
            prop_label = (f"ON{f' ({firm})' if firm else ''} — flat {fh:02d}:{fm:02d}"
                          f" · no entries {ch:02d}:{cm:02d} ET")
        else:
            prop_label = "off"
        _prof_box(f"PROFILE — {account}", [
            f"Now: {profile_summary(account)}"[:_PROF_INNER],
            "",
            f"S. Symbols        — trades {sym_label}"[:_PROF_INNER],
            f"P. Prop account   — {prop_label}"[:_PROF_INNER],
            "D. Default rule   — applies to every signal",
            f"R. Scoped rules   — {n_rules} configured (per symbol/strategy)",
            "E. Export         — this profile to a JSON file",
            "I. Import         — another account's profile, or a file",
            "X. Reset          — remove this account's profile",
        ], ["ENTER = back"])
        raw = (await _ask_line("OPTION")).lower()
        if raw in ("", "q"):
            return
        if raw == "p":
            prof = account_profiles.setdefault(account, {})
            if prof.get("prop"):
                for key in ("prop", "prop_firm", "prop_flat_et", "prop_cutoff_et"):
                    prof.pop(key, None)
                if not prof:
                    account_profiles.pop(account, None)
                print(Fore.GREEN + f"  ✔  {account} is no longer a prop account."
                      + Style.RESET_ALL)
            else:
                prof["prop"] = True
                firms = ", ".join(sorted({
                    k for k in PROP_FIRM_PRESETS
                    if k not in ("myfundedfutures", "takeprofittrader", "etf")}))
                raw_f = (await _ask_line(
                    f"FIRM ({firms}; ENTER = generic)")).strip().lower()
                if raw_f:
                    prof["prop_firm"] = raw_f
                    if raw_f not in PROP_FIRM_PRESETS:
                        print(Fore.YELLOW + f"  ⚠  Unknown firm '{raw_f}' — using "
                              "generic 16:57/16:55 ET times. Set them below if "
                              "your firm closes earlier." + Style.RESET_ALL)
                (dh, dm), (dch, dcm) = _prop_preset(account)
                for key, label, dflt in (
                        ("prop_flat_et", "FLAT-BY-CLOSE", f"{dh:02d}:{dm:02d}"),
                        ("prop_cutoff_et", "ENTRY CUTOFF", f"{dch:02d}:{dcm:02d}")):
                    raw_t = await _ask_line(f"{label} ET as HH:MM (ENTER = {dflt})")
                    hm = _parse_prop_hhmm(raw_t)
                    if hm:
                        prof[key] = f"{hm[0]:02d}:{hm[1]:02d}"
                    elif raw_t.strip():
                        print(Fore.YELLOW + f"  ⚠  '{raw_t.strip()}' rejected — "
                              "need 24h ET HH:MM between 12:00 and 17:59 "
                              f"(e.g. 16:55, not 4:55). Using {dflt}."
                              + Style.RESET_ALL)
                fh, fm = prop_flat_time(account)
                print(Fore.GREEN + f"  ✔  {account} marked PROP — one position at "
                      "a time (closes are confirmed before a new entry fires),"
                      + Style.RESET_ALL)
                print(Fore.GREEN + "     opposite entries across accounts are "
                      f"blocked, and it is flattened at {fh:02d}:{fm:02d} ET."
                      + Style.RESET_ALL)
            _save_profiles_tty()
        elif raw == "s":
            raw_s = await _ask_line(
                "ALLOWED SYMBOLS e.g. 'GC' or 'NQ ES' (ENTER = all symbols)")
            prof = account_profiles.setdefault(account, {})
            symbols = []
            for tok in raw_s.replace(",", " ").split():
                name = tok.strip().upper()
                if name and name not in symbols:
                    symbols.append(name)
            if symbols:
                prof["symbols_allowed"] = symbols
                print(Fore.GREEN + f"  ✔  {account} only enters {', '.join(symbols)} "
                      "(micro twins included) — other signals are ignored;" + Style.RESET_ALL)
                print(Fore.GREEN + "     round-robin passes it over without losing its turn."
                      + Style.RESET_ALL)
            else:
                prof.pop("symbols_allowed", None)
                if not prof:
                    account_profiles.pop(account, None)
                print(Fore.GREEN + f"  ✔  {account} trades all symbols." + Style.RESET_ALL)
            _save_profiles_tty()
        elif raw == "d":
            prof = account_profiles.setdefault(account, {})
            rule = prof.setdefault("default", {})
            await _edit_rule_menu(rule, f"DEFAULT RULE — {account}", scoped=False)
            _save_profiles_tty()
        elif raw == "r":
            await _edit_scoped_rules(account)
        elif raw == "e":
            await _export_profile_prompt(account)
        elif raw == "i":
            await _import_profile_prompt(account)
        elif raw == "x":
            confirm = (await _ask_line(f"Remove profile for {account}? [y/N]")).lower()
            if confirm == "y":
                account_profiles.pop(account, None)
                _save_profiles_tty()
                print(Fore.GREEN + f"  ✔  {account} back to defaults." + Style.RESET_ALL)


async def _edit_strategy_symbols():
    """Global strategy → symbol filter editor (applies to every account).

    Picker-driven: strategies are numbered from the installed ATM
    templates and the publisher names seen on the wire (no transcription
    from the log), and symbols are numbered from the futures catalog.
    Filters key on ATM-template identity, so a filter set on
    'GC-MacroZoneB' also catches the wire name 'macro_zone_b'.
    """
    while True:
        choices = strategy_filter_choices()
        lines = []
        if strategy_symbols:
            for name, roots in sorted(strategy_symbols.items()):
                lines.append(f"{name[:24].ljust(24)} → {', '.join(roots)}"[:_PROF_INNER])
        else:
            lines.append("No filters — every strategy trades every symbol.")
        if choices:
            lines.append("")
            lines.append("★ installed ATM template · ≈ seen from the server")
            for i, c in enumerate(choices, 1):
                mark = {"atm": "★", "seen": "≈"}.get(c["kind"], "·")
                cur = strategy_filter_symbols(c["name"])
                tail = f" → {', '.join(cur)}" if cur else ""
                lines.append(f"{str(i).rjust(2)}. {mark} {c['name'][:32]}{tail}"[:_PROF_INNER])
        _prof_box("GLOBAL STRATEGY → SYMBOL FILTERS", lines, [
            "A listed strategy only ENTERS trades on its symbols —",
            "on EVERY account, under its template name OR the wire",
            "name. Exits never filter; a blocked reversal closes.",
            "STRATEGY number (or type a name) · ENTER = back",
        ])
        raw = (await _ask_line("STRATEGY")).strip()
        if not raw:
            return
        if raw.isdigit() and 1 <= int(raw) <= len(choices):
            raw = choices[int(raw) - 1]["name"]
        name = sanitize_ati(raw).lower()
        if not name:
            continue
        # Every key that currently governs this strategy (template-linked
        # spellings included): editing consolidates them under the picked
        # name and removing drops them ALL — leaving one behind would keep
        # gating the strategy after a "filter removed" message.
        matching = [k for k in sorted(strategy_symbols)
                    if k == name or strategy_names_match(k, name)]
        current = ", ".join(strategy_filter_symbols(name) or [])
        cat = [p["root"] for p in instrument_catalog()]
        sym_lines, row = [], []
        for i, root in enumerate(cat, 1):
            row.append(f"{str(i).rjust(2)}.{root.ljust(4)}")
            if len(row) == 6:
                sym_lines.append(" ".join(row))
                row = []
        if row:
            sym_lines.append(" ".join(row))
        _prof_box(f"SYMBOLS — {raw[:40]}", sym_lines, [
            "Numbers and/or roots, e.g. '2 8' or 'NQ GC' — micro",
            "twins included (GC covers MGC).",
            "ENTER = remove the filter" + (f" (now {current})"[:28] if current else ""),
        ])
        raw_s = await _ask_line("SYMBOLS")
        roots: list[str] = []
        bad_nums: list[str] = []
        for tok in raw_s.replace(",", " ").split():
            if tok.isdigit():
                # A number is only ever a menu pick — out of range is a
                # typo, not a symbol root named "99".
                if not 1 <= int(tok) <= len(cat):
                    bad_nums.append(tok)
                    continue
                root = cat[int(tok) - 1]
            else:
                root = sanitize_ati(tok.strip().upper())
            if root and root not in roots:
                roots.append(root)
        if bad_nums:
            print(Fore.YELLOW + f"  ⚠  Ignored out-of-range number(s): "
                  f"{', '.join(bad_nums)} — menu has 1–{len(cat)}." + Style.RESET_ALL)
        if roots:
            for k in matching:
                strategy_symbols.pop(k, None)
            strategy_symbols[name] = roots
            print(Fore.GREEN + f"  ✔  '{raw}' now only enters {', '.join(roots)} "
                  "(micro twins included) on every account." + Style.RESET_ALL)
        elif not raw_s.strip() and matching:
            for k in matching:
                strategy_symbols.pop(k, None)
            print(Fore.GREEN + f"  ✔  '{raw}' filter removed — trades every symbol."
                  + Style.RESET_ALL)
        save_strategy_symbols()


async def prompt_profiles():
    """Per-account trade profiles: size, contracts, direction, delay,
    stagger, ATM override, and AI gating — per account, scoped by symbol
    and/or publisher strategy."""
    global awaiting_user_input
    awaiting_user_input = True
    show_cursor()
    try:
        nt_accounts = await asyncio.to_thread(_accounts_now, MENU_SNAPSHOT_MAX_AGE)
        names: list[str] = []
        for name in target_accounts() + [a["name"] for a in nt_accounts] + sorted(account_profiles):
            if name and name not in names:
                names.append(name)
        if not names:
            print(Fore.YELLOW + "\n  ⚠  No accounts known — set accounts first (S → 3)."
                  + Style.RESET_ALL)
            return
        while True:
            lines = []
            for i, name in enumerate(names, 1):
                if name == active_account:
                    role = "◀ leader"
                elif name in follower_accounts:
                    role = "＋ follower"
                else:
                    role = ""
                lines.append(f"{i}. {name[:13].ljust(13)} {role.ljust(10)} "
                             f"{profile_summary(name)[:29]}")
            n_filters = len(strategy_symbols)
            _prof_box("ACCOUNT PROFILES", lines, [
                "Per-account: symbol filter, micros/full, contracts,",
                "invert, delay, stagger, ATM override, AI gate.",
                f"G = global strategy→symbol filters ({n_filters} set)",
                "ACCOUNT number or name to edit · ENTER = close",
            ])
            raw = await _ask_line("ACCOUNT")
            if not raw:
                break
            if raw.strip().lower() == "g":
                await _edit_strategy_symbols()
                continue
            if raw.isdigit() and 1 <= int(raw) <= len(names):
                acct = names[int(raw) - 1]
            else:
                acct = raw
                if acct not in names:
                    names.append(acct)  # allow pre-configuring an offline account
            await _edit_account_profile(acct)
    finally:
        awaiting_user_input = False
        refresh_header_status()


# ---------- Server selector ----------
MAX_SAVED_SERVERS = 10  # cap saved server list


async def prompt_server():
    """Show saved servers and let user pick one or add a new server."""
    global awaiting_user_input
    awaiting_user_input = True
    show_cursor()

    cfg = load_config()
    servers = cfg.get("servers", [])
    current = cfg.get("ws_host", "")

    print(Fore.CYAN + "\n┌─ SERVER SELECT ───────────────────────────────────┐" + Style.RESET_ALL)
    if servers:
        for i, srv in enumerate(servers, 1):
            marker = " ◀" if srv.get("url") == current else ""
            line = f"{i}. {srv.get('name', 'unnamed')}  {srv.get('url', '')}{marker}"
            print(Fore.CYAN + f"│  {line[:49].ljust(49)}│" + Style.RESET_ALL)
    n = len(servers) + 1
    print(Fore.CYAN + f"│  {n}. + Add new server{' ' * (49 - len(str(n)) - 20)}│" + Style.RESET_ALL)
    if servers:
        d = n + 1
        print(Fore.CYAN + f"│  {d}. - Remove a server{' ' * (49 - len(str(d)) - 21)}│" + Style.RESET_ALL)
    print(Fore.CYAN + "│  Press ENTER to keep current.                     │" + Style.RESET_ALL)
    print(Fore.CYAN + "└───────────────────────────────────────────────────┘" + Style.RESET_ALL)
    sys.stdout.write(Fore.WHITE + "  SERVER ▸ " + Style.RESET_ALL)
    sys.stdout.flush()
    raw = (await asyncio.to_thread(read_line_raw)).strip()

    if raw == "":
        print(Fore.YELLOW + "  ↩  No change." + Style.RESET_ALL)
    elif raw.isdigit():
        choice = int(raw)
        if 1 <= choice <= len(servers):
            # Select existing server
            srv = servers[choice - 1]
            if srv["url"] != current:
                cfg["ws_host"] = srv["url"]
                save_config(cfg)
                print(Fore.GREEN + f"  ✔  Server → {srv['name']} ({srv['url']})" + Style.RESET_ALL)
                print(Fore.YELLOW + "  🔄  Reconnecting..." + Style.RESET_ALL)
                reconnect_event.set()
            else:
                print(Fore.YELLOW + "  ↩  Already connected to this server." + Style.RESET_ALL)
        elif choice == n:
            # Add new server
            sys.stdout.write(Fore.WHITE + "  NAME ▸ " + Style.RESET_ALL)
            sys.stdout.flush()
            name = (await asyncio.to_thread(read_line_raw)).strip()
            if not name:
                print(Fore.YELLOW + "  ↩  Cancelled." + Style.RESET_ALL)
            else:
                sys.stdout.write(Fore.WHITE + "  URL ▸ " + Style.RESET_ALL)
                sys.stdout.flush()
                url = (await asyncio.to_thread(read_line_raw)).strip()
                if url and (url.startswith("ws://") or url.startswith("wss://")):
                    if len(servers) >= MAX_SAVED_SERVERS:
                        print(Fore.RED + f"  ✖  Max {MAX_SAVED_SERVERS} servers. Remove one first." + Style.RESET_ALL)
                    else:
                        servers.append({"name": name, "url": url})
                        cfg["servers"] = servers
                        cfg["ws_host"] = url
                        save_config(cfg)
                        print(Fore.GREEN + f"  ✔  Added & selected → {name} ({url})" + Style.RESET_ALL)
                        print(Fore.YELLOW + "  🔄  Reconnecting..." + Style.RESET_ALL)
                        reconnect_event.set()
                else:
                    print(Fore.RED + "  ✖  URL must start with ws:// or wss://" + Style.RESET_ALL)
        elif servers and choice == n + 1:
            # Remove a server
            sys.stdout.write(Fore.WHITE + "  REMOVE # ▸ " + Style.RESET_ALL)
            sys.stdout.flush()
            rm_raw = (await asyncio.to_thread(read_line_raw)).strip()
            if rm_raw.isdigit() and 1 <= int(rm_raw) <= len(servers):
                removed = servers.pop(int(rm_raw) - 1)
                cfg["servers"] = servers
                save_config(cfg)
                print(Fore.GREEN + f"  ✔  Removed → {removed['name']}" + Style.RESET_ALL)
            else:
                print(Fore.YELLOW + "  ↩  Cancelled." + Style.RESET_ALL)

    print()
    awaiting_user_input = False


# ---------- Token prompt (runtime) ----------
async def prompt_token():
    """Prompt user to update their connection token."""
    global awaiting_user_input
    awaiting_user_input = True
    show_cursor()

    cfg = load_config()
    current = cfg.get("token", "")
    masked = "*" * len(current) if current else "not set"

    print(Fore.CYAN + "\n┌─ CONNECTION TOKEN ────────────────────────────────┐" + Style.RESET_ALL)
    print(Fore.CYAN + f"│  Current: {masked[:39].ljust(39)}│" + Style.RESET_ALL)
    print(Fore.CYAN + "│  Press ENTER to keep current.                     │" + Style.RESET_ALL)
    print(Fore.CYAN + "└───────────────────────────────────────────────────┘" + Style.RESET_ALL)
    sys.stdout.write(Fore.WHITE + "  TOKEN ▸ " + Style.RESET_ALL)
    sys.stdout.flush()
    raw = (await asyncio.to_thread(read_line_raw)).strip()

    if raw == "":
        print(Fore.YELLOW + "  ↩  No change." + Style.RESET_ALL)
    else:
        cfg["token"] = raw
        save_config(cfg)
        print(Fore.GREEN + "  ✔  Token updated." + Style.RESET_ALL)
        print(Fore.YELLOW + "  🔄  Reconnecting..." + Style.RESET_ALL)
        reconnect_event.set()

    print()
    awaiting_user_input = False


# ---------- Setup submenu ----------
# ---------- Live-monitor prompt (optional NinjaScript AddOn) ----------
def _live_bridge_status(timeout: float = 1.0) -> tuple[str, str]:
    """Return (label, color) summarising the current live-monitor state.

    The default timeout is short because the AddOn broadcasts a snapshot
    immediately on accept; anything slower than ~1s means it's not there.
    Callers that want a more patient probe (explicit Test Connection) can
    pass a longer timeout.
    """
    if not live_bridge_enabled:
        return ("disabled", "WHITE")
    host = _nt_host(nt_port)
    reachable = probe_live_bridge(host, live_bridge_port, timeout=timeout)
    return ("enabled · active", "GREEN") if reachable else ("enabled · NOT REACHABLE", "YELLOW")


def _print_addon_install_steps():
    print(Fore.CYAN + "\n┌─ INSTALL SOCKETTRADER ADDON ───────────────────────┐" + Style.RESET_ALL)
    print(Fore.CYAN + "│  The AddOn publishes live account P&L from inside  │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  NinjaTrader so stops/targets fire DURING a trade. │" + Style.RESET_ALL)
    print(Fore.CYAN + "│                                                    │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  1. Enable (option 1). Socket Trader copies the    │" + Style.RESET_ALL)
    print(Fore.CYAN + "│     .cs into NinjaTrader\\bin\\Custom\\AddOns\\ for    │" + Style.RESET_ALL)
    print(Fore.CYAN + "│     you (if NT folder is accessible locally).      │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  2. In NinjaTrader:                                │" + Style.RESET_ALL)
    print(Fore.CYAN + "│     Control Center → New → NinjaScript Editor.     │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  3. Press F5 to compile. (No restart needed —      │" + Style.RESET_ALL)
    print(Fore.CYAN + "│     AddOn hot-loads on successful compile.)        │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  4. Output tab should print:                       │" + Style.RESET_ALL)
    print(Fore.CYAN + "│     'SocketTraderBridge listening on 0.0.0.0:XXX'  │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  5. Test from the menu (option 3).                 │" + Style.RESET_ALL)
    print(Fore.CYAN + "│                                                    │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  Manual install: copy addon/SocketTraderBridge.cs  │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  into Documents\\NinjaTrader 8\\bin\\Custom\\AddOns\\.  │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  Remote NT? Set its LAN IP via option 5.           │" + Style.RESET_ALL)
    print(Fore.CYAN + "│                                                    │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  Full docs: addon/README.md                        │" + Style.RESET_ALL)
    print(Fore.CYAN + "└────────────────────────────────────────────────────┘" + Style.RESET_ALL)


async def prompt_live_bridge():
    """Setup submenu for the optional live-monitoring NinjaScript AddOn."""
    global live_bridge_enabled, live_bridge_port, nt_host_override, awaiting_user_input
    awaiting_user_input = True
    show_cursor()

    label, color = await asyncio.to_thread(_live_bridge_status)
    state_color = _STATE_COLORS.get(color, Fore.WHITE)
    host_display = nt_host_override or f"auto ({_nt_host(nt_port)})"

    print(Fore.CYAN + "\n┌─ LIVE TRADE MONITOR (optional AddOn) ──────────────┐" + Style.RESET_ALL)
    status_line = f"Status: {label}"
    print(Fore.CYAN + "│  " + state_color + status_line.ljust(50) + Fore.CYAN + "│" + Style.RESET_ALL)
    host_line = f"NT host: {host_display}"
    print(Fore.CYAN + f"│  {host_line[:50].ljust(50)}│" + Style.RESET_ALL)
    port_line = f"Port:    {live_bridge_port}"
    print(Fore.CYAN + f"│  {port_line[:50].ljust(50)}│" + Style.RESET_ALL)
    print(Fore.CYAN + "│                                                    │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  With the AddOn: session stops/targets fire DURING │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  an open trade. Without it: only after trade close.│" + Style.RESET_ALL)
    print(Fore.CYAN + "│                                                    │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  1. Toggle enabled / disabled                      │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  2. Show install steps                             │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  3. Test connection now                            │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  4. Change port                                    │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  5. Change NT host (for remote NT on LAN)          │" + Style.RESET_ALL)
    print(Fore.CYAN + "│  ESC to close                                      │" + Style.RESET_ALL)
    print(Fore.CYAN + "└────────────────────────────────────────────────────┘" + Style.RESET_ALL)

    if live_bridge_enabled and color != "GREEN":
        print(Fore.YELLOW + Style.BRIGHT +
              f"  ⚠  Live monitor is enabled but unreachable at " +
              f"{_nt_host(nt_port)}:{live_bridge_port}." + Style.RESET_ALL)
        print(Fore.YELLOW +
              "     The AddOn isn't compiled or NinjaTrader is down. "
              "Press 2 for steps." + Style.RESET_ALL)

    sys.stdout.write(Fore.WHITE + "  LIVE ▸ " + Style.RESET_ALL)
    sys.stdout.flush()
    key = await asyncio.to_thread(get_key)
    hide_cursor()

    cfg = load_config()
    host = _nt_host(nt_port)
    # Results go through _dash_set_alert because _dash_exit_menu() wipes
    # everything the submenu printed the moment control returns to the
    # outer setup_menu. The alert row is the only output that survives.
    if key == "1":
        live_bridge_enabled = not live_bridge_enabled
        cfg["live_bridge_enabled"] = live_bridge_enabled
        save_config(cfg)
        if live_bridge_enabled:
            # Auto-install SocketTraderBridge.cs into NT's AddOns folder
            # when we know where NT lives (output_directory's parent). This
            # only works when NT runs on the same box as SocketTrader or
            # the folder is mounted — remote NT installs still need manual
            # drop + F5.
            install_note = ""
            if output_directory and Path(output_directory).is_dir():
                nt_base = Path(output_directory).parent
                inst_ok, inst_msg = await asyncio.to_thread(
                    install_live_bridge_addon, nt_base)
                if inst_ok and "copied" in inst_msg.lower():
                    install_note = " · .cs copied to AddOns (F5 to compile)"
                elif not inst_ok:
                    install_note = f" · auto-install skipped: {inst_msg}"
            ok = await asyncio.to_thread(
                probe_live_bridge, host, live_bridge_port)
            if ok:
                _dash_set_alert(
                    Fore.GREEN +
                    f"  ✔  Live monitor enabled · AddOn active on "
                    f"{host}:{live_bridge_port}.{install_note}" +
                    Style.RESET_ALL)
            else:
                _dash_set_alert(
                    Fore.YELLOW +
                    f"  ⚠  Live monitor enabled.{install_note or ''}  "
                    f"Once compiled in NT (F5), S → 7 → 3 to test." +
                    Style.RESET_ALL)
        else:
            _dash_set_alert(
                Fore.CYAN + "  ✔  Live monitor disabled." + Style.RESET_ALL)
    elif key == "2":
        _print_addon_install_steps()
        sys.stdout.write(Fore.WHITE +
                         "\n  Press ENTER to return... " + Style.RESET_ALL)
        sys.stdout.flush()
        show_cursor()
        await asyncio.to_thread(read_line_raw)
        hide_cursor()
    elif key == "3":
        sys.stdout.write(Fore.WHITE +
                         "  Testing connection..." + Style.RESET_ALL)
        sys.stdout.flush()
        ok, reason = await asyncio.to_thread(
            _probe_live_bridge_detail, host, live_bridge_port, 2.5)
        if ok:
            _dash_set_alert(
                Fore.GREEN +
                f"  ✔  AddOn reachable · streaming live P&L from "
                f"{host}:{live_bridge_port}." + Style.RESET_ALL)
        else:
            _dash_set_alert(
                Fore.YELLOW +
                f"  ✖  {host}:{live_bridge_port}  →  {reason}" +
                Style.RESET_ALL)
    elif key == "4":
        show_cursor()
        sys.stdout.write(Fore.WHITE +
                         f"  NEW PORT [{live_bridge_port}] ▸ " + Style.RESET_ALL)
        sys.stdout.flush()
        raw = await asyncio.to_thread(read_line_raw)
        hide_cursor()
        if raw:
            try:
                p = int(raw.strip())
                if 1 <= p <= 65535:
                    live_bridge_port = p
                    cfg["live_bridge_port"] = p
                    save_config(cfg)
                    wrote = write_bridge_port(p)
                    write_bridge_bind()
                    _dash_set_alert(
                        Fore.GREEN +
                        f"  ✔  Live monitor port set → {p}."
                        + (f"  {BRIDGE_PORT_FILE} updated — recompile the AddOn (F5) or "
                           "restart NinjaTrader so it listens there." if wrote else "")
                        + Style.RESET_ALL)
                else:
                    _dash_set_alert(
                        Fore.RED + "  ✖  Port must be 1–65535." + Style.RESET_ALL)
            except ValueError:
                _dash_set_alert(
                    Fore.RED + "  ✖  Invalid port." + Style.RESET_ALL)
    elif key == "5":
        show_cursor()
        current = nt_host_override or "(auto)"
        sys.stdout.write(Fore.WHITE +
                         f"  NT HOST [{current}]  "
                         f"(IP or hostname, blank = auto) ▸ " + Style.RESET_ALL)
        sys.stdout.flush()
        raw = await asyncio.to_thread(read_line_raw)
        hide_cursor()
        raw = (raw or "").strip()
        # Clear the per-port probe cache so the new host gets re-tested.
        invalidate_nt_host_cache()
        if not raw:
            # Blank input = clear override, revert to auto-detect.
            nt_host_override = ""
            if cfg.get("nt_host_os") in (None, "", _platform_tag()):
                # Ours (or pre-tag): clear it. Set by the other OS: it is
                # already ignored here, and still theirs over there.
                cfg["nt_host"] = ""
                cfg.pop("nt_host_os", None)
            save_config(cfg)
            _dash_set_alert(
                Fore.CYAN + "  ✔  NT host reverted to auto-detect." +
                Style.RESET_ALL)
        else:
            nt_host_override = raw
            cfg["nt_host"] = raw
            cfg["nt_host_os"] = _platform_tag()   # only meaningful on this OS
            save_config(cfg)
            # Probe the new host on the live bridge port right away so the
            # alert tells the user whether it actually reaches NT.
            ok = await asyncio.to_thread(
                probe_live_bridge, raw, live_bridge_port, 2.5)
            if ok:
                _dash_set_alert(
                    Fore.GREEN +
                    f"  ✔  NT host set → {raw} · AddOn reachable on "
                    f"port {live_bridge_port}." + Style.RESET_ALL)
            else:
                _dash_set_alert(
                    Fore.YELLOW +
                    f"  ⚠  NT host set → {raw} but AddOn not responding "
                    f"on port {live_bridge_port}.  NT running? "
                    "Firewall open for the WSL/LAN subnet?" + Style.RESET_ALL)

    awaiting_user_input = False


async def setup_menu():
    """Show the setup submenu for config changes."""
    global awaiting_user_input
    _dash_enter_menu()
    awaiting_user_input = True
    show_cursor()
    cfg = load_config()
    current_server = cfg.get("ws_host", "not set")
    masked_token = "*" * min(len(cfg.get("token", "")), 33) or "not set"
    # Probe off-loop — a blocking probe here stalls the asyncio event loop
    # long enough for the WebSocket server to time out the connection.
    live_label, live_color = await asyncio.to_thread(_live_bridge_status)
    live_color_code = _STATE_COLORS.get(live_color, "")
    print(Fore.CYAN + "\n┌─ SETUP ──────────────────────────────────────────┐" + Style.RESET_ALL)
    print(Fore.CYAN + f"│  1. Server    ({current_server[:33]})" .ljust(53) + "│" + Style.RESET_ALL)
    print(Fore.CYAN + f"│  2. Token     ({masked_token[:33]})" .ljust(53) + "│" + Style.RESET_ALL)
    acct_label = active_account or "not set"
    if follower_accounts or roundrobin_accounts:
        acct_label = active_account or "?"
        if follower_accounts:
            acct_label += f" +{len(follower_accounts)} copy"
        if roundrobin_accounts:
            acct_label += f" +{len(roundrobin_accounts)} rr"
    print(Fore.CYAN + f"│  3. Accounts  ({acct_label[:33]})" .ljust(53) + "│" + Style.RESET_ALL)
    mode_tag = "FOLLOW" if follow_publisher_strategy else "LOCKED"
    strat_label = f"{atm_strategy} · {mode_tag}"
    print(Fore.CYAN + f"│  4. Strategy  ({strat_label[:33]})" .ljust(53) + "│" + Style.RESET_ALL)
    print(Fore.CYAN + f"│  5. Directory ({(output_directory or 'not set')[:33]})" .ljust(53) + "│" + Style.RESET_ALL)
    print(Fore.CYAN + f"│  6. ATI Port  ({nt_port})" .ljust(53) + "│" + Style.RESET_ALL)
    micro_label = "ON — NQ→MNQ, ES→MES, …" if micro_mode else "OFF"
    print(Fore.CYAN + f"│  7. Micros    ({micro_label[:33]})" .ljust(53) + "│" + Style.RESET_ALL)
    n_profiles = len(account_profiles)
    prof_label = f"{n_profiles} account{'s' if n_profiles != 1 else ''} customized" if n_profiles else "none"
    print(Fore.CYAN + f"│  8. Profiles  ({prof_label[:33]})" .ljust(53) + "│" + Style.RESET_ALL)
    # Live monitor row with inline color on the status label. Slot 9 —
    # 7 and 8 were already taken by micros and profiles on main.
    live_row_plain = f"│  9. Live Mon. ({live_label[:33]})"
    live_pad = " " * max(0, 53 - len(live_row_plain))
    live_row = (
        Fore.CYAN + "│  9. Live Mon. (" +
        live_color_code + live_label[:33] + Fore.CYAN +
        ")" + live_pad + "│"
    )
    print(live_row + Style.RESET_ALL)
    print(Fore.CYAN + "│  ESC to close                                    │" + Style.RESET_ALL)
    print(Fore.CYAN + "└──────────────────────────────────────────────────┘" + Style.RESET_ALL)

    # Inline warning if enabled-but-not-active
    if live_bridge_enabled and live_color != "GREEN":
        print(Fore.YELLOW +
              "  ⚠  Live monitor enabled but AddOn not reachable "
              "(option 9 for steps)." + Style.RESET_ALL)

    sys.stdout.write(Fore.WHITE + "  SETUP ▸ " + Style.RESET_ALL)
    sys.stdout.flush()
    key = await asyncio.to_thread(get_key)
    hide_cursor()
    awaiting_user_input = False

    if key == "1":
        await prompt_server()
    elif key == "2":
        await prompt_token()
    elif key == "3":
        await prompt_accounts()
    elif key == "4":
        await prompt_strategy()
    elif key == "5":
        await prompt_directory()
    elif key == "6":
        await prompt_port()
    elif key == "7":
        if toggle_micro_mode():
            _dash_set_alert(Fore.GREEN + "  ✔  MICRO MODE ON — signals convert to micros (NQ→MNQ). "
                            "Toggle while flat." + Style.RESET_ALL)
        else:
            _dash_set_alert(Fore.YELLOW + "  ✔  MICRO MODE OFF — instruments sent as-is." + Style.RESET_ALL)
        refresh_header_status()
    elif key == "8":
        await prompt_profiles()
    elif key == "9":
        await prompt_live_bridge()
    _dash_exit_menu()


# ---------- Balances display ----------
async def show_balances():
    """Display all NinjaTrader account balances with session P&L."""
    accounts = await asyncio.to_thread(_accounts_now, MENU_SNAPSHOT_MAX_AGE)
    if not accounts:
        _dash_set_alert(Fore.YELLOW + "  ⚠  Could not reach NinjaTrader ATI." + Style.RESET_ALL)
        return

    _dash_enter_menu()
    # Find longest account name for formatting
    max_name = max(len(a["name"]) for a in accounts)
    box_inner = max(max_name + 35, 50)

    print(Fore.CYAN + f"  ╭─ BALANCES {'─' * (box_inner - 9)}╮" + Style.RESET_ALL)
    for a in accounts:
        name = a["name"]
        cash = _held_balance(name, a["cash"])  # outage zeros → last known
        if cash is None:
            continue
        if name == active_account:
            marker = " ◀"
        elif name in follower_accounts:
            marker = " ＋"
        elif name in roundrobin_accounts:
            marker = " ⟳"
        else:
            marker = ""
        start = session_start_balances.get(name)
        if start is not None:
            pnl = session_pnl(name, cash)
            pnl_color = Fore.GREEN if pnl >= 0 else Fore.RED
            line = f"{name.ljust(max_name)}  ${cash:>12,.2f}  "
            pnl_str = f"P&L: ${pnl:+,.2f}{marker}"
            # Print with color for P&L portion
            pad = box_inner - len(line) - len(pnl_str.replace(marker, "")) - len(marker)
            print(f"\r\033[K" + Fore.CYAN + f"  │  {line}" + pnl_color + f"{pnl_str}" + " " * max(0, pad) + Fore.CYAN + "│" + Style.RESET_ALL)
        else:
            line = f"{name.ljust(max_name)}  ${cash:>12,.2f}{marker}"
            print(f"\r\033[K" + Fore.CYAN + f"  │  {line.ljust(box_inner)}│" + Style.RESET_ALL)
    print(f"\r\033[K" + Fore.CYAN + f"  ╰{'─' * (box_inner + 2)}╯" + Style.RESET_ALL)
    sys.stdout.write("\r\033[K")
    print(Fore.WHITE + Style.DIM + "  Press R to reset session P&L, or any key to close." + Style.RESET_ALL)
    sys.stdout.flush()

    global awaiting_user_input
    awaiting_user_input = True
    show_cursor()
    key = await asyncio.to_thread(get_key)
    hide_cursor()
    awaiting_user_input = False

    if key.lower() == "r":
        reset_session_pnl()
        logger.info("MANUAL RESET  session P&L reset by user")
        # Alert will be visible after menu exit
        _dash_set_alert(Fore.GREEN + "  ✔  Session P&L reset — balances re-snapshotted." + Style.RESET_ALL)
    _dash_exit_menu()


# ---------- Close positions menu ----------
def _draw_close_menu(entries: list[tuple[str, int]], selected: int, box_inner: int, account: str):
    """Draw the close positions box with the current selection highlighted."""
    total = len(entries)  # entries = positions + "Close ALL"
    title = f"─ CLOSE POSITIONS ({account}) "
    top_dashes = max(0, box_inner - len(title) + 2)
    sys.stdout.write(f"\033[{total + 4}A")  # move cursor up to top of box
    sys.stdout.write(Fore.CYAN + f"\r\033[K┌{title}{'─' * top_dashes}┐" + Style.RESET_ALL + "\n")
    for i, (instrument, qty) in enumerate(entries):
        if instrument == "_ALL_":
            label = f"Close ALL ({qty} position{'s' if qty != 1 else ''})"
            plain = label
            colored = label
        else:
            direction = "LONG" if qty > 0 else "SHORT"
            dir_color = Fore.GREEN if qty > 0 else Fore.RED
            plain = f"{instrument}  {direction} {abs(qty)}"
            colored = f"{instrument}  {dir_color}{direction} {abs(qty)}{Fore.CYAN}"
        if i == selected:
            marker = " ◀"
            line_color = Fore.WHITE + Style.BRIGHT
            reset = Style.RESET_ALL + Fore.CYAN
        else:
            marker = ""
            line_color = Fore.CYAN
            reset = ""
        pad = box_inner - len(plain) - len(marker)
        sys.stdout.write(Fore.CYAN + f"\r\033[K│  {line_color}{colored}{reset}{marker}{' ' * max(0, pad)}│" + Style.RESET_ALL + "\n")
    hint = "↑↓ navigate · ENTER select · ESC cancel"
    sys.stdout.write(Fore.CYAN + f"\r\033[K│  " + Fore.WHITE + Style.DIM + f"{hint.ljust(box_inner)}" + Style.RESET_ALL + Fore.CYAN + "│" + Style.RESET_ALL + "\n")
    sys.stdout.write(Fore.CYAN + f"\r\033[K└{'─' * (box_inner + 2)}┘" + Style.RESET_ALL + "\n")
    sys.stdout.flush()


async def close_positions_menu():
    """Show open positions and let user close one or all via arrow keys."""
    global awaiting_user_input
    if not active_account:
        _dash_set_alert(Fore.YELLOW + "  ⚠  Set an account first (press A)." + Style.RESET_ALL)
        return
    if not output_directory:
        _dash_set_alert(Fore.YELLOW + "  ⚠  Set an output directory first (press D)." + Style.RESET_ALL)
        return

    positions = await asyncio.to_thread(_positions_now, active_account, MENU_SNAPSHOT_MAX_AGE)
    open_pos = {k: v for k, v in positions.items() if v != 0}

    if not open_pos:
        _dash_set_alert(
            Fore.YELLOW + "  ⚠  No open positions for " + Fore.WHITE + active_account +
            Fore.YELLOW + "." + Style.RESET_ALL)
        return

    _dash_enter_menu()
    # Build entries: individual positions + "Close ALL"
    entries = list(open_pos.items())
    entries.append(("_ALL_", len(open_pos)))
    box_inner = max(max(len(k) for k in open_pos) + 25, 42)

    awaiting_user_input = True
    hide_cursor()
    selected = 0

    # Print blank lines to reserve space, then draw
    for _ in range(len(entries) + 4):
        print()
    _draw_close_menu(entries, selected, box_inner, active_account)

    # Arrow key navigation loop
    while True:
        key = await asyncio.to_thread(get_key)
        if key == "UP":
            selected = (selected - 1) % len(entries)
            _draw_close_menu(entries, selected, box_inner, active_account)
        elif key == "DOWN":
            selected = (selected + 1) % len(entries)
            _draw_close_menu(entries, selected, box_inner, active_account)
        elif key == "\r" or key == "\n":
            # Selected — ask for confirmation
            chosen = entries[selected]
            n_acct = len(target_accounts())
            if chosen[0] == "_ALL_":
                confirm_msg = (f"Flatten EVERY managed account "
                               f"({n_acct}) — {len(open_pos)} leader "
                               f"position{'s' if len(open_pos) != 1 else ''}?"
                               if n_acct > 1 else
                               f"Close ALL {len(open_pos)} position"
                               f"{'s' if len(open_pos) != 1 else ''}?")
            else:
                direction = "LONG" if chosen[1] > 0 else "SHORT"
                confirm_msg = f"Close {chosen[0]} ({direction} {abs(chosen[1])})?"
            sys.stdout.write(f"\r\033[K" + Fore.YELLOW + f"  {confirm_msg} [y/N] " + Style.RESET_ALL)
            sys.stdout.flush()
            confirm = await asyncio.to_thread(get_key)
            if confirm.lower() == "y":
                if chosen[0] == "_ALL_":
                    # Every managed account, leader first — not just the
                    # leader. Closing only the leader leaves followers and
                    # the rotation holding the other side of the book.
                    all_closed = await asyncio.to_thread(close_all_open_positions)
                    sys.stdout.write("\r\033[K")
                    for instrument in all_closed:
                        print(Fore.RED + f"  ⛔  CLOSEPOSITION → {instrument}" + Style.RESET_ALL)
                    logger.info(f"CLOSE ALL  accounts={target_accounts()}  "
                                f"contracts={all_closed}")
                    still = await verify_flat(target_accounts())
                    if still:
                        detail = ", ".join(
                            p["instrument"] if p["instrument"] == "UNVERIFIED"
                            else f"{p['account']} {p['qty']:+d} {p['instrument']}"
                            for p in still)
                        print(Fore.RED + Style.BRIGHT +
                              f"  ⛔  NOT FLAT — still open: {detail}" + Style.RESET_ALL)
                        logger.error(f"CLOSE ALL INCOMPLETE  {detail}")
                    else:
                        print(Fore.GREEN + "  ✔  verified flat" + Style.RESET_ALL)
                else:
                    fire_close_position(active_account, chosen[0])
                    sys.stdout.write("\r\033[K")
                    print(Fore.RED + f"  ⛔  CLOSEPOSITION → {chosen[0]}" + Style.RESET_ALL)
                    logger.info(f"CLOSE  account={active_account}  contract={chosen[0]}")
            else:
                sys.stdout.write("\r\033[K")
                print(Fore.WHITE + Style.DIM + "  Cancelled." + Style.RESET_ALL)
            break
        elif key == "\x1b" or key.lower() == "q":
            break

    awaiting_user_input = False
    _dash_exit_menu()


# ---------- Keyboard loop ----------
reconnect_event = asyncio.Event()


async def keyboard_loop():
    global paused, soft_stopped
    while not shutdown.is_set():
        try:
            key = await asyncio.to_thread(get_key)
            if awaiting_directory_input or awaiting_user_input:
                continue
            if key.lower() == "p":
                if hard_stopped:
                    _dash_set_alert(
                        Fore.RED + "  ⛔  Hard stop locked for the session — B→R to reset P&L, or exit to clear." + Style.RESET_ALL)
                    continue
                paused = not paused
                if paused:
                    set_session_state("paused")
                else:
                    # Resume: clear every soft (resumable) account lockout so
                    # those accounts trade again. Hard locks are blocked above.
                    for a in [k for k, v in account_stops.items() if v == "soft"]:
                        del account_stops[a]
                    soft_stopped = False
                    _recompute_session_lock()
                    set_session_state("ready")
                    _dash_set_alert(
                        Fore.GREEN + "  ▶  SIGNAL OUTPUT RESUMED" + Style.RESET_ALL)
            elif key.lower() == "b":
                await show_balances()
            elif key.lower() == "s":
                await setup_menu()
            elif key.lower() == "t":
                await prompt_limits()
            elif key.lower() == "r":
                _dash_set_alert(
                    Fore.YELLOW + "  🔄  MANUAL RECONNECT REQUESTED" + Style.RESET_ALL,
                    kind=ALERT_CONN)
                reconnect_event.set()
            elif key.lower() == "c":
                await close_positions_menu()
            elif key.lower() == "o":
                await manual_trade_menu()
            elif key.lower() == "u":
                if _update_info:
                    _dash_set_alert(Fore.CYAN + f"  ⬆  Downloading v{_update_info['version']}…"
                                    + Style.RESET_ALL)
                else:
                    _dash_set_alert(Fore.CYAN + "  ⬆  Checking GitHub for a newer release…"
                                    + Style.RESET_ALL)
                ok, msg = await asyncio.to_thread(install_update)
                if not ok:
                    _dash_set_alert(Fore.YELLOW + f"  ⬆  {msg}" + Style.RESET_ALL)
                    logger.info(f"UPDATE  not started — {msg}")
            elif key == "X":  # Shift+X only
                unpin_layout()
                clear()
                shutdown.set()
                break
        except Exception as e:
            logger.error(f"keyboard_loop error: {e}")


# ---------- Signal formatting ----------
SIGNAL_COLOURS = [Fore.GREEN, Fore.CYAN, Fore.LIGHTGREEN_EX]


# Signal tag colours for non-trade states
SIGNAL_TAG_COLOURS = {
    "PAUSED":   Fore.YELLOW,
    "LOCKED":   Fore.RED,
    "BLOCKED":  Fore.RED,
    "DUPE":     Fore.LIGHTBLACK_EX,
    "REJECTED": Fore.RED,
    "SKIPPED":  Fore.YELLOW,
    "REPLAY":   Fore.LIGHTBLACK_EX,
    "MANUAL":   Fore.LIGHTCYAN_EX,
}


def format_signal(signal_text: str, idx: int, latency_str: str = "", tag: str | None = None):
    colour = SIGNAL_COLOURS[idx % len(SIGNAL_COLOURS)]
    ts = time.strftime("%H:%M:%S")
    width = term_width()
    tag_str = ""
    if tag:
        tag_colour = SIGNAL_TAG_COLOURS.get(tag, Fore.YELLOW)
        tag_str = f"{tag_colour}[{tag}]{Style.RESET_ALL}{colour} "
        colour = Style.DIM + colour  # dim body when tagged
    prefix_plain = f"  #{idx} [{ts}] ▸  " + (f"[{tag}] " if tag else "")
    prefix = f"  #{idx} [{ts}] ▸  {tag_str}"
    suffix = f"  · {latency_str}" if latency_str else ""
    avail = width - len(prefix_plain) - len(suffix) - 2
    body = signal_text
    if len(body) > avail:
        body = body[: avail - 1] + "…"
    return f"{colour}{prefix}{body}{Style.DIM}{suffix}{Style.RESET_ALL}"


def plaintext_server_url(ws_host: str) -> bool:
    """True for a ws:// URL to anything but this machine: the token (sent
    in the URL) and every signal would cross the network unencrypted.
    wss:// and loopback ws:// are fine."""
    from urllib.parse import urlsplit
    try:
        u = urlsplit(str(ws_host or ""))
    except ValueError:
        return False
    if u.scheme.lower() != "ws":
        return False
    host = (u.hostname or "").lower()
    return host not in ("localhost", "127.0.0.1", "::1", "")


_plaintext_warned = False


def _ws_connect(ws_host: str, token: str):
    """The connection to the signal server. The token goes in the URL —
    what the server reads today — and as an Authorization: Bearer header,
    so the server can stop reading it from the URL (where it lands in
    access and proxy logs) without a client change."""
    return websockets.connect(f"{ws_host}?token={token}",
                              additional_headers={"Authorization": f"Bearer {token}"})


# ---------- Server message display ----------
WELCOME_FRAMES = ["◇", "◆", "◇", "◆", "●"]
HEARTBEAT_FRAMES = ["♡", "♥", "♡", "♥"]


async def display_server_message(data: dict, connect_latency: int):
    """Parse and display server messages on fixed dashboard rows."""
    global _server_name

    if "welcome" in data:
        _server_name = strip_terminal_input(str(data.get("server") or "SocketTrader"))[:40] or "SocketTrader"
        hb_interval = data.get("heartbeat_interval")
        ts = data.get("ts")

        # Animated welcome on heartbeat row
        for frame in WELCOME_FRAMES:
            _dash_set_heartbeat(
                f"{Fore.CYAN}  {frame} Connecting to {_server_name}...{Style.RESET_ALL}")
            await asyncio.sleep(0.15)

        # Final heartbeat line with connection details
        parts = [f"●  {_server_name}"]
        if ts:
            welcome_lat = int(time.time() * 1000) - ts
            parts.append(f"Latency: {welcome_lat}ms")
            logger.info(f"WELCOME  latency={welcome_lat}ms  handshake={connect_latency}ms")
        parts.append(f"Handshake: {connect_latency}ms")
        if hb_interval:
            parts.append(f"HB every {hb_interval // 60}min")
        _dash_set_heartbeat(
            Fore.CYAN + "  " + "  ·  ".join(parts) + Style.RESET_ALL)

    elif data.get("type") == "heartbeat":
        # Animated heartbeat pulse on fixed row
        for frame in HEARTBEAT_FRAMES:
            _dash_set_heartbeat(f"{Fore.RED}{Style.DIM}  {frame}{Style.RESET_ALL}")
            await asyncio.sleep(0.2)
        ts = time.strftime("%H:%M:%S")
        _dash_set_heartbeat(
            f"{Fore.RED}{Style.DIM}  ♥  [{ts}] heartbeat  ·  {_server_name}{Style.RESET_ALL}")
        logger.info("HEARTBEAT")
        # Connection is healthy — age out any stale one-shot alert so the
        # dashboard only shows conditions that are still true.
        _dash_expire_alert()

        # MOTD support: show server message-of-the-day, clear when absent
        motd = data.get("motd", "")
        if motd:
            _dash_set_motd(
                Fore.CYAN + f"  📢  {motd}" + Style.RESET_ALL)
        else:
            _dash_set_motd("")

    else:
        # Unknown server message — log only
        logger.info(f"SERVER  {data}")


# ---------- File output ----------
def extract_signal_string(msg: str, account: str, atm: str, follow_publisher: bool = False,
                          micros: bool = False) -> tuple[str | None, int | None, str | None, str | None]:
    """Parse JSON message and extract the raw signal string, server timestamp, signal ID, and reject reason.

    Signal format: PLACE;Account;Instrument;Action;Qty;OrderType;;;TIF;;;AtmStrategy;SignalID
    Index:           0      1        2        3     4      5     678  9  10 11          12
    - Field 1 (account) is replaced with the user's real account.
    - Field 2 (instrument): if micros is True, translated to its CME micro
      equivalent (NQ 06-26 → MNQ 06-26) via to_micro_instrument.
    - Field 11 (ATM strategy): if follow_publisher is True and the publisher's
      template exists locally, keep it; otherwise replace with the user's
      chosen strategy (`atm`) as a fallback.
    - Field 12 (last field) is the unique signal ID used for dedup.
    Returns (processed_signal, server_timestamp_ms, signal_id, reject_reason).
    A rejected-but-parsed signal returns (raw, ts, id, reason) so the UI can show it.
    """
    try:
        data = json.loads(msg)
        if isinstance(data, dict) and "signal" in data:
            # Verbatim wire capture — settles disputes about what the server
            # actually sends (field 11 vs extra envelope keys) from the log.
            logger.info(f"RAW ENVELOPE  {json.dumps(data)[:500]}")
            raw = data["signal"]
            ts = data.get("ts")
            # The envelope is the server's to get wrong: a number or list
            # where the signal string belongs, or a timestamp that is not a
            # number, is a rejected frame — not an exception that drops the
            # connection and sends this app into reconnect backoff.
            if not isinstance(ts, (int, float)) or isinstance(ts, bool):
                ts = None
            if not isinstance(raw, str):
                logger.warning(f"REJECTED  signal is not a string  raw={str(raw)[:200]!r}")
                return strip_terminal_input(str(raw))[:200], ts, None, "signal is not a string"
            shown = strip_terminal_input(raw)[:200]    # what the dashboard prints: no escapes
            parts = [sanitize_ati(p) for p in raw.split(";")]
            # Validate against NinjaTrader ATI spec
            error = validate_signal(parts)
            if error:
                logger.warning(f"REJECTED  {error}  raw={shown}")
                return shown, ts, None, error
            # Extract signal ID (last non-empty field)
            signal_id = parts[-1] if parts else None
            # Replace account (field 1)
            if len(parts) >= 2:
                parts[1] = account
            # Resolve ATM strategy (field 11)
            if len(parts) >= 12:
                pub_strategy = parts[11].strip()
                _record_pub_strategy(pub_strategy)
                resolved = None
                if follow_publisher:
                    resolved = resolve_publisher_atm(
                        pub_strategy, parts[2] if len(parts) >= 3 else "")
                if resolved:
                    if resolved != pub_strategy:
                        logger.info(f"STRATEGY MATCH  publisher='{pub_strategy}' → '{resolved}'")
                    parts[11] = resolved
                else:
                    if follow_publisher and pub_strategy and pub_strategy != atm:
                        logger.info(
                            f"STRATEGY FALLBACK  publisher='{pub_strategy}' not installed → using '{atm}'")
                        if pub_strategy not in _pub_atm_fallback_warned:
                            _pub_atm_fallback_warned.add(pub_strategy)
                            _dash_set_alert(
                                Fore.YELLOW + f"  ⚠  No local ATM for publisher '{pub_strategy}'"
                                f" — using {atm}" + Style.RESET_ALL)
                    parts[11] = atm
            # Translate the instrument (field 2) to its micro contract.
            # Runs on every command that carries an instrument (PLACE,
            # CLOSEPOSITION, REVERSEPOSITION, ...) so exits stay consistent
            # with micro entries; a blank field stays blank.
            if micros and len(parts) >= 3 and parts[2]:
                parts[2] = to_micro_instrument(parts[2])
            return ";".join(parts), ts, signal_id, None
    except (json.JSONDecodeError, TypeError, ValueError):
        pass
    return None, None, None, None


_ati_write_seq = 0
_ati_seq_lock = threading.Lock()


def _next_ati_filename(prefix: str) -> str:
    """Return a unique incoming-folder filename.

    `prefix` must start with "oif": NT classifies incoming files by NAME
    and consumes-then-discards anything not matching oif*.txt with
    "ERROR: Unknown OIF file type" — no order executes. close_*/cancel_*
    names were eaten exactly this way (NT trace 2026-08-10 23:31) while
    two followers stayed in the market. Normalized here rather than
    asserted because crashing a flatten path is worse than fixing the
    name.

    A bare millisecond timestamp isn't unique — two writes in the same
    millisecond (which happens when copy-trading fans one signal out to
    several accounts, or the hard-stop loop closes multiple contracts
    back-to-back) would overwrite each other. A process-local monotonic
    counter guarantees uniqueness, and the lock makes the increment safe
    if filename generation is called from concurrent paths.
    """
    global _ati_write_seq
    if not prefix.startswith("oif"):
        prefix = "oif" + prefix
    with _ati_seq_lock:
        _ati_write_seq += 1
        seq = _ati_write_seq
        # One clock read for both fields: read separately, a write that
        # straddled a second boundary could name itself ..._120000_000
        # after ..._120000_998 and sort before the file written before it.
        now = time.time()
    ts = time.strftime("%Y%m%d_%H%M%S", time.localtime(now))
    ms = int((now % 1) * 1000)
    return f"{prefix}_{ts}_{ms:03d}_{seq:04d}.txt"


def write_signal_to_file(signal_text: str) -> str | None:
    """Write the raw signal string (not JSON) to the output directory.

    Returns the absolute path written on success, or None if there was no
    output directory or the write failed — the caller uses this to verify
    each copy-trade fan-out leg actually landed a file.
    """
    if not output_directory:
        return None
    filename = _next_ati_filename("oif")
    filepath = os.path.join(output_directory, filename)
    try:
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(signal_text)
        try:
            _note_close_from_signal(signal_text)
        except Exception as exc:
            logger.error(f"CLOSE REGISTRY  could not record {signal_text.split(';')[0]}: {exc}")
        return filepath
    except Exception as exc:
        _dash_set_alert(Fore.RED + f"  ✖  File write error: {exc}" + Style.RESET_ALL)
        return None


# OIF fields that hold identifiers NinjaTrader resolves across the WHOLE
# platform instance, not per account: OCO id (9), order id (10) and ATM
# strategy id (12). CLOSESTRATEGY / CANCEL / CHANGE carry no account field
# at all — the id alone picks the target — so two accounts can never share
# one. When copy-trading reused the leader's strategy id verbatim, NT
# rejected the follower's PLACE with "strategy id 'X' already in use" and
# the follower silently missed the trade (see NT log 2026-07-23 05:10:18).
_ATI_GLOBAL_ID_FIELDS = (9, 10, 12)


def _with_account(signal_text: str, account: str) -> str:
    """Return a copy of a processed signal re-addressed to `account`.

    Field 1 (account) is swapped. When the swap re-addresses the signal to
    a DIFFERENT account than it arrived for — a copy-trade follower leg —
    every instance-global id field (OCO id, order id, strategy id) gets a
    "~<account>" suffix so the leg can't collide with the leader's ids.
    The leader's copy keeps the publisher's ids verbatim. Because the same
    transform runs on every fanned-out command, a later CLOSESTRATEGY /
    CANCEL / CHANGE naming the publisher's id still resolves per account:
    the leader leg matches the original id, each follower leg matches its
    own suffixed one.
    """
    parts = signal_text.split(";")
    if len(parts) < 2:
        return signal_text
    acct = sanitize_ati(account)
    is_follower_leg = parts[1] != acct
    parts[1] = acct
    if is_follower_leg:
        for i in _ATI_GLOBAL_ID_FIELDS:
            if len(parts) > i and parts[i]:
                parts[i] = f"{parts[i]}~{acct}"
    return ";".join(parts)


async def dispatch_signal(raw_signal: str, pub_strategy: str = "",
                          envelope: dict | None = None) -> list[str]:
    """Fan one signal out to every tradeable account through its profile.

    With no profiles configured this is the classic copy-trade fan-out: one
    identical order file per account, written immediately. Profiles can
    reshape a leg (size/qty/direction/ATM), defer it (delay, AI gate,
    staggered entry — those run as background tasks), or skip it. Returns
    the accounts whose file was written NOW; deferred legs report via the
    dashboard and log when they land.
    """
    plans, skipped = plan_signal_legs(raw_signal, pub_strategy, envelope=envelope)
    written = await execute_plans(plans)
    deferred = [p["account"] for p in plans if p["deferred"]]
    if len(target_accounts()) > 1 or deferred or skipped:
        logger.info(f"COPY DISPATCH  wrote={written}  deferred={deferred}  skipped={skipped}")
    return written


# ---------- Risk management ----------
def _limit_value(raw) -> float:
    """A limit from the config as a finite float; anything else is 0 (off).
    `"target": "500"` from a hand-edited file used to reach the balance
    monitor as a string and raise on every poll — limits silently dead."""
    if isinstance(raw, bool):
        return 0.0
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return 0.0
    return v if math.isfinite(v) else 0.0


def get_account_limits(account: str) -> dict:
    """Get target/stop for an account from config, typed: numbers finite,
    modes one of off/soft/hard."""
    limits = config_get_sub("account_limits", account)
    if not isinstance(limits, dict):
        limits = {}
    t_mode = str(limits.get("target_mode") or "soft").strip().lower()
    s_mode = str(limits.get("stop_mode") or "hard").strip().lower()
    return {
        "target": _limit_value(limits.get("target", 0)),
        "target_mode": t_mode if t_mode in ("off", "soft", "hard") else "soft",
        "stop": _limit_value(limits.get("stop", 0)),
        "stop_mode": s_mode if s_mode in ("off", "soft", "hard") else "hard",
    }


def set_account_limits(account: str, target: float, target_mode: str, stop: float, stop_mode: str) -> bool:
    """Save target/stop for an account to config. True when on disk."""
    cfg = load_config()
    if "account_limits" not in cfg:
        cfg["account_limits"] = {}
    cfg["account_limits"][account] = {
        "target": target, "target_mode": target_mode,
        "stop": stop, "stop_mode": stop_mode,
    }
    return save_config(cfg)


def query_nt_balance(account: str) -> float | None:
    """Query current cash balance for a specific account from ATI."""
    accounts = query_nt_accounts(nt_port)
    for a in accounts:
        if a["name"] == account:
            return a["cash"]
    return None


def _account_balance_now(account: str) -> float | None:
    """One account's cash from the shared stream (a direct query only when
    the stream is not running)."""
    for a in _accounts_now(MENU_SNAPSHOT_MAX_AGE):
        if a["name"] == account:
            return a["cash"]
    return None


# NT futures month codes for converting "NQ JUN26" → "NQ 06-26", the
# digit-month-dash format the file-based ATI PLACE/CLOSEPOSITION commands
# actually accept. NT broadcasts the human-readable JUN26 alias over TCP
# but rejects it as an order symbol.
_FUTURES_MONTH_CODES = {
    "JAN": "01", "FEB": "02", "MAR": "03", "APR": "04",
    "MAY": "05", "JUN": "06", "JUL": "07", "AUG": "08",
    "SEP": "09", "OCT": "10", "NOV": "11", "DEC": "12",
}


def _nt_contract_aliases(name: str) -> list[str]:
    """Return contract-name aliases to try on CLOSEPOSITION.

    NT broadcasts positions under many names (NQ JUN26, @NQ, NQM26, NQ M6)
    but the ATI file-based command only accepts one specific format —
    '<root> <MM>-<YY>'. We always try that normalized form first, then
    fall back to the original in case a given install accepts it.
    Aliases are deduplicated while preserving order.
    """
    if not name:
        return []
    aliases: list[str] = []
    normalized = name
    parts = name.strip().split()
    if len(parts) == 2:
        root, suffix = parts
        suffix_up = suffix.upper()
        if "-" not in suffix and len(suffix_up) == 5 and suffix_up[:3] in _FUTURES_MONTH_CODES:
            mm = _FUTURES_MONTH_CODES[suffix_up[:3]]
            yy = suffix_up[3:]
            normalized = f"{root} {mm}-{yy}"
    # Preferred format first
    for a in (normalized, name):
        if a and a not in aliases:
            aliases.append(a)
    return aliases


def _bridge_roundtrip(cmd: dict, timeout: float = 2.0) -> dict | None:
    """One command → one ack against the SocketTraderBridge AddOn.

    Opens a short-lived TCP connection, fires one newline-delimited JSON
    object, and returns the AddOn's parsed ack dict — None when the bridge
    is off/unreachable or no parseable ack came back. The AddOn accepts
    commands on the same socket it uses for the state-push stream;
    one-shot connections keep this code simple and avoid needing to share
    state with live_bridge_task.
    """
    if not (live_bridge_enabled and _live_bridge_connected):
        return None
    host = _nt_host(nt_port)
    s = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect((host, live_bridge_port))
        s.sendall(bridge_auth_line())
        s.sendall((json.dumps(cmd) + "\n").encode("utf-8"))
        # Half-close so the AddOn sees end-of-request but can still reply.
        # A full close() here would RST the socket and could discard the
        # command before the AddOn's reader ever sees it.
        try:
            s.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        # WAIT FOR THE ACK. sendall() only proves the kernel accepted the
        # bytes — not that the AddOn authenticated us, parsed the command,
        # or executed it. Callers treat a reply as "this is done" and skip
        # their fallback, so it must mean the AddOn said so.
        #
        # The ack is NOT the first line back. The AddOn answers every new
        # connection with its state snapshot before its command reader even
        # starts (HandleNewClient writes the snapshot, then spawns
        # ClientReadLoop), and keeps pushing state on account events; the
        # ack is the first line carrying an "ack" key. Reading one line and
        # calling it the ack made every flatten log "REFUSED by AddOn" with
        # a state line as the refusal (live log, 2026-09-17 12:38) while
        # the AddOn had in fact flattened — so the file fallback fired
        # every time and the native path was never confirmed.
        buf = b""
        deadline = time.monotonic() + timeout
        skipped = 0
        while time.monotonic() < deadline:
            s.settimeout(max(0.05, deadline - time.monotonic()))
            try:
                chunk = s.recv(65536)
            except socket.timeout:
                break
            if not chunk:
                break                          # AddOn closed without an ack
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                line = raw.decode("utf-8", errors="ignore").strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except (ValueError, json.JSONDecodeError):
                    logger.warning(f"bridge cmd  unparseable line {line[:80]!r} "
                                   f"while waiting for the ack: {cmd}")
                    continue
                if isinstance(obj, dict) and "ack" in obj:
                    return obj
                skipped += 1                   # a state push, not the answer
            if len(buf) > 1_000_000:
                break
        logger.warning(f"bridge cmd UNCONFIRMED (no ack; {skipped} state line(s) "
                       f"read): {cmd}")
        return None
    except OSError as exc:
        logger.warning(f"bridge cmd failed: {cmd} · {exc}")
        return None
    finally:
        if s is not None:
            try:
                s.close()
            except OSError:
                pass


def bridge_send_command(cmd: dict, timeout: float = 2.0) -> bool:
    """Send a command to the AddOn; True only when it acked ok."""
    ack = _bridge_roundtrip(cmd, timeout)
    if ack is None:
        return False
    # AddOn replies {"ack":true|false,"msg":"..."} — see SendAck().
    if not ack.get("ack"):
        logger.warning(f"bridge cmd REFUSED by AddOn: {cmd} · "
                       f"{ack.get('msg') or ack}")
        return False
    logger.info(f"bridge cmd acked: {cmd}")
    return True


def fire_close_position(account: str, contract: str):
    """Write a CLOSEPOSITION command to the incoming folder.

    NT's file-based ATI wants the '<root> <MM>-<YY>' contract format
    even though it broadcasts positions as '<root> <MMM><YY>' (e.g.
    NQ JUN26). We write one command per valid alias — the first NT
    recognizes flattens the position, subsequent ones no-op because
    MarketPosition is already Flat. Harmless and covers both format
    conventions without having to guess which NT version accepts which.
    """
    if not output_directory:
        return
    _ledger_clear(account, contract)   # a targeted flatten voids attribution
    try:
        shown = _shown_qty(account, contract)
        _note_close_dispatched(account, _alias_root(contract).upper(), shown, shown)
    except Exception as exc:
        logger.error(f"CLOSE REGISTRY  close of {contract} on {account} not recorded: {exc}")
    aliases = _nt_contract_aliases(contract)
    for alias in aliases:
        cmd = f"CLOSEPOSITION;{sanitize_ati(account)};{sanitize_ati(alias)};;;;;;;;;;"
        filename = _next_ati_filename("oifclose")
        filepath = os.path.join(output_directory, filename)
        try:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(cmd)
            logger.info(
                f"CLOSEPOSITION  account={account}  contract={alias}  "
                f"file={filename}  (aliases_tried={len(aliases)})")
        except Exception as exc:
            _dash_set_alert(Fore.RED + f"  ✖  Close position write error: {exc}" + Style.RESET_ALL)
            return


# NT order states that still carry (or may still gain) working exposure
# and are therefore worth cancelling when flattening an account. These are
# the ATI dump's spellings (NinjaTrader's OrderState names).
OPEN_ORDER_STATES = {
    "Working", "Accepted", "Submitted", "PartFilled",
    "TriggerPending", "ChangePending", "ChangeSubmitted", "PendingSubmit", "PendingChange",
}
# NinjaTrader's LOG spells the same states as display text — 'Trigger
# pending', 'Partially filled', 'Change submitted', 'Change pending' — and
# the bracket guard reads the log. 2026-10-30: a user's ATM used a simulated
# stop; NinjaTrader logged it as Name='SimStop1' New state='Trigger pending',
# neither spelling was known here, every position read as having no stop,
# and the naked watch closed every trade 15 s after entry.
NT_LOG_OPEN_STATES = OPEN_ORDER_STATES | {
    "Trigger pending", "Partially filled", "Change submitted", "Change pending",
}
# A stop by any of NinjaTrader's names: Stop, Stop1, Stop2 … and SimStop1 —
# the simulated stop NinjaTrader holds locally until its trigger trades.
_NT_STOP_NAME_RE = re.compile(r"^(?:Sim)?Stop\d*$", re.IGNORECASE)


def _nt_is_stop_name(name: str) -> bool:
    return bool(_NT_STOP_NAME_RE.match(name or ""))


def query_nt_open_orders(account: str, port: int = 36973) -> list[str]:
    """Return the NT order IDs currently open on one account.

    The ATI state dump lists Orders|<account> (pipe-joined order IDs) and
    OrderStatus|<id> per order; only IDs in an open state are returned.
    """
    text = _query_ati_complete("POSITIONS", port)
    if not text:
        return []
    ids: list[str] = []
    status: dict[str, str] = {}
    for field, key, val in _parse_ati_fields(text):
        if field == "Orders" and key == account and val:
            ids = [o for o in val.split("|") if o]
        elif field == "OrderStatus":
            status[key] = val
    return [o for o in ids if status.get(o) in OPEN_ORDER_STATES]


def fire_cancel_order(order_id: str):
    """Write a CANCEL for a single order ID to the incoming folder."""
    if not output_directory or not order_id:
        return
    cmd = f"CANCEL;;;;;;;;;;{sanitize_ati(order_id)};;"
    filename = _next_ati_filename("oifcancel")
    filepath = os.path.join(output_directory, filename)
    try:
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(cmd)
        logger.info(f"CANCEL  order={order_id}  file={filename}")
    except Exception as exc:
        _dash_set_alert(Fore.RED + f"  ✖  Cancel write error: {exc}" + Style.RESET_ALL)


def fire_cancel_account_orders(account: str, snap: dict | None = None) -> int:
    """Cancel every open order on ONE account, by order ID.

    `snap` is a state dump already in hand (close_account_positions reads
    the open-order ids and the position inventory from ONE dump — they
    used to be two requests for the same bytes); without it, one query.

    Replaces the old CANCELALLORDERS file: per the NT8 OIF docs that
    command "will cancel all active orders across all accounts and broker
    connections" (its account field is not even a parameter), so firing it
    when one copy-trade account trips its stop would strip every OTHER
    account's ATM stop/target while those accounts keep trading. Instead
    the account's open orders are enumerated over the ATI TCP dump and
    cancelled one file each. If the TCP query fails, the CLOSEPOSITION
    calls that follow in close_account_positions still cancel working
    orders on each closed instrument (per the OIF docs), so protection
    degrades per-instrument rather than nuking every account.
    """
    try:
        if snap is not None:
            order_ids = list((snap.get("open_orders") or {}).get(account, []))
        else:
            order_ids = query_nt_open_orders(account, nt_port)
    except Exception as e:
        logger.error(f"cancel_account_orders {account}  query error: {e}")
        return 0
    for oid in order_ids:
        fire_cancel_order(oid)
    if order_ids:
        logger.info(f"CANCEL ACCOUNT ORDERS  account={account}  count={len(order_ids)}  ids={order_ids}")
    return len(order_ids)


# ---------- Bracket guard ----------
# NinjaTrader attaches an ATM's stop and target only after the entry fills.
# When it is slow, price can pass the stop level before the bracket is even
# submitted: the stop is rejected ("can't be placed below the market"), the
# target is then refused into the same, now-dead OCO group, and the position
# runs with no exit at all (Oct 8: 13:05 on SimEverything, 14:10 on SimAI,
# Sim101 and SimEverything — up to 26 minutes naked each). NinjaTrader writes
# that rejection to its own log the same millisecond, so the guard tails the
# log and acts on it. A rejected STOP means price is already through the
# level the stop would have fired at, so the leg is closed at market — what
# the stop would have done — and flagged; a rejected target alone is flagged.
BRACKET_GUARD_POLL_S = 1.0
BRACKET_GUARD_MAX_AGE_S = 120.0     # a line older than this is history, not news
BRACKET_GUARD_KEY = "bracket_guard" # config: "close" (default) | "alert" | "off"
_NT_REJECT_RE = re.compile(
    r"\|1\|32\|Order='(?P<oid>[0-9a-f]+)/(?P<acct>[^']+)' Name='(?P<name>[^']+)' "
    r"New state='Rejected' Instrument='(?P<instr>[^']+)' Action='(?P<action>[^']+)'")
_NT_OCO_RE = re.compile(r"Oco='([^']*)'")
_NT_NATIVE_ERR_RE = re.compile(r"Native error='(.*)'\s*$")   # last field; the text itself has apostrophes ("can't")
_bracket_guard_seen: dict[str, float] = {}   # OCO group (or order id) -> when it was handled
# A bracket order that FILLS should close or trim a position, and so should
# a Close. Two opposite entries that netted to flat leave both ATMs alive,
# and the first bracket to fire then opens a position on a flat account
# instead; two closes against one position (2026-10-16 02:50) do the same
# the moment the second fills. NT logs the fill, then the position line
# with Operation_Add. Nobody's trade either way: closed.
_NT_BRACKET_FILL_RE = re.compile(
    r"\|1\|32\|Order='(?P<oid>[0-9a-f]+)/(?P<acct>[^']+)' Name='(?P<name>(?:(?:Sim)?Stop|Target)\d*|Close)' "
    r"New state='Filled' Instrument='(?P<instr>[^']+)'")
# NinjaTrader answers a CLOSESTRATEGY whose id it does not know with this
# line and does nothing else. The reset reads it as "no close in flight".
_NT_UNKNOWN_SID_RE = re.compile(
    r"\|3\|1\|OIF, 'CLOSESTRATEGY;[^']*;(?P<sid>[^;']+)' unknown strategy")
_nt_unknown_sids: dict[str, float] = {}   # strategy id -> NT's stamp on that answer
# NinjaTrader's own word that it could not close a position: an error-level
# (|0|) position-category (|64|) line. 2026-11-03 23:35:17 "Close operation
# failed. Operation timed out. Manually close your position" — NT's order
# pipeline had hung after a fill, the ATM bracket never went out, Chart
# Trader's closes went nowhere and this app's CLOSEPOSITION met the same
# wall. The operator found out by watching the chart; this says it out loud.
_NT_CLOSE_FAILED_RE = re.compile(r"\|0\|64\|(?P<msg>Close operation failed[^\r\n]*)")
# A close this process wrote that NinjaTrader has neither executed nor even
# logged a Close order for after this long is NinjaTrader not working, not
# NinjaTrader being slow (it logs the Close within a second of the file).
CLOSE_ACK_S = 12.0
_close_ack_alerted: dict[tuple[str, str, float], float] = {}
# Every order line NinjaTrader logs, by account and root: the reset asks
# whether a Close is still working before it dares a second close, whether
# an Entry is still working before it dares a REVERSEPOSITION, and the naked
# watch below asks how much Stop quantity protects each position.
_NT_ORDER_STATE_RE = re.compile(
    r"\|1\|32\|Order='(?P<oid>[0-9a-f]+)/(?P<acct>[^']+)' Name='(?P<name>[^']+)' "
    r"New state='(?P<state>[^']+)' Instrument='(?P<instr>[^']+)' Action='(?P<action>[^']*)' "
    r"Limit price=[0-9.]+ Stop price=[0-9.]+ Quantity=(?P<qty>\d+)")
_nt_orders: dict[tuple[str, str], dict[str, tuple[str, str, float, int, str]]] = {}  # (acct, ROOT) -> id -> (name, state, stamp, qty, action)
_nt_positions: dict[tuple[str, str], tuple[int, float, str]] = {}   # (acct, ROOT) -> (signed qty, stamp, NT instrument)
_nt_position_seen: dict[tuple[str, str], float] = {}   # (acct, ROOT) -> stamp of the last position line of any kind
_nt_flat_seen: dict[tuple[str, str], float] = {}       # (acct, ROOT) -> stamp of the last Remove line
# A request to cancel or change is not a cancel: the 2026-10-14 06:23 entry
# filled after its cancel was submitted. These still count as in flight.
_NT_INFLIGHT_STATES = NT_LOG_OPEN_STATES | {"Cancel submitted", "Cancel pending",
                                              "CancelSubmitted", "CancelPending"}
ENTRY_SETTLE_S = 3.0          # an Entry fill counts as in flight until its position line lands
ENTRY_INFLIGHT_MAX_S = 180.0  # a working Entry older than this is a lost line, not a live order
_nt_tail_seen = 0.0           # when the guard last read NinjaTrader's log
NT_TAIL_FRESH_S = 5.0         # a tail older than this is not in view
BRACKET_ATTACH_S = 15.0       # a position older than this with less Stop
                              # quantity working than it holds is naked
_NT_POSITION_RE = re.compile(
    r"\|1\|64\|Instrument='(?P<instr>[^']+)' Account='(?P<acct>[^']+)' Average price=[0-9.]+ "
    r"Quantity=(?P<qty>\d+) Market position=(?P<mp>\w+) Operation=(?P<op>\w+)")
# One fill, as NinjaTrader logs it the instant it happens: the price and
# size of THIS execution (a partial fill is its own line), which way it
# went (Market position=Long bought, Short sold) and the order it filled.
# The fills engine (_fills_on_execution) cuts trade rows from these.
_NT_EXECUTION_RE = re.compile(
    r"\|1\|8\|Execution='(?P<xid>[^']+)' Instrument='(?P<instr>[^']+)' Account='(?P<acct>[^']+)' "
    r"Exchange=\S+ Price=(?P<price>[0-9.]+) Quantity=(?P<qty>\d+) "
    r"Market position=(?P<mp>Long|Short) Operation=\w+ Order='(?P<oid>[^']*)'")
# The order file NinjaTrader read, echoed into its log as it processes it:
# "OIF, 'PLACE;SimAI;MNQ 12-26;SELL;3;MARKET;;;DAY;;;NQ-MacroZoneB;ent:...~SimAI' processing".
# Field 12 is the strategy this app named when it wrote the file, field 13
# its id (a "~Account" suffix marks a follower's copy). The Entry order
# NinjaTrader submits next for that account, side and size is that file's
# order, and every fill of it wears the file's strategy. The fills engine
# reads attribution from here first — live and when rebuilding a day from
# the log — so a label never depends on what this process remembers.
_NT_OIF_RE = re.compile(r"\|1\|1\|OIF, '(?P<oif>(?:PLACE|REVERSEPOSITION);[^']*)' processing")
BRACKET_GUARD_FILL_WINDOW_S = 5.0   # the position line that explains a bracket fill comes this soon after
_bracket_fills: dict[tuple[str, str], tuple[float, str, str]] = {}   # (acct, NT name) -> (stamp, order id, name)


def _nt_tail_alive(now: float | None = None) -> bool:
    """Is NinjaTrader's log being read right now (bracket_guard_task)?"""
    return (time.time() if now is None else now) - _nt_tail_seen <= NT_TAIL_FRESH_S


def _nt_open_orders(account: str, instrument: str, prefix: str,
                    since: float = 0.0, states: frozenset | set = NT_LOG_OPEN_STATES
                    ) -> list[tuple[str, int, str]]:
    """(name, qty, action) of orders on (account, root) whose name starts
    with `prefix` ("Stop" also takes NinjaTrader's SimStop), last seen in
    one of `states` since `since`, per NT's log."""
    orders = _nt_orders.get((account, _alias_root(instrument).upper())) or {}
    def wanted(name: str) -> bool:
        return _nt_is_stop_name(name) if prefix == "Stop" else name.startswith(prefix)
    return [(name, qty, action) for name, state, stamp, qty, action in list(orders.values())
            if wanted(name) and state in states and stamp >= since - 2.0]


def _nt_close_in_flight(account: str, instrument: str, since: float) -> bool | None:
    """Per NinjaTrader's own log: True when a Close order on (account, root)
    was last seen in an open state since `since`; False when the log is in
    view and shows none; None when the log is not in view (no evidence)."""
    if not _nt_tail_alive():
        return None
    return bool(_nt_open_orders(account, instrument, "Close", since, _NT_INFLIGHT_STATES))


def _nt_entry_in_flight(account: str, instrument: str, now: float | None = None) -> bool | None:
    """Per NinjaTrader's own log: is an Entry order still in flight on
    (account, root)? Working, or cancel-pending (it can still fill), or
    FILLED within ENTRY_SETTLE_S with no position line landed since — NT
    logs the fill 0.35-1 s before the position line, and a book read in
    that window still shows flat. None when the log is not in view."""
    if not _nt_tail_alive(now):
        return None
    now = time.time() if now is None else now
    key = (account, _alias_root(instrument).upper())
    if _nt_open_orders(account, instrument, "Entry", now - ENTRY_INFLIGHT_MAX_S,
                       states=_NT_INFLIGHT_STATES):
        return True
    seen = _nt_position_seen.get(key, 0.0)
    for name, state, stamp, _qty, _action in list((_nt_orders.get(key) or {}).values()):
        if name.startswith("Entry") and state == "Filled" and now - stamp <= ENTRY_SETTLE_S \
                and seen < stamp:
            return True
    return False


def _nt_entry_filled_within(account: str, instrument: str, before: float, window: float) -> bool:
    """Did an Entry on (account, root) fill in the `window` seconds before `before`?"""
    key = (account, _alias_root(instrument).upper())
    return any(name.startswith("Entry") and state == "Filled" and before - window <= stamp <= before
               for name, state, stamp, _q, _a in list((_nt_orders.get(key) or {}).values()))


def _nt_stop_qty(account: str, instrument: str, side: int = 0) -> int:
    """Stop quantity NinjaTrader shows working or resting on (account,
    root): Stop1 'Working'/'Accepted', a simulated stop ('SimStop1',
    'Trigger pending' — held locally until its trigger trades), a stop
    mid-trail ('Change submitted'). With `side` (+1 long, -1 short) only
    stops that would EXIT that side count: a buy stop left from a short is
    no cover for a long."""
    total = 0
    for _name, qty, action in _nt_open_orders(account, instrument, "Stop"):
        a = action.lower()
        if side > 0 and not a.startswith("sell"):
            continue
        if side < 0 and not a.startswith("buy"):
            continue
        total += qty
    return total


def _nt_reported_unknown(sids: list[str], since: float) -> bool:
    """True when NinjaTrader's log answered "unknown strategy" to EVERY one
    of these CLOSESTRATEGY ids since `since` (the bracket guard's tail
    records each such line). No tail running means no such evidence."""
    cutoff = since - 2.0      # NT stamps with its own clock; a hair early still counts
    return bool(sids) and all(_nt_unknown_sids.get(sid, 0.0) >= cutoff for sid in sids)


def _nt_log_dir() -> str | None:
    """NinjaTrader's log folder: beside the incoming folder orders go to."""
    if not output_directory:
        return None
    d = os.path.join(os.path.dirname(os.path.normpath(output_directory)), "log")
    return d if os.path.isdir(d) else None


NT_LOG_STUB_BYTES = 128   # a roll NinjaTrader opened and abandoned holds one "Session Break" line (61 bytes)


def _nt_log_file(log_dir: str) -> str | None:
    """The NinjaTrader log being written NOW. NT keeps `log.<date>.<roll>.txt`
    and an identical `.en.txt` beside it; one copy is enough.

    The file is the one most recently WRITTEN — not the lexically greatest
    name. NinjaTrader also opens a new roll number for a one-line "Session
    Break" stub (a second launch attempt, its own shutdown) and keeps
    logging to the old file. 2026-11-02 11:22: log.20261102.00001.txt (61
    bytes) outranked the 166 KB .00000 the session was logging to, the
    guard tailed the stub for twelve hours, and at midnight — reading the
    new day's file from its start — it knew the stop placed at 00:20 but
    not the one from 23:58: "SHORT 4 has 2 contracts of stop working",
    both strategies' legs closed at market. A stub-sized file is never
    chosen while a real one exists; among real files the newest write
    wins, the name breaking ties."""
    try:
        names = [n for n in os.listdir(log_dir)
                 if n.startswith("log.") and n.endswith(".txt") and ".en." not in n]
    except OSError:
        return None
    best: tuple[tuple[bool, float, str], str] | None = None
    for n in names:
        path = os.path.join(log_dir, n)
        try:
            stt = os.stat(path)
        except OSError:
            continue
        key = (stt.st_size > NT_LOG_STUB_BYTES, stt.st_mtime, n)
        if best is None or key > best[0]:
            best = (key, path)
    return best[1] if best else None


def _nt_log_stamp_ms(line: str) -> float | None:
    """_nt_log_stamp with the line's milliseconds kept: the order book needs
    them — an Entry fill and the Remove of the position before it can share
    one wall-clock second."""
    base = _nt_log_stamp(line)
    if base is None:
        return None
    ms = line[20:23]
    return base + (int(ms) / 1000.0 if len(line) > 22 and line[19] == ":" and ms.isdigit() else 0.0)


def _nt_log_stamp(line: str) -> float | None:
    """Wall-clock seconds of an NT log line's leading local timestamp."""
    try:
        return time.mktime(time.strptime(line[:19], "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return None


class _LogTail:
    """Incremental reader of an append-only log: whole new lines since the
    last call. The first file is joined at its END (history is not news);
    a later file — NT rolled or a new day — is read from its start."""

    def __init__(self):
        self.path: str | None = None
        self.offset = 0
        self.buf = b""
        # Where each file was left: coming back to one (NinjaTrader wrote a
        # stub, the newest-write pick wandered and returned) resumes there
        # instead of replaying the whole file as news.
        self.offsets: dict[str, int] = {}

    def read(self, path: str | None) -> list[str]:
        if not path:
            return []
        if path != self.path:
            first = self.path is None
            if self.path is not None:
                self.offsets[self.path] = self.offset
            self.path, self.buf = path, b""
            if path in self.offsets:
                self.offset = self.offsets[path]
            else:
                try:
                    self.offset = os.path.getsize(path) if first else 0
                except OSError:
                    self.offset = 0
            if first:
                return []
        try:
            size = os.path.getsize(path)
            if size < self.offset:            # rewritten underneath us: start over
                self.offset, self.buf = 0, b""
            if size == self.offset:
                return []
            with open(path, "rb") as f:
                f.seek(self.offset)
                chunk = f.read(size - self.offset)
        except OSError:
            return []
        self.offset += len(chunk)
        lines = (self.buf + chunk).split(b"\n")
        self.buf = lines.pop()                 # an unfinished line waits for its end
        return [ln.decode("utf-8", "replace").rstrip("\r") for ln in lines]


def _bracket_guard_policy() -> str:
    return str(config_get(BRACKET_GUARD_KEY, "close") or "close").lower()


def _bracket_guard_act(acct: str, instrument: str, key: str, reason: str,
                       exposure: str, now: float, close: bool) -> str | None:
    """Close the leg (a managed account, policy "close") or flag it — once
    per `key` (an OCO group or an order id)."""
    if key in _bracket_guard_seen:
        return None
    _bracket_guard_seen[key] = now
    if len(_bracket_guard_seen) > 256:
        _bracket_guard_seen.pop(min(_bracket_guard_seen, key=_bracket_guard_seen.get), None)
    if close and acct in target_accounts():
        fire_close_position(acct, instrument)
        _pnl_note_close(acct, instrument)
        _dash_set_alert(
            Fore.RED + Style.BRIGHT +
            f"  ⛔  {acct} {instrument}: {reason} — leg closed at market" + Style.RESET_ALL,
            sticky=True)
        logger.warning(f"BRACKET GUARD  account={acct}  {instrument}  {reason}  action=close")
        return "close"
    _dash_set_alert(
        Fore.RED + Style.BRIGHT +
        f"  ⛔  {acct} {instrument}: {reason} — {exposure}" + Style.RESET_ALL, sticky=True)
    logger.warning(f"BRACKET GUARD  account={acct}  {instrument}  {reason}  action=alert")
    return "alert"


def _bracket_guard_event(line: str, now: float | None = None) -> str | None:
    """Act on one NT log line: a rejected ATM bracket order, or a bracket
    fill that OPENED a position.

    Returns what was done — "close", "alert" — or None. The stop's
    rejection handles a leg; the target's refusal into the same OCO group
    two seconds later is the same event and not a second action. A
    bracket fill is remembered until the next position line for that
    account and contract says what it did: Remove or Update closed or
    trimmed a position, as a bracket should; Operation_Add opened one."""
    now = time.time() if now is None else now
    u = _NT_UNKNOWN_SID_RE.search(line)
    if u:
        _nt_unknown_sids[u["sid"]] = _nt_log_stamp(line) or now
        if len(_nt_unknown_sids) > 256:
            _nt_unknown_sids.pop(min(_nt_unknown_sids, key=_nt_unknown_sids.get), None)
        return None
    cf = _NT_CLOSE_FAILED_RE.search(line)
    if cf:
        stamp = _nt_log_stamp(line)
        if stamp is not None and now - stamp > BRACKET_GUARD_MAX_AGE_S:
            return None
        key = f"ntclosefail:{line[:23]}"
        if key in _bracket_guard_seen:
            return None
        _bracket_guard_seen[key] = now
        msg = cf["msg"].strip().rstrip(".")
        _dash_set_alert(
            Fore.RED + Style.BRIGHT +
            f"  ⛔  NinjaTrader: {msg} — NinjaTrader is not executing closes. "
            "Close the position at the broker (web/mobile) and restart NinjaTrader." +
            Style.RESET_ALL, sticky=True)
        logger.error(f"NT CLOSE FAILED  {msg} — NinjaTrader is not executing closes; "
                     "close at the broker and restart NinjaTrader")
        return "alert"
    w = _NT_OIF_RE.search(line)
    if w:
        _fills_note_oif(w["oif"], _nt_log_stamp_ms(line) or now)
        return None
    x = _NT_EXECUTION_RE.search(line)
    if x:
        stamp = _nt_log_stamp_ms(line) or now
        if now - stamp <= FILLS_MAX_AGE_S:          # history is not news
            try:
                _fills_on_execution(x["acct"], x["instr"], float(x["price"]), int(x["qty"]),
                                    x["mp"], x["oid"], stamp, xid=x["xid"])
            except Exception as exc:
                logger.error(f"FILLS  execution line skipped: {exc}")
        return None
    o = _NT_ORDER_STATE_RE.search(line)
    if o and o["name"] == "Entry" and o["state"] in ("Submitted", "Accepted", "Working",
                                                      "Filled", "Partially filled"):
        _fills_bind_order(o["acct"], o["oid"], o["instr"], o["action"], int(o["qty"]),
                          _nt_log_stamp_ms(line) or now)
    if o:
        book = _nt_orders.setdefault((o["acct"], _alias_root(o["instr"]).upper()), {})
        book[o["oid"]] = (o["name"], o["state"], _nt_log_stamp_ms(line) or now, int(o["qty"]), o["action"])
        if len(book) > 48:
            # Forget finished orders first: a Stop resting for hours on a
            # core position is the oldest id, and the one the naked watch needs.
            done = [k for k, v in book.items() if v[1] not in _NT_INFLIGHT_STATES]
            book.pop(min(done or list(book), key=lambda k: book[k][2]), None)
        # no return: a Filled close is also a fill the orphan check below must see
    m = _NT_REJECT_RE.search(line)
    if m:
        stamp = _nt_log_stamp(line)
        if stamp is not None and now - stamp > BRACKET_GUARD_MAX_AGE_S:
            return None
        policy = _bracket_guard_policy()
        if policy == "off":
            return None
        oco = _NT_OCO_RE.search(line)
        key = (oco.group(1) if oco and oco.group(1) else m["oid"])
        instrument = (_nt_contract_aliases(m["instr"]) or [m["instr"]])[0]
        err = _NT_NATIVE_ERR_RE.search(line)
        why = (err.group(1) if err else "rejected").rstrip(".")
        is_stop = _nt_is_stop_name(m["name"])
        return _bracket_guard_act(
            m["acct"], instrument, key, now=now,
            reason=f"NinjaTrader REJECTED the ATM {'stop' if is_stop else 'target'} ({why})",
            exposure="NO STOP on this position" if is_stop else "no target on this position",
            close=is_stop and policy == "close")
    f = _NT_BRACKET_FILL_RE.search(line)
    if f:
        _bracket_fills[(f["acct"], f["instr"])] = (_nt_log_stamp(line) or now, f["oid"], f["name"])
        return None
    p = _NT_POSITION_RE.search(line)
    if p:
        pkey = (p["acct"], _alias_root(p["instr"]).upper())
        pstamp = _nt_log_stamp_ms(line) or now
        signed = int(p["qty"]) * (1 if p["mp"] == "Long" else -1 if p["mp"] == "Short" else 0)
        _nt_position_seen[pkey] = pstamp
        if signed:
            _nt_positions[pkey] = (signed, pstamp, p["instr"])
        else:
            _nt_positions.pop(pkey, None)
            _uncovered_since.pop(pkey, None)
            _nt_flat_seen[pkey] = pstamp
        fill = _bracket_fills.pop((p["acct"], p["instr"]), None)
        if fill is None or p["op"] != "Operation_Add":
            return None
        stamp = _nt_log_stamp(line) or now
        if stamp - fill[0] > BRACKET_GUARD_FILL_WINDOW_S or now - stamp > BRACKET_GUARD_MAX_AGE_S:
            return None
        over_close = fill[2] == "Close"
        if over_close and (
                _nt_stop_qty(p["acct"], p["instr"], 1 if p["mp"] == "Long" else -1) >= int(p["qty"])
                or _nt_entry_filled_within(p["acct"], p["instr"], pstamp, 5.0)):
            # A REVERSEPOSITION: the entry filled first (1-2 s before) and
            # netted the account flat, the new ATM's stop went in, and this
            # Close fill opened the new side (SimTEST 2026-10-16 09:34 and
            # 09:38). Not an orphan — whichever of the two NT logged first.
            return None
        if (p["acct"], _alias_root(p["instr"]).upper()) not in _pnl_open_meta:
            # Nobody's trade — and the trade log should say so, instead of
            # calling the position a chart trade when it shows up.
            _pnl_note_open(p["acct"], p["instr"],
                           ("", "orphan close fill" if over_close else "orphan ATM bracket"))
        policy = _bracket_guard_policy()
        if policy == "off":
            return None
        instrument = (_nt_contract_aliases(p["instr"]) or [p["instr"]])[0]
        opened = f"opened {p['mp'].upper()} {p['qty']} on a flat account"
        return _bracket_guard_act(
            p["acct"], instrument, fill[1], now=now,
            reason=(f"a Close that over-covered {opened}" if over_close
                    else f"an orphaned ATM {fill[2]} {opened}"),
            exposure="this position is nobody's trade",
            close=policy == "close")
    return None

_uncovered_since: dict[tuple[str, str], float] = {}   # (acct, ROOT) -> when it was last seen under-protected


def _naked_watch(now: float | None = None) -> list[str]:
    """Every position NinjaTrader has shown under-protected — less Stop
    quantity working than it holds — for BRACKET_ATTACH_S RUNNING is exposure
    nobody meant: the long 2 with one Stop1 a second close left behind, the
    long 1 after that stop filled, a leg whose ATM never attached. The clock
    starts when the protection goes, not when the position opened, and a
    position in transit is not naked: NinjaTrader strips the bracket 1-3 s
    BEFORE it submits any close, and a reversal's new bracket goes in before
    the new side exists. So a close working on the root, an entry working on
    it, or a close this process wrote within RESET_CLOSE_PENDING_S holds the
    watch off. A managed account's position on a root this app trades is
    closed (policy "close"); anything else is flagged. Returns what was done."""
    now = time.time() if now is None else now
    policy = _bracket_guard_policy()
    if policy == "off":
        return []
    done: list[str] = []
    for (acct, root), (qty, stamp, instr) in list(_nt_positions.items()):
        key = (acct, root)
        covered = _nt_stop_qty(acct, instr, 1 if qty > 0 else -1)
        if covered >= abs(qty):
            _uncovered_since.pop(key, None)
            continue
        since = _uncovered_since.setdefault(key, now)
        if now - since < BRACKET_ATTACH_S:
            continue
        instrument = (_nt_contract_aliases(instr) or [instr])[0]
        if (_nt_close_in_flight(acct, instrument, since - 2.0)
                or _nt_entry_in_flight(acct, instrument)
                or _close_pending(acct, instrument)):
            continue
        seen_key = f"naked:{acct}:{root}:{qty}:{int(since)}"
        if seen_key in _bracket_guard_seen:
            continue
        meta = _pnl_open_meta.get(key) or {}
        ours = bool(_ledger_entries(acct, instrument)) or bool(meta.get("strategies"))
        side = "LONG" if qty > 0 else "SHORT"
        # What NinjaTrader DOES show open on the root, so a stop under a name
        # or state this watch does not know (2026-10-30: SimStop1 'Trigger
        # pending') is in the log beside the action it caused.
        shown = [f"{name} '{state}' x{q} {a}".rstrip()
                 for name, state, _s, q, a in list((_nt_orders.get(key) or {}).values())
                 if state in _NT_INFLIGHT_STATES]
        if shown:
            logger.warning(f"BRACKET GUARD  account={acct}  {instrument}  orders NinjaTrader shows "
                           f"open on this root: {'; '.join(shown)}")
        act = _bracket_guard_act(
            acct, instrument, seen_key, now=now,
            reason=(f"{side} {abs(qty)} has {covered} contract{'s' if covered != 1 else ''} "
                    f"of stop working after {now - since:.0f}s"),
            exposure=f"{abs(qty) - covered} contract{'s' if abs(qty) - covered != 1 else ''} with NO STOP",
            close=policy == "close" and ours)
        if act:
            done.append(act)
    return done


def _close_ack_watch(now: float | None = None) -> list[str]:
    """A close this process wrote (a signal's exit, the naked watch, the
    web UI) that NinjaTrader has not proven done after CLOSE_ACK_S, while
    its log — in view and current — shows NO Close order on that root since
    the file went out, is a NinjaTrader that is not acting on orders.
    2026-11-03 23:35: the ATM bracket never left NT, Chart Trader's closes
    produced no order, and this app's CLOSEPOSITION "timed out" — the only
    way out was the broker's own web page. Say so, once per close, in red.
    Returns the (account, root) pairs flagged."""
    now = time.time() if now is None else now
    if not _nt_tail_alive(now):
        return []
    flagged: list[str] = []
    for (acct, root), (stamp, shown, targeted, sids) in list(_closes_dispatched.items()):
        age = now - stamp
        if age < CLOSE_ACK_S or not shown:
            continue
        key = (acct, root, stamp)
        if key in _close_ack_alerted:
            continue
        if not _close_pending(acct, root, now):          # proven done meanwhile
            continue
        if _nt_close_in_flight(acct, root, stamp - 2.0) is not False:
            continue                                     # NT has a Close in hand, or no log view
        logged = _nt_orders.get((acct, root)) or {}
        if any(name.startswith("Close") and seen >= stamp - 2.0
               for name, _state, seen, _qty, _action in list(logged.values())):
            continue                                     # NT logged a Close (any state) for it
        _close_ack_alerted[key] = now
        if len(_close_ack_alerted) > 64:
            _close_ack_alerted.pop(min(_close_ack_alerted, key=_close_ack_alerted.get), None)
        _dash_set_alert(
            Fore.RED + Style.BRIGHT +
            f"  ⛔  {acct} {root}: NinjaTrader has not acted on the close sent {age:.0f}s ago "
            "(no Close order in its log). If NinjaTrader is frozen, close the position at "
            "the broker (web/mobile) and restart NinjaTrader." + Style.RESET_ALL, sticky=True)
        logger.error(f"CLOSE UNACKNOWLEDGED  account={acct}  {root}  sent {age:.0f}s ago — "
                     "NinjaTrader logged no Close order; close at the broker, restart NinjaTrader")
        flagged.append(f"{acct}:{root}")
    return flagged


async def bracket_guard_task():
    """Tail NinjaTrader's log for rejected ATM bracket orders.

    Reads only what NT appended since the last look, off the event loop;
    a quiet second costs one stat. Idle until an output directory names
    the NinjaTrader folder."""
    global _nt_tail_seen
    tail = _LogTail()
    path = None
    polls = 0
    while not shutdown.is_set():
        try:
            await asyncio.sleep(BRACKET_GUARD_POLL_S)
        except asyncio.CancelledError:
            return
        try:
            if path is None or polls % 15 == 0:
                log_dir = _nt_log_dir()
                path = _nt_log_file(log_dir) if log_dir else None
            polls += 1
            if not path:
                continue
            try:
                for line in await asyncio.to_thread(tail.read, path):
                    try:
                        _bracket_guard_event(line)
                    except Exception as exc:
                        logger.error(f"BRACKET GUARD  line skipped: {exc}")
            finally:
                _nt_tail_seen = time.time()
            _naked_watch()
            _close_ack_watch()
        except Exception as exc:
            logger.error(f"BRACKET GUARD  {exc}")


def close_account_positions(account: str) -> list[str]:
    """Close every open position on one account.

    When the SocketTraderBridge AddOn is connected, sends a single
    FLATTEN command over the bridge — NT calls `account.Flatten(...)`
    natively, no file-format fragility, no contract-name-alias dance.
    The file-based CLOSEPOSITION path is retained as a fallback for
    when the bridge is disabled or unreachable.

    In either path, cancels working orders first so a pending entry
    can't refill during the close.
    """
    if not account:
        return []
    try:
        for p in ((_bridge_snapshot() or _snap_latest_ok or {}).get("positions") or []):
            if p["account"] == account and p["qty"]:
                _note_close_dispatched(account, _alias_root(p["instrument"]).upper(),
                                       p["qty"], p["qty"])
    except Exception as exc:
        logger.error(f"CLOSE REGISTRY  flatten of {account} not recorded: {exc}")

    # One state read serves both the cancel-by-id sweep and the inventory
    # below — the same dump used to be requested twice, back to back, and
    # through the shared stream it is usually already in hand (see
    # _flatten_snapshot). None without the stream: each step queries.
    snap = _flatten_snapshot()

    # Cancel this account's working orders first so a pending entry can't
    # refill after we close. Scoped by order ID — never CANCELALLORDERS,
    # which NT applies globally across all accounts and connections.
    fire_cancel_account_orders(account, snap)
    # Those cancels also void any opening writes still registered as
    # in-flight — a phantom row here would keep re-triggering closes —
    # and a whole-account flatten voids every strategy attribution too.
    _clear_inflight_opens(account)
    _ledger_clear(account)

    closed: set[str] = set()

    # Capture what WAS open so the caller sees the same "Closed: ..."
    # list regardless of which path executed the flatten.
    try:
        positions = (_snapshot_positions(snap, account) if snap is not None
                     else query_nt_positions(account, nt_port))
        for instrument, qty in positions.items():
            if qty != 0 and instrument:
                closed.add(instrument)
    except Exception as e:
        logger.error(f"close_account_positions {account}  query error: {e}")
    # session_contracts is global — every account's instruments, including
    # other accounts' micro conversions. Using it wholesale made a
    # single-account close fire for contracts that account never traded and
    # report them as closed. Keep it only as a safety net for markets this
    # account is actually in, matched on the underlying so a micro/full
    # mismatch still counts.
    live_roots = {_underlying_root(c) for c in closed}
    for contract in session_contracts:
        if not contract:
            continue
        if not live_roots or _underlying_root(contract) in live_roots:
            closed.add(contract)

    # Preferred path: flatten through the AddOn bridge, which calls NT's
    # native account.Flatten() — no order-instruction file, so none of the
    # contract-name-format fragility that the file path has to work around.
    # Scoped to THIS account so the leader-first ordering in
    # close_all_open_positions still holds.
    # Only an ACKNOWLEDGED bridge flatten may skip the file path. Anything
    # else — no ack, refused, unauthenticated, AddOn wedged — must fall
    # through, because returning here while nothing closed would report a
    # successful flatten on a position that is still open.
    if bridge_send_command({"cmd": "flatten", "account": account}):
        logger.info(f"FLATTEN via bridge  account={account}  contracts={sorted(closed)}")
        return sorted(closed)
    if live_bridge_enabled:
        logger.warning(f"FLATTEN  bridge unconfirmed for {account} — "
                       "falling back to CLOSEPOSITION files")

    # Fallback: file-based CLOSEPOSITION per instrument, used whenever the
    # bridge is disabled, unreachable, or did not acknowledge.
    # `closed` is already de-duplicated (it is a set), so a contract that
    # appears in both the live-position query and session_contracts gets
    # exactly one CLOSEPOSITION write.
    for instrument in sorted(closed):
        fire_close_position(account, instrument)

    return sorted(closed)


def close_all_open_positions() -> list[str]:
    """Flatten every open position across all copy-trade target accounts.

    Safety-first: a session stop/target or manual close-all flattens every
    account the signal is copied to, not just the primary. Returns the union
    of contracts closed across accounts (single-account mode falls back to
    just the primary via target_accounts()).

    ORDER IS LOAD-BEARING — the leader is flattened FIRST, sequentially.
    target_accounts() puts the leader at the head of the list; do not
    reorder it and do not parallelise this loop. Rithmic's trade copier
    documents the hazard verbatim ("Always cancel the orders from the
    Leader Account first... If an order is canceled from a Follower
    account before canceling from the Leader Account, it may result in an
    unintended reverse position"), and an unintended position on one
    account while others sit the other way is exactly the cross-account
    hedge prop firms liquidate for.
    """
    all_closed: set[str] = set()
    for account in target_accounts():
        for contract in close_account_positions(account):
            all_closed.add(contract)
    return sorted(all_closed)


# ---------- Manual trading (terminal O key + web UI) ----------
# A manual order is a locally-built PLACE signal pushed through the SAME
# pipeline as a publisher signal: plan_signal_legs → per-account profiles
# (symbol filter, size, qty, ATM override, AI gate) → copy-trade fan-out and
# the round-robin rotation all apply. Manual orders always carry an ATM
# template and a unique signal id, and they respect session locks — but NOT
# pause, which only mutes the publisher: typing an order is deliberate.
_manual_seq = 0
_last_manual: dict = {"instrument": "", "qty": 1}


def build_manual_signal(side, instrument, qty, order_type: str = "market",
                        limit_price=None, atm: str = ""
                        ) -> tuple[str | None, str | None]:
    """Build a canonical manual PLACE signal. Returns (signal, error)."""
    global _manual_seq
    side_l = str(side or "").strip().lower()
    if side_l in ("long", "buy", "b"):
        action = "BUY"
    elif side_l in ("short", "sell", "s"):
        action = "SELL"
    else:
        return None, f"unknown side '{side}' — use long/short"
    instr = sanitize_ati(str(instrument or "").strip().upper())
    if not instr or " " not in instr:
        return None, "instrument needs an expiry, e.g. 'NQ 09-26'"
    try:
        qty_i = int(str(qty).strip())
    except (TypeError, ValueError):
        return None, f"invalid contract count '{qty}'"
    if not 1 <= qty_i <= 1000:
        return None, "contracts must be 1-1000"
    otype_l = str(order_type or "").strip().lower()
    limit_field = ""
    if otype_l in ("market", "m", "mkt"):
        otype = "MARKET"
    elif otype_l in ("limit", "l", "lmt"):
        otype = "LIMIT"
        try:
            price = float(str(limit_price).strip())
        except (TypeError, ValueError):
            return None, "limit orders need a price"
        if not math.isfinite(price) or price <= 0:
            return None, "limit price must be a positive number"
        limit_field = f"{price:.10g}"
    else:
        return None, f"unknown order type '{order_type}' — use market/limit"
    atm_name = sanitize_ati(str(atm or atm_strategy or "").strip())
    if not atm_name:
        return None, "no ATM template — set the session strategy first"
    if not validate_strategy(atm_name):
        return None, f"ATM template '{atm_name}' not installed"
    if micro_mode:
        instr = to_micro_instrument(instr)
    _manual_seq += 1
    sig_id = f"man{time.strftime('%H%M%S')}n{_manual_seq}"
    parts = ["PLACE", active_account or "", instr, action, str(qty_i), otype,
             limit_field, "", "DAY", "", "", atm_name, sig_id]
    err = validate_signal(parts)
    if err:
        return None, err
    return ";".join(parts), None


async def submit_manual_trade(side, instrument, qty, order_type: str = "market",
                              limit_price=None, atm: str = "",
                              source: str = "Manual"
                              ) -> tuple[bool, str]:
    """Fire a manual order through the normal dispatch pipeline.

    Returns (ok, message) for the terminal and web UI alike. Session locks
    block it; pause does not (pause mutes the publisher, not the trader).

    `source` names the surface that fired it and becomes the trade's label
    on the P&L calendar, so hand-fired trades stay separable by where they
    came from instead of collapsing into one bucket.

    The ATM template is also the order's STRATEGY NAME: a ticket order
    placed under 'NQ-Sides' is an NQ-Sides entry to every per-account
    scoped rule and to the global strategy → symbol filter, exactly like a
    publisher signal carrying that name in field 11. Without it no scoped
    rule could ever match a manual order, so an account whose default is
    entries-off refused every ticket order — including one placed under a
    strategy its rules let through.
    """
    global signal_count
    if hard_stopped:
        return False, "session hard-locked — manual trading disabled"
    if not tradeable_accounts():
        return False, "every account is stopped for the session"
    if not is_trade_ready():
        return False, "system not ready — check directory, account and strategy"
    signal, err = build_manual_signal(side, instrument, qty, order_type,
                                      limit_price, atm)
    if err:
        return False, err
    atm_name = signal.split(";")[11]   # validated by build_manual_signal
    plans, skipped = plan_signal_legs(signal, pub_strategy=atm_name,
                                      manual=True, source=source)
    if not plans:
        why = ", ".join(f"{a}: {r}" for a, r in skipped[:3]) or "no eligible accounts"
        return False, f"no legs to fire — {why}"
    signal_count += 1
    _dash_add_signal(format_signal(signal, signal_count, tag="MANUAL"))
    sig_id = signal.split(";")[-1]
    # From the shared stream: the write below never waits on a NinjaTrader
    # dump of its own (0.3–4 s live, on every click) — every account's
    # pre-position comes from the dump already in hand.
    pre = await asyncio.to_thread(_pre_positions, plans)
    written = await execute_plans(plans, sig_id)
    scheduled = [p["account"] for p in plans if p["deferred"]]
    if not written and not scheduled:
        return False, "no order file written — check the output directory"
    _note_contract(signal)
    _register_confirms(plans, written, sig_id, pre)
    p = signal.split(";")
    desc = f"MANUAL {p[3]} {p[4]} {p[2]} {p[5]}" + (f" @ {p[6]}" if p[6] else "")
    bits = [f"→ {len(written)} account{'s' if len(written) != 1 else ''}"]
    if scheduled:
        bits.append(f"{len(scheduled)} deferred")
    if skipped:
        bits.append(f"{len(skipped)} skipped")
    msg = f"{desc}  {' · '.join(bits)}"
    logger.info(f"{msg}  written={written}  deferred={scheduled}  skipped={skipped}")
    _dash_set_alert(Fore.GREEN + f"  ✔  {msg}" + Style.RESET_ALL)
    return True, msg


async def manual_trade_menu():
    """Terminal manual-order ticket (O key)."""
    global awaiting_user_input
    if hard_stopped:
        _dash_set_alert(Fore.RED + "  ⛔  Hard stop locked — manual trading disabled."
                        + Style.RESET_ALL)
        return
    awaiting_user_input = True
    show_cursor()
    try:
        micro_note = "micros ON — instrument auto-converts" if micro_mode else "micros off"
        _prof_box("MANUAL ORDER", [
            f"Leader {active_account or '—'} + copy/round-robin fan-out",
            f"ATM default: {atm_strategy or '—'} · {micro_note}",
            "Profiles (symbol filter, size, qty, AI) still apply.",
        ], ["ENTER on SIDE cancels."])
        raw_side = (await _ask_line("SIDE  [b]uy-long / [s]ell-short")).lower()
        if not raw_side:
            print(Fore.WHITE + Style.DIM + "  Cancelled." + Style.RESET_ALL)
            return
        default_instr = _last_manual["instrument"] or next(iter(sorted(session_contracts)), "")
        hint = f" [{default_instr}]" if default_instr else " e.g. NQ 09-26"
        instr = (await _ask_line(f"INSTRUMENT{hint}")) or default_instr
        qty = (await _ask_line(f"CONTRACTS [{_last_manual['qty']}]")) or _last_manual["qty"]
        otype = (await _ask_line("TYPE  [m]arket / [l]imit  [m]")).lower() or "m"
        price = None
        if otype.startswith("l"):
            price = await _ask_line("LIMIT PRICE")
        atm = (await _ask_line(f"ATM TEMPLATE [{atm_strategy}]")) or ""
        preview, err = build_manual_signal(raw_side, instr, qty, otype, price, atm)
        if err:
            print(Fore.YELLOW + f"  ⚠  {err}" + Style.RESET_ALL)
            return
        pp = preview.split(";")
        n_extra = len(target_accounts()) - 1
        fan = f" (+{n_extra} more account{'s' if n_extra != 1 else ''})" if n_extra else ""
        confirm = (await _ask_line(
            f"SUBMIT {pp[3]} {pp[4]} {pp[2]} {pp[5]}"
            + (f" @ {pp[6]}" if pp[6] else "") + f" · ATM {pp[11]}{fan}? [y/N]")).lower()
        if confirm != "y":
            print(Fore.WHITE + Style.DIM + "  Cancelled." + Style.RESET_ALL)
            return
        ok, msg = await submit_manual_trade(raw_side, instr, qty, otype, price,
                                            atm, source="Terminal")
        if ok:
            _last_manual["instrument"] = str(instr).strip().upper()
            try:
                _last_manual["qty"] = max(1, int(str(qty).strip()))
            except ValueError:
                pass
            print(Fore.GREEN + f"  ✔  {msg}" + Style.RESET_ALL)
        else:
            print(Fore.YELLOW + f"  ⚠  {msg}" + Style.RESET_ALL)
    finally:
        awaiting_user_input = False


def add_pending_confirm(signal_text: str, sig_id: str | None, instrument: str, action: str,
                        pre_pos: int = 0, account: str | None = None,
                        expect: int | float | None = None,
                        delta: int | float | None = None):
    """Register one written leg for post-trade confirmation on the account
    it was written to (the leader when `account` is omitted). `expect` is the
    signed position the leg should leave once filled; a book showing MORE
    than that is an overfill, not a confirmation."""
    acct = account or active_account
    pre_balance = session_current_balances.get(acct) if acct else None
    cmd = signal_text.split(";", 1)[0].strip().upper()
    with _confirms_lock:
        if len(_pending_confirms) >= MAX_PENDING_CONFIRMS:
            _pending_confirms.pop(0)  # drop oldest
        _pending_confirms.append({
            "signal": signal_text,
            "id": sig_id,
            "account": acct,
            "entry": cmd in ("PLACE", "REVERSEPOSITION"),
            "instrument": instrument,
            "action": action,
            "ts": time.time(),
            "pre_pos": pre_pos,
            "pre_balance": pre_balance,
            "expect": expect,
            "delta": delta,
        })


def _confirm_snapshot() -> dict | None:
    """The newest dump the stream has, without waiting for a fresher one.

    The verdict below compares each dump's request time with each order's
    write time, so an old dump defers instead of misleading — and the
    balance monitor, which calls this every cycle, is not held for the
    wait _stream_snapshot would spend on a NinjaTrader too slow to finish
    a dump. None without the stream: the caller then queries directly."""
    bridged = _bridge_snapshot()
    if bridged is not None:
        return bridged
    return _snap_latest if snapshot_poller_running() else None


def check_pending_confirms():
    """Check pending legs for a fill via position or balance change — on the
    account each leg was written to, not only the leader (31 follower-only
    entries in the live log had no fill check at all).

    Called every balance poll cycle. Position delta catches trades that
    stay open; cash-balance delta catches fast round-trips where the ATM
    stop/target closes the fill before any poll sees the open position.
    One snapshot read serves every account in the batch.

    A fill is evidence whichever dump shows it. A MISSING fill is not: a
    dump requested before NinjaTrader had the order says nothing about it,
    and a cut-off dump can simply lack the position. Live log, Oct 8: 13 of
    13 "no fill" verdicts were fills that showed 11–25 s after the write,
    each judged from a dump 9–11 s old. So the no-fill verdict waits for a
    complete dump requested CONFIRM_TIMEOUT after the write, and gives up
    as UNVERIFIED — never UNCONFIRMED — when none comes in time.
    """
    if not _pending_confirms:
        return

    snap = _confirm_snapshot()
    positions_by_account: dict[str, dict[str, int]] = {}
    multi = len(target_accounts()) > 1
    now = time.time()
    # A direct query is live and whole; a dump speaks for the moment it was
    # requested, and only a complete one can vouch for an absence.
    seen_ts = now if snap is None else snap["req_ts"]
    whole = snap is None or bool(snap.get("ok"))
    still_pending = []

    with _confirms_lock:
        for entry in _pending_confirms:
            elapsed = now - entry["ts"]
            instrument = entry["instrument"]
            acct = entry.get("account") or active_account or ""
            pre_pos = entry["pre_pos"]
            pre_balance = entry.get("pre_balance")
            positions = positions_by_account.get(acct)
            if positions is None:
                positions = (_snapshot_positions(snap, acct) if snap is not None
                             else query_nt_positions(acct, nt_port))
                positions_by_account[acct] = positions
            cur_pos = _position_qty(positions, instrument)
            cur_balance = session_current_balances.get(acct)
            label = f"[{acct}] " if multi else ""

            pos_changed = cur_pos != pre_pos
            balance_changed = (
                pre_balance is not None
                and cur_balance is not None
                and abs(cur_balance - pre_balance) > 0.01
            )

            if pos_changed or balance_changed:
                expect = entry.get("expect")
                allowed = None
                if pos_changed and isinstance(expect, (int, float)):
                    # Other entries of this account on the same root still
                    # pending explain contracts too: two strategies stacking
                    # 1 + 1 is not an overfill.
                    root = _alias_root(instrument).upper()
                    others = sum(e.get("delta") or 0 for e in _pending_confirms
                                 if e is not entry and e.get("account") == acct
                                 and isinstance(e.get("delta"), (int, float))
                                 and _alias_root(e.get("instrument") or "").upper() == root)
                    allowed = max(abs(expect), abs(expect + others))
                if allowed is not None and abs(cur_pos) > allowed:
                    # More contracts than this entry placed: a reset's two
                    # closes both filling (2026-10-16 02:50, pos -1→2 on a
                    # 1-lot buy) looks exactly like a fill to a plain "did
                    # it change" check. It is not a confirmation.
                    detail = f"pos: {pre_pos}→{cur_pos}  expected {expect:+g}"
                    _dash_set_alert(
                        Fore.RED + Style.BRIGHT +
                        f"  ⛔  {label}OVERFILL {instrument} {entry['action']}  {detail} — "
                        "more contracts than this entry placed; check NinjaTrader" +
                        Style.RESET_ALL, sticky=True)
                    logger.warning(f"OVERFILL  id={entry['id']}  account={acct}  {instrument}  "
                                   f"{entry['action']}  {detail}  elapsed={elapsed:.1f}s")
                    continue  # drop from pending
                if pos_changed:
                    detail = f"pos: {pre_pos}→{cur_pos}"
                else:
                    delta = cur_balance - pre_balance
                    detail = f"round-trip  balance: ${delta:+.2f}"
                _dash_set_alert(
                    Fore.GREEN +
                    f"  ✔  {label}FILLED {instrument} {entry['action']}  {detail}" +
                    Style.RESET_ALL)
                logger.info(f"CONFIRMED  id={entry['id']}  account={acct}  {instrument}  "
                            f"{entry['action']}  {detail}  "
                            f"elapsed={elapsed:.1f}s")
                continue  # drop from pending

            if elapsed < CONFIRM_TIMEOUT:
                still_pending.append(entry)
                continue

            if not (whole and seen_ts - entry["ts"] >= CONFIRM_TIMEOUT):
                # Past the wait by the clock, but nothing NinjaTrader was
                # asked for since the order has had its say yet.
                if elapsed < CONFIRM_GIVE_UP_S:
                    still_pending.append(entry)
                    continue
                _dash_set_alert(
                    Fore.YELLOW + Style.DIM +
                    f"  ⚠  {label}Fill unverified for {instrument} — no complete "
                    f"NinjaTrader snapshot since the order ({elapsed:.0f}s)" +
                    Style.RESET_ALL)
                logger.warning(f"UNVERIFIED  id={entry['id']}  account={acct}  {instrument}  "
                               f"{entry['action']}  no complete snapshot taken after "
                               f"the order  elapsed={elapsed:.1f}s")
                continue  # drop from pending

            # A complete dump taken after the wait shows no position delta
            # and no balance delta.
            _dash_set_alert(
                Fore.YELLOW + Style.DIM +
                f"  ⚠  {label}No fill detected for {instrument} after {CONFIRM_TIMEOUT}s "
                f"(ID: {entry['id']})" + Style.RESET_ALL)
            logger.warning(f"UNCONFIRMED  id={entry['id']}  account={acct}  {instrument}  "
                           f"{entry['action']}  pos unchanged at {pre_pos}, "
                           f"balance unchanged  elapsed={elapsed:.1f}s")
            # The P&L stage is left alone. PNL_STAGED_TTL_S already retires
            # an entry that never becomes a position, handing its parked
            # cost back; dropping it here, on a verdict NinjaTrader's pacing
            # can still overturn, is how every follower leg of Oct 8 lost
            # its strategy name and showed in the trade log as a chart trade.
            continue  # drop from pending

        _pending_confirms.clear()
        _pending_confirms.extend(still_pending)

_TRIP_STATE = {
    ("stop", "hard"):   ("hard_stop",   Fore.RED,   "⛔", "HARD STOP", "Limit", "⇧X=EXIT"),
    ("stop", "soft"):   ("soft_stop",   Fore.RED,   "⛔", "STOP HIT",  "Limit", "P to resume"),
    ("target", "hard"): ("hard_target", Fore.GREEN, "🎯", "TARGET HIT", "Target", "⇧X=EXIT"),
    ("target", "soft"): ("soft_target", Fore.GREEN, "🎯", "TARGET HIT", "Target", "P to resume"),
}


async def _trip_account(account: str, mode: str, kind: str, pnl: float, limit: float):
    """Lock one account after its session stop/target is hit and flatten it.

    mode is "hard" (locked for the session) or "soft" (resumable via P).
    kind is "stop" or "target". Only the tripped account is flattened —
    other copy-trade accounts keep running. A leading label ("[Sim101] ")
    is shown when more than one account is in play so the user knows which.
    """
    mode = mode if mode in ("hard", "soft") else "soft"
    account_stops[account] = mode
    state, colour, icon, title, limit_word, hint = _TRIP_STATE[(kind, mode)]

    # to_thread: this does up to three blocking NT round-trips, and running
    # them on the event loop stalls signal intake and every other account's
    # risk poll at exactly the moment a limit has tripped.
    closed = await asyncio.to_thread(close_account_positions, account)

    # CONFIRM the flatten. balance_monitor skips accounts already in
    # account_stops, so this account is never looked at again — if the close
    # missed a leg (truncated dump, rejected order), that position would run
    # unmanaged for the rest of the session against the other accounts.
    still = await verify_flat([account])
    if still:
        detail = ", ".join(
            p["instrument"] if p["instrument"] == "UNVERIFIED"
            else f"{p['qty']:+d} {p['instrument']}" for p in still)
        logger.warning(f"TRIP FLATTEN INCOMPLETE  account={account}  {detail}")
        await asyncio.to_thread(close_account_positions, account)   # one retry
        still = await verify_flat([account])
    if still:
        _dash_set_alert(
            Fore.RED + Style.BRIGHT +
            f"  ⛔  {account} STOPPED BUT NOT FLAT — close it in NinjaTrader now"
            + Style.RESET_ALL, sticky=True)
        logger.error(f"TRIP FLATTEN FAILED  account={account}  still open")

    close_str = ", ".join(closed) if closed else "none"

    multi = len(target_accounts()) > 1
    who = f"[{account}] " if multi else ""
    _dash_set_alert(
        colour + Style.BRIGHT +
        f"  {icon}  {who}{title}  P&L: ${pnl:+,.2f}  {limit_word}: ${limit:+,.2f}  "
        f"Closed: {close_str}  — {hint}" + Style.RESET_ALL,
        sticky=True)
    logger.info(
        f"{title} ({mode})  account={account}  kind={kind}  pnl={pnl:.2f}  "
        f"limit={limit}  closed={closed}")
    if mode == "hard":
        save_session_state()


def _recompute_session_lock():
    """Refresh the session-aggregate lock flags from per-account stops.

    hard_stopped / soft_stopped remain the session-level view the header,
    keyboard and listen loop read: the session is hard-locked only when
    EVERY target account is hard-stopped, and once every account has
    stopped (soft or hard) the whole session pauses and its header state
    reflects the strongest lock in effect.
    """
    global hard_stopped, soft_stopped, paused
    targets = target_accounts()
    if not targets:
        hard_stopped = False
        soft_stopped = False
        return
    all_stopped = all(a in account_stops for a in targets)
    hard_stopped = all(account_stops.get(a) == "hard" for a in targets)
    soft_stopped = all_stopped and not hard_stopped
    if all_stopped:
        paused = True
        set_session_state("hard_stop" if hard_stopped else "soft_stop")
# ---------- Live P&L bridge consumer (optional SocketTraderBridge AddOn) ----------
_live_bridge_connected = False
_live_bridge_last_data_ts: float = 0.0  # wall-clock seconds of last parsed line

async def live_bridge_task():
    """Maintain a streaming connection to the SocketTraderBridge AddOn.

    When connected, feeds `equity` (cash + unrealized) from the AddOn's
    JSON stream into session_current_balances[active_account] so the
    existing balance_monitor trips stops/targets mid-trade, and caches
    every full state line as the live book (_bridge_ingest_book) so a
    prop entry can skip its pre-entry ATI snapshot when the book proves
    there is nothing to close. Falls back silently to ATI CashValue
    polling (via balance_monitor) whenever the AddOn is disabled,
    unreachable, or stale.

    Reconnects with exponential backoff up to 30s so NT restarts,
    temporary network hiccups, or AddOn recompiles auto-recover.
    """
    global _live_bridge_connected, _live_bridge_last_data_ts
    backoff = 1.0
    stale_seconds = 12.0  # no data in this long → drop + reconnect

    while not shutdown.is_set():
        if not live_bridge_enabled:
            await asyncio.sleep(2.0)
            backoff = 1.0
            continue

        host = _nt_host(nt_port)
        port = live_bridge_port
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port), timeout=3.0)
        except (OSError, asyncio.TimeoutError) as exc:
            _live_bridge_connected = False
            # Say something. This path used to be completely silent, so a
            # blocked port (Windows Firewall drops WSL traffic to 36984 by
            # default) produced a session log with no bridge lines at all —
            # indistinguishable from the feature being switched off. Log the
            # first failure and then only on each backoff step, so a long
            # outage does not flood the log.
            if backoff <= 1.0 or backoff >= 30.0:
                logger.warning(
                    f"live bridge unreachable at {host}:{port} — "
                    f"{type(exc).__name__}: {exc or 'timed out'}. "
                    "If NinjaTrader is running with the AddOn compiled, this is "
                    "usually the Windows Firewall blocking the port.")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30.0)
            continue

        try:
            writer.write(bridge_auth_line())
            await writer.drain()
        except OSError:
            _live_bridge_connected = False
            try:
                writer.close()
            except OSError:
                pass
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30.0)
            continue

        # NOT connected yet: the auth write only proves the kernel took
        # the bytes. A rejected token looks exactly like a clean EOF, so
        # the flag flips only once a line actually comes back — otherwise
        # bridge_send_command would think it had a live bridge.
        got_data = False
        if backoff <= 1.0:
            logger.info(f"live bridge socket open → {host}:{port} (awaiting auth)")

        try:
            while not shutdown.is_set():
                try:
                    line = await asyncio.wait_for(
                        reader.readline(), timeout=stale_seconds)
                except asyncio.TimeoutError:
                    logger.info("live bridge stale — reconnecting")
                    break
                if not line:
                    if not got_data:
                        # Closed before sending anything: the AddOn refused
                        # our token (rotated secret, stale AddOn, or no
                        # token file). Said on the first refusal and at each
                        # backoff step only — on 2026-10-27 this line and
                        # the "socket open" one were written 23,000 times
                        # in 16 s and rotated three log files of trading
                        # history out of existence, because the reconnect
                        # below never waited.
                        if backoff <= 1.0 or backoff >= 30.0:
                            logger.warning(
                                "live bridge closed before any data — token rejected? "
                                "Re-check the AddOn has SocketTraderBridge.token and "
                                f"was recompiled. (retrying every {min(backoff * 2, 30.0):.0f}s)")
                    else:
                        logger.info("live bridge EOF — reconnecting")
                    break
                if not got_data:
                    got_data = True
                    _live_bridge_connected = True
                    backoff = 1.0
                    logger.info("live bridge authenticated and streaming")
                    # NT is reachable — pull the front months it would
                    # trade per root, so signal-time month correction is a
                    # pure map lookup (see refresh_front_months).
                    asyncio.create_task(_front_months_sync())
                elif _front_months_attempt_date != datetime.now(ET).strftime("%Y-%m-%d"):
                    # New ET day mid-session: contracts roll while the app
                    # runs, so re-sync once per day off the stream's own
                    # traffic (bounded by the attempt date, success or not).
                    asyncio.create_task(_front_months_sync())
                try:
                    obj = json.loads(line.decode("utf-8", errors="ignore"))
                except (ValueError, json.JSONDecodeError):
                    continue
                _live_bridge_last_data_ts = time.time()
                accts = obj.get("accounts") if isinstance(obj, dict) else None
                if not accts:
                    continue
                _bridge_ingest_book(accts)
                _fills_note_point_values(obj)
                for a in accts:
                    name = a.get("name")
                    if not name:
                        continue
                    eq = a.get("equity")
                    if eq is None:
                        continue
                    # Only drive session_current_balances for the active
                    # account — other accounts still get CashValue from
                    # balance_monitor, which is enough for their display.
                    # _ingest_balance quarantines the equity:0 heartbeats NT
                    # keeps streaming while its broker connection is down.
                    if name == active_account:
                        _ingest_balance(name, eq, "bridge")
        except asyncio.CancelledError:
            try: writer.close()
            except Exception: pass
            _live_bridge_connected = False
            return
        except Exception as e:
            logger.error(f"live_bridge_task error: {e}")
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
            _live_bridge_connected = False
        # Never reconnect in a tight loop: a refused token backs off like
        # an unreachable port (1 → 30 s); a stream that was flowing and
        # dropped (EOF, stale) retries after a second.
        if got_data:
            backoff = 1.0
            await asyncio.sleep(1.0)
        else:
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30.0)


async def balance_monitor():
    """Periodically check account balance and enforce target/stop."""
    global paused, soft_stopped, hard_stopped

    while not shutdown.is_set():
        try:
            await asyncio.sleep(BALANCE_POLL_INTERVAL)
        except asyncio.CancelledError:
            return

        try:
            if not active_account:
                continue

            # Poll balances for status bar + realized-cash fallback. When
            # the live bridge AddOn is streaming, it owns the active
            # account's entry in session_current_balances (equity, not
            # cash) so mid-trade unrealized P&L reaches the stop/target
            # check. Other accounts always get ATI's CashValue.
            all_accounts = await asyncio.to_thread(_accounts_now, BALANCE_POLL_INTERVAL)
            for a in all_accounts:
                if (live_bridge_enabled and _live_bridge_connected
                        and a["name"] == active_account):
                    # Bridge owns `current` for the leader — but a session
                    # baseline can still be missing (NT was down at boot,
                    # then the bridge connected), and without one the
                    # enforcement loop below skips the account taking every
                    # trade. Seed it from the ATI cash reading; the seeder
                    # itself refuses outage zeros and never overwrites.
                    _seed_start_balance(a["name"], a["cash"])
                    continue  # bridge is authoritative for `current` here
                if not _ingest_balance(a["name"], a["cash"], "ATI poll"):
                    continue
                # Late baseline: an account with no start yet (NT was down
                # when the session began) gets one from its first real
                # reading — otherwise it would run all session with no P&L
                # and no stop/target enforcement.
                _seed_start_balance(a["name"], a["cash"])
            refresh_controls()

            # Auto-reset P&L at 4:20 PM ET (futures session boundary)
            global _last_auto_reset_date, _balance_poll_count
            now_et = datetime.now(ET)
            today_str = now_et.strftime("%Y-%m-%d")
            past_reset = ((now_et.hour == SESSION_RESET_HOUR and now_et.minute >= SESSION_RESET_MINUTE)
                          or now_et.hour > SESSION_RESET_HOUR)
            if past_reset and _last_auto_reset_date != today_str:
                _last_auto_reset_date = today_str
                reset_session_pnl()
                _dash_set_alert(
                    Fore.CYAN + Style.BRIGHT + "  🔄  Session P&L auto-reset (4:20 PM ET)" + Style.RESET_ALL)
                logger.info("AUTO RESET  session P&L reset at 4:20 PM ET")

            # Prop accounts must be flat before their firm's close deadline.
            # Spawned, not awaited: the close/verify/retry cycle can take
            # tens of seconds per stuck account, and stalling this loop
            # would suspend stop/target enforcement for every other account
            # at exactly the close. The once-per-day markers inside make
            # re-entry safe; the task guard stops overlapping sweeps.
            global _prop_flat_task
            if _prop_flat_task is None or _prop_flat_task.done():
                _prop_flat_task = asyncio.create_task(
                    _check_prop_flat_by_close(now_et))

            # Periodically persist session state for crash recovery
            _balance_poll_count += 1
            if _balance_poll_count >= SESSION_SAVE_INTERVAL:
                _balance_poll_count = 0
                save_session_state()

            if hard_stopped:
                continue

            # Check if pending signals were filled
            if _pending_confirms:
                await asyncio.to_thread(check_pending_confirms)

            # Per-account risk enforcement: each copy-trade account is
            # governed independently by its own target/stop limits. One
            # account tripping only flattens and locks that account; the
            # others keep trading the signal.
            for acct in target_accounts():
                if acct in account_stops:
                    continue  # already locked (hard) or paused-out (soft)
                if acct not in session_start_balances:
                    # An account whose cash legitimately reads ~$0.00 never
                    # seeds a baseline (the zero-refusing seeder cannot
                    # tell it from an outage artifact), so its stop/target
                    # would silently never be enforced. Losing enforcement
                    # must at least be visible: warn once per session when
                    # limits are configured and the feed is alive.
                    if (acct in session_current_balances
                            and acct not in _balance_suspect_since
                            and acct not in _no_baseline_warned):
                        limits = get_account_limits(acct)
                        if limits["target"] or limits["stop"]:
                            _no_baseline_warned.add(acct)
                            logger.warning(
                                f"NO BASELINE  {acct} has limits configured but no "
                                "session baseline (balance reads ~$0.00) — "
                                "stop/target NOT enforced until a nonzero reading")
                            _dash_set_alert(
                                Fore.YELLOW + f"  ⚠  {acct}: no session baseline "
                                "($0.00 balance) — its stop/target is NOT "
                                "enforced until NT reports a nonzero balance."
                                + Style.RESET_ALL, sticky=True)
                    continue
                current = session_current_balances.get(acct)
                if current is None:
                    continue
                limits = get_account_limits(acct)
                if limits["target"] == 0 and limits["stop"] == 0:
                    continue

                # Transfers netted out: a deposit counted as profit pushes a
                # real loss out of the stop's reach, and trips a target that
                # was never traded for.
                pnl = session_pnl(acct, current, risk=True)

                # Check stop (loss limit)
                if limits["stop"] != 0 and pnl <= limits["stop"]:
                    await _trip_account(
                        acct, limits["stop_mode"], "stop", pnl, limits["stop"])
                # Check target (profit goal)
                elif limits["target"] != 0 and pnl >= limits["target"]:
                    await _trip_account(
                        acct, limits["target_mode"], "target", pnl, limits["target"])

            _recompute_session_lock()
        except Exception as e:
            logger.error(f"balance_monitor error: {e}")


async def prompt_limits():
    """Prompt user to set session target/stop for any copy-trade account.

    With followers configured, first asks which account the limits apply
    to — the leader, one follower, or ALL target accounts at once. Before
    this picker existed, limits could only ever be attached to the leader,
    so followers ran without any session risk cap.
    """
    global awaiting_user_input, soft_stopped
    if not active_account:
        _dash_set_alert(Fore.YELLOW + "  ⚠  Set an account first (press A)." + Style.RESET_ALL)
        return

    _dash_enter_menu()
    awaiting_user_input = True
    show_cursor()

    # Pick the account (leader default). "0" applies the entered limits
    # to every target account.
    targets = target_accounts()
    acct = active_account
    apply_all = False
    if len(targets) > 1:
        print(Fore.CYAN + "\n\r\033[K  Set limits for:" + Style.RESET_ALL)
        print(Fore.CYAN + "\r\033[K    0. ALL accounts (same limits for each)" + Style.RESET_ALL)
        for i, a in enumerate(targets, 1):
            if a == active_account:
                role = "leader"
            elif a in follower_accounts:
                role = "follower"
            elif a in roundrobin_accounts:
                role = "round-robin"
            else:
                role = "account"
            print(Fore.CYAN + f"\r\033[K    {i}. {a}  ({role})" + Style.RESET_ALL)
        sys.stdout.write(Fore.WHITE + f"  ACCOUNT # (ENTER = {active_account}) ▸ " + Style.RESET_ALL)
        sys.stdout.flush()
        raw_a = (await asyncio.to_thread(read_line_raw)).strip()
        if raw_a == "0":
            apply_all = True
        elif raw_a.isdigit() and 1 <= int(raw_a) <= len(targets):
            acct = targets[int(raw_a) - 1]
        elif raw_a:
            print(Fore.YELLOW + f"  ⚠  Invalid choice — using {active_account}." + Style.RESET_ALL)

    limits = get_account_limits(acct)
    start_bal = session_start_balances.get(acct)
    # The balance monitor keeps this current every 3 s; no dump needed.
    current_bal = session_current_balances.get(acct)
    if current_bal is None:
        current_bal = _held_balance(
            acct, await asyncio.to_thread(_account_balance_now, acct))

    _lim_inner = 52
    _lim_title = f"─ SESSION LIMITS ({'ALL ACCOUNTS' if apply_all else acct}) "
    _lim_top_dashes = _lim_inner - len(_lim_title)
    print(Fore.CYAN + f"\n\r\033[K┌{_lim_title}{'─' * _lim_top_dashes}┐" + Style.RESET_ALL)
    if start_bal is not None and current_bal is not None:
        pnl = current_bal - start_bal
        info = f"Balance: ${current_bal:,.2f}  ·  Session P&L: ${pnl:+,.2f}"
        print(Fore.CYAN + f"\r\033[K│  {info.ljust(_lim_inner)}│" + Style.RESET_ALL)
    if limits["target"] or limits["stop"]:
        cur = f"Target: ${limits['target']:+,.2f} ({limits['target_mode']})  ·  Stop: ${limits['stop']:+,.2f} ({limits['stop_mode']})"
        print(Fore.CYAN + f"\r\033[K│  {cur.ljust(_lim_inner)}│" + Style.RESET_ALL)
    print(Fore.CYAN + f"\r\033[K│  {'When a limit is hit, the lockout mode decides:'.ljust(_lim_inner)}│" + Style.RESET_ALL)
    print(Fore.CYAN + f"\r\033[K│  {'soft = pause signals · press P to resume'.ljust(_lim_inner)}│" + Style.RESET_ALL)
    print(Fore.CYAN + f"\r\033[K│  {'hard = flatten all positions · signals off'.ljust(_lim_inner)}│" + Style.RESET_ALL)
    print(Fore.CYAN + f"\r\033[K│  {'Enter 0 to disable. ENTER to keep current.'.ljust(_lim_inner)}│" + Style.RESET_ALL)
    print(Fore.CYAN + f"\r\033[K└{'─' * (_lim_inner + 2)}┘" + Style.RESET_ALL)

    # Target (profit)
    sys.stdout.write(Fore.WHITE + f"  TARGET $ (current: {limits['target']:+,.2f}) ▸ " + Style.RESET_ALL)
    sys.stdout.flush()
    raw_t = await asyncio.to_thread(read_line_raw)
    if raw_t.strip():
        try:
            target = float(raw_t.strip())
            if target < 0:
                print(Fore.YELLOW + "  ⚠  Target must be positive (it's a profit goal). Using absolute value." + Style.RESET_ALL)
                target = abs(target)
        except ValueError:
            print(Fore.YELLOW + "  ⚠  Invalid number — keeping current target." + Style.RESET_ALL)
            target = limits["target"]
    else:
        target = limits["target"]

    # Target mode
    target_mode = limits["target_mode"]
    if target != 0:
        sys.stdout.write(Fore.WHITE + f"  TARGET MODE (current: {limits['target_mode']}) [soft/hard] ▸ " + Style.RESET_ALL)
        sys.stdout.flush()
        raw_tm = await asyncio.to_thread(read_line_raw)
        tm_input = raw_tm.strip().lower()
        if tm_input in ("soft", "s"):
            target_mode = "soft"
        elif tm_input in ("hard", "h"):
            target_mode = "hard"
        elif tm_input:
            print(Fore.YELLOW + f"  ⚠  Invalid mode — keeping {target_mode}." + Style.RESET_ALL)

    # Stop
    sys.stdout.write(Fore.WHITE + f"  STOP $ (current: {limits['stop']:+,.2f}) ▸ " + Style.RESET_ALL)
    sys.stdout.flush()
    raw_s = await asyncio.to_thread(read_line_raw)
    if raw_s.strip():
        try:
            stop = float(raw_s.strip())
            # Positive stop = profit protection — cap at 90% of current P&L
            if stop > 0 and start_bal is not None and current_bal is not None:
                pnl = current_bal - start_bal
                if pnl <= 0:
                    print(Fore.YELLOW + f"  ⚠  Positive stop requires profit. Current P&L: ${pnl:+,.2f}. Use a negative value for loss limit." + Style.RESET_ALL)
                    stop = limits["stop"]
                else:
                    max_stop = round(pnl * 0.9, 2)
                    if stop > max_stop:
                        print(Fore.YELLOW + f"  ⚠  Positive stop capped at 90% of P&L (${max_stop:+,.2f})." + Style.RESET_ALL)
                        stop = max_stop
        except ValueError:
            print(Fore.YELLOW + "  ⚠  Invalid number — keeping current stop." + Style.RESET_ALL)
            stop = limits["stop"]
    else:
        stop = limits["stop"]

    # Stop mode
    stop_mode = limits["stop_mode"]
    if stop != 0:
        sys.stdout.write(Fore.WHITE + f"  STOP MODE (current: {limits['stop_mode']}) [soft/hard] ▸ " + Style.RESET_ALL)
        sys.stdout.flush()
        raw_sm = await asyncio.to_thread(read_line_raw)
        sm_input = raw_sm.strip().lower()
        if sm_input in ("soft", "s"):
            stop_mode = "soft"
        elif sm_input in ("hard", "h"):
            stop_mode = "hard"
        elif sm_input:
            print(Fore.YELLOW + f"  ⚠  Invalid mode — keeping {stop_mode}." + Style.RESET_ALL)

    # Apply to the chosen account, or every target account with "0. ALL".
    # New limits lift a soft (resumable) lockout so the account re-arms
    # against the new numbers; a hard lock stays until reset/exit.
    for a in (targets if apply_all else [acct]):
        set_account_limits(a, target, target_mode, stop, stop_mode)
        if account_stops.get(a) == "soft":
            del account_stops[a]
    soft_stopped = False
    _recompute_session_lock()
    t_label = f"${target:+,.2f} ({target_mode})" if target else "off"
    s_label = f"${stop:+,.2f} ({stop_mode})" if stop else "off"
    who = "ALL accounts" if apply_all else acct
    # Will be visible on alert line after menu exit
    _dash_set_alert(Fore.GREEN + f"  ✔  {who} → Target: {t_label}  ·  Stop: {s_label}" + Style.RESET_ALL)

    awaiting_user_input = False
    _dash_exit_menu()


# ---------- WebSocket listener with reconnection ----------
MAX_BACKOFF = 1800  # 30 minutes in seconds
BACKOFF_START_S = 60  # first step of the Fibonacci schedule (1m, 1m, 2m, 3m, 5m, …)


QUICK_RETRY_S = 3              # first fast retry after an established link drops …
QUICK_RETRY_MIN_UPTIME_S = 30  # … provided the link had lived this long
_quick_retry_s = QUICK_RETRY_S  # current fast-retry wait; grows when the server refuses one
FAST_RETRY_KEY = "fast_retry_s"  # config key holding the learned wait across restarts


def retry_wait(uptime_s: float | None, fib_curr: int,
               quick_s: int | None = None) -> tuple[int, bool]:
    """(seconds until the next connect attempt, whether it is a fast retry).

    A link that dropped after running at least QUICK_RETRY_MIN_UPTIME_S is
    retried in `quick_s` (the adaptive _quick_retry_s by default): every
    such drop in the live log ("no close frame received", keepalive
    timeouts, proxy restarts) reconnected on the first try, yet each cost
    the full minute the backoff starts at — 48 drops on 2026-10-06 alone.
    A failed attempt, or a link that died young, keeps the Fibonacci
    schedule so a down server is never hammered; so does a fast-retry wait
    that has grown to the schedule's own first step."""
    quick_s = _quick_retry_s if quick_s is None else quick_s
    if (uptime_s is not None and uptime_s >= QUICK_RETRY_MIN_UPTIME_S
            and quick_s < fib_curr):
        return quick_s, True
    return fib_curr, False


def note_fast_retry_refused() -> int:
    """The server closed a fast retry's session with 1008 while it still
    held the one that dropped. Open the next fast retry later — 3 → 10 →
    24 → 52 → 60 s, where the schedule takes over — and never shrink it: a
    server that holds sessions keeps holding them. Returns the new wait."""
    global _quick_retry_s
    _quick_retry_s = min(_quick_retry_s * 2 + 4, BACKOFF_START_S)
    cfg = load_config()
    if cfg or not CONFIG_FILE.exists():     # never replace an unreadable config
        cfg[FAST_RETRY_KEY] = _quick_retry_s
        save_config(cfg)                    # learned once, not once per restart
    return _quick_retry_s


def _restore_fast_retry(cfg: dict):
    """Reload the learned fast-retry wait at boot, clamped to the range the
    ladder itself can reach (QUICK_RETRY_S … BACKOFF_START_S)."""
    global _quick_retry_s
    try:
        v = int(cfg.get(FAST_RETRY_KEY, QUICK_RETRY_S))
    except (TypeError, ValueError):
        v = QUICK_RETRY_S
    _quick_retry_s = min(max(v, QUICK_RETRY_S), BACKOFF_START_S)


def classify_connection_failure(http_status, ws_code, after_quick_retry: bool) -> str:
    """How listen() reads a failed attempt. "auth_failed": HTTP 401/403, or
    close 1008 on an ordinary attempt — the token is bad, re-prompt for it.
    "session_held": close 1008 right after a fast retry — the handshake
    passed with the token that worked seconds ago, so the server refused
    the session it still holds, not the token (2026-10-08 01:47:02 and
    09:01:39, both 3 s after "no close frame received", both logged the
    user out as an invalid token). Anything else: "retry"."""
    if http_status is not None and int(http_status) in (401, 403):
        return "auth_failed"
    if ws_code == 1008:
        return "session_held" if after_quick_retry else "auth_failed"
    return "retry"


def fib_backoff(prev: int, curr: int) -> tuple[int, int]:
    """Advance fibonacci sequence, clamped between 60s and MAX_BACKOFF."""
    nxt = prev + curr
    return curr, min(nxt, MAX_BACKOFF)


def fmt_wait(seconds: int) -> str:
    """Format seconds as a human-readable wait time."""
    if seconds >= 60:
        return f"{seconds // 60}m {seconds % 60}s" if seconds % 60 else f"{seconds // 60}m"
    return f"{seconds}s"


async def listen(token: str):
    global signal_count, _plaintext_warned
    fib_prev, fib_curr = BACKOFF_START_S, BACKOFF_START_S  # Start at 1m, 1m → 2m → 3m → 5m → ...
    ever_connected = False       # distinguishes first boot from a reconnect
    conn_lost_at = None          # when the current outage began
    quick_retry = False          # the wait before the next attempt is a fast retry

    await boot_sequence()

    while not shutdown.is_set():
        manual_reconnect = False
        after_quick_retry = quick_retry   # this attempt follows a fast retry
        linked_at = None               # when this attempt's link came up (None: never)
        wait_s, quick_retry = fib_curr, False   # next retry wait, set per failure below
        hb_reason = "CONNECTION LOST"  # heartbeat-row label while waiting to retry
        # Header + heartbeat row reflect the attempt in progress
        note_connection_down(reconnecting=ever_connected)
        _dash_set_heartbeat(
            Fore.CYAN + ("  ↻  Reconnecting to server..." if ever_connected
                         else "  ↻  Connecting to server...") + Style.RESET_ALL)
        try:
            # Re-read config each loop so server/token changes via Setup take effect
            cfg = load_config()
            ws_host = cfg.get("ws_host", "")
            if not ws_host:
                logger.error("No ws_host configured — cannot connect")
                return
            token = cfg.get("token", token)
            if plaintext_server_url(ws_host):
                logger.warning(f"UNENCRYPTED SERVER URL  {ws_host} — the token and every signal travel "
                               "in cleartext; use wss://")
                if not _plaintext_warned:
                    _plaintext_warned = True
                    _dash_set_alert(Fore.RED + f"  ⚠  {ws_host} is ws:// not wss:// — token and signals "
                                    "travel unencrypted" + Style.RESET_ALL, sticky=True)
            connect_start = time.time()
            async with _ws_connect(ws_host, token) as ws:
                linked_at = time.time()
                connect_latency = int((time.time() - connect_start) * 1000)
                baseline_latency = None  # First signal sets the baseline
                fib_prev, fib_curr = BACKOFF_START_S, BACKOFF_START_S  # Reset on successful connection

                # How we got here: first boot, or recovery from an outage.
                was_reconnect = ever_connected
                ever_connected = True
                note_connection_up()
                note_connected()  # arm the id-less replay guard window

                # Restore persisted session if still in the same trading session
                restored = restore_session_state()

                # Snapshot account balances (realized CashValue) for the
                # session P&L baseline. When an ATM stop or target fills and
                # the position closes, CashValue jumps by the realized delta
                # — the monitor then trips the session limit if crossed.
                nt_accounts = await asyncio.to_thread(_accounts_now, BALANCE_POLL_INTERVAL)
                for a in nt_accounts:
                    if _ingest_balance(a["name"], a["cash"], "session snapshot"):
                        _seed_start_balance(a["name"], a["cash"])

                # Only announce a restore on first boot — mid-run reconnects
                # re-apply state that never left memory, and the row is
                # better spent confirming the reconnect below.
                if restored and not was_reconnect:
                    pnl_parts = []
                    for name in session_start_balances:
                        cur = session_current_balances.get(name)
                        if cur is not None:
                            pnl_parts.append(f"{name}: ${session_pnl(name, cur):+,.2f}")
                    _dash_set_alert(
                        Fore.CYAN + Style.BRIGHT +
                        f"  🔄  Session P&L restored ({', '.join(pnl_parts) if pnl_parts else 'no data'})" +
                        Style.RESET_ALL)
                    logger.info(f"SESSION RESTORED  id={get_session_id()}  accounts={list(session_start_balances.keys())}")

                # Context-aware welcome message
                missing = []
                if not active_account:
                    missing.append("A = set account")
                if not output_directory:
                    missing.append("D = set output directory")
                if not validate_strategy(atm_strategy):
                    missing.append(f"S = strategy '{atm_strategy}' not found")

                _dash_set_heartbeat(
                    Fore.GREEN + f"  ✔  Connected  ·  Account: {active_account or 'not set'}  ·  Handshake: {connect_latency}ms" + Style.RESET_ALL)
                logger.info(f"CONNECTED  account={active_account}  handshake={connect_latency}ms  strategy={atm_strategy}")
                if missing:
                    _dash_set_alert(
                        Fore.YELLOW + f"  ⚠  Setup incomplete: {', '.join(missing)}" + Style.RESET_ALL,
                        sticky=True)
                elif not was_reconnect:
                    # Clean first connect: drop any lingering connection alert
                    _dash_clear_alert(kind=ALERT_CONN)
                # A reconnect is announced once the server speaks (receive
                # loop below), not at the handshake: a held session accepts
                # the handshake and closes 1008 a moment later, and the live
                # log booked each such attempt as a 3 s outage followed by a
                # fresh 60 s one instead of the single 64 s outage it was.
                reconnect_event.clear()

                while not shutdown.is_set():
                    # Check for manual reconnect request
                    if reconnect_event.is_set():
                        reconnect_event.clear()
                        fib_prev, fib_curr = BACKOFF_START_S, BACKOFF_START_S  # Reset backoff on manual reconnect
                        manual_reconnect = True
                        conn_lost_at = time.time()
                        set_session_state("reconnecting")
                        _dash_set_alert(
                            Fore.YELLOW + "  🔄  Dropping connection for reconnect..." + Style.RESET_ALL,
                            kind=ALERT_CONN)
                        break

                    _flush_replay_guard()   # mirror dedup memory before blocking
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=1)
                        if conn_lost_at is not None:
                            # The server spoke: the outage that began at the
                            # drop is over, whatever handshakes it refused
                            # in between.
                            outage_secs = int(time.time() - conn_lost_at)
                            conn_lost_at = None
                            if not missing:
                                down = f"  ·  down {fmt_wait(outage_secs)}" if outage_secs else ""
                                _dash_set_alert(
                                    Fore.GREEN + f"  ✔  Reconnected{down}" + Style.RESET_ALL,
                                    kind=ALERT_CONN)
                            logger.info(f"RECONNECTED  downtime={outage_secs}s")
                        raw_signal, server_ts, sig_id, reject_reason = extract_signal_string(
                            msg, active_account, atm_strategy, follow_publisher_strategy, micro_mode)
                        if raw_signal:
                            # Compute latency once — used by all paths below
                            lat_str = ""
                            if server_ts:
                                latency_ms = int(time.time() * 1000) - server_ts
                                if baseline_latency is None:
                                    baseline_latency = latency_ms
                                lat_str = f"{latency_ms}ms" if latency_ms < 1000 else f"{latency_ms / 1000:.1f}s"
                                logger.info(f"  latency={latency_ms}ms  baseline={baseline_latency}ms")

                            # Validation-rejected — show in dashboard and skip the trade path
                            if reject_reason:
                                signal_count += 1
                                _dash_add_signal(format_signal(raw_signal, signal_count, lat_str, tag="REJECTED"))
                                _dash_set_alert(
                                    Fore.RED + f"  ✖  Signal rejected: {reject_reason}" + Style.RESET_ALL)
                                continue

                            # Duplicate detection by signal ID — still show in dashboard so user can see it arrived
                            if sig_id and sig_id in _recent_signal_ids:
                                signal_count += 1
                                _dash_add_signal(format_signal(raw_signal, signal_count, lat_str, tag="DUPE"))
                                if not paused:
                                    _dash_set_alert(
                                        Fore.YELLOW + Style.DIM +
                                        f"  ⚠  Duplicate signal ignored (ID: {sig_id})" +
                                        Style.RESET_ALL)
                                logger.info(f"DUPLICATE IGNORED  id={sig_id}  signal={raw_signal}")
                                continue
                            if sig_id:
                                _note_signal_id(sig_id)

                            # Id-less replay guard: after a reconnect the server
                            # re-delivers recent signals; commands without a
                            # signal id (publisher CLOSEPOSITIONs) would bypass
                            # id dedup and fire twice — see 2026-08-07 04:21:58.
                            if not sig_id and _is_idless_replay(raw_signal):
                                signal_count += 1
                                _dash_add_signal(format_signal(raw_signal, signal_count, lat_str, tag="REPLAY"))
                                _dash_set_alert(
                                    Fore.YELLOW + "  ⚠  Post-reconnect replay blocked — id-less signal "
                                    "already fired. Press C to close manually if it was real."
                                    + Style.RESET_ALL)
                                logger.warning(f"REPLAY BLOCKED  {raw_signal}")
                                continue

                            signal_count += 1

                            # Non-trade states still show the signal in the dashboard, tagged
                            tag = None
                            if hard_stopped:
                                tag = "LOCKED"
                            elif paused:
                                tag = "PAUSED"
                            elif not is_trade_ready():
                                tag = "BLOCKED"
                            elif not tradeable_accounts():
                                # Every target account soft-stopped for the session
                                tag = "LOCKED"

                            if tag:
                                _dash_add_signal(format_signal(raw_signal, signal_count, lat_str, tag=tag))
                                if tag == "BLOCKED":
                                    _dash_set_alert(
                                        Fore.RED + f"  ✖  Signal blocked — system NOT READY" +
                                        Style.RESET_ALL)
                                    logger.warning(f"SIGNAL #{signal_count} (NOT READY)  {raw_signal}")
                                else:
                                    logger.info(f"SIGNAL #{signal_count} ({tag})  {raw_signal}")
                                continue

                            # Resolve per-account legs. With no profiles this
                            # is one identical leg per account (classic copy
                            # trading); profiles can reshape, defer, or skip
                            # individual accounts' legs.
                            pub_strategy = publisher_strategy_of(msg)
                            plans, skipped_legs = plan_signal_legs(
                                raw_signal, pub_strategy,
                                envelope=publisher_envelope_of(msg))
                            if not plans:
                                _dash_add_signal(format_signal(raw_signal, signal_count, lat_str, tag="SKIPPED"))
                                _dash_set_alert(
                                    Fore.YELLOW + f"  ⚠  Signal skipped — {skip_summary(skipped_legs)}"
                                    + Style.RESET_ALL)
                                logger.info(f"SIGNAL #{signal_count} (ALL LEGS SKIPPED)  {skipped_legs}  "
                                            f"locked={dict(account_stops)}  {raw_signal}")
                                continue

                            # Snapshot every instant leg's position BEFORE
                            # writing so fast fills don't make pre/post look
                            # identical — from the dump already in hand, so
                            # the order never waits on a NinjaTrader query.
                            # Each account's TRANSFORMED instrument is used
                            # (its profile may resize it); deferred legs
                            # snapshot inside their own task instead.
                            leader_plan = next(
                                (p for p in plans if p["account"] == active_account), None)
                            pre = await asyncio.to_thread(_pre_positions, plans)
                            # Re-check state after the await — balance_monitor could
                            # have fired a soft/hard stop while we were away.
                            # Without this, a signal in-flight during a stop can race
                            # the close and open a new position right after flatten.
                            if paused or not tradeable_accounts():
                                late_tag = "PAUSED" if paused else "LOCKED"
                                _dash_add_signal(format_signal(raw_signal, signal_count, lat_str, tag=late_tag))
                                logger.info(f"SIGNAL #{signal_count} ({late_tag} post-query)  {raw_signal}")
                                continue
                            written = await execute_plans(plans, sig_id)
                            scheduled = [p["account"] for p in plans if p["deferred"]]
                            if not written and not scheduled:
                                _dash_add_signal(format_signal(raw_signal, signal_count, lat_str, tag="BLOCKED"))
                                logger.warning(f"SIGNAL #{signal_count} (NO WRITE)  {raw_signal}")
                                continue
                            _note_fired_signal(raw_signal)  # replay-guard memory
                            # One fill confirmation per leg written now, on
                            # its own account (deferred legs register in-task).
                            _register_confirms(plans, written, sig_id, pre)
                            total_legs = len(written) + len(scheduled)
                            note_bits = []
                            # Always say where it went: a single leg used to
                            # show only "N skip", which read as a total skip
                            # ("#23 … 8 skip" while 1632306 had filled).
                            if total_legs == 1:
                                note_bits.append(f"→ {(written or scheduled)[0]}")
                            else:
                                note_bits.append(f"→ {total_legs} accts")
                            rr_account = next(
                                (p["account"] for p in plans if p.get("rr_pick")), None)
                            if rr_account:
                                note_bits.append(f"RR→{rr_account}")
                            if scheduled:
                                note_bits.append(f"{len(scheduled)} deferred")
                            if skipped_legs:
                                note_bits.append(f"{len(skipped_legs)} skip")
                            copy_note = ("  " + " · ".join(note_bits)) if note_bits else ""
                            display_sig = leader_plan["signal"] if leader_plan else raw_signal
                            _dash_add_signal(format_signal(
                                display_sig, signal_count, (lat_str + copy_note).strip()))
                            await signal_pulse("SIGNAL RECEIVED")
                            logger.info(
                                f"SIGNAL #{signal_count}  accounts={written}  "
                                f"deferred={scheduled}  skipped={skipped_legs}  {raw_signal}")
                        else:
                            # Non-signal message (server info, heartbeat, etc.)
                            if not paused:
                                try:
                                    data = json.loads(msg)
                                    await display_server_message(data, connect_latency)
                                except json.JSONDecodeError:
                                    logger.info(f"SERVER RAW  {msg}")
                    except asyncio.TimeoutError:
                        continue

        except websockets.exceptions.InvalidURI:
            _dash_set_alert(Fore.RED + "  ⛔  INVALID SERVER URI" + Style.RESET_ALL,
                            sticky=True)
            return "shutdown"

        except Exception as e:
            if conn_lost_at is None:
                conn_lost_at = time.time()

            # Check for HTTP status rejection (old and new websockets lib)
            http_status = (getattr(e, "status_code", None) or getattr(e, "status", None)
                           or getattr(getattr(e, "response", None), "status_code", None))

            # The close code and reason the SERVER sent, if any: on websockets
            # ≥ 10 they live on the received Close frame (e.rcvd — None when
            # the TCP connection just died, or when we sent the close); the
            # e.code / e.reason shortcuts are deprecated since 13.1 and will
            # go, which would turn every 1008 into an endless retry. Older
            # libraries only have the shortcuts.
            if hasattr(e, "rcvd"):
                ws_code = getattr(e.rcvd, "code", None)
                close_reason = getattr(e.rcvd, "reason", None) or ""
            else:
                ws_code = getattr(e, "code", None)
                close_reason = getattr(e, "reason", None) or ""
            verdict = classify_connection_failure(http_status, ws_code, after_quick_retry)
            if verdict == "auth_failed":
                if http_status is not None:
                    _dash_set_alert(Fore.RED + f"  ⛔  AUTH FAILED (HTTP {http_status})" + Style.RESET_ALL,
                                    sticky=True)
                    logger.warning(f"AUTH FAILED  http={http_status}")
                else:
                    _dash_set_alert(Fore.RED + "  ⛔  AUTH FAILED (invalid token)" + Style.RESET_ALL,
                                    sticky=True)
                    logger.warning(f"AUTH FAILED  ws_code=1008  reason={close_reason!r}")
                return "auth_failed"
            elif shutdown.is_set():
                break

            # Retryable failure. Ongoing state goes on the header (RECONNECTING)
            # and heartbeat row (live countdown in the wait loop below); the
            # drop itself is recorded as a timestamped event on the alert row.
            note_connection_down()
            _flush_replay_guard(force=True)
            if verdict == "session_held":
                # Not a token problem: the server still holds the session that
                # dropped seconds ago and refused a second one. Wait the
                # schedule out and open the next fast retry later.
                next_quick = note_fast_retry_refused()
                wait_s, quick_retry = fib_curr, False
                hb_reason = "SESSION STILL OPEN ON SERVER"
                _dash_set_alert(
                    Fore.YELLOW + f"  ⚠  Server still holds the dropped session — "
                    f"retrying in {fmt_wait(wait_s)}; fast retries now wait {next_quick}s"
                    + Style.RESET_ALL, kind=ALERT_CONN)
                logger.warning(f"SESSION HELD  ws_code=1008  reason={close_reason!r}  "
                               f"fast retry refused  retry={fmt_wait(wait_s)}  "
                               f"next_fast_retry={next_quick}s")
            else:
                wait_s, quick_retry = retry_wait(
                    None if linked_at is None else time.time() - linked_at, fib_curr)
                if http_status is not None:
                    hb_reason = f"CONNECTION ERROR (HTTP {http_status})"
                    logger.warning(f"CONNECTION ERROR  http={http_status}  retry={fmt_wait(wait_s)}")
                else:
                    err = (str(e).strip() or type(e).__name__)[:60]
                    _dash_set_alert(
                        Fore.RED + f"  ⛔  Connection lost: {err}" + Style.RESET_ALL,
                        kind=ALERT_CONN)
                    logger.warning(f"CONNECTION LOST  error={e}  retry={fmt_wait(wait_s)}")

        if shutdown.is_set():
            break

        # Manual reconnect: brief 3s pause then reconnect (skip fib backoff).
        # It is a fast reconnect too: a 1008 on the attempt that follows is
        # the server still holding this session, not a bad token.
        if manual_reconnect:
            quick_retry = True
            await asyncio.sleep(3)
            continue

        # Backoff wait (interruptible by shutdown or manual reconnect) with a
        # live countdown on the heartbeat row: seconds after a healthy link
        # dropped, the Fibonacci schedule otherwise (see retry_wait).
        wait_end = time.time() + wait_s
        last_countdown = None
        while time.time() < wait_end:
            if shutdown.is_set():
                return "shutdown"
            if reconnect_event.is_set():
                reconnect_event.clear()
                fib_prev, fib_curr = BACKOFF_START_S, BACKOFF_START_S
                _dash_set_alert(
                    Fore.YELLOW + "  🔄  Manual reconnect — resetting backoff." + Style.RESET_ALL,
                    kind=ALERT_CONN)
                break
            remaining = max(0, int(wait_end - time.time()))
            if remaining != last_countdown:
                last_countdown = remaining
                _dash_set_heartbeat(
                    Fore.RED + f"  ⛔  {hb_reason}  ·  retry in {fmt_wait(remaining)}" + Style.RESET_ALL)
            await asyncio.sleep(0.5)

        if not quick_retry:
            # Only failed attempts climb the schedule; a quick retry after a
            # healthy link leaves it at 1m for the attempt that follows.
            fib_prev, fib_curr = fib_backoff(fib_prev, fib_curr)

    return "shutdown"


# ---------- Setup (runs before async loop) ----------
# ---------- Strategy template installer ----------
# Where the bundled resources live (strategy templates, the AddOn source,
# the icon): next to this file when run as a script, inside the frozen
# bundle when built into SocketTrader.exe (PyInstaller sets _MEIPASS).
FROZEN = bool(getattr(sys, "frozen", False))
SCRIPT_DIR = Path(getattr(sys, "_MEIPASS", "") or Path(__file__).resolve().parent)
STRATEGY_FILES = {
    "AtmStrategy": "NQ_Med.xml",
    "StopStrategy": "algoNQmed.xml",
}


def install_strategy_templates(nt_base: Path):
    """Copy ATM and Stop strategy templates into NinjaTrader 8 template dirs.

    nt_base is the NinjaTrader 8 root (parent of incoming/).
    """
    source_dir = SCRIPT_DIR / "strategy"
    if not source_dir.is_dir():
        print(Fore.YELLOW + "  ⚠  strategy/ folder not found — skipping template install." + Style.RESET_ALL)
        return

    for subdir, filename in STRATEGY_FILES.items():
        src = source_dir / filename
        dest_dir = nt_base / "templates" / subdir
        dest = dest_dir / filename

        if not src.exists():
            print(Fore.YELLOW + f"  ⚠  {filename} not found in strategy/ — skipping." + Style.RESET_ALL)
            continue

        if dest.exists():
            # Already installed
            continue

        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(src), str(dest))
            print(Fore.GREEN + f"  ✔  Installed {filename} → {dest}" + Style.RESET_ALL)
        except OSError as exc:
            print(Fore.RED + f"  ✖  Could not install {filename}: {exc}" + Style.RESET_ALL)


def install_live_bridge_addon(nt_base: Path) -> tuple[bool, str]:
    """Copy SocketTraderBridge.cs from the repo into NT's AddOns folder.

    Returns (ok, message). Three outcomes:
      - Source missing → (False, reason).
      - Dest missing or differs from source → copy (backing up any existing
        local edits as .cs.bak) and return (True, "installed" message).
      - Dest already matches source → (True, "already installed" message).
    Caller surfaces the message to the user.
    """
    source = SCRIPT_DIR / "addon" / "SocketTraderBridge.cs"
    if not source.is_file():
        return False, "addon/SocketTraderBridge.cs not found in repo."
    # Publish the shared secret alongside the AddOn — it refuses every
    # connection until this file exists, so installing one without the
    # other yields a listener that never talks to anyone.
    publish_bridge_files()
    dest_dir = nt_base / "bin" / "Custom" / "AddOns"
    dest = dest_dir / "SocketTraderBridge.cs"
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return False, f"cannot create AddOns dir: {exc}"

    try:
        src_bytes = source.read_bytes()
    except OSError as exc:
        return False, f"cannot read source: {exc}"

    if dest.exists():
        try:
            if dest.read_bytes() == src_bytes:
                return True, f"AddOn already installed at {dest}"
        except OSError:
            pass
        # Exists and differs — preserve any local edits before overwriting.
        backup = dest.with_suffix(".cs.bak")
        try:
            shutil.copy2(str(dest), str(backup))
        except OSError:
            pass
    try:
        dest.write_bytes(src_bytes)
        return True, f"AddOn copied to {dest} — F5 in NT to compile."
    except OSError as exc:
        return False, f"copy failed: {exc}"


def _save_server_to_list(cfg: dict, ws_host: str, server_name: str):
    """Ensure the server URL is in the saved servers list."""
    servers = cfg.get("servers", [])
    if not any(s.get("url") == ws_host for s in servers):
        servers.append({"name": server_name, "url": ws_host})
        cfg["servers"] = servers


def setup() -> tuple[str, dict]:
    """Run first-time or repeat setup. Returns (token, config).

    Only server + token are required to connect. Account, directory, and
    strategy can be configured later via the Setup menu (S key) — the app
    will connect but show "setup incomplete" until they are set.
    """
    cfg = load_config()

    print(Fore.GREEN + Style.BRIGHT)
    print("  ╔══════════════════════════════════════════╗")
    print("  ║       VOIDORIGIN  ·  SOCKET TRADER       ║")
    print("  ╚══════════════════════════════════════════╝")
    print(Style.RESET_ALL)

    changed = False

    # 1. Server — required to connect
    if not cfg.get("ws_host"):
        ws_host, server_name = ask_server(cfg)
        cfg["ws_host"] = ws_host
        _save_server_to_list(cfg, ws_host, server_name)
        changed = True

    # 2. Token — required to authenticate
    if not cfg.get("token"):
        token = ask_token(cfg)
        cfg["token"] = token
        changed = True

    # 3. Account — auto-detected via ATI when reachable, manual otherwise.
    if not cfg.get("account"):
        account = ask_account(cfg)
        cfg["account"] = account
        changed = True

    # 4. Output directory — auto-detected on Windows/WSL, manual otherwise.
    # Re-checked every start, not only when unset: the folder is shared
    # between OSes in translated form, and a saved path this OS cannot see
    # would otherwise fail every order file quietly.
    if not cfg.get("output_directory") or not Path(cfg["output_directory"]).is_dir():
        if cfg.get("output_directory"):
            print(Fore.YELLOW + f"  ⚠  Saved NinjaTrader folder not found here: "
                  f"{cfg['output_directory']}" + Style.RESET_ALL)
        global output_directory
        output_directory = detect_or_ask_directory(cfg)
        if output_directory:
            cfg["output_directory"] = output_directory
            changed = True

    if changed:
        save_config(cfg)

    # Display current config
    if "NOT be shared" in _data_home_note or "unusable" in _data_home_note:
        print(Fore.YELLOW + f"  ⚠  Data: {DATA_HOME}  — {_data_home_note}" + Style.RESET_ALL)
    else:
        print(Fore.GREEN + f"  ✔  Data: {DATA_HOME}"
              + (f"  ({_data_home_note})" if _data_home_note else "") + Style.RESET_ALL)
    print(Fore.GREEN + f"  ✔  Server: {cfg['ws_host']}" + Style.RESET_ALL)
    print(Fore.GREEN + f"  ✔  Token: {'*' * len(cfg.get('token', ''))}" + Style.RESET_ALL)
    if cfg.get("account"):
        print(Fore.GREEN + f"  ✔  Account: {cfg['account']}" + Style.RESET_ALL)
    if cfg.get("output_directory") and Path(cfg["output_directory"]).is_dir():
        print(Fore.GREEN + f"  ✔  Output: {cfg['output_directory']}" + Style.RESET_ALL)
    if not cfg.get("account") or not cfg.get("output_directory"):
        print(Fore.YELLOW + f"  ⚠  Press S after connecting to finish setup." + Style.RESET_ALL)

    # Startup warning: live monitor enabled but AddOn not reachable.
    if cfg.get("live_bridge_enabled"):
        _bridge_port = int(cfg.get("live_bridge_port", 36984))
        if probe_live_bridge(_nt_host(cfg.get("nt_port", 36973)), _bridge_port):
            print(Fore.GREEN +
                  f"  ✔  Live monitor active on port {_bridge_port}." + Style.RESET_ALL)
        else:
            print(Fore.YELLOW +
                  f"  ⚠  Live monitor enabled but AddOn not reachable on "
                  f"port {_bridge_port}." + Style.RESET_ALL)
            print(Fore.YELLOW +
                  "     Press S → 7 for install steps, or disable to silence." +
                  Style.RESET_ALL)

    # Install strategy templates if output directory is configured
    if cfg.get("output_directory") and Path(cfg["output_directory"]).is_dir():
        nt_base = Path(cfg["output_directory"]).parent
        install_strategy_templates(nt_base)

    print()
    return cfg["token"], cfg


# ---------- Embedded web UI ----------
# A localhost-only control panel started alongside the terminal UI. It is a
# stdlib ThreadingHTTPServer (no new dependencies): GET /api/state polls a
# JSON snapshot of the session; every mutating POST hops onto the asyncio
# main loop via run_coroutine_threadsafe so all trading state stays
# single-threaded. Manual orders, pause/resume, flatten, reconnect, micro
# toggle, accounts, strategy, limits and profiles all drive the exact same
# functions as the keyboard.
_WEB_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_web_loop: asyncio.AbstractEventLoop | None = None
_web_httpd = None
_web_url: str | None = None
_web_events: deque[dict] = deque(maxlen=80)


def _web_note(kind: str, text: str):
    """Mirror a dashboard line into the web event feed (ANSI stripped)."""
    plain = _WEB_ANSI_RE.sub("", text).strip()
    if plain:
        _web_events.append({"ts": time.time(), "kind": kind, "text": plain})


def web_state() -> dict:
    """JSON-safe snapshot of everything the web dashboard shows."""
    accounts = []
    for name in target_accounts():
        if name == active_account:
            role = "leader"
        elif name in follower_accounts:
            role = "follower"
        else:
            role = "round-robin"
        start = session_start_balances.get(name)
        current = session_current_balances.get(name)
        pnl = session_pnl(name, current)
        accounts.append({
            "name": name, "role": role, "start": start, "current": current,
            "pnl": pnl, "stop": account_stops.get(name),
            "stale": name in _balance_suspect_since,
            "prop": is_prop_account(name),
            "profile": profile_summary(name),
            "limits": get_account_limits(name),
        })
    atm_templates = list_atm_strategies()   # one disk glob, reused below
    return {
        "version": __version__,
        "update": update_state(),
        "loop_stalled_s": round(loop_stalled_seconds()),
        "state": _session_state,
        "status_text": _WEB_ANSI_RE.sub("", get_session_status_text()),
        "paused": paused, "hard_stopped": hard_stopped, "soft_stopped": soft_stopped,
        "trade_ready": is_trade_ready(),
        "micro_mode": micro_mode,
        "reset_verify": _reset_verify_policy(),
        "atm_strategy": atm_strategy,
        "follow_publisher_strategy": follow_publisher_strategy,
        "atm_available": atm_templates,
        "accounts": accounts,
        "leader": active_account or "",
        "followers": list(follower_accounts),
        "rr": {"pool": list(roundrobin_accounts),
               "remaining": list(_rr_remaining), "last": _rr_last},
        "signal_count": signal_count,
        "session_contracts": sorted(session_contracts),
        "last_manual": dict(_last_manual),
        "micro_map": dict(micro_map),
        "strategy_symbols": {k: list(v) for k, v in strategy_symbols.items()},
        "strategy_choices": strategy_filter_choices(atm_templates),
        # Raw wire names for the scoped-rule strategy picker: unlike the
        # global filter above, profile rules match the publisher name
        # exactly (case-insensitive), so the picker must offer the names
        # actually seen on the wire, not ATM-template spellings.
        "strategies_seen": list(pub_strategies_seen),
        "rule_defaults": dict(DEFAULT_RULE),
        "catalog": instrument_catalog(),
        "favorites": [f for f in (config_get("web_favorites") or [])
                      if isinstance(f, str)][:12],
        "events": list(_web_events),
        # Snapshot (the loop thread clears/repopulates this dict, and
        # json.dumps on the HTTP thread would raise mid-iteration), and
        # mask each AI gate down to its provider name: the write path
        # refuses to accept gates, so the read path should not hand out
        # their endpoints and key env vars — but the rules editor still
        # has to show which rules carry one.
        "profiles": _mask_ai_config(json.loads(json.dumps(account_profiles))),
        "server": _server_name,
        "output_directory": output_directory or "",
        "ts": time.time(),
    }


async def _web_toggle_pause(pause: bool) -> tuple[bool, str]:
    global paused, soft_stopped
    if hard_stopped:
        return False, "session hard-locked — exit to clear"
    if bool(pause) == paused:
        return True, "paused" if paused else "running"
    paused = bool(pause)
    if paused:
        set_session_state("paused")
        _dash_set_alert(Fore.YELLOW + "  ⏸  PAUSED from web UI" + Style.RESET_ALL)
        return True, "paused"
    for a in [k for k, v in account_stops.items() if v == "soft"]:
        del account_stops[a]
    soft_stopped = False
    _recompute_session_lock()
    set_session_state("ready")
    _dash_set_alert(Fore.GREEN + "  ▶  RESUMED from web UI" + Style.RESET_ALL)
    return True, "resumed"


# A flatten is WATCHED, not slept through. Success is answered the moment
# a post-close witness shows nothing open — the live bridge book on its
# next push, or the first complete state dump requested after the closes.
# Failure is not rushed: at least FLATTEN_VERIFY_TRIES post-close reads
# AND (FLATTEN_VERIFY_TRIES + 1) × FLATTEN_VERIFY_DELAY seconds of
# watching before "incomplete", because a fill can take a few seconds
# (2026-09-17: still open at +2 s, flat by +4 s). Without the stream
# (tests, terminal tools) direct dumps are spaced FLATTEN_VERIFY_DELAY
# apart, as before.
FLATTEN_VERIFY_DELAY = 1.5
FLATTEN_VERIFY_TRIES = 3
FLATTEN_VERIFY_MAX_S = 30.0     # cap on watching when NinjaTrader is slow or silent
BRIDGE_VERIFY_MARGIN_S = 0.25   # a book line is post-close only if RECEIVED this long after the closes
# How long one wait for a stream dump may take: the dump in flight when
# the wait begins (up to one cap) plus the qualifying one after it, so a
# slow-but-answering NinjaTrader still yields proof.
VERIFY_SNAPSHOT_WAIT = 2 * SNAPSHOT_TIMEOUT + SNAPSHOT_INTERVAL + 1.0
# The web budget for a flatten: the whole watch at its worst, then some.
# A button that waits this long under a congested NinjaTrader is showing
# the truth; one that times out and cancels the verification mid-flight
# would hide it.
FLATTEN_WEB_TIMEOUT = FLATTEN_VERIFY_MAX_S + 15.0


async def _snapshot_requested_after(after: float, timeout: float) -> dict | None:
    """A state dump whose request went out at or after wall-clock `after`.

    Through the shared stream when it runs — the next dump it takes, so a
    verification adds no second stream to NinjaTrader's ATI — else one
    direct dump once `after` has passed: the pre-stream path, which the
    tests drive through nt_snapshot. Exceptions propagate; each verifier
    logs its own. None means no dump arrived within `timeout`."""
    wait = after - time.time()
    if wait > 0:
        await asyncio.sleep(wait)
    if snapshot_poller_running():
        return await asyncio.to_thread(snapshot_after, after, timeout)
    return await asyncio.to_thread(nt_snapshot, nt_port)


async def verify_flat(accounts: list[str]) -> list[dict]:
    """Re-query NinjaTrader and return positions still open on `accounts`.

    "Close sent" is not "closed". A flatten that lands on some accounts and
    fails on others is worse than no flatten at all: it turns one hedged
    group into an unbalanced one, and prop firms judge cross-account
    direction, not intent. Topstep says so explicitly — a hedge is
    "prohibited even if the overlap is brief or unintentional" and "cannot
    be appealed". So the close is confirmed, not assumed.
    """
    # Minimum watch before "incomplete": (tries + 1) delays, no shorter
    # than the old sleep-then-check cadence's last look (~5.4 s live).
    gone, remaining, confirmed = await _watch_closed(
        lambda positions: [p for p in positions if p["account"] in accounts],
        lambda since: _bridge_book_shows_flat(accounts, since),
        FLATTEN_VERIFY_TRIES, (FLATTEN_VERIFY_TRIES + 1) * FLATTEN_VERIFY_DELAY,
        "FLATTEN VERIFY")
    if gone:
        return []
    if not confirmed:
        logger.warning("FLATTEN VERIFY  never got a complete dump")
        return [{"account": ", ".join(accounts), "instrument": "UNVERIFIED",
                 "qty": 0, "avg_price": None}]
    return remaining


async def _watch_closed(open_in, book_flat, tries: int, min_s: float,
                        label: str) -> tuple[bool, list[dict], bool]:
    """Watch NinjaTrader after closes were written until nothing that
    `open_in(positions)` reports is left. Returns (gone, remaining,
    confirmed); `confirmed` is False when no complete dump ever arrived,
    and an unverifiable state is NOT flat.

    Two post-close witnesses, either one enough for success:
      · the live bridge book — NinjaTrader's own Account.Positions, pushed
        by the AddOn on every position event. A line RECEIVED at least
        BRIDGE_VERIFY_MARGIN_S after the closes went out that shows
        nothing open is proof: the same negative the prop fast path
        already trusts the book for (_bridge_book_snapshot), under the
        same trust rules (bridge streaming, book fresh, account present
        with a believable balance).
      · complete ATI state dumps REQUESTED after the closes, taken one
        after another by the shared stream. The first showing nothing open
        is proof; one still showing a position only means keep watching —
        never "sleep a fixed 1.5 s and look again".
    Failure is not rushed: at least `tries` post-close reads and `min_s`
    of watching, capped by FLATTEN_VERIFY_MAX_S. A read that fails or
    comes back incomplete still counts against `tries`, as it always did,
    so a NinjaTrader that never answers cleanly cannot hold the watch
    open past the cap."""
    since = time.time()
    remaining: list[dict] = []
    confirmed = False
    attempts = 0
    # Without the stream every read is a direct dump, so they are spaced
    # FLATTEN_VERIFY_DELAY apart as before; the stream paces itself.
    spacing = 0.0 if snapshot_poller_running() else FLATTEN_VERIFY_DELAY
    mark = since + spacing         # the next dump must have been requested after this
    while True:
        elapsed = time.time() - since
        if elapsed >= FLATTEN_VERIFY_MAX_S:
            logger.warning(f"{label}  watched {elapsed:.0f}s — giving up")
            break
        if attempts >= tries and elapsed >= min_s:
            break
        if book_flat(since):
            logger.info(f"{label}  bridge book shows nothing open — confirmed")
            return True, [], True
        # The next post-mark dump, checking the book between short waits so
        # its push is not missed while a slow dump is still in flight.
        snap = None
        failed = False
        budget = time.monotonic() + VERIFY_SNAPSHOT_WAIT
        while snap is None and time.monotonic() < budget:
            if book_flat(since):
                logger.info(f"{label}  bridge book shows nothing open — confirmed")
                return True, [], True
            try:
                snap = await _snapshot_requested_after(mark, 0.25)
            except Exception as exc:
                logger.error(f"{label}  snapshot failed: {exc}")
                failed = True
                break
            if time.time() - since >= FLATTEN_VERIFY_MAX_S:
                break
        attempts += 1
        if snap is None:
            if not failed:
                logger.warning(f"{label}  no state dump arrived — cannot confirm")
            mark = time.time() + spacing
            continue
        mark = (snap.get("ts") or time.time()) + spacing
        if not snap.get("ok"):
            # A truncated dump parses cleanly and simply comes back short,
            # so "positions vanished" is indistinguishable from "flat".
            logger.warning(f"{label}  incomplete dump — cannot confirm")
            continue
        confirmed = True
        remaining = open_in(snap["positions"])
        if not remaining:
            return True, [], True
        logger.info(f"{label}  read {attempts}: still open {remaining}")
    return False, remaining, confirmed


async def _confirm_flat(accounts: list[str], closed: list[str]) -> tuple[bool, str]:
    """Shared verdict for every web flatten: verify against NT, then report.

    ALWAYS verifies, even when nothing was closed. An empty list can mean
    "already flat" or "the position query failed and we wrote no closes at
    all" — close_account_positions swallows that error — and those must
    not both report success.
    """
    still = await verify_flat(accounts)
    _live_invalidate()
    if still:
        detail = ", ".join(
            p["instrument"] if p["instrument"] == "UNVERIFIED"
            else f"{p['account']} {p['qty']:+d} {p['instrument']}" for p in still)
        logger.warning(f"FLATTEN INCOMPLETE  {detail}")
        _dash_set_alert(
            Fore.RED + f"  ⛔  FLATTEN INCOMPLETE — still open: {detail}"
            + Style.RESET_ALL, sticky=True)
        return False, (f"FLATTEN INCOMPLETE — still open: {detail}. "
                       "Close these in NinjaTrader now: a group left part "
                       "flat and part in the market is how a cross-account "
                       "hedge gets created.")
    if not closed:
        return True, "verified flat — nothing was open"
    return True, f"flat — closes confirmed for {', '.join(closed)}"


async def _web_close_all() -> tuple[bool, str]:
    accounts = target_accounts()
    closed = await asyncio.to_thread(close_all_open_positions)
    logger.info(f"WEB CLOSE ALL  contracts={closed}")
    if closed:
        _dash_set_alert(Fore.RED + f"  ⛔  WEB CLOSE ALL → {', '.join(closed)}"
                        + Style.RESET_ALL)
    return await _confirm_flat(accounts, closed)


async def _web_toggle_micro() -> tuple[bool, str]:
    if hard_stopped:
        return False, "session hard-locked — settings are frozen"
    on = toggle_micro_mode()
    refresh_terminal()
    return True, f"micro mode {'ON' if on else 'off'}"


async def _web_toggle_reset_verify() -> tuple[bool, str]:
    if hard_stopped:
        return False, "session hard-locked — settings are frozen"
    on = _reset_verify_policy() != "on"      # flip
    cfg = load_config()
    cfg[RESET_VERIFY_KEY] = "on" if on else "off"
    save_config(cfg)
    refresh_terminal()
    logger.info(f"RESET VERIFY  global {'ON' if on else 'OFF'}")
    return True, ("reset verify ON — opposite-direction resets wait for proof flat"
                  if on else "reset verify off — blind settle")


async def _web_set_accounts(leader, followers, robins) -> tuple[bool, str]:
    global active_account, follower_accounts, roundrobin_accounts
    if hard_stopped:
        return False, "session hard-locked — settings are frozen"
    lead = sanitize_ati(str(leader or "").strip())
    if not lead:
        return False, "leader account required"
    fols: list[str] = []
    for f in (followers or []):
        name = sanitize_ati(str(f).strip())
        if name and name != lead and name not in fols:
            fols.append(name)
    active_account = lead
    follower_accounts = fols
    roundrobin_accounts = sanitize_roundrobin(
        [sanitize_ati(str(r).strip()) for r in (robins or [])], lead, fols)
    _rr_reset_rotation()
    cfg = load_config()
    cfg["account"] = active_account
    cfg["follower_accounts"] = follower_accounts
    cfg["roundrobin_accounts"] = roundrobin_accounts
    save_config(cfg)
    refresh_terminal()
    logger.info(f"WEB ACCOUNTS SET  leader={lead}  followers={fols}  "
                f"roundrobin={roundrobin_accounts}")
    return True, (f"leader {lead} · {len(fols)} follower(s) · "
                  f"{len(roundrobin_accounts)} round-robin")


async def _web_set_strategy(name, follow_publisher=None) -> tuple[bool, str]:
    global atm_strategy, follow_publisher_strategy
    if hard_stopped:
        return False, "session hard-locked — settings are frozen"
    cfg = load_config()
    msg_bits = []
    if name is not None:
        atm = sanitize_ati(str(name).strip())
        if not atm:
            return False, "strategy name required"
        if not validate_strategy(atm):
            return False, f"template '{atm}' not in templates/AtmStrategy"
        atm_strategy = atm
        cfg["atm_strategy"] = atm
        msg_bits.append(f"strategy {atm}")
    if follow_publisher is not None:
        follow_publisher_strategy = bool(follow_publisher)
        cfg["follow_publisher_strategy"] = follow_publisher_strategy
        msg_bits.append("FOLLOW publisher" if follow_publisher_strategy else "LOCKED")
    save_config(cfg)
    refresh_terminal()
    logger.info(f"WEB STRATEGY  {'; '.join(msg_bits)}")
    return True, " · ".join(msg_bits) or "no change"


async def _web_set_limits(account, target, target_mode, stop, stop_mode) -> tuple[bool, str]:
    global soft_stopped
    # Risk limits are a safety control: a hard-locked session freezes them so
    # they cannot be weakened while a lockout is in force.
    if hard_stopped:
        return False, "session hard-locked — limits are frozen"
    acct = sanitize_ati(str(account or "").strip())
    if not acct:
        return False, "account required"
    modes = {"off", "soft", "hard"}
    t_mode = str(target_mode or "off").strip().lower()
    s_mode = str(stop_mode or "off").strip().lower()
    if t_mode not in modes or s_mode not in modes:
        return False, "mode must be off, soft or hard"
    try:
        t_val, s_val = float(target or 0), float(stop or 0)
    except (TypeError, ValueError) as exc:
        return False, f"invalid limits: {exc}"
    # nan/inf would store a limit that never compares true — pnl <= nan is
    # always False — leaving a stop displayed but permanently dead, and it
    # also serialises as bare NaN which is not valid JSON.
    if not (math.isfinite(t_val) and math.isfinite(s_val)):
        return False, "limits must be finite numbers"
    # The same sign rules as the terminal's T prompt — the balance monitor
    # trips a target at pnl >= target and a stop at pnl <= stop, so a
    # negative target or a positive stop on a flat account would trip the
    # moment it was saved (a hard one flattening the account). A target is
    # a profit goal: made positive. A positive stop is profit protection:
    # only with a positive session P&L, capped at 90% of it.
    notes = []
    if t_val < 0:
        t_val = abs(t_val)
        notes.append(f"target made positive ({t_val:+,.2f}) — it is a profit goal")
    if s_val > 0:
        current = session_current_balances.get(acct)
        pnl = session_pnl(acct, current, risk=True) if current is not None else None
        if pnl is None or pnl <= 0:
            shown = f"${pnl:+,.2f}" if pnl is not None else "unknown"
            return False, (f"a positive stop is profit protection and needs a positive session P&L "
                           f"(now {shown}) — use a negative value for a loss limit")
        max_stop = round(pnl * 0.9, 2)
        if s_val > max_stop:
            s_val = max_stop
            notes.append(f"stop capped at 90% of session P&L ({max_stop:+,.2f})")
    try:
        saved = set_account_limits(acct, t_val, t_mode, s_val, s_mode)
    except (TypeError, ValueError) as exc:
        return False, f"invalid limits: {exc}"
    logger.info(f"WEB LIMITS  {acct}  target={target}/{target_mode}  stop={stop}/{stop_mode}"
                + ("" if saved else "  (NOT SAVED)"))
    if not saved and not _cfg_unsaved:
        # Refused outright (unreadable file): the limit is NOT in force —
        # get_account_limits reads the file, and the file still says the old thing.
        return False, f"limits for {acct} were NOT saved{config_save_warning()}"
    # Same contract as the terminal's limits prompt: new limits re-arm a
    # soft (resumable) lockout against the new numbers. Without this an
    # account tripped on a stale target stayed out for the whole session
    # after the operator raised it from the web (Sim101, 2026-10-29: locked
    # at 11:50 on a $600 target, target set to $1,000, never traded again
    # until the 4:20 PM reset). A hard lock stays until reset/exit; the
    # balance monitor re-trips within seconds if the new limit is already met.
    relit = ""
    if account_stops.get(acct) == "soft":
        del account_stops[acct]
        soft_stopped = False
        _recompute_session_lock()
        relit = " · lockout lifted — re-armed against the new limits"
        if paused:
            relit += " (session is paused — resume to trade)"
        logger.info(f"WEB LIMITS  {acct}  soft lockout lifted by new limits")
        _dash_set_alert(Fore.GREEN + f"  ▶  {acct} re-armed — new limits lift its lockout"
                        + Style.RESET_ALL)
    noted = "".join(f" · {n}" for n in notes)
    return True, f"limits saved for {acct}{noted}{relit}" + config_save_warning()


def _strip_ai_config(raw):
    """Remove every `ai` key from a profiles payload arriving over HTTP.

    An AI gate names an outbound endpoint and an environment variable whose
    value is sent as a bearer token, so accepting one over the web API would
    turn a single request into "POST my API key to this host". AI gates are
    configured from the terminal editor only; existing ones are preserved
    untouched by _web_set_profiles.
    """
    if isinstance(raw, dict):
        return {k: _strip_ai_config(v) for k, v in raw.items() if k != "ai"}
    if isinstance(raw, list):
        return [_strip_ai_config(v) for v in raw]
    return raw


def _mask_ai_config(raw):
    """Reduce every `ai` config in a profiles payload to its provider name.

    The web UI needs to KNOW a rule carries an AI gate — to show it, and so
    deleting the rule visibly discards it — but the read path must not hand
    out the gate's endpoint or API-key env var (see _strip_ai_config).
    """
    if isinstance(raw, dict):
        out = {}
        for k, v in raw.items():
            if k == "ai":
                if isinstance(v, dict) and v:
                    out[k] = {"provider": str(v.get("provider", ""))}
                continue
            out[k] = _mask_ai_config(v)
        return out
    if isinstance(raw, list):
        return [_mask_ai_config(v) for v in raw]
    return raw


def _extract_ai_hints(raw: dict) -> dict[str, list]:
    """Pop the web rules editor's `_ai_idx` markers out of a profiles payload.

    The editor can reorder, delete, and insert scoped rules, so each rule it
    sends carries the index of the served rule it descends from (-1 on a rule
    added in the editor). Markers are popped here so they never reach the
    config file, and each returned list is aligned with the rules that will
    survive load_account_profiles: a rule that coerces to nothing is skipped
    by both. An account whose rules carry NO markers at all returns no entry,
    which tells _restore_ai_config to fall back to positional matching — the
    pre-marker behavior; an all-new-rules save from the editor still carries
    its -1 markers, so old gates are not resurrected positionally there.
    """
    hints: dict[str, list] = {}
    for acct, prof in raw.items():
        if not isinstance(prof, dict) or not isinstance(prof.get("rules"), list):
            continue
        per: list = []
        saw_marker = False
        for rule in prof["rules"]:
            if not isinstance(rule, dict):
                continue
            idx = rule.pop("_ai_idx", None)
            is_marker = isinstance(idx, int) and not isinstance(idx, bool)
            saw_marker = saw_marker or is_marker
            if _coerce_rule(_strip_ai_config(rule), scoped=True):
                per.append(idx if is_marker else None)
        if per and saw_marker:
            hints[str(acct)] = per
    return hints


def _restore_ai_config(cleaned: dict, previous: dict,
                       hints: dict[str, list] | None = None) -> dict:
    """Carry each rule's existing AI gate across a web profile update.

    Gates only ever come from `previous` (server state), never from the
    wire. Rules are matched through the client's `_ai_idx` markers when the
    account sent any (the web editor reorders, deletes, and inserts rules),
    positionally when it didn't (payloads predating the markers). A marker
    that is out of range or already claimed restores nothing.
    """
    for acct, prof in cleaned.items():
        old = previous.get(acct, {})
        if old.get("default", {}).get("ai") and prof.get("default") is not None:
            prof["default"]["ai"] = old["default"]["ai"]
        old_rules = old.get("rules", [])
        acct_hints = (hints or {}).get(acct)
        claimed: set[int] = set()
        for i, rule in enumerate(prof.get("rules", [])):
            if acct_hints is None:
                src = i
            elif i < len(acct_hints):
                src = acct_hints[i]
            else:
                src = None
            if src is None or not 0 <= src < len(old_rules) or src in claimed:
                continue
            claimed.add(src)
            if old_rules[src].get("ai"):
                rule["ai"] = old_rules[src]["ai"]
    return cleaned


async def _web_set_profiles(raw, only=None) -> tuple[bool, str]:
    """Apply a profiles payload from the web editor.

    `only` names the one account the editor was open on: then exactly that
    account's entry is set (or removed when absent) and every other
    account keeps its server-side profile, whatever the page believed
    about them. The page's copy of the map comes from a poll that can be
    stale or — after a failed /api/state — empty, and before this a save
    from such a page replaced the whole map and silently wiped every other
    account's profile. Without `only` the payload is the whole map (older
    pages, scripts)."""
    if hard_stopped:
        return False, "session hard-locked — settings are frozen"
    if not isinstance(raw, dict):
        return False, "profiles must be a JSON object keyed by account"
    acct = None
    if only is not None:
        acct = sanitize_ati(str(only).strip())
        if not acct:
            return False, "account required"
    # A rule with no symbols and no strategies would apply to EVERY signal.
    # The loader drops such rules, but a save that silently loses a rule
    # the editor showed is the other half of the same trap: refuse it and
    # say which rule, before anything changes.
    bad = [(a, i) for a, i in scopeless_rules(raw) if acct is None or a == acct]
    if bad:
        where = "; ".join(f"{a} rule {i}" for a, i in bad)
        return False, (f"not saved — {where} has no symbols and no strategies, so it would "
                       "apply to every signal. Pick a strategy or symbol for it, or delete it")
    previous = {a: json.loads(json.dumps(p)) for a, p in account_profiles.items()}
    hints = _extract_ai_hints(raw)
    cleaned = load_account_profiles({"account_profiles": _strip_ai_config(raw)})
    cleaned = _restore_ai_config(cleaned, previous, hints)
    if acct is not None:
        merged = previous
        if acct in cleaned:
            merged[acct] = cleaned[acct]
        else:
            merged.pop(acct, None)
        cleaned = merged
    account_profiles.clear()
    account_profiles.update(cleaned)
    # Say what this save changed: the one account the editor was open on,
    # not the whole map it carried along (that read as "every profile
    # saved" when exactly one had).
    if acct is not None:
        what = (f"profile saved for {acct}" if acct in cleaned
                else f"profile reset for {acct} (back to default)")
    else:
        what = f"profiles saved for {', '.join(sorted(cleaned)) or 'no accounts'}"
    if save_account_profiles():
        refresh_terminal()
        return True, what
    refresh_terminal()
    return False, (f"{what} but NOT written to disk ({_cfg_last_error}) — it stays live "
                   "and the save is retried automatically; check the alert line")


def _web_export_profile(account) -> tuple[bool, object]:
    """Export document for the browser to download — AI gates stripped.

    The read path never hands out a gate's endpoint or key env var (see
    _mask_ai_config), so a browser export cannot carry gates; the file says
    so, and the terminal export (S → 8 → account → E) carries them.
    """
    acct = sanitize_ati(str(account or "").strip())
    if not acct:
        return False, "account required"
    if not account_profiles.get(acct):
        return False, f"{acct} has no profile to export"
    doc = export_profile_data(acct)
    if _has_ai_config(doc["profile"]):
        doc = _strip_ai_config(doc)
        doc["note"] = ("AI gates are not exported from the web UI — export from the "
                       "terminal (S → 8 → account → E) to carry them")
    return True, doc


async def _web_import_profile(account, data, preview: bool = False) -> tuple[bool, object]:
    """Replace one account's profile with an exported profile document.

    `preview=True` changes nothing and answers with profile_import_preview
    (current vs. incoming), which the page puts in its confirm.

    Like every profile payload arriving over HTTP the document is stripped
    of AI gates first (see _strip_ai_config). The account's previous
    profile — old gates included — is replaced whole, which is why this
    does not route through _web_set_profiles: an import is the one web
    write where "carry the existing gate across the edit" would be wrong.
    """
    if hard_stopped:
        return False, "session hard-locked — settings are frozen"
    acct = sanitize_ati(str(account or "").strip())
    if not acct:
        return False, "account required"
    if not isinstance(data, dict):
        return False, "profile document must be a JSON object"
    if preview:
        info, err = profile_import_preview(acct, _strip_ai_config(data))
        return (True, info) if info else (False, err)
    dropped = _has_ai_config(data)
    ok, msg = import_profile(acct, _strip_ai_config(data), source="the imported file")
    if ok:
        refresh_terminal()
        _live_invalidate()
        if dropped:
            msg += "  ⚠  its AI gate was not imported — AI gates are set from the terminal"
    return ok, msg


async def _web_update(action) -> tuple[bool, str]:
    """UPDATE button: "check" asks GitHub now; "install" downloads the
    verified installer and stops the app for it (see install_update)."""
    act = str(action or "install").strip().lower()
    if act == "check":
        rel = await asyncio.to_thread(check_for_update, True)
        if rel:
            return True, f"v{rel['version']} is available"
        return True, (f"v{__version__} is the latest"
                      + (f" (GitHub not reachable: {_update_last_error})" if _update_last_error else ""))
    if act != "install":
        return False, "action must be check or install"
    if hard_stopped:
        return False, "session hard-locked — exit to clear, then update"
    return await asyncio.to_thread(install_update)


async def _web_copy_profile(account, source) -> tuple[bool, str]:
    """Copy another account's profile onto this one, AI gate included.

    The gate never crosses the wire — it is the source account's own,
    already-validated config entry — so the reason the API refuses gates
    (a request naming an attacker's endpoint) does not apply here.
    """
    if hard_stopped:
        return False, "session hard-locked — settings are frozen"
    acct = sanitize_ati(str(account or "").strip())
    src = sanitize_ati(str(source or "").strip())
    if not acct or not src:
        return False, "account and source required"
    ok, msg = copy_profile(src, acct)
    if ok:
        refresh_terminal()
        _live_invalidate()
    return ok, msg


async def _web_reset_pnl() -> tuple[bool, str]:
    # reset_session_pnl() clears account_stops and hard_stopped, so without
    # this the web button quietly undoes a tripped risk limit — the one
    # control the app says can only be cleared by exiting.
    if hard_stopped:
        return False, ("session hard-locked — a stop or target was hit. "
                       "Exit and restart to clear it deliberately.")
    # Same path as the terminal's B → R: re-snapshot from the balances the
    # balance monitor already keeps current.
    reset_session_pnl()
    refresh_terminal()
    _dash_set_alert(Fore.GREEN + "  ↺  SESSION P&L RESET from web UI" + Style.RESET_ALL)
    logger.info("WEB RESET P&L")
    return True, "session P&L reset — balances re-snapshotted"


async def _web_close_position(account, instrument) -> tuple[bool, str]:
    acct = sanitize_ati(str(account or "").strip())
    instr = sanitize_ati(str(instrument or "").strip())
    if not acct or not instr:
        return False, "account and instrument required"
    if acct not in target_accounts():
        return False, f"{acct} is not a managed account"
    await asyncio.to_thread(fire_close_position, acct, instr)
    _live_invalidate(fresh=True)
    _dash_set_alert(Fore.RED + f"  ⛔  CLOSE {instr} on {acct} (web)" + Style.RESET_ALL)
    return True, f"close sent — {instr} on {acct}"


async def _web_set_micro_map(raw) -> tuple[bool, str]:
    """Persist micro-contract overrides ({"GC": "MGC"} style) from the web UI."""
    if hard_stopped:
        return False, "session hard-locked — settings are frozen"
    if not isinstance(raw, dict):
        return False, "micro map must be a JSON object"
    global micro_map
    cfg = load_config()
    overrides = {}
    for k, v in raw.items():
        key = sanitize_ati(str(k).strip().upper())
        val = sanitize_ati(str(v).strip().upper())
        if key and val:
            overrides[key] = val
    cfg["micro_map"] = overrides
    save_config(cfg)
    micro_map = load_micro_map(cfg)
    return True, f"{len(overrides)} micro override(s) saved" + config_save_warning()


async def _web_set_strategy_symbols(raw) -> tuple[bool, str]:
    """Persist the global strategy → symbol filter from the web UI.

    The UI sends the complete map on every save (like profiles), so an
    entry sanitized down to nothing is a removal.
    """
    if hard_stopped:
        return False, "session hard-locked — settings are frozen"
    if not isinstance(raw, dict):
        return False, "strategy_symbols must be a JSON object"
    cleaned = load_strategy_symbols({"strategy_symbols": raw})
    strategy_symbols.clear()
    strategy_symbols.update(cleaned)
    save_strategy_symbols()
    return True, (f"{len(cleaned)} strategy filter(s) saved"
                  if cleaned else "strategy filters cleared") + config_save_warning()


async def _web_set_favorites(raw) -> tuple[bool, str]:
    """Pin the contracts the ticket shows first (starred in the picker)."""
    if not isinstance(raw, list):
        return False, "favorites must be a list"
    favs: list[str] = []
    for item in raw:
        name = sanitize_ati(str(item).strip().upper())
        if name and name not in favs:
            favs.append(name)
    cfg = load_config()
    cfg["web_favorites"] = favs[:12]
    save_config(cfg)
    return True, f"{len(favs[:12])} favourite(s) saved" + config_save_warning()


def hidden_accounts() -> list[str]:
    """Accounts the operator folded away in the web UI (config
    "web_hidden_accounts"). Display only — a hidden account that holds a
    role is still shown and still traded."""
    raw = config_get("web_hidden_accounts")
    return [str(a) for a in raw if isinstance(a, str) and a] if isinstance(raw, list) else []


async def _web_hide_account(account, hidden) -> tuple[bool, str]:
    acct = sanitize_ati(str(account or "").strip())
    if not acct:
        return False, "account required"
    cfg = load_config()
    current = [a for a in hidden_accounts() if a != acct]
    if hidden:
        current.append(acct)
    cfg["web_hidden_accounts"] = current[:200]
    save_config(cfg)
    _live_invalidate()
    return True, (f"{acct} hidden — 'show hidden' brings it back" if hidden
                  else f"{acct} shown again") + config_save_warning()


_live_cache: dict = {"ts": 0.0, "seq": None, "data": None}
LIVE_ZERO_FREEZE_S = 180        # how long zeroed AccountItems freeze the live view
_live_zeroed_since: float | None = None   # wall-clock start of the current zeroed run
_live_lock = threading.Lock()
LIVE_CACHE_TTL = 1.0   # seconds; several browser tabs share one ATI round-trip (no-stream path)


def _live_invalidate(fresh: bool = False):
    """Drop the derived dashboard view so the next poll rebuilds it (a role
    or profile changed), and with `fresh` also start the stream's next
    dump now (positions just changed: a close or reversal was written)."""
    _live_cache["data"] = None
    if fresh:
        _snapshot_nudge()


def web_live(force: bool = False) -> dict:
    """Live NinjaTrader view for the web UI: every account NT reports, with
    role, cash, realized P&L, session P&L, open positions and working orders.

    This is the panel's source of truth — it shows what NinjaTrader actually
    has right now, including accounts this session does not manage, so the
    grid matches the terminal's balances screen instead of only echoing
    configured names.
    """
    with _live_lock:
        if snapshot_poller_running():
            # Served from the live bridge while it streams, else from the
            # shared stream: this request never waits on NinjaTrader. The
            # rows are rebuilt only when a new line or dump has landed (or
            # a role/profile edit dropped them) — otherwise the last build
            # is returned as is.
            snap = _bridge_snapshot()
            if snap is None:
                snap = _snap_latest
            if snap is None:
                snap = snapshot_after(0.0, SNAPSHOT_FIRST_WAIT)   # first poll after start
            if snap is None:
                snap = {"ok": False, "accounts": {}, "positions": [],
                        "working": {}, "ts": time.time(), "seq": None}
            elif (not force and _live_cache["data"] is not None
                    and _live_cache["seq"] == snap.get("seq")):
                return _live_cache["data"]
        else:
            # No stream (terminal tools, the test suite): poll directly,
            # throttled so several tabs still share one round-trip.
            fresh = _live_cache["data"] is not None and (
                time.time() - _live_cache["ts"] < LIVE_CACHE_TTL)
            if fresh and not force:
                return _live_cache["data"]
            snap = _bridge_snapshot()
            try:
                if snap is None:
                    snap = nt_snapshot(nt_port)
            except Exception as exc:
                logger.error(f"WEB LIVE  snapshot failed: {exc}")
                snap = {"ok": False, "accounts": {}, "positions": [],
                        "working": {}, "ts": time.time()}
        # A truncated or failed dump must not be rendered as "these accounts
        # and positions are gone" — that is what made rows blink. Same for a
        # dump that answers with AccountItems zeroed out: that is NT with its
        # broker connection down, not accounts at $0. Serve the last good
        # view instead and let the timestamp show it is stale — but only for
        # a bounded window: past it the zeros are no longer a blip being
        # ridden out but the actual state (one broker connection dropped for
        # the day, an account the firm zeroed), and freezing every OTHER
        # account's positions forever is worse than rendering the truth
        # with held balances.
        global _live_zeroed_since
        zeroed = bool(snap.get("ok")) and any(
            isinstance(info.get("cash"), (int, float))
            and _suspect_zero_balance(name, info["cash"])
            for name, info in snap["accounts"].items())
        if zeroed:
            if _live_zeroed_since is None:
                _live_zeroed_since = time.time()
            zeroed = time.time() - _live_zeroed_since < LIVE_ZERO_FREEZE_S
        elif snap.get("ok"):
            # Only a complete, non-zeroed dump proves recovery. Truncated
            # dumps interleaving with zeroed ones must not restart the
            # freeze clock — that made the "bounded" freeze unbounded.
            _live_zeroed_since = None
        if (not snap.get("ok") or zeroed) and _live_cache.get("last_good"):
            stale = dict(_live_cache["last_good"])
            stale["stale"] = True
            _live_cache.update(ts=time.time(), seq=snap.get("seq"), data=stale)
            return stale

        managed = target_accounts()
        hidden = set(hidden_accounts())
        rows = []
        names = list(snap["accounts"]) or list(managed)
        for name in names:
            info = snap["accounts"].get(name, {})
            if name == active_account:
                role = "leader"
            elif name in follower_accounts:
                role = "follower"
            elif name in roundrobin_accounts:
                role = "round-robin"
            else:
                role = ""
            start = session_start_balances.get(name)
            cash = _held_balance(name, info.get("cash"))  # outage zeros → last known
            # Named apart from session_pnl() deliberately: binding the name
            # locally here would shadow the function for the whole scope.
            sess_pnl = session_pnl(name, cash)
            rows.append({
                "name": name,
                "role": role,
                "managed": name in managed,
                "cash": cash,
                "realized": info.get("realized"),
                "session_pnl": sess_pnl,
                "working": snap["working"].get(name, 0),
                "stop": account_stops.get(name),
                "profile": profile_summary(name),
                "limits": get_account_limits(name),
                "positions": [p for p in snap["positions"] if p["account"] == name],
                # NinjaTrader lists every account its connections have ever
                # reported — closed evaluations included — so the page can
                # fold away what is not connected and what the operator hid.
                "status": str(info.get("status") or ""),
                "hidden": name in hidden,
            })
        rows.sort(key=lambda r: (not r["managed"], r["name"]))
        _annotate_sync(rows)
        # Positions in the same order as the grid — the accounts being
        # traded first — and tagged, so a book with hundreds of stale
        # accounts cannot push the live ones below the fold.
        positions = sorted(
            ({**p, "managed": p["account"] in managed} for p in snap["positions"]),
            key=lambda p: (p["account"] not in managed, p["account"], p["instrument"]))
        data = {"ok": snap["ok"], "accounts": rows, "stale": False,
                "positions": positions, "ts": snap["ts"],
                "totals": _live_totals(rows)}
        _live_cache.update(ts=time.time(), seq=snap.get("seq"), data=data,
                           last_good=data)
        return data


def _position_shape(positions: list[dict]) -> set[tuple[str, int]]:
    """(market, direction) pairs an account holds.

    Copy-traded accounts legitimately differ in SIZE — that is what
    per-account multipliers are for — so sync compares which markets are
    held and on which side, not how many contracts. Micro and full-size
    are the same market here, since an account may be sized to micros.
    """
    shape = set()
    for p in positions:
        root = _underlying_root(p["instrument"])
        if root and p["qty"]:
            shape.add((root, 1 if p["qty"] > 0 else -1))
    return shape


def _annotate_sync(rows: list[dict]):
    """Mark each copy-trade account in/out of sync with the leader.

    Out-of-sync is the failure mode copy trading actually suffers: a
    follower's entry was rejected, or its exit did not land, so it now
    holds something the leader does not (or misses something the leader
    has). Every copier surfaces failures somehow, but none of them show
    the one number a copy trader wants at a glance — how many accounts
    currently match. Round-robin accounts are exempt: holding different
    positions is the entire point of a rotation.
    """
    leader_row = next((r for r in rows if r["role"] == "leader"), None)
    leader_shape = _position_shape(leader_row["positions"]) if leader_row else set()
    for r in rows:
        r["sync_detail"] = ""   # always present so the UI contract is total
        if r["role"] == "leader":
            r["sync"] = "leader"
        elif r["role"] == "follower":
            shape = _position_shape(r["positions"])
            if shape == leader_shape:
                r["sync"] = "in-sync"
            else:
                r["sync"] = "out-of-sync"
                missing = leader_shape - shape
                extra = shape - leader_shape
                bits = []
                if missing:
                    bits.append("missing " + ", ".join(
                        f"{'long' if d > 0 else 'short'} {s}" for s, d in sorted(missing)))
                if extra:
                    bits.append("holds " + ", ".join(
                        f"{'long' if d > 0 else 'short'} {s}" for s, d in sorted(extra)))
                r["sync_detail"] = "; ".join(bits)
        elif r["role"] == "round-robin":
            r["sync"] = "rotation"
        else:
            r["sync"] = ""


def _hedge_conflicts(rows: list[dict]) -> list[dict]:
    """Managed accounts holding the same underlying on OPPOSITE sides.

    Prop firms treat this as hedging and liquidate for it: Apex requires
    all funded accounts trade the same direction and bans offsetting
    positions on the same or correlated instruments; Take Profit Trader's
    rule 6 bans opposite positions across any accounts outright. The check
    is at the UNDERLYING level because MyFunded Futures states plainly
    that E-mini NQ and Micro NQ are the same underlying — so a long MNQ
    against a short NQ is a hedge, not two unrelated trades.

    _position_shape already folds micro into full-size, so comparing
    shapes across accounts gives the underlying-level view for free.
    """
    sides: dict[str, dict[int, list[str]]] = {}
    for r in rows:
        if not r["managed"]:
            continue
        for root, direction in _position_shape(r["positions"]):
            sides.setdefault(root, {}).setdefault(direction, []).append(r["name"])
    conflicts = []
    for root, by_dir in sorted(sides.items()):
        if len(by_dir) > 1:
            conflicts.append({
                "root": root,
                "long": sorted(by_dir.get(1, [])),
                "short": sorted(by_dir.get(-1, [])),
            })
    return conflicts


def _live_totals(rows: list[dict]) -> dict:
    """Roll-up tiles: exposure and copy health across managed accounts."""
    managed = [r for r in rows if r["managed"]]
    followers = [r for r in managed if r["role"] == "follower"]
    return {
        "hedges": _hedge_conflicts(rows),
        "accounts": len(managed),
        "realized": sum(r["realized"] or 0 for r in managed),
        "session_pnl": sum(r["session_pnl"] or 0 for r in managed
                           if r["session_pnl"] is not None),
        "open_positions": sum(len(r["positions"]) for r in managed),
        "contracts": sum(abs(p["qty"]) for r in managed for p in r["positions"]),
        "working": sum(r["working"] or 0 for r in managed),
        "in_sync": sum(1 for r in followers if r["sync"] == "in-sync"),
        "followers": len(followers),
        "out_of_sync": [r["name"] for r in followers if r["sync"] == "out-of-sync"],
        "locked": [r["name"] for r in managed if r["stop"]],
    }


# ---------- Daily P&L history (calendar) ----------
# A durable day-by-day trading record for the web P&L calendar, built from
# data the app already watches: the same /api/live snapshot the dashboard
# renders (ATI cash + positions) and the strategy identity each entry WRITE
# already carries. Nothing new is asked of NinjaTrader.
#
# Two layers, deliberately separate in trustworthiness:
#   · The per-day per-account NET (last cash − first cash of the session
#     date, less money that crossed the account boundary) is authoritative
#     — same source and same definition as the session P&L tile, fees
#     included, no attribution involved.
#   · Trades are the drill-down: when an (account, root) position shrinks
#     between observations, the account's cash delta over that window is
#     attributed to the root(s) that closed. One root closing (the normal
#     case) is exact; several roots closing inside one poll window split
#     the delta by closed contracts and are flagged "approx". The day's
#     Σtrades can still differ from the net by drift — the UI shows that
#     remainder as its own line instead of hiding it.
#
# Every cash movement lands in exactly one of three buckets, because a
# dollar that belongs to none of them is a dollar that makes the headline
# net and the trade-derived stats disagree with no way to see why:
#   · a window that CLOSES something → that trade's P&L;
#   · a window that only OPENS something → entry cost, parked on the
#     position and paid back into the trade when it closes;
#   · a window with no position activity at all → a transfer (deposit,
#     withdrawal, fee sweep), held out of P&L and reported separately.
#
# Days are keyed by get_session_id() (the CME close date), so Sunday-night
# trades land on Monday like every other session number in the app.

# The record is kept as ONE FILE PER MONTH under PNL_DIR, forever. Three
# reasons it is not one growing file:
#   · Nothing is ever deleted. A single file had to be pruned to stay a
#     sane size to load and rewrite; a month only ever rewrites itself, so
#     the archive can keep every year of it for the cost of one small file.
#   · Paging back a month reads that month — about 50 KB — instead of
#     every day ever recorded, so browsing stays flat no matter how deep
#     the history gets.
#   · A file that cannot be parsed costs one month, not the whole record,
#     and is never overwritten unless that month is the live one.
PNL_DIR = DATA_HOME / ".voidorigin_pnl"
PNL_HISTORY_FILE = DATA_HOME / ".voidorigin_pnl_history.json"   # legacy, migrated once
PNL_TRACK_INTERVAL = 2.0        # seconds between live-view observations
PNL_SAVE_MIN_GAP_S = 10.0       # batch disk writes; data loss window is tiny
PNL_TRADES_PER_DAY_CAP = 2000   # runaway guard — a real day is nowhere close
PNL_SETTLE_POLLS = 3            # quiet polls before the transfer identity is trusted
PNL_LATE_FALLBACK_S = 180.0     # after a restart, late money joins the last row only this soon after it
PNL_MONTH_CACHE = 6             # past months held in memory while paging
# How long a dispatched entry may sit unfilled before the record stops
# believing in it. NinjaTrader books an entry's commission into RealizedPnL
# before the position reaches the snapshot, so there is always a window
# where money has moved and no position explains it; inside this window it
# is read as that order's entry cost. Generous against CONFIRM_TIMEOUT so a
# slow fill keeps its strategy label, and bounded so a never-filled order
# cannot keep claiming money — or lending its name to it — all session.
PNL_STAGED_TTL_S = 120.0
# How far apart two `unseen` rows may sit and still be read as one
# rollover artifact and its negation. They were minted a poll or two
# apart; this is generous against that and far short of anything a pair
# of real fills would do.
PNL_PHANTOM_PAIR_S = 30.0

_pnl_lock = threading.Lock()    # history is read from web threads, fed by the loop
_pnl_history: dict | None = None            # LIVE month only: {"v": 2, "days": {...}}
_pnl_hot_month: str | None = None           # which month _pnl_history holds
_pnl_cache: "OrderedDict[str, dict]" = OrderedDict()   # past month -> days, for paging
_pnl_migrated = False                       # legacy split attempted this run
_pnl_prev: dict[str, dict] = {}             # account -> {"cash", "shape"} last observed
_pnl_open_meta: dict[tuple[str, str], dict] = {}  # (account, ROOT) -> entry meta
# account -> (session date, the rows written for its most recent close), so
# a fill whose cash lands a poll after the position vanished can still be
# handed to the trade that earned it instead of falling on the floor.
_pnl_recent: dict[str, tuple[str, list[dict]]] = {}
# account -> [cash, realized, consecutive polls unchanged]. Guards the
# transfer identity against being read mid-settlement — see _pnl_observe.
_pnl_stable: dict[str, list] = {}
_pnl_dirty = False
_pnl_last_save = 0.0
_pnl_written_stat: dict[str, tuple | None] = {}   # month -> (mtime_ns, size) as this process last read/wrote it
_pnl_unflushed: dict[str, dict] = {}              # a left month whose flush was refused -> its days


_PNL_SHARD_RE = re.compile(r"^\d{4}-\d\d$")


PNL_CORRECTIONS_FILE = "corrections.json"   # in PNL_DIR; applied once, at load


def _pnl_shard(month: str) -> Path:
    return PNL_DIR / f"{month}.json"


def _pnl_dir_ready() -> bool:
    """Make sure the archive directory exists and is private. Never raises."""
    try:
        PNL_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.error(f"PNL HISTORY  archive directory unusable ({exc})")
        return False
    if not IS_WINDOWS:
        try:
            os.chmod(PNL_DIR, 0o700)
        except OSError:
            pass          # DrvFs (the Windows drive seen from WSL) ignores modes
    return True


def _pnl_read_shard(month: str) -> dict:
    """One month's day records, {} when there are none. Never raises.

    A month that will not parse is reported and served empty rather than
    taken as "no history" for everything — and because only the live
    month is ever written, a damaged old month is never overwritten."""
    try:
        with open(_pnl_shard(month), "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        _pnl_written_stat[month] = None
        return {}
    except (json.JSONDecodeError, OSError) as exc:
        logger.error(f"PNL HISTORY  {month} could not be read ({exc}) — that "
                     "month shows empty; the file is left alone for recovery")
        return {}
    _pnl_written_stat[month] = _pnl_shard_stat(month)
    days = data.get("days") if isinstance(data, dict) else None
    if not isinstance(days, dict):
        return {}
    # A hand-edited file: a day whose key is not a date or whose record is
    # not an object is set aside (reported, not served) so one bad line
    # cannot stop the month — or the app — from loading. Inside a day,
    # `accounts` and `trades` of the wrong shape are treated as absent by
    # every reader; a trade row that is not an object is dropped here.
    bad = [k for k, rec in days.items()
           if not (isinstance(k, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", k) and isinstance(rec, dict))]
    for k in bad:
        days.pop(k, None)
    fixed = 0
    for rec in days.values():
        if "accounts" in rec and not isinstance(rec.get("accounts"), dict):
            rec["accounts"] = {}
            fixed += 1
        trades = rec.get("trades")
        if "trades" in rec and not isinstance(trades, list):
            rec["trades"] = []
            fixed += 1
        elif isinstance(trades, list) and any(not isinstance(t, dict) for t in trades):
            rec["trades"] = [t for t in trades if isinstance(t, dict)]
            fixed += 1
    if bad or fixed:
        logger.error(f"PNL HISTORY  {month}: {len(bad)} day record(s) that are not a dated object "
                     f"and {fixed} malformed field(s) were set aside on load — the file is left "
                     "as it is until this month is next written")
    healed = _pnl_strip_phantom_pairs(days)
    if healed:
        logger.info(
            f"PNL HISTORY  {month}: dropped {healed} rollover phantom row(s) "
            "left by the RealizedPnL counter restart — they cancelled, so "
            "every total is unchanged")
    return days


def _pnl_write_shard(month: str, payload: str) -> bool:
    """Atomically replace one month's file. Never raises; False on failure."""
    global _pnl_written_stat
    if not _pnl_dir_ready():
        return False
    try:
        _write_atomic(_pnl_shard(month), payload, ".pnl")
    except OSError as exc:
        logger.error(f"PNL HISTORY  save failed for {month}: {exc} — kept in memory, "
                     "will retry")
        return False
    _pnl_written_stat[month] = _pnl_shard_stat(month)
    return True


def _pnl_shard_stat(month: str) -> tuple | None:
    try:
        st_ = os.stat(_pnl_shard(month))
    except OSError:
        return None
    return (st_.st_mtime_ns, st_.st_size)


def _pnl_trade_key(t: dict) -> tuple:
    """Identity of a trade row across copies of the archive. NOT its pnl:
    a row's pnl is amended in place after it is written (a fill that
    settles a poll late is added to the row that earned it), so a copy on
    disk can legitimately carry an older number for the same trade — and
    keying on it would re-import that stale copy as a second trade."""
    return (str(t.get("account")), repr(t.get("ts")), str(t.get("symbol") or ""),
            str(t.get("side") or ""), bool(t.get("unseen")))


def _pnl_merge_days(into: dict, other: dict) -> int:
    """Fold `other`'s day records into `into` without losing either side.

    A day only one side has is copied. A day both have keeps `into`'s
    per-account baselines (they describe the process that is writing) and
    gains any account only `other` saw; trade rows are unioned, matched on
    (account, ts, symbol, pnl), in time order. Returns how many rows or
    days were added — 0 means `into` already held everything."""
    added = 0
    if not isinstance(other, dict):
        return 0
    for date, rec in other.items():
        if not isinstance(date, str) or not isinstance(rec, dict):
            continue
        mine = into.get(date)
        if not isinstance(mine, dict):
            into[date] = json.loads(json.dumps(rec))
            added += 1
            continue
        if not isinstance(mine.get("accounts"), dict):
            mine["accounts"] = {}
        other_accts = rec.get("accounts")
        for name, acct in (other_accts.items() if isinstance(other_accts, dict) else ()):
            if name not in mine["accounts"] and isinstance(acct, dict):
                mine["accounts"][name] = json.loads(json.dumps(acct))
                added += 1
        if not isinstance(mine.get("trades"), list):
            mine["trades"] = []
        trades = mine["trades"]
        have = {_pnl_trade_key(t) for t in trades if isinstance(t, dict)}
        other_trades = rec.get("trades")
        new_rows = [t for t in (other_trades if isinstance(other_trades, list) else [])
                    if isinstance(t, dict) and _pnl_trade_key(t) not in have]
        if new_rows:
            trades.extend(json.loads(json.dumps(new_rows)))
            trades.sort(key=lambda t: (t.get("ts") if isinstance(t.get("ts"), (int, float)) else 0))
            added += len(new_rows)
    return added


def _pnl_shard_readable(month: str) -> bool:
    """False only when the month's file EXISTS and will not parse — the one
    state in which writing over it destroys a recoverable record."""
    try:
        with open(_pnl_shard(month), "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return True
    except (json.JSONDecodeError, OSError):
        return False
    return isinstance(data, dict) and isinstance(data.get("days"), dict)


def _pnl_merge_from_disk(month: str, days: dict) -> int:
    """Before the live month is written back whole: if the file changed
    since this process last read or wrote it, fold what is there into
    memory. That is what keeps a second writer — a WSL run left open while
    the Windows one starts, or the other way round — from erasing a
    month of the other's trades with its own copy."""
    if _pnl_shard_stat(month) == _pnl_written_stat.get(month):
        return 0
    on_disk = _pnl_read_shard(month)
    if not on_disk:
        return 0
    try:
        added = _pnl_merge_days(days, on_disk)
    except Exception as exc:           # a malformed row must never stall the archive
        logger.error(f"PNL HISTORY  {month}: merge from disk failed ({exc}) — "
                     "writing this process's copy")
        return 0
    if added:
        logger.warning(f"PNL HISTORY  {month}: merged {added} record(s) another writer "
                       "put on disk — two SocketTraders may be running against the same "
                       "data home")
    return added


def _pnl_months() -> list[str]:
    """Every month on record, oldest first. Never raises."""
    try:
        return sorted(p.stem for p in PNL_DIR.glob("*.json")
                      if _PNL_SHARD_RE.match(p.stem))
    except OSError:
        return []


def _pnl_migrate_legacy():
    """Split the old single-file history into months, once.

    The original file is renamed rather than deleted — it is a trading
    record, and a migration that eats one is not a migration."""
    global _pnl_migrated
    if _pnl_migrated:
        return
    _pnl_migrated = True
    try:
        if not PNL_HISTORY_FILE.exists():
            return
        with open(PNL_HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        logger.error(f"PNL HISTORY  legacy file not migrated ({exc}) — it is "
                     "left in place untouched")
        return
    days = (data or {}).get("days") or {}
    by_month: dict[str, dict] = {}
    for date, rec in days.items():
        if isinstance(date, str) and len(date) >= 7:
            by_month.setdefault(date[:7], {})[date] = rec
    for month, recs in by_month.items():
        merged = dict(recs)
        merged.update(_pnl_read_shard(month))   # anything already sharded wins
        _pnl_write_shard(month, json.dumps({"v": 2, "days": merged}))
    try:
        PNL_HISTORY_FILE.rename(
            PNL_HISTORY_FILE.with_name(PNL_HISTORY_FILE.name + ".migrated"))
    except OSError:
        pass
    logger.info(f"PNL HISTORY  migrated {len(days)} day(s) into "
                f"{len(by_month)} monthly file(s) under {PNL_DIR}")


def _pnl_apply_corrections(month: str, days: dict) -> int:
    """Apply operator corrections to the live month's trade rows, once.

    PNL_DIR/corrections.json holds {"v": 1, "rows": [{"day": "2026-10-08",
    "ts": <row ts>, "account": "Sim101", "strategy": "Gooping", "role":
    "follower"}, ...]}. A row is matched by day, account and its exact
    `ts`; only `strategy` and `role` can be set (an empty role removes
    it). Corrections for this month are consumed whether or not they
    matched — a miss is logged — and the rest wait for their month. This
    is how a row the recorder named wrong gets fixed without stopping the
    trader: the live month is written back from memory, so an edit to the
    archive on disk would only be overwritten."""
    path = PNL_DIR / PNL_CORRECTIONS_FILE
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return 0
    except (json.JSONDecodeError, OSError) as exc:
        logger.error(f"PNL HISTORY  {PNL_CORRECTIONS_FILE} could not be read "
                     f"({exc}) — left alone")
        return 0
    rows = data.get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return 0
    keep: list = []
    applied = missed = 0
    for c in rows:
        day = str((c or {}).get("day") or "") if isinstance(c, dict) else ""
        if not day.startswith(month + "-"):
            keep.append(c)
            continue
        try:
            want = float(c.get("ts"))
        except (TypeError, ValueError):
            missed += 1
            continue
        hits = [t for t in ((days.get(day) or {}).get("trades") or [])
                if isinstance(t, dict) and t.get("account") == c.get("account")
                and isinstance(t.get("ts"), (int, float))
                and abs(t["ts"] - want) < 0.001]
        if not hits:
            missed += 1
            continue
        for t in hits:
            if "strategy" in c:
                t["strategy"] = str(c["strategy"] or "")
            if "role" in c:
                if c["role"]:
                    t["role"] = str(c["role"])
                else:
                    t.pop("role", None)
        applied += 1
    try:
        if keep:
            fd, tmp = tempfile.mkstemp(dir=str(PNL_DIR), prefix=".corr", suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"v": 1, "rows": keep}, f)
            os.replace(tmp, path)
        else:
            os.remove(path)
    except OSError as exc:
        logger.error(f"PNL HISTORY  {PNL_CORRECTIONS_FILE} could not be updated: {exc}")
    if applied or missed:
        logger.info(f"PNL HISTORY  {month}: applied {applied} correction(s) from "
                    f"{PNL_CORRECTIONS_FILE}"
                    + (f", {missed} matched no row" if missed else ""))
    return applied


def _pnl_hot(month: str) -> dict:
    """Day records for `month`, loaded as the live month. Caller holds the lock.

    Switching months flushes the one being left, so a session that rolls
    over midnight on the 1st cannot strand the previous month's last
    trades in memory."""
    global _pnl_history, _pnl_hot_month, _pnl_dirty
    if _pnl_hot_month == month and _pnl_history is not None:
        return _pnl_history["days"]
    if _pnl_dirty and _pnl_hot_month and _pnl_history is not None:
        _pnl_merge_from_disk(_pnl_hot_month, _pnl_history["days"])
        if _pnl_write_shard(_pnl_hot_month,
                            json.dumps({"v": 2, "days": _pnl_history["days"]})):
            _pnl_dirty = False
        else:
            # Not lost: the calendar keeps serving it from the cache and
            # _pnl_save retries the write until it lands.
            _pnl_cache[_pnl_hot_month] = _pnl_history["days"]
            _pnl_unflushed[_pnl_hot_month] = _pnl_history["days"]
    _pnl_migrate_legacy()
    _pnl_hot_month = month
    _pnl_history = {"v": 2, "days": _pnl_read_shard(month)}
    _pnl_apply_corrections(month, _pnl_history["days"])
    # _pnl_read_shard heals rollover phantoms on the way in and corrections
    # land here; the live month is the one that gets written back, so make
    # sure the amended copy is.
    _pnl_dirty = True
    _pnl_cache.pop(month, None)          # the live copy supersedes any cached one
    return _pnl_history["days"]


def _pnl_days(month: str) -> dict:
    """Day records for any month — live from memory, past from disk.
    Caller holds the lock."""
    if _pnl_hot_month == month and _pnl_history is not None:
        return _pnl_history["days"]
    _pnl_migrate_legacy()
    cached = _pnl_cache.get(month)
    if cached is None:
        cached = _pnl_read_shard(month)
        _pnl_cache[month] = cached
        while len(_pnl_cache) > PNL_MONTH_CACHE:
            _pnl_cache.popitem(last=False)
    else:
        _pnl_cache.move_to_end(month)
    return cached


def _pnl_load(month: str | None = None) -> dict:
    """The live month's record, hot-loading `month` when one is named.

    Kept as the way to reach the in-memory day map directly; everything
    that only wants to read a month should use _pnl_month()."""
    with _pnl_lock:
        m = month or _pnl_hot_month or (get_session_id() or "")[:7]
        if not m:
            return {"v": 2, "days": {}}
        _pnl_hot(m)
        return _pnl_history


def _pnl_save(force: bool = False):
    """Atomically persist the live month when dirty (throttled unless forced).

    Only the current month is ever rewritten, so the cost of a save does
    not grow with the depth of the archive."""
    global _pnl_dirty, _pnl_last_save
    # Left-behind months first. Serialised under the lock, WRITTEN outside
    # it: a rename waiting out a sharing lock must not park the observer
    # (the asyncio thread) or the calendar behind it.
    with _pnl_lock:
        pending = []
        for m, d in _pnl_unflushed.items():
            _pnl_merge_from_disk(m, d)
            pending.append((m, json.dumps({"v": 2, "days": d})))
    for month, payload in pending:
        if _pnl_write_shard(month, payload):
            with _pnl_lock:
                _pnl_unflushed.pop(month, None)
    with _pnl_lock:
        if _pnl_history is None or not _pnl_dirty or not _pnl_hot_month:
            return
        if not force and time.monotonic() - _pnl_last_save < PNL_SAVE_MIN_GAP_S:
            return
        month = _pnl_hot_month
        _pnl_merge_from_disk(month, _pnl_history["days"])
        payload = json.dumps({"v": 2, "days": _pnl_history["days"]})
        _pnl_dirty = False
        _pnl_last_save = time.monotonic()
    if not _pnl_write_shard(month, payload):
        # The write was refused (a Windows lock, a full or missing drive):
        # the record is still in memory, so mark it dirty again or the
        # next save — the one at exit included — would find nothing to do
        # and the day's last trades would never reach disk. If the session
        # rolled into a new month while the write was out, the old month
        # is no longer the live one: park its payload for the retry loop
        # above instead of letting it fall between the two.
        with _pnl_lock:
            if _pnl_hot_month == month:
                _pnl_dirty = True
            elif month not in _pnl_unflushed:
                try:
                    _pnl_unflushed[month] = json.loads(payload)["days"]
                except (ValueError, KeyError, TypeError):
                    pass


def _pnl_side(action: str) -> int:
    """+1 for a buy, -1 for a sell, 0 when the OIF action is not known."""
    a = (action or "").strip().upper()
    if a in ("BUY", "BUYTOCOVER"):
        return 1
    if a in ("SELL", "SELLSHORT"):
        return -1
    return 0


def _pnl_follows_a_close(meta: dict, action: str, now: float) -> bool:
    """Does an entry staged now follow the position `meta` describes OUT?

    Yes when dispatch has fired a close on that position and the flag is
    still inside its window, or when the entry goes the other way from the
    side the position was last seen holding — a reset before an opposite
    entry writes both. Either way the position on the books is leaving,
    and the new label is for its successor, not for it."""
    fired = meta.get("close_fired")
    if isinstance(fired, (int, float)) and now - fired <= PNL_STAGED_TTL_S:
        return True
    side = _pnl_side(action)
    held = meta.get("side")
    return bool(side and held and side != held)


def _pnl_next_slot(meta: dict, now: float) -> dict | None:
    """The label staged for the position that follows `meta`'s, while fresh.

    An entry that never fills must not name a position that opens an hour
    later, so the slot ages out on the same clock as any staged entry."""
    nxt = meta.get("next")
    if not isinstance(nxt, dict):
        return None
    staged = nxt.get("staged_ts")
    if not isinstance(staged, (int, float)) or now - staged > PNL_STAGED_TTL_S:
        meta.pop("next", None)
        return None
    return nxt


def _pnl_meta_from_next(nxt: dict) -> dict:
    """A fresh root record waiting on the entry `nxt` was staged for."""
    meta = {"strategies": list(nxt.get("strategies") or []), "ts": None,
            "avg": None, "cost": 0.0, "staged_ts": nxt.get("staged_ts")}
    if nxt.get("role"):
        meta["role"] = nxt["role"]
    if nxt.get("sides"):
        meta["sides"] = dict(nxt["sides"])
    return meta


def _pnl_keep_labels_on_side(meta: dict, held: int):
    """Drop staged labels whose entry went the other way from the position
    that showed up: a reset cancels the entry it found unfilled, and that
    entry's name must not ride on the fill that followed it. A label with
    no known side stays, and so do all of them when none agrees — an
    unexplained position is still better named than blank."""
    sides = meta.get("sides") or {}
    names = meta.get("strategies") or []
    kept = [s for s in names if sides.get(s, held) == held]
    if kept and len(kept) != len(names):
        meta["strategies"] = kept


def _pnl_note_open(account: str, instrument: str, ident: tuple[str, str],
                   manual: bool = False, source: str = "",
                   now: float | None = None, role: str = "",
                   action: str = ""):
    """Stage strategy attribution for an entry the write path just fired.

    Called from _ledger_note_file, i.e. inside the dispatch path — it must
    never raise and never do I/O. The observed position (pnl_tracker_task)
    later adopts this label; stacked entries from different strategies on
    one root accumulate, and the close joins them ("A + B").

    Staging also starts a clock. Until a snapshot actually shows the
    position, this entry is the only explanation the record has for money
    NinjaTrader books before the fill becomes visible, and the only name it
    could lend to an orphaned amount — both of which have to expire, or an
    order that never filled goes on claiming trades hours later.

    A hand-fired entry is labelled by the surface it came from, so the
    calendar separates a click in the web UI from one in the terminal.
    Neither can be confused with a trade taken straight off a NinjaTrader
    chart: that one never reaches this function at all, and is recognised
    downstream by having no staged label despite an observed open.

    `role` is the leg's part in the signal — "follower" for a copy of the
    leader's entry, "round-robin" for the rotation's one draw — kept on
    the position so its trade row can say so beside the strategy name.
    The leader's own legs carry none.

    `action` is the OIF side (BUY/SELL). An entry that follows the open
    position out — a close was fired on it, or this goes the other way —
    is staged for the NEXT position on the root, never on the one about
    to leave: on 2026-10-08 21:15 the XRetest short was staged over the
    MSSComp long on SimEverything, the long was seen closing at 21:15:11
    and took the root's whole record with it, and the short seen at
    21:15:20 had no name left — "Manual", for a copy trade."""
    try:
        root = _alias_root(instrument).upper()
        if not account or not root:
            return
        label = (ident[1] or "").strip() or (ident[0] or "").strip()
        if not label and manual:
            label = (source or "").strip() or "Manual"
        stamp = time.time() if now is None else now
        side = _pnl_side(action)
        meta = _pnl_open_meta.setdefault(
            (account, root), {"strategies": [], "ts": None, "avg": None,
                              "cost": 0.0, "staged_ts": None})
        if meta.get("ts") is not None and _pnl_follows_a_close(meta, action, stamp):
            # The position on the books is leaving: this label belongs to
            # the one that comes next on the root. Kept aside so the
            # closing row never wears it and the opening row never loses
            # it when the close is seen a poll before the fill.
            nxt = _pnl_next_slot(meta, stamp)
            if nxt is None:
                nxt = meta["next"] = {"strategies": [], "role": "",
                                      "staged_ts": stamp}
            if label and label not in nxt["strategies"]:
                nxt["strategies"].append(label)
            if label and side:
                nxt.setdefault("sides", {})[label] = side
            if role:
                nxt["role"] = role
            return
        if meta.get("ts") is None:
            # Nothing has been observed on this root yet, so this dispatch
            # is what the record is waiting on. Adding to an already-open
            # position must not restart the clock: that position is real
            # and its meta is no longer pending anything.
            meta["staged_ts"] = stamp
        if label and label not in meta["strategies"]:
            meta["strategies"].append(label)
        if label and side:
            meta.setdefault("sides", {})[label] = side
        if role:
            meta["role"] = role
    except Exception as exc:      # bookkeeping must never block dispatch
        logger.error(f"PNL HISTORY  note_open failed: {exc}")


def _pnl_note_close(account: str, instrument: str, now: float | None = None):
    """Record that a close was fired for a root that still holds a position.

    Trade rows are cut from the CHANGE in net position between two polls,
    which cannot see a leg that opens and closes inside one interval. Close
    one contract and take another the same way two seconds later and the
    snapshot reads -1 then -1: nothing closed, nothing opened, and two
    round trips collapse into a single row carrying the first one's entry
    price and open time, with a hold spanning both.

    Polling faster would not fix it — there is always an interval. The
    dispatch path is the only place that knows, so it says so here, and
    the observer treats the next open on this root as a fresh leg however
    the quantity happens to line up.

    Never raises and never does I/O: it is called from inside dispatch."""
    try:
        key = (account, _alias_root(instrument).upper())
        meta = _pnl_open_meta.get(key)
        if meta is not None and meta.get("ts") is not None:
            # Only a position the record believes is OPEN can be re-legged.
            meta["close_fired"] = time.time() if now is None else now
    except Exception as exc:      # bookkeeping must never block dispatch
        logger.error(f"PNL HISTORY  note_close failed: {exc}")


def _pnl_strip_phantom_pairs(days: dict) -> int:
    """Drop equal-and-opposite `unseen` rows minted moments apart.

    Before RealizedPnL was recognised as a session-scoped counter, every
    session rollover differenced it across its restart and booked the
    previous session as a fill, then booked its exact negation when the
    settle-up closed the gap that opened. One pair per account per
    rollover, four figures apiece on a one-lot book.

    The cause is fixed, but the rows are already written, and they are
    what a reader sees. They cancel, so removing both leaves every total
    in the archive exactly where it was — which is also the check: a pair
    that does not sum to zero is not one of these and is left alone.

    Runs on load, so the record heals itself on the next restart instead
    of needing a maintenance pass with the trader stopped."""
    dropped = 0
    for rec in days.values():
        trades = rec.get("trades") if isinstance(rec, dict) else None
        if not isinstance(trades, list) or len(trades) < 2:
            continue
        uns = [(i, t) for i, t in enumerate(trades)
               if isinstance(t, dict) and t.get("unseen")
               and isinstance(t.get("pnl"), (int, float))
               and isinstance(t.get("ts"), (int, float))]
        drop: set[int] = set()
        for a, (i, t) in enumerate(uns):
            if i in drop or abs(t["pnl"]) < 0.005:
                continue
            for j, u in uns[a + 1:]:
                if (j not in drop
                        and abs(u["ts"] - t["ts"]) <= PNL_PHANTOM_PAIR_S
                        and abs(u["pnl"] + t["pnl"]) < 0.005):
                    drop.update((i, j))
                    break
        if drop:
            rec["trades"] = [t for i, t in enumerate(trades) if i not in drop]
            dropped += len(drop)
    return dropped


def _pnl_staged_pending(account: str, shape: dict[str, int],
                        ts: float) -> list[tuple[tuple[str, str], dict]]:
    """Entries dispatched for `account` that no snapshot has shown yet.

    An entry is pending only while all three hold: no poll has ever seen
    the position (`ts` is None), the current snapshot does not show it, and
    the dispatch is still inside PNL_STAGED_TTL_S. That last clause is the
    whole point — without it a rejected order stays 'pending' forever and
    keeps answering for money it had nothing to do with."""
    out = []
    for key, meta in _pnl_open_meta.items():
        if key[0] != account or key[1] in shape:
            continue
        if meta.get("ts") is not None:
            continue
        staged = meta.get("staged_ts")
        if staged is None or ts - staged > PNL_STAGED_TTL_S:
            continue
        out.append((key, meta))
    return out


def _pnl_expire_staged(account: str, shape: dict[str, int], date: str,
                       trades: list, ts: float) -> bool:
    """Drop dispatched entries that never became a position.

    Anything parked on one is money that did leave the balance, so it is
    handed back to the late-settlement path on the way out rather than
    dropped — the day has to keep adding up even when the guess about
    which order spent it turns out to be wrong."""
    changed = False
    for key in [k for k, m in _pnl_open_meta.items()
                if k[0] == account and k[1] not in shape
                and m.get("ts") is None]:
        meta = _pnl_open_meta[key]
        staged = meta.get("staged_ts")
        # No staged_ts means dispatch never put this here — it is a
        # position adopted at startup, which is real and simply has not
        # been seen closing yet. Only a dispatched entry can go stale.
        if staged is None or ts - staged <= PNL_STAGED_TTL_S:
            continue
        _pnl_open_meta.pop(key, None)
        cost = round(float(meta.get("cost") or 0.0), 2)
        if abs(cost) >= 0.005:
            logger.info(
                f"PNL HISTORY  {account}: {key[1]} never filled — releasing "
                f"${cost:+,.2f} of entry cost back for attribution")
            if _pnl_settle_late(account, cost, date, trades, ts, shape):
                changed = True
    return changed


def _pnl_shape(row: dict) -> dict[str, int]:
    """Signed contracts per root one live account row currently holds."""
    shape: dict[str, int] = {}
    for p in row.get("positions") or []:
        root = _alias_root(str(p.get("instrument") or "")).upper()
        try:
            qty = int(p.get("qty") or 0)
        except (TypeError, ValueError):
            qty = 0
        if root and qty:
            shape[root] = shape.get(root, 0) + qty
    return shape


def _pnl_avg_price(row: dict, root: str) -> float | None:
    """Average entry price the snapshot reports for one root, if any."""
    for p in row.get("positions") or []:
        if _alias_root(str(p.get("instrument") or "")).upper() == root:
            try:
                avg = float(p.get("avg_price"))
            except (TypeError, ValueError):
                continue
            if math.isfinite(avg) and avg:
                return avg
    return None


_pnl_unclassified: set[tuple[str, str]] = set()   # (date, account) warned


def _pnl_warn_unclassified(date: str, name: str, dcash: float):
    """Say once a day when a cash move cannot be told apart from P&L.

    Without RealizedPnL a flat account whose cash moved is either a
    transfer or a fill nobody attributed, and the two are identical from
    here. The safe reading wins — it stays in the day's P&L — but a
    feature that quietly never fires is worse than one that says it
    cannot decide, so it is said out loud, once."""
    if (date, name) in _pnl_unclassified:
        return
    if len(_pnl_unclassified) > 4000:     # only unbounded across years
        _pnl_unclassified.clear()
    _pnl_unclassified.add((date, name))
    logger.warning(
        f"PNL HISTORY  {name} {date}: ${dcash:+,.2f} moved with the account "
        "flat and no RealizedPnL reported — a transfer and an unattributed "
        "fill are indistinguishable here, so it stays in the day's P&L. "
        "Deposits and withdrawals are only held out for accounts where "
        "NinjaTrader reports RealizedPnL.")


def _pnl_settle_late(account: str, amount: float, date: str,
                     trades: list, ts: float,
                     shape: dict[str, int]) -> bool:
    """Give trading cash that arrived after its close to the trade it made.

    NinjaTrader can drop a position from the snapshot a poll before the
    fill reaches CashValue. The close is then seen with no money attached
    — the tell is a trade row of exactly $0.00 — and the money turns up in
    a later window where no position changed, which used to be discarded.

    What that loses is a whole leg, not a commission. It is why a quiet
    session of a few big trades could drift further from its balance than
    a busy one: the gap follows the size of the fills that settled late,
    never the number of trades.

    With nothing to hand it to — a whole round trip inside polls nobody
    saw, which a truncated ATI dump, an outage or a restart all produce —
    a row is minted for it instead, so the day's trades never stop adding
    up to the day's balance. That row is marked `unseen` and carries only
    what the dispatch path had already staged, so it can never be read as
    an observed fill."""
    have = _pnl_recent.get(account)
    rows = have[1] if have and have[0] == date else None
    if rows:
        # Only rows that are IN the record: a row a rebuild replaced is a
        # dead dict, and money written to it is money gone from the day.
        rows = [r for r in rows if any(r is t for t in trades)] or None
    if not rows:
        # In-memory state is gone (a restart), but the day's rows are not:
        # the account's last close is still the trade this money came
        # from. Falling back to it is what puts a late-settling winner
        # back on the trade that earned it instead of somewhere else.
        # Only a RECENT close, though: money landing long after the last
        # row is trading nobody here saw (2026-11-05 13:05: −$1,349 of
        # manual trades during a 40-minute blind spot was glued onto a
        # 12:14 row), and that belongs in a row of its own.
        mine = [t for t in trades if t.get("account") == account
                and not t.get("unseen")]
        rows = mine[-1:] if mine else None
        if rows and ts - float(rows[0].get("ts") or 0) > PNL_LATE_FALLBACK_S:
            rows = None
    if not rows:
        return _pnl_unseen_row(account, amount, date, trades, ts, shape)
    total = sum(abs(r.get("qty") or 0) for r in rows)
    for r in rows:
        share = (amount if len(rows) == 1 else
                 amount * (abs(r.get("qty") or 0)) / total if total else
                 amount / len(rows))
        r["pnl"] = round(r["pnl"] + share, 2)
        r["late"] = True
    return True


def _pnl_unseen_row(account: str, amount: float, date: str,
                    trades: list, ts: float, shape: dict[str, int]) -> bool:
    """Record realized P&L from a fill no poll ever saw, as its own row.

    Marked `unseen` and filled only from what the dispatch path had
    already staged. The amount is NinjaTrader's own; the market, side and
    size are genuinely unknown and are left empty rather than guessed,
    because a plausible-looking market on a trading record is worse than
    an admitted blank."""
    if len(trades) >= PNL_TRADES_PER_DAY_CAP:
        return False
    # Borrow the market from a staged entry only when the account is flat
    # and exactly one entry is still pending — anything else would be a
    # guess. Pending is the operative word: an order that was rejected
    # hours ago is not evidence about this money, and letting it answer
    # here is how a strategy that never filled ends up owning the day's
    # biggest win.
    pending = _pnl_staged_pending(account, shape, ts) if not shape else []
    key, meta = pending[0] if len(pending) == 1 else (None, {})
    row = {
        "ts": round(ts, 3),
        "account": account,
        "symbol": key[1] if key else "",
        "side": "",
        "qty": 0,
        "strategy": " + ".join(meta.get("strategies") or []),
        "entry": meta.get("avg"),
        "opened_ts": meta.get("ts"),
        "pnl": round(amount, 2),
        "approx": True,
        "unseen": True,
    }
    if meta.get("role"):
        row["role"] = meta["role"]
    trades.append(row)
    logger.warning(
        f"PNL HISTORY  {account} {date}: ${amount:+,.2f} of realized P&L from "
        "a fill no poll observed — recorded as an unseen trade so the day "
        "still adds up; its market and side are not known")
    return True


def _pnl_realized_restarted(name: str, acct_day: dict, prev: dict,
                            date: str, realized: float | None,
                            shape: dict[str, int], ts: float | None = None) -> bool:
    """True when RealizedPnL is no longer the counter it was last poll.

    NinjaTrader's RealizedPnL is session-scoped: it restarts at zero with
    the trading session. It is a counter, and the one thing that may never
    be done with a counter is difference it across a restart — the answer
    is the whole previous session, sign inverted, and nothing about it is
    a fill. Once a day at the rollover that produced a pair of `unseen`
    rows per account: one for the phantom delta, and its exact negation
    moments later when the settle-up closed the gap the first had opened.
    Both amounts equal to the account's previous session, which is why a
    quiet day could show a four-figure "largest win" on a one-lot book.

    Two ways the epoch ends. The session date turning over is the expected
    one and needs no evidence — that boundary is already known, and the
    new day's baseline is read off the new counter. The other is
    NinjaTrader restarting at an instant that is not this app's boundary,
    recognised only by its signature: the reading lands on zero, from
    somewhere else, with no position in either snapshot that could have
    closed to put it there.

    Deliberately strict. Missing a restart costs a pair of rows that
    cancel and are excluded from every trade statistic; mistaking a real
    fill for a restart would quietly drop money out of the record, and
    the day would stop adding up to its balance with nothing to say why.

    Re-anchors the day's realized baseline onto the new counter, carrying
    across whatever this day had already booked on the old one, so the
    transfer identity keeps describing this session and not the last.

    With NinjaTrader's log in view the "no position" half of the signature
    is not needed: the tail reads every execution for the account, so a
    counter landing on exactly zero while the position sat still and NO
    execution was read for the account is a restart too — the 18:00
    reset reaching the snapshot a few polls after this app's own boundary
    with a swing trade held overnight, or NinjaTrader restarted
    mid-trade. Without that relaxation the whole previous session was
    booked as a trade (−$pr, `late` or `unseen`) and then again, sign
    inverted, as a transfer."""
    pr = prev.get("realized")
    if realized is None or not isinstance(pr, (int, float)):
        return False
    if prev.get("date") != date:
        # A new session day is a new counter by definition, and the fresh
        # acct_day was seeded from the new one — nothing to re-anchor. The
        # session's own realized anchor (a mid-day "Reset P&L") is from a
        # counter that no longer exists: drop it, and the tile falls back
        # to the fresh day's baseline, which was seeded from the session's.
        session_realized_anchor.pop(name, None)
        return True
    if abs(realized) >= BALANCE_ZERO_EPS or abs(pr) < BALANCE_ZERO_EPS:
        return False
    if shape or prev.get("shape"):
        # Only a position that sat still between the polls: one that
        # changed was a fill, and this zero may be what it made.
        if shape != prev.get("shape") or ts is None or not _fills_active(ts):
            return False
        last_exec = _fills_last_exec.get(name)
        if last_exec is not None and ts - last_exec <= FILLS_BOOK_GRACE_S:
            return False       # a fill was just read: this zero may be its result
    base = acct_day.get("start_realized")
    if isinstance(base, (int, float)):
        acct_day["start_realized"] = round(realized - (pr - base), 2)
    anchor = session_realized_anchor.get(name)
    if isinstance(anchor, (int, float)):
        session_realized_anchor[name] = round(realized - (pr - anchor), 2)
    logger.info(
        f"PNL HISTORY  {name}: NinjaTrader's RealizedPnL restarted "
        f"(${pr:+,.2f} to ${realized:+,.2f}) — re-baselined rather than "
        "booked as a fill")
    return True


def _pnl_tracks(name: str, managed: bool, day: dict | None = None) -> bool:
    """Does the calendar follow this account?

    Every account in the copy set, and every account the balance monitor
    knows this session (it reports every account on the connection,
    managed or not) that the operator has not folded away in the web UI.
    The operator sets a follower to OFF while trading it by hand "so
    trades don't interfere", and back on when done — or not, when done
    for the day. Those are the trades they most want to see, and until
    now they were exactly the ones dropped: PTLOP's 12:53–13:04 scalps
    on Nov 5, 1632306's first two trades on Nov 6, each invisible until
    the role came back and then glued onto an old row as a lump. An
    account with a ~$0.00 balance never gets a record (the seeding rule),
    so the dormant ones on the connection cost nothing."""
    if managed:
        return True
    if name in hidden_accounts():
        return False
    if day and name in (day.get("accounts") or {}):
        return True
    # Known to the monitor AND carrying money: the connection reports
    # dozens of dormant prop accounts at $0.00, and a record for each of
    # those is seventy empty names in the ACCOUNT list (1.0.5rc5, 11:03).
    return _monitor_knows_money(name)


def _monitor_knows_money(name: str) -> bool:
    """Has the balance monitor seen this account with a nonzero balance?"""
    bal = session_current_balances.get(name, session_start_balances.get(name))
    return isinstance(bal, (int, float)) and abs(bal) > BALANCE_ZERO_EPS


def _pnl_seed_start(name: str, acct_day: dict, cash: float,
                    realized: float | None, ts: float) -> None:
    """Baseline for an account the calendar first sees this session.

    The balance the SESSION opened with, not the cash at first sight. The
    balance monitor keeps a session baseline for every account the dump
    reports, managed or not, so an account that joins the copy set
    mid-session carries its whole session: 1632306, 2026-11-06, traded
    by hand from 23:18, added at 00:04 — its day read +$1,285.56 (the
    six trades after it joined) against NinjaTrader's +$614.08 (all
    eight), the two losses before 00:04 having come out of the balance
    before the old baseline was taken. The dashboard tile already read
    +$614.08 from the same session baseline; the calendar now agrees
    with it. Transfers the monitor has already booked this session come
    across too, and the realized baseline is set so the transfer
    identity (cash − start − adj == realized − start_realized) holds
    from the first poll. With no session baseline (an account the
    monitor never saw) the first reading is the baseline, as before."""
    base = session_start_balances.get(name)
    adj = session_adjustments.get(name)
    if (isinstance(base, (int, float)) and math.isfinite(base)
            and abs(base) > BALANCE_ZERO_EPS):
        start = float(base)
        adj = round(float(adj), 2) if isinstance(adj, (int, float)) and math.isfinite(adj) else 0.0
    else:
        start, adj = cash, 0.0
    acct_day["start"] = start
    if adj:
        acct_day["adj"] = adj
    # Pinned together so the two always describe one window.
    acct_day["start_realized"] = (round(realized - (cash - start - adj), 2)
                                  if isinstance(realized, (int, float)) else realized)
    acct_day["start_ts"] = round(ts, 3)
    joined = round(cash - start - adj, 2)
    if abs(joined) >= 0.005:
        acct_day["joined_pnl"] = joined     # what the account had made before it joined
        logger.info(f"PNL HISTORY  {name}: joins mid-session with ${joined:+,.2f} already "
                    f"realized — baseline taken from the session open ({start:,.2f})")


def _pnl_rebase_late_joiner(name: str, acct_day: dict) -> bool:
    """One-time repair of a record seeded by the old rule (cash at first
    sight) for an account that had joined mid-session. Recognised by its
    signature: the realized baseline equals exactly the balance move
    between the session baseline and that first reading — the pre-join
    trades, which NinjaTrader's counter had and the calendar missed.
    Rebases onto the session baseline; a record seeded at the open (the
    two baselines agree) is only stamped. Returns True when changed."""
    if "start" not in acct_day or "start_ts" in acct_day:
        return False
    acct_day["start_ts"] = 0.0                    # looked at; never again
    base = session_start_balances.get(name)
    start, sr = acct_day.get("start"), acct_day.get("start_realized")
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (base, start, sr)):
        return True
    missed = round(float(start) - float(base), 2)
    if abs(missed) < 1.0 or abs(float(sr) - missed) >= 1.0:
        return True
    acct_day["start"] = float(base)
    acct_day["start_realized"] = round(float(sr) - missed, 2)
    acct_day["joined_pnl"] = missed
    logger.info(f"PNL HISTORY  {name}: rebased onto the session open — ${missed:+,.2f} "
                "made before the account joined is now in its day")
    return True


def _pnl_reconcile(name: str, acct_day: dict, cash: float,
                   realized: float | None, shape: dict[str, int],
                   settled: bool) -> bool:
    """Re-derive how much of an account's balance move was not trading.

    Watching deltas go by can only ever find a transfer the app was
    running for. This asks a different question, and asks it from scratch
    every time: NinjaTrader's RealizedPnL resets with the session and
    books commissions into itself, so across a whole session

        (cash − session baseline) − realized  ==  money from outside

    exactly. A deposit that landed while the app was down, or before any
    of this existed, still falls straight out of that subtraction.

    Derived, never accumulated, so it is idempotent — a restart, a replay
    or a double poll all land on the same number instead of stacking.

    Only while FLAT. An open position has already paid its entry
    commission out of cash while realized still books nothing, and that
    gap is not a transfer; reconciling mid-trade would flicker it into
    the calendar as one. Flat, every fill is settled and the identity is
    exact, so the value simply holds until the position closes.

    Returns True when the stored value changed."""
    if realized is None or shape or not settled or "start" not in acct_day:
        return False
    base_r = acct_day.get("start_realized")
    if base_r is None:
        # Written before this was recorded. The baseline is that session's
        # first reading and NT's realized restarts at the session too, so
        # the pair describes one window and realized began it at zero.
        base_r = 0.0
        acct_day["start_realized"] = 0.0
    adj = round((cash - acct_day["start"]) - (realized - base_r), 2)
    if abs(adj) < 0.005:
        adj = 0.0
    # The dashboard tile and the risk check read the same money from here
    # — measured from the SESSION's own anchor where one was taken. The
    # day's baseline stood in for it before, and the two part ways the
    # moment the operator presses "Reset P&L" mid-day: the baseline moved
    # to the current cash, the day's realized baseline did not, and the
    # next poll wrote the whole day's realized back in as a withdrawal.
    sb = session_start_balances.get(name)
    if sb is not None:
        anchor = session_realized_anchor.get(name)
        if not isinstance(anchor, (int, float)):
            anchor = base_r
        session_adjustments[name] = round((cash - sb) - (realized - anchor), 2)
    changed = acct_day.get("adj", 0.0) != adj
    if changed:
        if adj:
            logger.info(
                f"PNL HISTORY  {name}: ${adj:+,.2f} of the session's balance "
                "move is not trading P&L (NinjaTrader's realized accounts "
                "for the rest) — booked as a transfer, held out of every "
                "P&L number")
        acct_day["adj"] = adj
    return changed


def _pnl_settle_session(name: str, acct_day: dict, cash: float,
                        shape: dict[str, int], trades: list,
                        date: str, ts: float, settled: bool) -> bool:
    """Close the gap between an account's trade rows and its day net.

    The backstop, and deliberately the LAST thing each poll does, so the
    precise per-window attribution always gets first refusal — running it
    earlier would mint a row for money the same poll was about to attach
    to a real trade.

    Flat, NinjaTrader's realized is the session's whole trading result, so
    anything the rows do not account for is P&L that never got one: fills
    lost to a truncated ATI dump, an outage, or a restart landing between
    the open and the close. It becomes an `unseen` row rather than a
    number on the unattributed line that nobody can read.

    Needs a baseline and a flat book; mid-trade the cash has already paid
    a commission that realized has not booked, and that is not a gap."""
    # Same quiet-window rule as _pnl_reconcile: mid-settlement the balance
    # is behind the rows, and "closing the gap" would move a trade's P&L
    # back and forth under the reader until the cash caught up.
    if (shape or not settled or "start" not in acct_day
            or "last" not in acct_day):
        return False
    mine = [t for t in trades if t.get("account") == name]
    # Money already parked on an entry that has not reached the snapshot is
    # spent but not yet recordable. It is not a gap, and minting a row for
    # it here would take the commission straight back off the position it
    # was just attached to.
    parked = sum(float(m.get("cost") or 0.0)
                 for _, m in _pnl_staged_pending(name, shape, ts))
    gap = round((cash - acct_day["start"] - (acct_day.get("adj") or 0.0))
                - sum(t["pnl"] for t in mine) - parked, 2)
    if abs(gap) < 0.005:
        return False
    return _pnl_settle_late(name, gap, date, trades, ts, shape)


# ---------- Fills engine ----------
# Trade rows cut from NinjaTrader's own execution lines, not from the
# difference between two position snapshots.
#
# 2026-11-05 11:00:02: one NQ-MacroZoneB signal fanned out to four
# accounts and every leg was stopped out within 1.0 s of filling. The 2 s
# snapshot diff saw SimWhop's leg (labelled right), caught SimAI's 3-lot
# mid-partial as 1 contract (a 1-lot row, the other two "unobserved"), and
# never saw SimTEST's or PTLOP's at all ("unobserved fill", no market, no
# side). The same poll-timing lottery is what minted $0.00 rows (the
# position left the snapshot a poll after its money moved, so the money
# went `late` onto the previous trade) and "Manual" rows after a restart
# (the attribution lived in memory only).
#
# NinjaTrader logs every fill the instant it happens — price, size, side,
# account, the order it filled — and bracket_guard_task already tails that
# log every second. So: each fill opens or closes lots on (account, root),
# FIFO; a closing fill cuts a row with the exact entry and exit, the lots'
# strategy labels (staged by the dispatch path when it fired the entry),
# and a P&L from the prices and the contract's point value. NinjaTrader's
# realized, when it lands within FILLS_MONEY_WINDOW_S, replaces the
# estimate with the exact dollars; the day-end settle-up stays as the
# backstop. Open lots and their labels persist across restarts.
#
# The snapshot diff remains the engine when NinjaTrader's log is not in
# view (no output directory, log not readable, the tail not running).
FILLS_MAX_AGE_S = 120.0        # an execution line older than this is history
FILLS_MONEY_WINDOW_S = 8.0     # realized landing within this of a row is that row's
FILLS_ENTRY_COMM_WINDOW_S = 8.0  # realized dipping within this of an entry is its commission
FILLS_OPEN_FILE = "open_lots.json"   # in PNL_DIR: open lots + labels, for restarts
_fills_lots: dict[tuple[str, str], list[dict]] = {}   # (account, ROOT) -> open lots, FIFO
_fills_wait: dict[str, list[tuple[float, dict]]] = {}  # account -> rows awaiting NT's dollars
_fills_entries: dict[str, list[tuple[float, str, int]]] = {}  # account -> recent (ts, ROOT, qty) opens
_fills_comm: dict[tuple[str, str], float] = {}         # (account, ROOT) -> $/contract/side, learned
_fills_dirty = False
_fills_seen_xids: "OrderedDict[str, float]" = OrderedDict()   # execution ids already applied
_fills_last_row: dict[tuple[str, str], tuple[str, dict]] = {}  # (account, ROOT) -> (closing order id, its row)
_fills_last_exec: dict[str, float] = {}                # account -> stamp of the last execution line read for it
FILLS_MERGE_S = 60.0           # partial fills of one closing order land in one row
# Dollars per 1.00 of price, by root. The bridge reports NinjaTrader's own
# PointValue per position (snapshot "pv"), which wins; this table is the
# fallback for the roots a futures account is likely to trade.
_POINT_VALUE: dict[str, float] = {
    "NQ": 20.0, "MNQ": 2.0, "ES": 50.0, "MES": 5.0, "RTY": 50.0, "M2K": 5.0,
    "YM": 5.0, "MYM": 0.5, "NKD": 5.0, "EMD": 100.0,
    "GC": 100.0, "MGC": 10.0, "SI": 5000.0, "SIL": 1000.0, "HG": 25000.0, "MHG": 2500.0,
    "PL": 50.0, "PA": 100.0,
    "CL": 1000.0, "MCL": 100.0, "QM": 500.0, "NG": 10000.0, "QG": 2500.0, "MNG": 1000.0,
    "RB": 42000.0, "HO": 42000.0, "BZ": 1000.0,
    "ZB": 1000.0, "ZN": 1000.0, "ZF": 1000.0, "ZT": 2000.0, "UB": 1000.0, "TN": 1000.0,
    "ZC": 50.0, "ZS": 50.0, "ZW": 50.0, "ZM": 100.0, "ZL": 600.0, "KE": 50.0,
    "HE": 400.0, "LE": 400.0, "GF": 500.0,
    "6E": 125000.0, "6B": 62500.0, "6J": 12500000.0, "6A": 100000.0, "6C": 100000.0,
    "6S": 125000.0, "6N": 100000.0, "M6E": 12500.0, "M6B": 6250.0, "M6A": 10000.0, "DX": 1000.0,
    "BTC": 5.0, "MBT": 0.1, "ETH": 50.0, "MET": 0.1,
    "VX": 1000.0, "VXM": 100.0,
}
_fills_pv_seen: dict[str, float] = {}     # ROOT -> point value NinjaTrader reported


def _point_value(root: str) -> float | None:
    r = (root or "").upper()
    pv = _fills_pv_seen.get(r)
    if pv:
        return pv
    return _POINT_VALUE.get(r)


def _fills_note_point_values(doc: dict) -> None:
    """Remember NinjaTrader's own point value per root when a bridge line
    carries them ({"pv": {"NQ": 20, ...}}) or a position row does."""
    global _fills_dirty
    if not isinstance(doc, dict):
        return
    pvs = doc.get("pv")
    if isinstance(pvs, dict):
        for root, pv in pvs.items():
            try:
                v = float(pv)
            except (TypeError, ValueError):
                continue
            r = str(root or "").strip().upper()
            if r and v > 0 and _fills_pv_seen.get(r) != v:
                _fills_pv_seen[r] = v
                _fills_dirty = True
    for row in doc.get("accounts") or []:
        if not isinstance(row, dict):
            continue
        for p in row.get("positions") or []:
            if not isinstance(p, dict):
                continue
            try:
                pv = float(p.get("pv") or 0)
            except (TypeError, ValueError):
                continue
            if pv > 0:
                root = _alias_root(str(p.get("instrument") or p.get("inst") or "")).upper()
                if root and _fills_pv_seen.get(root) != pv:
                    _fills_pv_seen[root] = pv
                    _fills_dirty = True


def _session_date_of(stamp: float) -> str | None:
    """Session id (close date) of a wall-clock moment — the machine's local
    time, as NinjaTrader stamps its log, read in Eastern time."""
    try:
        local = datetime.fromtimestamp(stamp).astimezone()
        return get_session_id(local.astimezone(ET))
    except (OverflowError, OSError, ValueError):
        return None


def _fills_active(now: float | None = None) -> bool:
    """Is the fills engine the one cutting rows right now? True while
    NinjaTrader's log is in view (the tail read it within NT_TAIL_FRESH_S)."""
    return _nt_tail_alive(now)


def _fills_net(key: tuple[str, str]) -> int:
    return sum(int(l.get("qty") or 0) for l in _fills_lots.get(key) or [])


# OIF lines seen but not yet matched to the order NinjaTrader submitted
# for them, and order id -> (strategy, role) once matched.
_fills_oif_pending: dict[tuple[str, str], list[dict]] = {}   # (account, ROOT) -> [{ts, side, qty, label, role}]
_fills_oid_label: "OrderedDict[tuple[str, str], tuple[str, str]]" = OrderedDict()
FILLS_OIF_BIND_S = 15.0        # the Entry for a file is submitted within this of the file


class _FillsState:
    """Everything the fills engine keeps between lines. The LIVE state's
    attributes are the module-level dicts themselves (same objects), so
    the engine and the rest of the app share them; a rebuild from an old
    log gets a state of its own and never touches the live one."""

    def __init__(self, live: bool = False):
        if live:
            self.lots, self.wait, self.entries = _fills_lots, _fills_wait, _fills_entries
            self.comm, self.seen, self.last_row = _fills_comm, _fills_seen_xids, _fills_last_row
            self.oif_pending, self.oid_label = _fills_oif_pending, _fills_oid_label
            self.orders, self.meta, self.recent = _nt_orders, _pnl_open_meta, _pnl_recent
            self.sink: list | None = None          # rows go to the record
            self.accounts: set[str] | None = None  # target_accounts() decides
        else:
            self.lots, self.wait, self.entries, self.comm = {}, {}, {}, {}
            self.seen, self.last_row = OrderedDict(), {}
            self.oif_pending, self.oid_label = {}, OrderedDict()
            self.orders, self.meta, self.recent = {}, {}, {}
            self.sink = []
            self.accounts = set()
        self.live = live


_LIVE: "_FillsState | None" = None


def _fills_state(state: "_FillsState | None") -> "_FillsState":
    global _LIVE
    if state is not None:
        return state
    if _LIVE is None:
        _LIVE = _FillsState(live=True)
    return _LIVE


def _fills_note_oif(oif: str, stamp: float, state: "_FillsState | None" = None) -> None:
    """Remember what this app asked for, from NinjaTrader's echo of the file."""
    S = _fills_state(state)
    parts = oif.split(";")
    if len(parts) < 13:
        return
    cmd, account, instr, action, qty = parts[0].strip().upper(), parts[1].strip(), parts[2].strip(), \
        parts[3].strip().upper(), parts[4].strip()
    label, sid = parts[11].strip(), parts[12].strip()
    if cmd not in ("PLACE", "REVERSEPOSITION") or not account or not instr:
        return
    try:
        q = int(qty)
    except ValueError:
        return
    side = 1 if action == "BUY" else -1 if action == "SELL" else 0
    if not side:
        return
    role = "follower" if sid.endswith("~" + account) else ""
    key = (account, _alias_root(instr).upper())
    rows = [r for r in S.oif_pending.get(key) or [] if stamp - r["ts"] <= FILLS_OIF_BIND_S]
    rows.append({"ts": stamp, "side": side, "qty": q, "label": label, "role": role})
    S.oif_pending[key] = rows[-8:]


def _fills_bind_order(account: str, oid: str, instr: str, action: str, qty: int,
                      stamp: float, state: "_FillsState | None" = None) -> None:
    """The Entry order NinjaTrader submitted for a file this app wrote:
    same account, root, side and size, within FILLS_OIF_BIND_S of the
    file. Its id now carries the file's strategy."""
    S = _fills_state(state)
    if not oid or (account, oid) in S.oid_label:
        return
    act = (action or "").strip().lower()
    side = 1 if act.startswith("buy") else -1 if act.startswith("sell") else 0
    key = (account, _alias_root(instr).upper())
    rows = S.oif_pending.get(key) or []
    for i, r in enumerate(rows):
        if r["side"] == side and r["qty"] == qty and 0 <= stamp - r["ts"] <= FILLS_OIF_BIND_S:
            S.oid_label[(account, oid)] = (r["label"], r["role"])
            del rows[i]
            break
    while len(S.oid_label) > 1024:
        S.oid_label.popitem(last=False)


def _fills_label(account: str, root: str, side: int, stamp: float,
                 oid: str = "", lots: list[dict] | None = None,
                 state: "_FillsState | None" = None) -> tuple[str, str]:
    """(strategy label, role) for a lot opening on (account, root) in
    `side` (+1 long, -1 short): what the dispatch path staged for this
    root — the strategies it fired entries for, their sides — or nothing
    for a fill nobody here fired (a Chart Trader trade: "Manual").

    One staged label goes to one order: a second partial fill of the same
    order wears the first partial's label, a second order on the root
    takes the next label still unclaimed, and an order with nothing left
    to claim wears the last label fired that way (an add-on)."""
    S = _fills_state(state)
    for lot in lots or []:
        if oid and lot.get("oid") == oid:
            return lot.get("strategy") or "", lot.get("role") or ""
    bound = S.oid_label.get((account, oid)) if oid else None
    if bound is not None:
        return bound
    meta = S.meta.get((account, root)) or {}
    nxt = meta.get("next") if isinstance(meta.get("next"), dict) else None
    source = meta
    labels = list(meta.get("strategies") or [])
    sides = meta.get("sides") or {}
    same = [s for s in labels if sides.get(s, side) == side]
    if not same and nxt:
        source = nxt
        same = [s for s in (nxt.get("strategies") or [])
                if (nxt.get("sides") or {}).get(s, side) == side]
    if not same:
        return "", ""
    staged = source.get("staged_ts")
    if staged is not None and stamp - staged > PNL_STAGED_TTL_S and meta.get("ts") is None:
        return "", ""                      # the staged entry is stale: not this fill
    claimed = source.setdefault("lotted", [])
    fresh = [s for s in same if s not in claimed]
    pick = fresh[0] if fresh else same[-1]
    if pick not in claimed:
        claimed.append(pick)
    return pick, source.get("role") or ""


def _fills_follows(account: str) -> bool:
    """Which accounts' fills the live engine turns into rows: the copy set,
    and any account the balance monitor knows this session (it reports
    every account on the connection, managed or not) that the operator
    has not folded away — so an account traded by hand with its role OFF
    gets its rows. Accounts the dump never showed are nobody's, and so are
    the dormant ones at $0.00: the same rule as _pnl_tracks, so a row is
    never cut for an account the calendar keeps no record of."""
    if account in target_accounts():
        return True
    if account in hidden_accounts():
        return False
    return _monitor_knows_money(account)


def _fills_on_execution(account: str, instrument: str, price: float, qty: int,
                        mp: str, oid: str, stamp: float, xid: str = "",
                        state: "_FillsState | None" = None) -> list[dict]:
    """Apply one NinjaTrader fill to the lots of (account, root). A fill in
    the direction of what is held (or onto a flat root) opens lots; one
    against it closes lots FIFO and cuts a trade row; more than is held
    closes everything and opens the rest the other way (a reversal).
    Returns the rows cut (usually none or one)."""
    S = _fills_state(state)
    if qty <= 0 or not math.isfinite(price) or price <= 0:
        return []
    if S.accounts is not None:
        if account not in S.accounts:
            return []
    elif not _fills_follows(account):
        return []
    xid = xid or f"{account}|{oid}|{stamp:.3f}|{price}|{qty}"
    if xid in S.seen:
        return []
    S.seen[xid] = stamp
    while len(S.seen) > 2048:
        S.seen.popitem(last=False)
    global _fills_dirty
    if S.live:
        _fills_last_exec[account] = max(stamp, _fills_last_exec.get(account, 0.0))
    root = _alias_root(instrument).upper()
    if not root:
        return []
    key = (account, root)
    signed = qty if mp == "Long" else -qty
    lots = S.lots.setdefault(key, [])
    net = sum(int(l["qty"]) for l in lots)
    rows: list[dict] = []
    remaining = abs(signed)
    direction = 1 if signed > 0 else -1
    if net and (net > 0) != (signed > 0):
        # Closing against what is held, oldest lots first.
        pieces: list[dict] = []
        while remaining and lots and (lots[0]["qty"] > 0) != (signed > 0):
            lot = lots[0]
            held = abs(int(lot["qty"]))
            take = min(remaining, held)
            share_cost = float(lot.get("cost") or 0.0) * take / held
            pieces.append({"qty": take, "price": float(lot["price"]), "ts": lot["ts"],
                           "strategy": lot.get("strategy") or "", "role": lot.get("role") or "",
                           "cost": share_cost, "side": 1 if lot["qty"] > 0 else -1})
            if take == held:
                lots.pop(0)
            else:
                lot["qty"] = (held - take) * (1 if lot["qty"] > 0 else -1)
                lot["cost"] = float(lot.get("cost") or 0.0) - share_cost
            remaining -= take
        if pieces:
            rows.append(_fills_cut_row(account, root, instrument, pieces, price, oid, stamp, S))
    if remaining:
        # Opening (or the far side of a reversal).
        label, role = _fills_label(account, root, direction, stamp, oid, lots, S)
        lots.append({"qty": remaining * direction, "price": price, "ts": stamp,
                     "strategy": label, "role": role, "cost": 0.0, "oid": oid})
        S.entries.setdefault(account, []).append((stamp, root, remaining))
        S.entries[account] = S.entries[account][-32:]
        meta = S.meta.setdefault(
            key, {"strategies": [], "ts": None, "avg": None, "cost": 0.0})
        if meta.get("ts") is None:
            meta["ts"] = stamp
        meta["side"] = direction
        meta["avg"] = _fills_avg(lots)
        if label and label not in meta.get("strategies", []):
            meta.setdefault("strategies", []).append(label)
        if role and not meta.get("role"):
            meta["role"] = role
    if not lots:
        S.lots.pop(key, None)
        if S.live:
            _ledger_prune_flat(account, root)
        gone = S.meta.pop(key, None)
        nxt = _pnl_next_slot(gone, stamp) if gone else None
        if nxt is not None:
            S.meta[key] = _pnl_meta_from_next(nxt)
    if S.live:
        _fills_dirty = True
    return rows


def _fills_avg(lots: list[dict]) -> float | None:
    tot = sum(abs(int(l["qty"])) for l in lots)
    if not tot:
        return None
    return sum(abs(int(l["qty"])) * float(l["price"]) for l in lots) / tot


def _fills_exit_kind(account: str, root: str, oid: str,
                     state: "_FillsState | None" = None) -> str:
    """stop / target / close / entry (a reversal) / manual — from the name
    NinjaTrader gave the order that filled, per its log."""
    book = _fills_state(state).orders.get((account, root)) or {}
    rec = book.get(oid)
    name = (rec[0] if rec else "") or ""
    if _nt_is_stop_name(name):
        return "stop"
    low = name.lower()
    if low.startswith("target"):
        return "target"
    if low.startswith("close") or low.startswith("exit"):
        return "close"
    if low.startswith("entry"):
        return "reverse"
    return "manual" if not name else low


def _fills_cut_row(account: str, root: str, instrument: str, pieces: list[dict],
                   exit_price: float, oid: str, stamp: float,
                   state: "_FillsState | None" = None) -> dict:
    """One trade row for the lots a closing fill just took out. A later
    partial fill of the SAME closing order (NinjaTrader fills a 3-lot stop
    as 2 then 1) joins the row it started instead of cutting another."""
    global _pnl_dirty
    S = _fills_state(state)
    qty = sum(p["qty"] for p in pieces)
    side = pieces[0]["side"]
    cost = sum(p["cost"] for p in pieces)                 # entry commissions parked on the lots
    labels: list[str] = []
    for p in pieces:
        for s in (p["strategy"] or "").split(" + "):
            if s and s not in labels:
                labels.append(s)
    role = next((p["role"] for p in pieces if p["role"]), "")
    prior = S.last_row.get((account, root))
    if prior and oid and prior[0] == oid and stamp - float(prior[1]["ts"]) <= FILLS_MERGE_S:
        row = prior[1]
        q0 = int(row["qty"])
        entry = (float(row["entry"]) * q0 + sum(p["qty"] * p["price"] for p in pieces)) / (q0 + qty)
        exit_vwap = (float(row["exit"]) * q0 + exit_price * qty) / (q0 + qty)
        for s in labels:
            if s not in (row["strategy"].split(" + ") if row["strategy"] else []):
                row["strategy"] = (row["strategy"] + " + " + s) if row["strategy"] else s
        if role and not row.get("role"):
            row["role"] = role
        row["qty"] = q0 + qty
        row["opened_ts"] = min(row["opened_ts"], min(p["ts"] for p in pieces))
        row["cost"] = round(float(row.get("cost") or 0.0) + cost, 4)
        qty, cost = row["qty"], row["cost"]
    else:
        entry = sum(p["qty"] * p["price"] for p in pieces) / qty
        exit_vwap = exit_price
        row = None
    pv = _point_value(root)
    gross = ((exit_vwap - entry) * side * qty * pv) if pv else None
    rate = S.comm.get((account, root))
    exit_comm = (rate * qty) if rate else 0.0
    est = (gross + cost - exit_comm) if gross is not None else cost - exit_comm
    if row is not None:
        row["entry"], row["exit"] = round(entry, 6), round(exit_vwap, 6)
        row["pnl"], row["approx"] = round(est, 2), gross is None
        row["gross"] = round(gross, 2) if gross is not None else None
        if S.live:
            _pnl_dirty = True
            logger.info(f"FILLS  {account} {root} {row['side']} +{sum(p['qty'] for p in pieces)} "
                        f"(same order) -> {qty} @ {entry:g} -> {exit_vwap:g} est ${est:+,.2f}")
        return row
    date = (get_session_id() if S.live else _session_date_of(stamp)) \
        or time.strftime("%Y-%m-%d", time.localtime(stamp))
    row = {
        "ts": round(stamp, 3),
        "account": account,
        "symbol": root,
        "side": "LONG" if side > 0 else "SHORT",
        "qty": qty,
        "strategy": " + ".join(labels),
        "entry": round(entry, 6),
        "exit": round(exit_vwap, 6),
        "opened_ts": min(p["ts"] for p in pieces),
        "pnl": round(est, 2),
        "approx": gross is None,
        "fills": True,
        "exit_kind": _fills_exit_kind(account, root, oid, S),
        "cost": round(cost, 4),
        "gross": round(gross, 2) if gross is not None else None,
    }
    if role:
        row["role"] = role
    if S.sink is not None:
        S.sink.append(row)
    else:
        with _pnl_lock:
            days = _pnl_hot(date[:7])
            day = days.setdefault(date, {"accounts": {}, "trades": []})
            if len(day["trades"]) < PNL_TRADES_PER_DAY_CAP:
                day["trades"].append(row)
                _pnl_dirty = True
        S.recent[account] = (date, [row])
        S.wait.setdefault(account, []).append((stamp, row))
        S.wait[account] = S.wait[account][-16:]
        logger.info(f"FILLS  {account} {root} {row['side']} {qty} @ {entry:g} -> {exit_vwap:g} "
                    f"({row['exit_kind']}) {row['strategy'] or 'manual'} est ${est:+,.2f}")
    S.last_row[(account, root)] = (oid, row)
    if len(S.last_row) > 512:
        S.last_row.pop(next(iter(S.last_row)))
    return row


FILLS_MAX_COMM_PER_SIDE = 10.0   # $/contract/side: a realized dip above this is a loss, not a commission
FILLS_PARK_HOLD_S = 2.5          # a commission-sized dip waits this long for an exit row before it is parked
FILLS_POOL_HOLD_S = 3.0          # realized covering more than the rows waiting waits this long for the rest
FILLS_LATE_COST_AGE_S = 120.0    # a lot entered longer ago than this is not what a stray fee paid for
_fills_money: dict[str, list[tuple[float, float]]] = {}   # account -> (ts, $) realized moves with nothing to take them yet


def _fills_in_flight(account: str, ts: float) -> bool:
    """Is money or a row still inside its matching window? While it is, the
    settle-up must not read the gap between them as P&L nobody saw."""
    if any(ts - t <= FILLS_MONEY_WINDOW_S for t, _ in _fills_money.get(account) or []):
        return True
    if any(ts - t <= FILLS_MONEY_WINDOW_S for t, _ in _fills_wait.get(account) or []):
        return True
    return any(ts - t <= FILLS_ENTRY_COMM_WINDOW_S
               for t, _, _ in _fills_entries.get(account) or [])


def _fills_row_order_still_filling(account: str, row: dict) -> bool:
    """Is the closing order that cut `row` still partially filled, with
    more contracts to come than the row holds? Judged from NinjaTrader's
    own order-state lines."""
    for (acct, root), (oid, r) in _fills_last_row.items():
        if acct != account or r is not row or not oid:
            continue
        rec = (_nt_orders.get((acct, root)) or {}).get(oid)
        if not rec:
            return False
        state, qty = rec[1], rec[3]
        return state == "Partially filled" and int(row.get("qty") or 0) < int(qty or 0)
    return False


def _fills_park_late_cost(account: str, amount: float, ts: float) -> bool:
    """A fee-sized debit with no row to take it and a position open the
    snapshot agrees with: that is what it cost to get on, reaching the
    snapshot after its entry's window had closed (a poll skipped as
    stale, a slow bridge, a commission NinjaTrader books a beat late).

    Park it on the open lots, so the row at exit carries it as any entry
    commission does. The alternative was an "unobserved fill" row for a
    few dollars of fees — a line in the trade log that reads like a
    trade nobody saw and is nothing of the kind (SimWhop 2026-11-17:
    −$2.18; Sim101 2026-11-23: −$2.40). The rate is NOT learned from it:
    unlike a dip inside its entry's window, this one is only probably a
    commission."""
    global _fills_dirty
    if amount >= 0 or any(k[0] == account for k in _fills_mismatch):
        return False
    # Only a lot this fee could be FOR: recently entered, and nothing
    # parked on it yet. A lot that already carries its commission does
    # not pay a second one, and an old one is not what this bought.
    lots = [(key, lot) for key, group in _fills_lots.items() if key[0] == account
            for lot in group
            if int(lot.get("qty") or 0) and not float(lot.get("cost") or 0.0)
            and ts - float(lot.get("ts") or 0) <= FILLS_LATE_COST_AGE_S]
    qty = sum(abs(int(l["qty"])) for _, l in lots)
    if not qty:
        return False
    # Measured against what these lots' commissions are KNOWN to cost
    # wherever the rate has been learned. A loss whose exit line was
    # never read is money with a trade behind it, and must stay visible
    # as an unseen row rather than disappearing into an open position:
    # "$10 a contract" is a wide enough door for a 5-lot book to let a
    # $40 scratch trade through, the learned rate is not.
    # A root with no rate of its own is measured against the account's
    # other markets: commissions there are the same order of money, and
    # that is a far narrower door than "$10 a contract". Only an account
    # that has never learned a rate at all — its first trade since a
    # fresh install — falls back to the generic bound.
    known = max((r for (acct, _), r in _fills_comm.items() if acct == account), default=None)
    rates = [_fills_comm.get(key) or known for key, _ in lots]
    if all(rates):
        ceiling = 1.5 * sum(r * abs(int(l["qty"])) for r, (_, l) in zip(rates, lots))
    else:
        ceiling = FILLS_MAX_COMM_PER_SIDE * qty
    if abs(amount) > ceiling:
        return False
    for _, lot in lots:
        share = amount * abs(int(lot["qty"])) / qty
        lot["cost"] = round(float(lot.get("cost") or 0.0) + share, 4)
    _fills_dirty = True
    return True


def _fills_pool_overshoots(account: str, rows: list[dict], pool: float) -> bool:
    """Does this realized move cover more than the rows waiting for it?

    Two positions stopped out in the same second reach the snapshot as
    ONE realized move, and the tail may have read only the first exit
    line — the second is in the log, a pass behind. Handed to whichever
    row happens to be ready, the other trade's dollars land on it
    (2026-11-19 SimWhop: −$454.36 booked on a −$220 trade; 2026-11-09
    Sim84651238: a +$1,270 winner paid into an MNQ row) and the row cut
    a moment later finds the money gone, ending up holding only its own
    parked commission — the $0.00-and-fees rows. Two tells, either of
    which means wait for the rest:

    * the lots still hold a position the snapshot has already let go —
      an exit the tail has not read yet; or
    * the pool is further from what these rows' own fills made than any
      commission could be.

    Judged only while the money is young enough to wait (the caller):
    what nothing ever claims still goes to the late path as before."""
    if any(k[0] == account for k in _fills_mismatch):
        return True
    gross, qty = 0.0, 0
    for r in rows:
        g = r.get("gross")
        if g is None:
            return False          # a position adopted at a restart: nothing to compare
        gross += float(g)
        qty += abs(int(r.get("qty") or 0))
    return abs(pool - gross) > FILLS_MAX_COMM_PER_SIDE * 2 * max(qty, 1) + 1.0


def _fills_split_by_fills(account: str, rows: list[dict], pool: float) -> bool:
    """Share one realized move between the rows it closed, by what each
    row's own fills made.

    The rows' prices are exact and so is the total: all that is inferred
    is which row paid which part of the commission, and that follows the
    learned per-contract rate (two markets in one move — an NQ and an
    MNQ leg — are charged at their own rates, not averaged). Splitting
    by each row's estimate instead, as this used to, put a loss on the
    winner whenever the two legs went opposite ways. False when the
    money does not match the fills, leaving the caller its estimate."""
    gross = [r.get("gross") for r in rows]
    if any(g is None for g in gross):
        return False
    qtys = [abs(int(r.get("qty") or 0)) or 1 for r in rows]
    comm = round(sum(float(g) for g in gross) - pool, 2)
    if not -1.0 <= comm <= FILLS_MAX_COMM_PER_SIDE * 2 * sum(qtys):
        return False
    want = [(_fills_comm.get((account, r.get("symbol"))) or 0.0) * q
            for r, q in zip(rows, qtys)]
    if sum(want) > 0:
        shares = [comm * w / sum(want) for w in want]
    else:
        shares = [comm * q / sum(qtys) for q in qtys]
    for r, g, share in zip(rows, gross, shares):
        r["pnl"] = round(float(g) - share + float(r.get("cost") or 0.0), 2)
        r["approx"] = False
    target = round(pool + sum(float(r.get("cost") or 0.0) for r in rows), 2)
    residual = round(target - sum(r["pnl"] for r in rows), 2)
    if abs(residual) >= 0.005:
        big = max(rows, key=lambda r: abs(float(r.get("gross") or 0.0)))
        big["pnl"] = round(big["pnl"] + residual, 2)
    return True


def _fills_assign_money(account: str, dreal: float | None, ts: float, date: str,
                        trades: list, shape: dict[str, int]) -> bool:
    """Put NinjaTrader's realized change on the rows it belongs to.

    Realized moves for two reasons: an exit filled (its P&L net of the
    exit commission) or an entry filled (its commission). Rows cut from
    fills within FILLS_MONEY_WINDOW_S take the money — one row takes it
    exactly, several split it by their estimates; an entry with no exit
    in the window parks the dip on its lots as cost (and teaches the
    commission rate).

    Money with neither WAITS. The bridge pushes NinjaTrader's realized the
    instant a fill books; the fill's own log line is read by the tail up
    to a second later. 2026-11-05 12:40: three stop-outs' winnings
    (+$133, +$420, +$440) reached the snapshot a poll before their rows
    existed, were handed to the previous trade as `late` money, and the
    settle-up then zeroed the real rows to make each account add up. So
    realized that has nothing to take it is held for the window and
    matched on a later poll — this runs every poll, dollars or not — and
    only what has waited the whole window goes to the late path as
    before. Returns True when something was written."""
    global _pnl_dirty, _fills_dirty
    pend = _fills_money.get(account) or []
    if dreal is not None and abs(dreal) >= 0.005:
        pend.append((ts, dreal))
    if not pend:
        _fills_money.pop(account, None)
        return False
    waiting = [(t, r) for t, r in _fills_wait.get(account) or [] if ts - t <= FILLS_MONEY_WINDOW_S]
    _fills_wait[account] = waiting
    opened = [(t, root, q) for t, root, q in _fills_entries.get(account) or []
              if ts - t <= FILLS_ENTRY_COMM_WINDOW_S]
    dreal = round(sum(d for _, d in pend), 2)
    age = ts - min(t for t, _ in pend)
    if (waiting and len(waiting) == 1 and age < FILLS_PARK_HOLD_S
            and _fills_row_order_still_filling(account, waiting[0][1])):
        # A stop filled 2 then 1, 67 ms apart, the two lines read by
        # different tail passes with a poll between them: the snapshot
        # already carries all three lots' money while the row holds two.
        # Given to the row now, the row is closed to the third lot, which
        # then cuts a row of its own that nothing pays — a $0.00 `late`
        # row. Hold the money a poll so the rest of the order joins first.
        _fills_money[account] = pend[-16:]
        return False
    if waiting:
        # An entry in the same window whose lots are STILL open paid its
        # commission out of this delta too: take the known rate back out
        # and park it on that lot, so the rows share only what the exits
        # made. An entry that already closed inside the window (a
        # one-second stop-out) is part of a row here, and its commission
        # belongs in that row.
        pool = dreal
        park: list[tuple[dict, float]] = []
        for t, root, q in opened:
            rate = _fills_comm.get((account, root))
            lot = next((l for l in _fills_lots.get((account, root)) or []
                        if abs(l["ts"] - t) < 0.5), None)
            if lot is not None and rate:
                pool += rate * q
                park.append((lot, rate * q))
        rows = [r for _, r in waiting]
        if age < FILLS_POOL_HOLD_S and _fills_pool_overshoots(account, rows, pool):
            # More closed than these rows account for: wait for the row
            # whose exit line the tail has not reached yet. Only a tail
            # pass or two — FILLS_MONEY_WINDOW_S is measured from the
            # ROW, so holding to the end of the money's own window would
            # release it after the rows it was held for had already aged
            # out of the wait list, leaving it to be parked on an
            # unrelated lot (and taught as that lot's commission rate).
            # Released, it is assigned exactly as it was before.
            _fills_money[account] = pend[-16:]
            return False
        _fills_money.pop(account, None)
        for lot, amount in park:
            lot["cost"] = round(float(lot.get("cost") or 0.0) - amount, 4)
        if len(rows) == 1:
            r = rows[0]
            r["pnl"] = round(pool + float(r.get("cost") or 0.0), 2)
            r["approx"] = False
        elif not _fills_split_by_fills(account, rows, pool):
            weights = [abs(float(r.get("pnl") or 0.0)) or float(r.get("qty") or 1) for r in rows]
            total = sum(weights) or 1.0
            for r, w in zip(rows, weights):
                r["pnl"] = round(pool * w / total + float(r.get("cost") or 0.0), 2)
                r["approx"] = True
        # A row holding NinjaTrader's dollars is closed: a later partial of
        # the same closing order (a limit filled 1 then 1, thirty seconds
        # apart) cuts its own row rather than joining this one — joining
        # re-estimated the whole row from prices, over the exact dollars,
        # and the second partial's money then found no row waiting and
        # went `late` onto the same row a second time.
        for key, (_, r0) in list(_fills_last_row.items()):
            if any(r0 is r for r in rows):
                _fills_last_row.pop(key, None)
        _fills_wait[account] = []
        _fills_entries[account] = [e for e in _fills_entries.get(account) or [] if e not in opened]
        _pnl_dirty = True
        _fills_dirty = True
        return True
    # A commission-sized dip is parked only once it has waited out a short
    # hold with no exit row turning up AND the lots agree with the
    # snapshot. The exit's own line is read by the tail up to a second
    # after its money lands: parked at once, a small loss (one tick and
    # the fees, $9 on NQ) became the next entry's "commission", was taught
    # as the rate, and its row, cut a second later, never got its dollars.
    # While the book disagrees with the snapshot an exit is in flight by
    # definition. The entries judged here are seen over a window that
    # covers the hold and a poll, so a dip that reaches the snapshot late
    # (a stale poll skipped, ATI's cash lagging) is still parked rather
    # than minted as an unseen row under an open position.
    parkable = [(t, root, q) for t, root, q in _fills_entries.get(account) or []
                if ts - t <= FILLS_ENTRY_COMM_WINDOW_S + FILLS_PARK_HOLD_S + PNL_TRACK_INTERVAL]
    total_q = sum(q for _, _, q in parkable) or 1
    held_long_enough = age >= FILLS_PARK_HOLD_S
    book_quiet = not any(k[0] == account for k in _fills_mismatch)
    if (parkable and dreal < 0 and abs(dreal) / total_q <= FILLS_MAX_COMM_PER_SIDE
            and held_long_enough and book_quiet):
        # Nothing closed: this is what the entries cost. Park it on their
        # lots so the row at exit carries it, and learn the rate. A dip
        # too big to be a commission is a loss whose row is still on its
        # way (or an entry's commission plus that loss), and waits below.
        _fills_money.pop(account, None)
        for t, root, q in parkable:
            share = dreal * q / total_q
            for lot in _fills_lots.get((account, root)) or []:
                if abs(lot["ts"] - t) < 0.5:
                    lot["cost"] = round(float(lot.get("cost") or 0.0) + share, 4)
                    break
            per = abs(share) / q
            if 0 < per <= FILLS_MAX_COMM_PER_SIDE:
                old = _fills_comm.get((account, root))
                _fills_comm[(account, root)] = round(per if old is None else (old * 0.7 + per * 0.3), 4)
        _fills_entries[account] = [e for e in _fills_entries.get(account) or [] if e not in parkable]
        _fills_dirty = True
        return False
    # Nothing to take it yet: hold what is still inside the window for the
    # row (or entry) the tail is about to read; hand the rest on.
    keep = [(t, d) for t, d in pend if ts - t <= FILLS_MONEY_WINDOW_S]
    stale = round(sum(d for t, d in pend if ts - t > FILLS_MONEY_WINDOW_S), 2)
    if keep:
        _fills_money[account] = keep[-16:]
    else:
        _fills_money.pop(account, None)
    if abs(stale) < 0.005:
        return False
    if _fills_park_late_cost(account, stale, ts):
        return False
    return _pnl_settle_late(account, stale, date, trades, ts, shape)


def _fills_shape(account: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for (acct, root), lots in _fills_lots.items():
        if acct == account:
            n = sum(int(l["qty"]) for l in lots)
            if n:
                out[root] = n
    return out


def _fills_reconcile_book(account: str, shape: dict[str, int], row: dict, ts: float) -> None:
    """At the first snapshot after boot, bring the persisted lots into
    line with what NinjaTrader actually holds, at once: lots for a root
    the book no longer shows closed while this app was down (their money
    reaches the record through the settle-up, as an unseen row, as
    before); a root held in a size the lots do not match is re-seeded
    from the snapshot, keeping the labels."""
    mine = _fills_shape(account)
    for root in set(mine) | set(shape):
        if mine.get(root, 0) != shape.get(root, 0):
            _fills_mismatch[(account, root)] = ts - FILLS_BOOK_GRACE_S - 1
    _fills_sync_book(account, shape, row, ts)


FILLS_BOOK_GRACE_S = 6.0       # lots and the snapshot may disagree this long (tail lag)
_fills_mismatch: dict[tuple[str, str], float] = {}   # (account, ROOT) -> since when they disagree


def _fills_sync_book(account: str, shape: dict[str, int], row: dict, ts: float) -> None:
    """Every poll: keep the lots honest against the snapshot. The log is
    the source of truth for fills, but a line can be missed (the tail
    was down for a moment, NinjaTrader wrote it late), so a root the
    snapshot shows flat while lots say open — or held while lots say
    flat — for longer than FILLS_BOOK_GRACE_S is re-seeded from the
    snapshot."""
    global _fills_dirty
    mine = _fills_shape(account)
    # A root flat on both sides is in agreement too — and it is the one
    # that matters: a mismatch that began at an exit (the bridge shows
    # flat a second before the tail reads the fill) ended with the lot
    # closed, not with an equal poll, and its start time stayed behind.
    # The next entry on that root then met a one-second-old snapshot and
    # was judged "flat for 10 minutes" — dropped at once, no row when it
    # closed (SimAI 2026-11-05 22:50, SimAlwaySummer 2026-11-06 08:12).
    for key in [k for k in _fills_mismatch
                if k[0] == account and k[1] not in mine and k[1] not in shape]:
        _fills_mismatch.pop(key, None)
    for root in set(mine) | set(shape):
        key = (account, root)
        have, want = mine.get(root, 0), shape.get(root, 0)
        if have == want:
            _fills_mismatch.pop(key, None)
            continue
        lots = _fills_lots.get(key) or []
        snapshot_sourced = bool(lots) and all(not l.get("oid") for l in lots)
        since = _fills_mismatch.setdefault(key, ts)
        # Every lot waits out the grace — the one adopted from a snapshot
        # too. The bridge shows an exit a second before the tail reads
        # it; a lot dropped in that second leaves the exit's fill with
        # nothing to close, so it OPENS a phantom lot and the trade
        # leaves no row (every position adopted at a restart was exposed
        # to this at its exit). Boot alone backdates `since` so a book
        # the restart no longer holds is reconciled at once.
        if ts - since < FILLS_BOOK_GRACE_S:
            continue
        _fills_mismatch.pop(key, None)
        if not want:
            _fills_lots.pop(key, None)
            _ledger_prune_flat(account, root)
            gone = _pnl_open_meta.pop(key, None)
            nxt = _pnl_next_slot(gone, ts) if gone else None
            if nxt is not None:
                _pnl_open_meta[key] = _pnl_meta_from_next(nxt)
            if not snapshot_sourced:
                logger.info(f"FILLS  {account} {root}: snapshot flat for {ts - since:.0f}s with "
                            f"{abs(have)} lot(s) open and no exit logged — lots dropped")
        else:
            labels = [l.get("strategy") for l in lots if l.get("strategy")]
            role = next((l.get("role") for l in lots if l.get("role")), "")
            if not labels:
                lab, role2 = _fills_label(account, root, 1 if want > 0 else -1, ts)
                if lab:
                    labels, role = [lab], role2
            avg = _pnl_avg_price(row, root) or (lots[0]["price"] if lots else 0.0)
            _fills_lots[key] = [{"qty": want, "price": float(avg or 0.0), "ts": ts,
                                 "strategy": " + ".join(dict.fromkeys(labels)), "role": role,
                                 "cost": sum(float(l.get("cost") or 0.0) for l in lots),
                                 "oid": ""}]
            meta = _pnl_open_meta.setdefault(
                key, {"strategies": [], "ts": None, "avg": None, "cost": 0.0})
            if meta.get("ts") is None:
                meta["ts"] = ts
            meta["avg"], meta["side"] = float(avg or 0.0) or None, (1 if want > 0 else -1)
            logger.info(f"FILLS  {account} {root}: snapshot shows {want:+d}, lots had {have:+d} — "
                        "re-seeded from the snapshot")
        _fills_dirty = True


# ---------- Rebuilding a day from NinjaTrader's log ----------
# The same engine, run over an old log in a state of its own: every fill
# NinjaTrader logged that session becomes a row, labelled from the order
# file echo. The day's dollars are then reconciled to what the record
# already knows the account made (last - start - transfers), the gap
# being the commissions NinjaTrader charged; rows that cannot be explained
# that way keep their price-based estimate and the gap is recorded as an
# unseen row, so the day still adds up.
FILLS_REBUILD_MAX_DAYS = 62
FILLS_REBUILD_MAX_COMM = 10.0   # $/contract/side: a larger "commission" is not one


def _fills_replay_line(line: str, S: "_FillsState") -> None:
    stamp = _nt_log_stamp_ms(line)
    if stamp is None:
        return
    w = _NT_OIF_RE.search(line)
    if w:
        _fills_note_oif(w["oif"], stamp, S)
        return
    o = _NT_ORDER_STATE_RE.search(line)
    if o:
        book = S.orders.setdefault((o["acct"], _alias_root(o["instr"]).upper()), {})
        book[o["oid"]] = (o["name"], o["state"], stamp, int(o["qty"]), o["action"])
        if o["name"] == "Entry":
            _fills_bind_order(o["acct"], o["oid"], o["instr"], o["action"], int(o["qty"]), stamp, S)
        return
    x = _NT_EXECUTION_RE.search(line)
    if x:
        _fills_on_execution(x["acct"], x["instr"], float(x["price"]), int(x["qty"]),
                            x["mp"], x["oid"], stamp, xid=x["xid"], state=S)


def _nt_log_files_for(log_dir: str, date: str) -> list[str]:
    """NinjaTrader log files that can hold session `date`: the calendar
    day before (the evening open) and the day itself, every roll, the
    plain copies only (the .en.txt beside each is identical)."""
    try:
        d = datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError:
        return []
    names = []
    for day in (d - timedelta(days=1), d):
        tag = day.strftime("%Y%m%d")
        for f in sorted(os.listdir(log_dir)):
            if f.startswith(f"log.{tag}.") and f.endswith(".txt") and not f.endswith(".en.txt"):
                names.append(os.path.join(log_dir, f))
    return names


def _nt_log_lines_for(date: str) -> list[str] | None:
    """Every NinjaTrader log line of session `date`, in time order; None
    when the log folder is not reachable."""
    log_dir = _nt_log_dir()
    if not log_dir:
        return None
    lines: list[tuple[float, int, str]] = []
    n = 0
    for path in _nt_log_files_for(log_dir, date):
        try:
            with open(path, "rb") as f:
                raw = f.read()
        except OSError:
            continue
        for ln in raw.decode("utf-8", "replace").splitlines():
            ln = ln.lstrip("\ufeff")
            stamp = _nt_log_stamp_ms(ln)
            if stamp is None or _session_date_of(stamp) != date:
                continue
            lines.append((stamp, n, ln))
            n += 1
    lines.sort()
    return [ln for _, _, ln in lines]


FILLS_REBUILD_LIVE_KEEP_S = 120.0   # live rows younger than this may still be waiting for their dollars


def _pnl_rebuild_days(month: str) -> dict:
    """The day map a rebuild works on. Caller holds the lock. The live
    month's own map — never a hot-load of another month, which would
    swap the live month out and back in as new dicts and leave the fills
    engine holding rows that are no longer in the record."""
    if _pnl_hot_month == month and _pnl_history is not None:
        return _pnl_history["days"]
    return _pnl_days(month)


def _pnl_rows_twin(a: dict, b: dict) -> bool:
    """The same close seen twice (a live row and its rebuilt copy): same
    account, market, side and size, exits within 1.5 s."""
    return (a.get("account") == b.get("account") and a.get("symbol") == b.get("symbol")
            and a.get("side") == b.get("side") and int(a.get("qty") or 0) == int(b.get("qty") or 0)
            and abs(float(a.get("ts") or 0) - float(b.get("ts") or 0)) < 1.5)


def _fills_repoint_rows(date: str, trades: list[dict]) -> None:
    """After the live day's rows were replaced: every reference the
    engine keeps to a row (the last close per account, rows waiting for
    dollars, the last row per order) must point at a row that is in the
    record — the replaced row's twin where there is one, nothing where
    there is not. Caller holds the lock."""
    def twin_of(r: dict) -> dict | None:
        for t in trades:
            if t is r:
                return t
        twins = [t for t in trades if _pnl_rows_twin(t, r)]
        if not twins:
            return None
        # Two one-lot stop-outs on one root within the second: the one at
        # the same exit price, else the nearest in time.
        same_exit = [t for t in twins if t.get("exit") == r.get("exit")]
        pool = same_exit or twins
        return min(pool, key=lambda t: abs(float(t.get("ts") or 0) - float(r.get("ts") or 0)))
    for acct, have in list(_pnl_recent.items()):
        if have[0] != date:
            continue
        rows = [t for t in (twin_of(r) for r in have[1]) if t is not None]
        if rows:
            _pnl_recent[acct] = (date, rows)
        else:
            _pnl_recent.pop(acct, None)
    for acct, waiting in list(_fills_wait.items()):
        kept = []
        for t0, r in waiting:
            t = twin_of(r)
            if t is not None:
                kept.append((t0, t))
        _fills_wait[acct] = kept
    for key, (oid, r) in list(_fills_last_row.items()):
        t = twin_of(r)
        if t is None:
            _fills_last_row.pop(key, None)
        elif t is not r:
            _fills_last_row[key] = (oid, t)


def _pnl_rebuild_day(date: str, lines: list[str] | None = None, live: bool = False) -> dict:
    """Rebuild one session's trade rows from NinjaTrader's log. Returns a
    report; writes the record only when at least one row was rebuilt.

    `live`: this is the session in progress. Rows the live fills engine
    cut itself and settled exactly are kept (a rebuilt twin — same
    account, market, side, size and exit second — is dropped in its
    favour); a live row whose dollars came `late` or were split (≈) did
    not get them cleanly and yields to its twin. Only the rows the
    snapshot engine left behind earlier in the session are replaced
    otherwise. Rows younger than FILLS_REBUILD_LIVE_KEEP_S are never
    touched: they may still be waiting for NinjaTrader's dollars. The
    dollars are reconciled over the rows that end up in the record, so a
    kept live row's exact P&L is taken out of what the rebuilt rows must
    explain."""
    global _pnl_dirty
    report = {"date": date, "rows": 0, "replaced": [], "kept": [], "unseen": 0, "note": ""}
    if lines is None:
        lines = _nt_log_lines_for(date)
    if lines is None:
        report["note"] = "NinjaTrader's log folder is not reachable (set the output directory)"
        return report
    if not lines:
        report["note"] = "no NinjaTrader log lines for this session"
        return report
    with _pnl_lock:
        days = _pnl_rebuild_days(date[:7])
        rec = days.get(date) or {}
        tracked = set((rec.get("accounts") or {}).keys())
        acct_days = {k: dict(v) for k, v in (rec.get("accounts") or {}).items()}
        old_rows = list(rec.get("trades") or [])
    for ln in lines:
        w = _NT_OIF_RE.search(ln)
        if w:
            parts = w["oif"].split(";")
            if len(parts) > 1 and parts[1].strip():
                tracked.add(parts[1].strip())
    S = _FillsState(live=False)
    S.accounts = tracked
    for ln in lines:
        try:
            _fills_replay_line(ln, S)
        except Exception as exc:
            logger.warning(f"PNL REBUILD  {date}: line skipped — {exc}")
    rebuilt = S.sink
    if not rebuilt:
        report["note"] = "no fills for a tracked account in this session's log"
        report["kept"] = sorted({t.get("account") for t in old_rows if t.get("account")})
        return report
    by_acct: dict[str, list[dict]] = {}
    for r in rebuilt:
        by_acct.setdefault(r["account"], []).append(r)
    kept = [t for t in old_rows if t.get("account") not in by_acct]
    own: list[dict] = []
    if live:
        now = time.time()
        twin = _pnl_rows_twin
        for t in old_rows:
            if t.get("account") not in by_acct:
                continue
            young = now - float(t.get("ts") or 0) <= FILLS_REBUILD_LIVE_KEEP_S
            # A live row is exact only when its dollars came in cleanly:
            # one that got them `late` (handed on by the settle-up) or
            # split (≈) is what a rebuild is for, and yields to its twin
            # — unless it is young enough to still be waiting for them.
            exact = t.get("fills") and not t.get("late") and not t.get("approx")
            # An `unseen` row is the settle-up's IOU for money with no
            # trade behind it — the very thing the log can now name. It
            # is never kept, however young, or the replay's real rows
            # would be added on top of it and the day would count the
            # same money twice.
            if (young or exact) and not t.get("unseen"):
                own.append(t)
        for acct, rows in list(by_acct.items()):
            rows[:] = [r for r in rows if not any(twin(r, o) for o in own)]
            if not rows:
                del by_acct[acct]
        kept.extend(own)
    final: list[dict] = []
    rebuilt_ids: set[int] = set()
    for acct, rows in by_acct.items():
        a = acct_days.get(acct) or {}
        if live:
            # An account that joined mid-session under the old rule has
            # its day short by what it made before it joined; its fills
            # are in the log, so give the day its real baseline first.
            _pnl_rebase_late_joiner(acct, a)
        start, last, adj = a.get("start"), a.get("last"), float(a.get("adj") or 0.0)
        net = (round(last - start - adj, 2)
               if isinstance(start, (int, float)) and isinstance(last, (int, float)) else None)
        if net is not None:
            # What the kept live rows already account for is not for the
            # rebuilt rows to explain.
            net = round(net - sum(float(o.get("pnl") or 0.0) for o in own
                                  if o.get("account") == acct), 2)
        contracts = sum(int(r["qty"]) for r in rows)
        gross_sum = sum(float(r["gross"] if r.get("gross") is not None else r["pnl"]) for r in rows)
        for r in rows:
            r.pop("cost", None)
        if net is not None and contracts and all(r.get("gross") is not None for r in rows):
            comm_total = round(gross_sum - net, 2)
            if -1.0 <= comm_total <= FILLS_REBUILD_MAX_COMM * contracts * 2:
                rate = max(comm_total, 0.0) / (contracts * 2)
                for r in rows:
                    r["pnl"] = round(float(r["gross"]) - rate * int(r["qty"]) * 2, 2)
                    r["approx"] = False
                residual = round(net - sum(r["pnl"] for r in rows), 2)
                if abs(residual) >= 0.005:
                    rows[-1]["pnl"] = round(rows[-1]["pnl"] + residual, 2)
            else:
                # The fills do not explain the money: commissions at the
                # learned rate, the rest as an unseen row.
                for r in rows:
                    rate = _fills_comm.get((acct, r["symbol"])) or 0.0
                    r["pnl"] = round(float(r["gross"]) - rate * int(r["qty"]) * 2, 2)
                    r["approx"] = True
                gap = round(net - sum(r["pnl"] for r in rows), 2)
                if abs(gap) >= 0.005:
                    rows.append({"ts": round(rows[-1]["ts"] + 0.001, 3), "account": acct,
                                 "symbol": "", "side": "", "qty": 0, "strategy": "",
                                 "entry": None, "opened_ts": None, "pnl": gap,
                                 "approx": True, "unseen": True})
                    report["unseen"] += 1
        final.extend(rows)
        rebuilt_ids.update(id(r) for r in rows)
        report["replaced"].append(acct)
    report["kept"] = sorted({t.get("account") for t in kept if t.get("account")})
    final.extend(kept)
    final.sort(key=lambda t: float(t.get("ts") or 0))
    report["rows"] = len(rebuilt)
    with _pnl_lock:
        days = _pnl_rebuild_days(date[:7])
        day = days.setdefault(date, {"accounts": {}, "trades": []})
        # Rows the live engine cut while the replay ran (it reads the log
        # lines first, then works for seconds outside the lock) are not
        # in `old_rows` and not in the log it replayed: keep them, or a
        # REBUILD pressed during a trade would erase that trade.
        # Rows the live engine cut after `old_rows` was taken are kept —
        # except the settle-up's own IOU. Now that the replay runs on a
        # thread, a poll can mint an `unseen` row for the whole restart
        # gap while this is between reading the log and writing the day;
        # kept, it stands beside the very trades it stood in for and the
        # day counts that money twice (it can never be dropped as a twin
        # either: an unseen row has no market, side or size to match on).
        fresh = [t for t in day["trades"]
                 if not any(t is o for o in old_rows)
                 and not (t.get("unseen") and t.get("account") in by_acct)]
        if fresh:
            # A fill whose line was already in the log when it was read,
            # but whose live row was cut after `old_rows` was taken, is in
            # both: the live row wins, as a young live row does above.
            # Only a REBUILT row yields — a kept old row that happens to
            # twin a fresh one is a second trade, not a copy.
            final = [r for r in final
                     if not (id(r) in rebuilt_ids and any(_pnl_rows_twin(r, f) for f in fresh))]
            final = sorted(final + fresh, key=lambda t: float(t.get("ts") or 0))
        day["trades"] = final[:PNL_TRADES_PER_DAY_CAP]
        if live:
            # The baselines were reconciled on copies; a rebased one
            # (joined mid-session) has to reach the record itself.
            for acct, a in acct_days.items():
                if acct in by_acct and acct in day["accounts"]:
                    for k in ("start", "start_realized", "start_ts", "joined_pnl"):
                        if k in a:
                            day["accounts"][acct][k] = a[k]
            # The live engine still holds references to rows this just
            # replaced; money settling on those would land on dead dicts.
            _fills_repoint_rows(date, day["trades"])
        _pnl_dirty = True
        if date[:7] != _pnl_hot_month:
            _pnl_unflushed[date[:7]] = days      # written by the next _pnl_save
    logger.info(f"PNL REBUILD  {date}: {len(rebuilt)} row(s) from NinjaTrader's log for "
                f"{', '.join(sorted(by_acct))}" + (f"; kept as recorded: {', '.join(report['kept'])}"
                                                    if report["kept"] else ""))
    return report


_pnl_recovered: set[str] = set()     # session dates already recovered this run
_pnl_recovery_thread: threading.Thread | None = None   # the replay in flight, for anything that must wait on it


def _pnl_recover_session(date: str, ts: float) -> None:
    """A restart lands mid-session: replay NinjaTrader's log for the
    session so the fills this app was down for reach the record as the
    trades they were.

    Without it the settle-up books that money as `unseen` — "unobserved
    fill", with no market, side or size, because a snapshot engine that
    was not running has nothing to attribute it with. The log was
    running. 2026-11-25 is four such rows in one second, one evening
    restart; the operator closes the console most evenings, so this was
    every restart.

    Once per session per run, and only while the log is in view. The
    rebuild's own rules decide what may be replaced: rows this run cut
    and settled exactly are kept, estimates and `unseen` rows are what
    it is for. Failure is not fatal — the settle-up still backs it up on
    the next poll."""
    if not _nt_log_dir():
        return
    # The same one-at-a-time rule a REBUILD obeys: the operator can press
    # it while this runs, and two replays of one day must not interleave.
    if not _pnl_rebuild_lock.acquire(blocking=False):
        return
    try:
        rep = _pnl_rebuild_day(date, live=True)
    except Exception as exc:
        logger.warning(f"PNL RECOVERY  {date}: could not replay the log — {exc}")
        return
    finally:
        _pnl_rebuild_lock.release()
    if rep.get("rows"):
        logger.info(f"PNL RECOVERY  {date}: {rep['rows']} row(s) read back from "
                    f"NinjaTrader's log for {', '.join(rep['replaced'])}"
                    + (f"; {rep['unseen']} gap(s) still unseen" if rep["unseen"] else ""))
    elif rep.get("note"):
        logger.info(f"PNL RECOVERY  {date}: {rep['note']}")


def _pnl_backup_shard(month: str) -> str | None:
    src = _pnl_shard(month)
    if not src.exists():
        return None
    dst = src.with_name(f"{src.name}.bak-rebuild-{time.strftime('%Y%m%d-%H%M%S')}")
    try:
        shutil.copy2(src, dst)
        return str(dst)
    except OSError as exc:
        logger.warning(f"PNL REBUILD  backup of {src.name} failed: {exc}")
        return None


_pnl_rebuild_lock = threading.Lock()     # one rebuild at a time (a double-click must not interleave two)


def _pnl_rebuild_range(frm: str, to: str) -> tuple[bool, str, list[dict]]:
    """Rebuild every session from `frm` to `to` (inclusive) from
    NinjaTrader's log. The month files are backed up first."""
    try:
        d0 = datetime.strptime(frm, "%Y-%m-%d").date()
        d1 = datetime.strptime(to, "%Y-%m-%d").date()
    except ValueError:
        return False, "dates must be YYYY-MM-DD", []
    if d1 < d0:
        d0, d1 = d1, d0
    if (d1 - d0).days + 1 > FILLS_REBUILD_MAX_DAYS:
        return False, f"at most {FILLS_REBUILD_MAX_DAYS} days per rebuild", []
    if not _nt_log_dir():
        return False, ("NinjaTrader's log folder is not reachable from here — the output "
                       "directory must be NinjaTrader's incoming folder on this machine"), []
    if not _pnl_rebuild_lock.acquire(blocking=False):
        return False, "a rebuild is already running — wait for it to finish", []
    try:
        backed: set[str] = set()
        reports: list[dict] = []
        rebuilt = 0
        live_date = get_session_id()
        d = d0
        while d <= d1:
            date = d.strftime("%Y-%m-%d")
            if date[:7] not in backed:
                _pnl_backup_shard(date[:7])
                backed.add(date[:7])
            rep = _pnl_rebuild_day(date, live=(date == live_date))
            reports.append(rep)
            rebuilt += rep["rows"]
            d += timedelta(days=1)
        _pnl_save(force=True)
    finally:
        _pnl_rebuild_lock.release()
    days_done = sum(1 for r in reports if r["rows"])
    unseen = sum(r["unseen"] for r in reports)
    msg = (f"rebuilt {rebuilt} trade row(s) over {days_done} session(s) from NinjaTrader's log"
           + (f"; {unseen} gap(s) recorded as unseen" if unseen else ""))
    if not rebuilt:
        msg = "nothing rebuilt — " + "; ".join(sorted({r["note"] for r in reports if r["note"]}))
    return bool(rebuilt), msg, reports


def _fills_save(force: bool = False) -> None:
    """Persist open lots (and their labels) so a restart keeps them."""
    global _fills_dirty
    if not _fills_dirty and not force:
        return
    if not _pnl_dir_ready():
        return
    payload = {
        "v": 1,
        "lots": [{"account": a, "root": r, "lots": lots}
                 for (a, r), lots in _fills_lots.items() if lots],
        "comm": [{"account": a, "root": r, "rate": v} for (a, r), v in _fills_comm.items()],
        "pv": dict(_fills_pv_seen),
    }
    path = PNL_DIR / FILLS_OPEN_FILE
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(tmp, path)
        _fills_dirty = False
    except OSError as exc:
        logger.warning(f"FILLS  open lots not saved: {exc}")


def _fills_load() -> int:
    """Restore open lots saved by the previous run. Returns how many."""
    path = PNL_DIR / FILLS_OPEN_FILE
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    n = 0
    for ent in doc.get("lots") or []:
        try:
            key = (str(ent["account"]), str(ent["root"]).upper())
            lots = [{"qty": int(l["qty"]), "price": float(l["price"]), "ts": float(l["ts"]),
                     "strategy": str(l.get("strategy") or ""), "role": str(l.get("role") or ""),
                     "cost": float(l.get("cost") or 0.0), "oid": str(l.get("oid") or "")}
                    for l in ent["lots"] if int(l["qty"])]
        except (KeyError, TypeError, ValueError):
            continue
        if lots:
            _fills_lots[key] = lots
            n += len(lots)
            meta = _pnl_open_meta.setdefault(
                key, {"strategies": [], "ts": None, "avg": None, "cost": 0.0})
            meta["ts"] = min(l["ts"] for l in lots)
            meta["avg"] = _fills_avg(lots)
            meta["side"] = 1 if lots[0]["qty"] > 0 else -1
            for l in lots:
                for s in (l["strategy"] or "").split(" + "):
                    if s and s not in meta["strategies"]:
                        meta["strategies"].append(s)
                if l["role"] and not meta.get("role"):
                    meta["role"] = l["role"]
    for ent in doc.get("comm") or []:
        try:
            _fills_comm[(str(ent["account"]), str(ent["root"]).upper())] = float(ent["rate"])
        except (KeyError, TypeError, ValueError):
            continue
    for root, pv in (doc.get("pv") or {}).items():
        try:
            if float(pv) > 0:
                _fills_pv_seen[str(root).upper()] = float(pv)
        except (TypeError, ValueError):
            continue
    if n:
        logger.info(f"FILLS  restored {n} open lot(s) from the previous run")
    return n


def _pnl_observe(live: dict, now: float | None = None,
                 session_date: str | None = None):
    """Feed one /api/live view into the daily history.

    Only data that can be trusted moves the record: failed or stale
    snapshots are skipped whole, quarantined balances (_ingest_balance's
    outage guard) freeze their account's diff so a broker-feed drop can
    never mint phantom closes, and out-of-session hours record nothing
    because nothing can fill. A restart adopts open positions without
    inventing trades for them."""
    global _pnl_dirty
    if not isinstance(live, dict) or not live.get("ok") or live.get("stale"):
        return
    date = session_date if session_date is not None else get_session_id()
    if not date:
        return
    ts = now if now is not None else time.time()
    _fills_note_point_values(live)
    fills = _fills_active(ts)
    # First sight of anything this run: the fills that happened while this
    # app was down are in NinjaTrader's log. Let this pass bring the
    # balances in and hold the settle-up back one poll, then read them
    # back below — the gap it would have minted as `unseen` is a trade
    # the log can name. Judged on the log FOLDER, not on whether the tail
    # has read anything yet: at boot the first snapshot often arrives
    # before the tail's first pass, and waiting for it would mean the
    # settle-up had already minted the row this is here to avoid.
    recovering = (not _pnl_prev and date not in _pnl_recovered
                  and bool(_nt_log_dir()))
    with _pnl_lock:
        # The live month, flushing any previous one on the way in.
        hist_days = _pnl_hot(date[:7])
        # Built detached and only kept if something lands in it — otherwise
        # every quiet poll would mint an empty "$0.00 day" on the calendar.
        day = hist_days.get(date)
        day_is_new = day is None
        if day_is_new:
            day = {"accounts": {}, "trades": []}
        for row in live.get("accounts") or []:
            name = row.get("name")
            if not name or not _pnl_tracks(name, bool(row.get("managed")), day):
                continue
            cash = row.get("cash")
            if (not name or not isinstance(cash, (int, float))
                    or not math.isfinite(cash)):
                continue
            if name in _balance_suspect_since:
                continue    # outage-quarantined: hold the diff engine too
            shape = _pnl_shape(row)

            realized = row.get("realized")
            if not isinstance(realized, (int, float)) or not math.isfinite(realized):
                realized = None

            acct_day = day["accounts"].get(name)
            if acct_day is None:
                # Same seeding rule as every session baseline: a ~$0.00
                # first reading is an outage artifact or an untradeable
                # account — and no record at all until there is a baseline.
                if abs(cash) <= BALANCE_ZERO_EPS:
                    continue
                acct_day = day["accounts"][name] = {}
                _pnl_seed_start(name, acct_day, cash, realized, ts)
                _pnl_dirty = True
            elif "start" not in acct_day:
                if abs(cash) <= BALANCE_ZERO_EPS:
                    continue
                _pnl_seed_start(name, acct_day, cash, realized, ts)
                _pnl_dirty = True
            elif _pnl_rebase_late_joiner(name, acct_day):
                _pnl_dirty = True
            if acct_day.get("last") != cash and "start" in acct_day:
                acct_day["last"] = cash
                _pnl_dirty = True

            prev = _pnl_prev.get(name)
            # Cash and realized only describe the same instant once the
            # feed has gone quiet. Mid-settlement they do not: NT can book
            # a fill into RealizedPnL a poll or more before it reaches
            # CashValue, and reconciling in that window invents a transfer
            # the size of the trade. That is not a cosmetic flicker —
            # session_adjustments feeds the dashboard tile AND
            # balance_monitor's stop check, and a phantom withdrawal there
            # reads as profit, which is the direction that holds a stop
            # off. One still poll is not enough either: a lag that stalls
            # looks exactly like a quiet account, so the pair has to hold
            # still across PNL_SETTLE_POLLS of them before it is believed.
            stable = _pnl_stable.get(name)
            if stable and stable[0] == cash and stable[1] == realized:
                stable[2] += 1
            else:
                stable = _pnl_stable[name] = [cash, realized, 1]
            settled = stable[2] >= PNL_SETTLE_POLLS

            # Before the prev/delta machinery, and independent of it: this
            # is what recognises a deposit the app was not running for.
            if _pnl_reconcile(name, acct_day, cash, realized, shape, settled):
                _pnl_dirty = True

            # Independent of the delta machinery too, and on every path: an
            # order that was dispatched and never became a position has to
            # stop being treated as one, whether or not anything else
            # happened this poll.
            if _pnl_expire_staged(name, shape, date, day["trades"], ts):
                _pnl_dirty = True

            _pnl_prev[name] = {"cash": cash, "shape": shape,
                               "realized": realized, "date": date}
            if prev is None:
                if fills:
                    _fills_reconcile_book(name, shape, row, ts)
                # First sight after boot: adopt what is already open as
                # unattributed rather than pretending it just happened.
                for root, qty in shape.items():
                    meta = _pnl_open_meta.setdefault(
                        (name, root), {"strategies": [], "ts": None,
                                       "avg": None, "cost": 0.0})
                    if meta.get("avg") is None:
                        meta["avg"] = _pnl_avg_price(row, root)
                    meta["side"] = 1 if qty > 0 else -1
                # Falls through to the session settle-up below: a restart
                # is one of the ways a fill goes unseen in the first place
                # — unless the log can still be read back for it, which is
                # what `recovering` is about to do with this same gap.
                if not recovering and _pnl_settle_session(
                        name, acct_day, cash, shape, day["trades"], date, ts, settled):
                    _pnl_dirty = True
                continue

            dcash = cash - prev["cash"]
            # NinjaTrader books a fill's whole result into RealizedPnL the
            # moment it closes, commissions included, so the CHANGE in
            # realized is what the trade made. Cash only agrees eventually
            # — it can lag a poll behind the position disappearing — which
            # is why realized, not the balance delta, decides attribution
            # wherever NT reports it.
            pr = prev.get("realized")
            if _pnl_realized_restarted(name, acct_day, prev, date,
                                       realized, shape, ts):
                pr = None
            dreal = (realized - pr
                     if realized is not None and isinstance(pr, (int, float))
                     else None)
            if fills:
                # NinjaTrader's log is in view: the fills engine has cut
                # the rows already, from the executions themselves. All
                # the snapshot contributes here is the dollars — and a
                # check that the lots still agree with the book. Without
                # a realized figure (ATI alone reports none) the cash
                # move is the dollars, as it is for the snapshot engine.
                _fills_sync_book(name, shape, row, ts)
                money = dreal if dreal is not None else (dcash if realized is None else None)
                if _fills_assign_money(name, money, ts, date, day["trades"], shape):
                    _pnl_dirty = True
                # The settle-up waits while a row is still due its dollars
                # or dollars their row: that gap is a second of tail lag,
                # not P&L nobody saw.
                if (not _fills_in_flight(name, ts)
                        and _pnl_settle_session(name, acct_day, cash, shape,
                                                day["trades"], date, ts, settled)):
                    _pnl_dirty = True
                continue
            # Money moved this poll: the only evidence a snapshot has that
            # a leg left and another arrived while the quantity held still.
            moved = (abs(dreal) >= 0.005 if dreal is not None
                     else abs(dcash) >= 0.005)
            closes: list[dict] = []
            opens: list[dict] = []
            for root in set(prev["shape"]) | set(shape):
                q0 = prev["shape"].get(root, 0)
                q1 = shape.get(root, 0)
                key = (name, root)
                flipped = bool(q0 and q1 and (q0 > 0) != (q1 > 0))
                # A close was dispatched for this root and a position is
                # still showing. The snapshot cannot tell "never left" from
                # "left and came straight back the same size" — the two are
                # the same arithmetic — nor from "the close has not filled
                # yet" (NinjaTrader fills 4–27 s late on a slow day). So a
                # re-leg needs all three: the close was fired, the entry
                # that came back was staged, and money moved. Until a
                # transition is seen the flag waits; it describes one, and
                # is consumed by it or ages out unused.
                meta0 = _pnl_open_meta.get(key) or {}
                fired = meta0.get("close_fired")
                if isinstance(fired, (int, float)) and ts - fired > PNL_STAGED_TTL_S:
                    meta0.pop("close_fired", None)
                    fired = None
                staged_next = _pnl_next_slot(meta0, ts) if meta0 else None
                relegged = bool(q0 and q1 and not flipped
                                and isinstance(fired, (int, float))
                                and staged_next is not None and moved)
                if fired is not None and (q0 != q1 or flipped or relegged):
                    meta0.pop("close_fired", None)
                if flipped or relegged:
                    closed, opened = abs(q0), abs(q1)
                else:
                    closed = max(0, abs(q0) - abs(q1))
                    opened = max(0, abs(q1) - abs(q0))
                if closed:
                    meta = _pnl_open_meta.get(key) or {}
                    # What it cost to get on rides back out with the
                    # contracts leaving, pro rata, so a partial close hands
                    # back its share and the runner keeps the rest.
                    cost = float(meta.get("cost") or 0.0)
                    share = cost * closed / (abs(q0) or closed)
                    if meta:
                        meta["cost"] = cost - share
                    closes.append({
                        "root": root, "qty": closed,
                        "side": "LONG" if q0 > 0 else "SHORT",
                        "opened_ts": meta.get("ts"),
                        "entry": meta.get("avg"),
                        "strategy": " + ".join(meta.get("strategies") or []),
                        "role": meta.get("role") or "",
                        "cost": share,
                    })
                if opened:
                    meta = _pnl_open_meta.setdefault(
                        key, {"strategies": [], "ts": None, "avg": None,
                              "cost": 0.0})
                    if flipped or relegged:
                        # The far side of a reversal — or of a close the
                        # poll never saw — is a fresh trade: it takes the
                        # label staged for the position that follows, or,
                        # when dispatch gave no side to tell them apart,
                        # the last label staged on the root.
                        nxt = _pnl_next_slot(meta, ts)
                        if nxt is not None:
                            fresh_meta = _pnl_meta_from_next(nxt)
                        else:
                            fresh_meta = {"strategies": meta["strategies"][-1:],
                                          "ts": None, "avg": None, "cost": 0.0}
                            if meta.get("role"):
                                fresh_meta["role"] = meta["role"]
                        meta.clear()
                        meta.update(fresh_meta)
                    if not q0 or flipped or relegged or meta.get("ts") is None:
                        _pnl_keep_labels_on_side(meta, 1 if q1 > 0 else -1)
                        meta["ts"] = ts
                    meta["avg"] = _pnl_avg_price(row, root) or meta.get("avg")
                    opens.append({"key": key, "qty": opened})
                elif q1 and _pnl_open_meta.get(key, {}).get("avg") is None:
                    _pnl_open_meta.setdefault(
                        key, {"strategies": [], "ts": None, "avg": None,
                              "cost": 0.0}
                    )["avg"] = _pnl_avg_price(row, root)
                if q1 and key in _pnl_open_meta:
                    # Which way the root is held, so an entry staged the
                    # other way is known to follow this position out.
                    _pnl_open_meta[key]["side"] = 1 if q1 > 0 else -1
                if not q1:
                    _ledger_prune_flat(name, root)
                    gone = _pnl_open_meta.pop(key, None)
                    nxt = _pnl_next_slot(gone, ts) if gone else None
                    if nxt is not None:
                        # The position left, and an entry dispatched to
                        # follow it is still pending: its label is what
                        # the record waits on now.
                        _pnl_open_meta[key] = _pnl_meta_from_next(nxt)

            if not closes:
                # An entry whose position became visible in THIS poll is
                # the same situation as one still invisible: NinjaTrader
                # booked the commission in the very window that showed the
                # fill. Only asking "is the book flat NOW" missed exactly
                # that case, and it is the common one — which is why the
                # first entry of every session still minted a phantom row
                # for its own commission while later ones quietly wore a
                # `late` flag instead.
                cands = [k for k, _ in _pnl_staged_pending(name, shape, ts)]
                cands += [o["key"] for o in opens
                          if (_pnl_open_meta.get(o["key"]) or {})
                          .get("staged_ts") is not None]
                if (dreal is not None and dreal <= -0.005
                        and len(cands) == 1):
                    # NinjaTrader books an entry's commission into
                    # RealizedPnL as the order fills, routinely a poll or
                    # more before the position reaches the snapshot. Read
                    # literally that is "realized moved, nothing closed",
                    # and the branch below would hand it to the PREVIOUS
                    # trade — which is how every row in the log came to
                    # carry the next trade's entry bill and wear a `late`
                    # flag for it, and how the first entry of a session,
                    # with no previous trade to take it, minted a phantom
                    # row for its own commission. It belongs to the
                    # position about to open, so it waits there.
                    #
                    # Exactly one dispatched entry to answer for it, and
                    # only for money LEAVING: an entry costs, it never
                    # pays, so realized moving up here is P&L and belongs
                    # to the late path however recently an order went out.
                    # NOT "only while flat": a second market still held is
                    # no explanation for the debit — nothing closed on it
                    # (a partial exit changes its shape and lands in the
                    # closes branch above) and its ATM moving a stop or
                    # target never touches realized — and gating on the
                    # book being flat before the entry is what put the
                    # 2026-09-24 11:25 row in the log: a Gooping NQ entry
                    # filled on Sim101 while GC-ExhaustM was still held,
                    # and its $2.18 became an 'unobserved fill' (with an
                    # earlier close on the account it would have gone
                    # `late` onto that row instead). Multi-strategy mode
                    # overlaps markets as a matter of course, so that was
                    # the common case, not the edge. What stays ambiguous
                    # — a loss settling late from an earlier close while a
                    # new entry is pending — is the same ambiguity accepted
                    # while flat, and either way the day still adds up.
                    meta = _pnl_open_meta.get(cands[0])
                    if meta is not None:
                        meta["cost"] = round(
                            float(meta.get("cost") or 0.0) + dreal, 2)
                elif dreal is not None and abs(dreal) >= 0.005:
                    # Realized moved with nothing closing here: a fill that
                    # settled after its position had already gone from the
                    # snapshot. Hand it back to the trade it belongs to.
                    if _pnl_settle_late(name, dreal, date, day["trades"],
                                        ts, shape):
                        _pnl_dirty = True
                elif dreal is None and opens and dcash:
                    # Nothing closed, so this cash is what it cost to get
                    # on — commission, and whatever else the broker books
                    # against cash at entry. Park it on the position
                    # instead of dropping it: dropped, every round trip
                    # reads better than the balance does and Σtrades walks
                    # away from the day net by the entry bill.
                    total_o = sum(o["qty"] for o in opens) or 1
                    for o in opens:
                        meta = _pnl_open_meta.get(o["key"])
                        if meta is None:
                            continue
                        meta["cost"] = float(meta.get("cost") or 0.0) + (
                            dcash if len(opens) == 1
                            else dcash * o["qty"] / total_o)
                elif (dcash and realized is None
                        and not prev["shape"] and not shape):
                    # No realized feed, so _pnl_reconcile never runs and a
                    # deposit cannot be told from a fill nobody attributed.
                    # The safe reading keeps the money in the day's P&L.
                    _pnl_warn_unclassified(date, name, dcash)
                if _pnl_settle_session(name, acct_day, cash, shape,
                                       day["trades"], date, ts, settled):
                    _pnl_dirty = True
                continue
            total_q = sum(c["qty"] for c in closes) or 1
            # Realized is exact and already net of every commission — but
            # only of the commissions NinjaTrader booked inside THIS
            # window. An entry's commission was booked when the order
            # filled, polls earlier, so the delta measured across the close
            # does not contain it. Whatever was parked on the position back
            # then has to come back here, for the same reason the balance
            # fallback always needed it: leave it behind and every round
            # trip reads better than the balance does.
            pool = dcash if dreal is None else dreal
            trades = day["trades"]
            fresh: list[dict] = []
            for c in closes:
                if len(trades) >= PNL_TRADES_PER_DAY_CAP:
                    logger.warning("PNL HISTORY  trade cap reached for "
                                   f"{date} — further trades not itemized")
                    break
                pnl = pool if len(closes) == 1 else pool * c["qty"] / total_q
                pnl += c["cost"]
                fresh.append({
                    "ts": round(ts, 3),
                    "account": name,
                    "symbol": c["root"],
                    "side": c["side"],
                    "qty": c["qty"],
                    "strategy": c["strategy"],
                    "entry": c["entry"],
                    "opened_ts": c["opened_ts"],
                    "pnl": round(pnl, 2),
                    "approx": len(closes) > 1,
                })
                if c["role"]:
                    fresh[-1]["role"] = c["role"]
                trades.append(fresh[-1])
                _pnl_dirty = True
            if fresh:
                # Whatever settles late belongs to these.
                _pnl_recent[name] = (date, fresh)
            # Last word each poll, after everything else had its chance.
            if _pnl_settle_session(name, acct_day, cash, shape,
                                   day["trades"], date, ts, settled):
                _pnl_dirty = True
        # A record with no baseline says nothing and clutters the account
        # list (1.0.5rc5 made seventy of them): drop any that slipped in.
        empty = [k for k, v in day["accounts"].items()
                 if not isinstance(v, dict) or "start" not in v]
        for k in empty:
            del day["accounts"][k]
            _pnl_dirty = True
        if day_is_new and (day["accounts"] or day["trades"]):
            hist_days[date] = day
    if recovering:
        # In a thread of its own: this runs on the event loop, and
        # reading a session out of NinjaTrader's log is seconds of work
        # on a busy day (19 MB is ~4 s) — the web server, the bracket
        # guard and the dispatch path would all stop for it. Started
        # after the balances landed above, so the day's `last` is this
        # moment's and the recovered rows reconcile against it; the
        # replay takes the record's lock itself.
        global _pnl_recovery_thread
        _pnl_recovered.add(date)
        _pnl_recovery_thread = threading.Thread(
            target=_pnl_recover_session, args=(date, ts),
            name="pnl-recovery", daemon=True)
        _pnl_recovery_thread.start()


LOG_TAIL_MAX_LINES = 5000
LOG_TAIL_READ_BYTES = 4 * 1024 * 1024   # how far back into the file (and its .1 copy) the tail looks


def _log_tail(n: int = 500, grep: str = "") -> dict:
    """The last `n` lines of the app's own log, newest last, optionally only
    those containing `grep` (case-insensitive). Reads the end of the current
    file and, when that is short, the end of the first rotated copy, so a
    rollover does not hide the minutes that matter.

    The web UI serves this at GET /api/log so a problem can be read off the
    machine without someone finding the file: "why did that account get no
    row" is answered by the FILLS lines, "why was that leg skipped" by the
    LEG SKIPPED lines, and the file lives in a folder a helper cannot be
    handed."""
    n = max(1, min(int(n or 500), LOG_TAIL_MAX_LINES))
    needle = (grep or "").strip().lower()
    chunks: list[str] = []
    budget = LOG_TAIL_READ_BYTES
    torn = False
    for path in (LOG_FILE, Path(str(LOG_FILE) + ".1")):
        try:
            size = path.stat().st_size
        except OSError:
            continue
        take = min(size, budget)
        if take <= 0:
            continue
        try:
            with open(path, "rb") as fh:
                fh.seek(size - take)
                chunks.insert(0, fh.read(take).decode("utf-8", "replace"))
        except OSError:
            continue
        # The oldest chunk begins mid-line unless it is the whole file.
        # (Judged in bytes: the decoded text is shorter than what was read
        # whenever a line carries a multi-byte character.)
        torn = take < size
        budget -= take
        if budget <= 0:
            break
    lines = "".join(chunks).splitlines()
    if torn:
        lines = lines[1:]                      # the first line is a torn one
    if needle:
        lines = [ln for ln in lines if needle in ln.lower()]
    total = len(lines)
    return {"ok": True, "file": str(LOG_FILE), "lines": lines[-n:],
            "total": total, "truncated": total > n}


def _pnl_month(month: str) -> dict:
    """One month of the calendar, rolled up for the web UI.

    Reads only that month's file, so paging back stays the same cost at
    any depth of history."""
    with _pnl_lock:
        src = _pnl_days(month)
        days: dict[str, dict] = {}
        transfers = 0.0
        # Rolled up per account as well as in total, because the per-account
        # view has to keep working on days dropped below — a month whose
        # only record for an account is a deposit still has to show it.
        xfer_by: dict[str, float] = {}
        names: list[str] = []
        for date in sorted(src):
            if not date.startswith(month + "-"):
                continue
            rec = src[date]
            accounts = {}
            net = 0.0
            adj_day = 0.0
            for name, a in (rec.get("accounts") or {}).items():
                if not isinstance(a, dict) or "start" not in a:
                    continue                    # no baseline: nothing to show
                start, last = a.get("start"), a.get("last")
                adj = a.get("adj") or 0.0
                # The balance moved by P&L AND by money crossing the
                # boundary; only the first half is a trading result.
                pnl = (round(last - start - adj, 2)
                       if isinstance(start, (int, float))
                       and isinstance(last, (int, float)) else None)
                if pnl is not None:
                    net += pnl
                adj_day += adj
                xfer_by[name] = round(xfer_by.get(name, 0.0) + adj, 2)
                if name not in names:
                    names.append(name)
                accounts[name] = {"start": start, "last": last, "pnl": pnl,
                                  "adj": round(adj, 2)}
            # Counted for the month even when the day itself is dropped
            # below, so a deposit never just disappears from the view.
            transfers += adj_day
            # A connected-but-idle day (baselines seeded, nothing happened)
            # is not a trading day, and neither is one whose only movement
            # was funding. Showing a $0.00 cell for every session the app
            # merely ran would bury the real record; showing a funded day
            # as a green one would invent a record that never happened.
            if not rec.get("trades") and abs(net) < 0.005:
                continue
            days[date] = {
                "pnl": round(net, 2),
                "adj": round(adj_day, 2),
                "accounts": accounts,
                "trades": list(rec.get("trades") or []),
            }
        months = _pnl_months()
        # Earliest day on record, for the UI to stop paging back at.
        oldest = _pnl_days(months[0]) if months else {}
        first = min(oldest) if oldest else None
    return {"ok": True, "month": month, "days": days, "first": first,
            # Which engine is cutting rows right now: NinjaTrader's fills
            # (its log in view) or the snapshot diff (log not reachable).
            "engine": "fills" if _fills_active() else "snapshot",
            "nt_log": bool(_nt_log_dir()),
            # Oldest month on record, so the UI can stop paging back at the
            # beginning instead of into empty months forever.
            "first_month": months[0] if months else None,
            "transfers": round(transfers, 2),
            "accounts": sorted(names),
            "transfers_accounts": xfer_by,
            "today": datetime.now(ET).strftime("%Y-%m-%d"),
            "session": get_session_id()}


async def pnl_tracker_task():
    """Feed the daily P&L history from the shared live NinjaTrader view.

    Rides web_live()'s 1s cache, so with a dashboard tab open this costs
    zero extra ATI traffic; headless it is one state dump per interval —
    the same class of load as balance_monitor. Purely observational:
    nothing here can touch an order."""
    try:
        # Open lots from the previous run, so a restart keeps every open
        # position's entry price and strategy label (2026-11-03 23:49: the
        # two MNQ that filled after NinjaTrader's restart closed as
        # "Manual" because the attribution lived in memory only).
        try:
            await asyncio.to_thread(_fills_load)
        except Exception as exc:
            logger.error(f"FILLS  restore failed: {exc}")
        while not shutdown.is_set():
            try:
                await asyncio.sleep(PNL_TRACK_INTERVAL)
            except asyncio.CancelledError:
                return
            # Housekeeping that rides this 2 s tick, and must keep running
            # even when the P&L step below is failing: the data-home
            # heartbeat (a silent one admits a second instance after 45 s)
            # and a config save the disk refused earlier.
            try:
                await asyncio.to_thread(instance_lock_beat)
                await asyncio.to_thread(config_flush_pending)
            except Exception as exc:
                logger.error(f"housekeeping error: {exc}")
            try:
                live = await asyncio.to_thread(web_live)
                _pnl_observe(live)
                await asyncio.to_thread(_pnl_save)
                await asyncio.to_thread(_fills_save)
            except Exception as exc:
                logger.error(f"pnl_tracker error: {exc}")
    finally:
        # Best effort on the way out — the window since the last throttled
        # save is at most a few seconds of bookkeeping.
        try:
            _pnl_save(force=True)
            _fills_save(force=True)
        except Exception:
            pass


async def _web_set_sizing(account, mode, value) -> tuple[bool, str]:
    """Set one account's contract sizing straight from the grid.

    A per-account multiplier on the leader's contract count is the
    dominant idiom in futures copy trading, so it belongs in the grid
    rather than three clicks deep in a profile editor.
    """
    if hard_stopped:
        return False, "session hard-locked — settings are frozen"
    acct = sanitize_ati(str(account or "").strip())
    mode = str(mode or "").strip().lower()
    if not acct:
        return False, "account required"
    if mode not in ("copy", "fixed", "multiple"):
        return False, "mode must be copy, fixed or multiple"
    prof = account_profiles.setdefault(acct, {})
    rule = prof.setdefault("default", {})
    rule["qty_mode"] = mode
    note = ""
    if mode == "copy":
        rule.pop("qty_value", None)
    else:
        try:
            val = float(value)
        except (TypeError, ValueError):
            return False, f"invalid size value '{value}'"
        lo, hi = RULE_CLAMPS["qty_value"]
        rule["qty_value"] = max(lo, min(val, hi))
        if mode == "multiple" and rule["qty_value"] < 0.5:
            # _rule_qty rounds half up, so anything under 0.5 sizes a
            # single-contract signal to zero and the leg is skipped.
            note = "  ⚠  below ×0.5 a 1-contract signal sizes to 0 and is skipped"
    save_account_profiles()
    _live_invalidate()
    label = "copy" if mode == "copy" else (
        f"×{rule['qty_value']:g}" if mode == "multiple" else f"fixed {int(rule['qty_value'])}")
    logger.info(f"WEB SIZING  {acct} -> {label}")
    return True, f"{acct} → {label}{note}" + config_save_warning()


def _root_atm_template(account: str, instrument: str) -> str | None:
    """The ATM template protecting (account, root) now — the recorder's label
    for it, resolved to an installed template — else the session default;
    None when nothing installed matches, so a reversal never goes out bare."""
    meta = _pnl_open_meta.get((account, _alias_root(instrument).upper())) or {}
    for name in reversed(meta.get("strategies") or []):
        tmpl = resolve_publisher_atm(str(name), instrument)
        if tmpl:
            return tmpl
    return atm_strategy if atm_strategy and validate_strategy(atm_strategy) else None


async def _sequenced_flip(plan: dict):
    """A web reversal that cannot be one REVERSEPOSITION: close, prove flat,
    then place — the entry is not written without that proof."""
    account, instrument, qty = plan["account"], plan["instrument"], plan["qty"]
    try:
        if not await _reset_close_standing(account, instrument, close_twin=False):
            _reset_not_placed(account, instrument, "WEB REVERSE")
            return
        await _write_entry_tranches(plan, [qty], None, quiet=True)
        _live_invalidate(fresh=True)
    except Exception as exc:
        logger.error(f"WEB REVERSE  {account}  error={exc}")


async def _web_reverse_position(account, instrument) -> tuple[bool, str]:
    """Reverse one account's position — NinjaTrader's `Rev` action.

    Writes a REVERSEPOSITION for that account only; NT closes the current
    position and opens the same size on the other side. Deliberately
    account-scoped rather than fanned out, so it cannot silently flip a
    whole copy set from a single click.
    """
    acct = sanitize_ati(str(account or "").strip())
    instr = sanitize_ati(str(instrument or "").strip())
    if not acct or not instr:
        return False, "account and instrument required"
    # The live view may name the contract the dump's way ("NQ DEC26"); the
    # files must name it the OIF way ("NQ 12-26").
    instr_oif = (_nt_contract_aliases(instr) or [instr])[0]
    if acct not in target_accounts():
        return False, f"{acct} is not a managed account"
    if hard_stopped:
        return False, "session hard-locked"
    if acct in account_stops:
        return False, f"{acct} is stopped for the session"
    if is_prop_account(acct) and _prop_entry_blocked_now(acct):
        return False, (f"{acct} is a prop account inside its flat-by-close "
                       "window — a reversal would open a position nothing "
                       "re-flattens today. Close it instead.")
    live = await asyncio.to_thread(web_live)
    if live.get("stale"):
        # The frozen last-good view can be minutes old; sizing a live
        # REVERSEPOSITION from it can reverse a quantity that no longer
        # exists and open an unintended net position.
        return False, ("live view is stale — NinjaTrader has not confirmed "
                       "current positions; refusing to size a reversal from it")
    pos = next((p for p in live["positions"]
                if p["account"] == acct and p["instrument"] in (instr, instr_oif)), None)
    if not pos:
        return False, f"no open {instr} position on {acct}"
    instr = instr_oif
    action = "SELL" if pos["qty"] > 0 else "BUY"
    qty = abs(int(pos["qty"]))
    atm = _root_atm_template(acct, instr)
    if not atm:
        return False, ("no ATM template to protect the reversal — set a session "
                       "ATM or reverse from NinjaTrader")
    sid = f"rev:{time.strftime('%H%M%S')}:{acct}"
    signal = f"PLACE;{acct};{instr};{action};{qty};MARKET;;;DAY;;;{sanitize_ati(atm)};{sid}"
    err = validate_signal(signal.split(";"))
    if err:
        return False, f"could not build reversal: {err}"
    # The same flip the publisher reset uses: NinjaTrader's REVERSEPOSITION
    # when the position is filled and quiet (its new bracket is submitted
    # before the new side exists), else close → proof of flat → place, and
    # no entry without that proof. Never a bare reversal.
    mode, why, twin = await asyncio.to_thread(_flip_mode, acct, instr)
    plan = {"account": acct, "rule": resolve_rule(acct, instr, atm), "signal": signal,
            "instrument": instr, "action": action, "qty": qty, "manual": True,
            "manual_source": "Web", "rr_pick": False, "strat_ident": ("", atm),
            # A click on one instrument reverses that instrument only; a
            # micro/full twin the account also holds is not its business.
            "reset_first": True, "flip": mode == "reverse", "flip_twin": False}
    logger.info(f"WEB REVERSE  {acct}  {instr}  {action} {qty}  atm={atm}  mode={mode}  ({why})")
    if mode == "reverse":
        placed = await _write_entry_tranches(plan, [qty], None, quiet=True)
        _live_invalidate(fresh=True)
        if not placed:
            return False, "order file write failed — check the output directory"
    else:
        task = asyncio.create_task(_sequenced_flip(plan))
        _leg_tasks.add(task)
        task.add_done_callback(_leg_tasks.discard)
    _dash_set_alert(Fore.YELLOW + f"  ⇄  REVERSE {instr} on {acct}" + Style.RESET_ALL)
    if is_prop_account(acct):
        # One position at a time: sweep any OTHER market this prop account
        # still holds, trailing the reversal (exits are never delayed).
        # cross_account — this reversal was account-scoped, so another
        # prop account left on the now-opposite side of the product group
        # would be exactly the cross-account hedge the firms close accounts
        # for, and no other leg of this action exists to handle it.
        task = asyncio.create_task(_prop_reversal_cleanup(
            [{"account": acct, "instrument": instr, "action": action}],
            cross_account=True))
        _leg_tasks.add(task)
        task.add_done_callback(_leg_tasks.discard)
    return True, f"{acct}: reversing {instr} ({action} {abs(pos['qty'])})"


async def _web_flatten_account(account) -> tuple[bool, str]:
    """Flatten one account (its positions and working orders)."""
    acct = sanitize_ati(str(account or "").strip())
    if not acct:
        return False, "account required"
    if acct not in target_accounts():
        return False, f"{acct} is not a managed account"
    closed = await asyncio.to_thread(close_account_positions, acct)
    _live_invalidate(fresh=True)
    logger.info(f"WEB FLATTEN  account={acct}  contracts={closed}")
    _dash_set_alert(Fore.RED + f"  ⛔  FLATTEN {acct} (web)" + Style.RESET_ALL)
    # Same contract as FLATTEN ALL: never answer the button from the
    # request alone. This path used to reply "close sent" — true even
    # when NT discarded every close file and the account stayed in the
    # market (2026-08-10, two followers left holding NQ).
    ok, msg = await _confirm_flat([acct], closed)
    return ok, f"{acct}: {msg}"


async def _web_set_role(account, role) -> tuple[bool, str]:
    """Assign one account's role without rebuilding the whole set.

    Clicking a role in the grid is the fast path for "add this account to
    the rotation" / "stop copying to this one", so it edits in place rather
    than making the user restate every account.
    """
    global active_account, follower_accounts, roundrobin_accounts
    if hard_stopped:
        return False, "session hard-locked — settings are frozen"
    acct = sanitize_ati(str(account or "").strip())
    role = str(role or "").strip().lower()
    if not acct:
        return False, "account required"
    if role not in ("leader", "follower", "round-robin", "off"):
        return False, "role must be leader, follower, round-robin or off"

    follower_accounts = [a for a in follower_accounts if a != acct]
    roundrobin_accounts = [a for a in roundrobin_accounts if a != acct]
    if role == "leader":
        if active_account and active_account != acct:
            # the outgoing leader keeps trading as a follower rather than
            # silently dropping out of the copy set
            follower_accounts = _dedup_accounts([active_account], follower_accounts)
        active_account = acct
    elif role == "follower":
        if acct == active_account:
            return False, f"{acct} is the leader — promote another account first"
        follower_accounts = _dedup_accounts(follower_accounts, [acct])
    elif role == "round-robin":
        if acct == active_account:
            return False, f"{acct} is the leader — promote another account first"
        roundrobin_accounts = sanitize_roundrobin(
            roundrobin_accounts + [acct], active_account, follower_accounts)
    else:
        if acct == active_account:
            return False, "cannot unassign the leader — promote another account first"
    _rr_reset_rotation()
    cfg = load_config()
    cfg["account"] = active_account
    cfg["follower_accounts"] = follower_accounts
    cfg["roundrobin_accounts"] = roundrobin_accounts
    save_config(cfg)
    _live_invalidate()
    refresh_terminal()
    logger.info(f"WEB ROLE  {acct} -> {role}  leader={active_account} "
                f"followers={follower_accounts} rr={roundrobin_accounts}")
    return True, f"{acct} → {role}"


def refresh_terminal():
    """Redraw both pinned terminal regions after a web-initiated change.

    The two live in different places: the header status bar carries session
    state, and the bottom controls bar carries the leader, follower count
    and balance. A web change that touched only the header left the
    terminal advertising the old account, so both are refreshed together.
    """
    refresh_header_status()
    refresh_controls()


async def _web_shielded(coro):
    """Run `coro` so that a web timeout cannot cancel it mid-flight.

    A flatten writes its closes and then PROVES them against NinjaTrader;
    if the browser's request times out first, the proof must still finish
    and raise its verdict (the sticky FLATTEN INCOMPLETE alert) — a
    verification cancelled halfway is a silent failure. The inner task is
    tracked with the deferred legs so shutdown still cancels it."""
    task = asyncio.ensure_future(coro)
    _leg_tasks.add(task)
    task.add_done_callback(_leg_tasks.discard)
    return await asyncio.shield(task)


def _web_run(coro, timeout: float = 20.0):
    """Run a coroutine on the app loop from a web server thread.

    The timeout is a backstop for a wedged handler, NOT a shutdown wait:
    once the app is shutting down the loop stops running submitted work, so
    a request in flight at that moment would otherwise sit here for the full
    timeout — which is what made quitting take ~20 seconds. Refuse
    immediately instead.
    """
    if _web_loop is None or _web_loop.is_closed() or shutdown.is_set():
        coro.close()          # never leave the coroutine un-awaited
        raise RuntimeError("app is shutting down")
    fut = asyncio.run_coroutine_threadsafe(coro, _web_loop)
    deadline = time.monotonic() + timeout
    while True:
        if shutdown.is_set():
            fut.cancel()
            raise RuntimeError("app is shutting down")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            fut.cancel()
            raise TimeoutError("request timed out")
        try:
            return fut.result(min(remaining, 0.25))
        except concurrent.futures.TimeoutError:
            continue          # re-check the shutdown flag and keep waiting


# The web UI controls real money, so the loopback bind is NOT treated as the
# security boundary — a browser on this machine can be driven to it by any
# page the user visits. Three checks gate every request:
#   Host   — must be loopback, so a rebound DNS name can't reach the API
#   Origin — when present it must be our own origin (blocks cross-site POSTs)
#   Token  — a per-process secret embedded in the page and echoed in a custom
#            request header, which a cross-origin caller cannot set without a
#            preflight the server never approves
_web_token = ""
_WEB_TOKEN_HEADER = "X-ST-Token"


def _web_allowed_hosts() -> set[str]:
    port = _web_httpd.server_address[1] if _web_httpd else 0
    hosts = {"127.0.0.1", "localhost", "[::1]", "::1"}
    return hosts | {f"{h}:{port}" for h in hosts}


class _WebServer(http.server.ThreadingHTTPServer):
    """ThreadingHTTPServer whose handle_error keeps the terminal clean.

    The stdlib's prints forty dashes and a traceback to stderr — over the
    TUI — every time a request thread dies, and a browser tab closing or
    reloading mid-poll kills one: the keep-alive socket ends in
    ConnectionResetError (WinError 10054, "forcibly closed by the remote
    host") inside handle_one_request. That is the client leaving, not an
    error here. Anything else goes to the log."""
    daemon_threads = True

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError,
                            socket.timeout, TimeoutError)):
            return
        try:
            where = client_address[0]
        except (TypeError, IndexError):
            where = "?"
        logger.warning(f"WEB UI  request from {where} failed: {exc!r}")


class _WebHandler(http.server.BaseHTTPRequestHandler):
    server_version = "SocketTrader"
    sys_version = ""
    # Keep-alive: the page polls twice a second and every click is a
    # POST; under HTTP/1.0 each one paid a fresh TCP connection and a
    # fresh handler thread. Every response carries Content-Length (see
    # _reply), which is what HTTP/1.1 needs to reuse the connection.
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep the TUI clean
        pass

    def _reply(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
            "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        # allow_nan=False: bare NaN/Infinity is invalid JSON and would make
        # every poll throw in the browser, pinning the panel offline.
        try:
            body = json.dumps(obj, allow_nan=False).encode("utf-8")
        except ValueError:
            body = json.dumps({"ok": False,
                               "message": "state contains non-finite numbers"}).encode()
            code = 500
        self._reply(code, body, "application/json; charset=utf-8")

    def _host_ok(self) -> bool:
        """Reject DNS-rebinding: the Host must name loopback, not a domain."""
        host = (self.headers.get("Host") or "").strip().lower()
        return host in _web_allowed_hosts()

    def _origin_ok(self) -> bool:
        """A cross-site page's POST carries a foreign Origin — refuse it."""
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return True  # same-origin fetch/XHR may omit it; token still required
        try:
            netloc = urllib.parse.urlparse(origin).netloc.lower()
        except ValueError:
            return False
        return netloc in _web_allowed_hosts()

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            if not self._host_ok():
                self._json({"ok": False, "message": "forbidden host"}, 403)
                return
            if path == "/":
                page = WEB_UI_HTML.replace("__ST_TOKEN__", _web_token)
                self._reply(200, page.encode("utf-8"), "text/html; charset=utf-8")
            elif path == "/api/state":
                if not self._token_ok():
                    self._json({"ok": False, "message": "forbidden"}, 403)
                    return
                self._json(web_state())
            elif path == "/api/live":
                if not self._token_ok():
                    self._json({"ok": False, "message": "forbidden"}, 403)
                    return
                self._json(web_live())
            elif path == "/api/pnl":
                if not self._token_ok():
                    self._json({"ok": False, "message": "forbidden"}, 403)
                    return
                query = urllib.parse.parse_qs(
                    urllib.parse.urlparse(self.path).query)
                month = (query.get("month") or [""])[0]
                if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
                    self._json({"ok": False,
                                "message": "month must be YYYY-MM"}, 400)
                    return
                self._json(_pnl_month(month))
            elif path == "/api/log":
                if not self._token_ok():
                    self._json({"ok": False, "message": "forbidden"}, 403)
                    return
                query = urllib.parse.parse_qs(
                    urllib.parse.urlparse(self.path).query)
                try:
                    n = int((query.get("n") or ["500"])[0])
                except ValueError:
                    self._json({"ok": False, "message": "n must be a number"}, 400)
                    return
                self._json(_log_tail(n, (query.get("grep") or [""])[0]))
            elif path == "/api/profile_export":
                if not self._token_ok():
                    self._json({"ok": False, "message": "forbidden"}, 403)
                    return
                query = urllib.parse.parse_qs(
                    urllib.parse.urlparse(self.path).query)
                ok, doc = _web_export_profile((query.get("account") or [""])[0])
                if not ok:
                    self._json({"ok": False, "message": doc}, 400)
                    return
                self._json(doc)
            else:
                self._json({"ok": False, "message": "not found"}, 404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            logger.error(f"WEB GET {path}  {exc}")
            try:
                self._json({"ok": False, "message": "internal error"}, 500)
            except OSError:
                pass

    def _token_ok(self) -> bool:
        sent = self.headers.get(_WEB_TOKEN_HEADER) or ""
        return bool(_web_token) and secrets.compare_digest(sent, _web_token)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        # The refusals below answer before the body is read; on a kept-alive
        # connection those bytes would be parsed as the next request, so a
        # refused request also closes its connection.
        if not self._host_ok():
            self.close_connection = True
            self._json({"ok": False, "message": "forbidden host"}, 403)
            return
        if not self._origin_ok() or not self._token_ok():
            logger.warning(f"WEB POST {path}  rejected — bad origin or token")
            self.close_connection = True
            self._json({"ok": False, "message": "forbidden"}, 403)
            return
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            self.close_connection = True
            self._json({"ok": False, "message": "content-type must be application/json"}, 415)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length > 1_000_000:
                raise ValueError("body too large")
            data = json.loads(self.rfile.read(length) or b"{}") if length else {}
            if not isinstance(data, dict):
                raise ValueError("body must be a JSON object")
        except (ValueError, json.JSONDecodeError) as exc:
            self._json({"ok": False, "message": f"bad request: {exc}"}, 400)
            return
        try:
            if path == "/api/trade":
                ok, msg = _web_run(submit_manual_trade(
                    data.get("side"), data.get("instrument"), data.get("qty"),
                    data.get("order_type", "market"), data.get("limit_price"),
                    data.get("atm", ""), source="Web UI"))
            elif path == "/api/pause":
                ok, msg = _web_run(_web_toggle_pause(data.get("paused", True)))
            elif path == "/api/close_all":
                ok, msg = _web_run(_web_shielded(_web_close_all()),
                                   timeout=FLATTEN_WEB_TIMEOUT)
            elif path == "/api/close_position":
                ok, msg = _web_run(_web_close_position(
                    data.get("account"), data.get("instrument")), timeout=30.0)
            elif path == "/api/flatten_account":
                ok, msg = _web_run(_web_shielded(_web_flatten_account(data.get("account"))),
                                   timeout=FLATTEN_WEB_TIMEOUT)
            elif path == "/api/role":
                ok, msg = _web_run(_web_set_role(data.get("account"),
                                                 data.get("role")))
            elif path == "/api/sizing":
                ok, msg = _web_run(_web_set_sizing(
                    data.get("account"), data.get("mode"), data.get("value")))
            elif path == "/api/reverse_position":
                ok, msg = _web_run(_web_reverse_position(
                    data.get("account"), data.get("instrument")), timeout=30.0)
            elif path == "/api/reset_pnl":
                ok, msg = _web_run(_web_reset_pnl())
            elif path == "/api/pnl_rebuild":
                frm, to = str(data.get("from") or ""), str(data.get("to") or "")
                ok, msg, _reports = _pnl_rebuild_range(frm, to)
            elif path == "/api/reconnect":
                _web_loop.call_soon_threadsafe(reconnect_event.set)
                ok, msg = True, "reconnect requested"
            elif path == "/api/micro":
                ok, msg = _web_run(_web_toggle_micro())
            elif path == "/api/reset_verify":
                ok, msg = _web_run(_web_toggle_reset_verify())
            elif path == "/api/micro_map":
                ok, msg = _web_run(_web_set_micro_map(data.get("map")))
            elif path == "/api/favorites":
                ok, msg = _web_run(_web_set_favorites(data.get("favorites")))
            elif path == "/api/hide_account":
                ok, msg = _web_run(_web_hide_account(data.get("account"),
                                                     bool(data.get("hidden", True))))
            elif path == "/api/accounts":
                ok, msg = _web_run(_web_set_accounts(
                    data.get("leader"), data.get("followers"),
                    data.get("roundrobin")))
            elif path == "/api/strategy":
                ok, msg = _web_run(_web_set_strategy(
                    data.get("name"), data.get("follow_publisher")))
            elif path == "/api/strategy_symbols":
                ok, msg = _web_run(_web_set_strategy_symbols(
                    data.get("strategy_symbols")))
            elif path == "/api/limits":
                ok, msg = _web_run(_web_set_limits(
                    data.get("account"), data.get("target"),
                    data.get("target_mode"), data.get("stop"),
                    data.get("stop_mode")))
            elif path == "/api/profiles":
                ok, msg = _web_run(_web_set_profiles(data.get("profiles"),
                                                     data.get("only")))
            elif path == "/api/profile_import":
                ok, msg = _web_run(_web_import_profile(
                    data.get("account"), data.get("data"), bool(data.get("preview"))))
                if ok and isinstance(msg, dict):
                    self._json({"ok": True, "preview": msg})
                    return
            elif path == "/api/profile_copy":
                ok, msg = _web_run(_web_copy_profile(
                    data.get("account"), data.get("source")))
            elif path == "/api/update":
                ok, msg = _web_run(_web_update(data.get("action")))
            else:
                self._json({"ok": False, "message": "not found"}, 404)
                return
            self._json({"ok": bool(ok), "message": msg})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except TimeoutError:
            # The action was dispatched; only the wait for its answer ran
            # out. Say that, not "error": a flatten keeps verifying and
            # reports in the Activity feed.
            logger.warning(f"WEB POST {path}  still running past its web timeout")
            try:
                self._json({"ok": False, "message":
                            "NinjaTrader has not confirmed in time — the request "
                            "is still running; watch Activity for the verdict"}, 504)
            except OSError:
                pass
        except Exception as exc:
            logger.error(f"WEB POST {path}  {exc}")
            try:
                self._json({"ok": False, "message": "internal error"}, 500)
            except OSError:
                pass


def start_web_ui(loop: asyncio.AbstractEventLoop, cfg: dict) -> str | None:
    """Start the localhost web UI. Returns the URL, or None when disabled."""
    global _web_loop, _web_httpd, _web_url, _web_token
    if not bool(cfg.get("webui_enabled", True)):
        return None
    try:
        port = int(cfg.get("webui_port", 8720))
    except (TypeError, ValueError):
        port = 8720
    _web_loop = loop
    _web_token = secrets.token_urlsafe(32)
    try:
        httpd = _WebServer(("127.0.0.1", port), _WebHandler)
    except OSError as exc:
        logger.warning(f"WEB UI  port {port} busy ({exc}) — trying an ephemeral port")
        try:
            httpd = _WebServer(("127.0.0.1", 0), _WebHandler)
        except OSError as exc2:
            logger.error(f"WEB UI  failed to start: {exc2}")
            return None
    httpd.daemon_threads = True
    _web_httpd = httpd
    threading.Thread(target=httpd.serve_forever, name="webui", daemon=True).start()
    _web_url = f"http://127.0.0.1:{httpd.server_address[1]}"
    logger.info(f"WEB UI  serving at {_web_url}")
    return _web_url


def stop_web_ui():
    global _web_httpd
    if _web_httpd is not None:
        try:
            _web_httpd.shutdown()
            _web_httpd.server_close()
        except Exception:
            pass
        _web_httpd = None


WEB_UI_HTML = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SocketTrader</title>
<style>
:root{
--bg:#080b11;--panel:#10151f;--panel2:#161d2b;--edge:#212a3b;--edge2:#2d394f;
--fg:#dde4ef;--dim:#7f8ca5;--mute:#4a5568;
--green:#2fbf84;--green-d:#0f3527;--red:#ef5865;--red-d:#3a1216;
--yellow:#dfae57;--cyan:#4bb2d1;--violet:#8a7fd6;
--shadow:0 8px 28px rgba(0,0,0,.5);
}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--fg);
font:13.5px/1.5 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;padding-bottom:30px}
::-webkit-scrollbar{width:9px;height:9px}
::-webkit-scrollbar-thumb{background:var(--edge2);border-radius:5px}

/* top bar */
#top{position:sticky;top:0;z-index:30;background:rgba(8,11,17,.97);
border-bottom:1px solid var(--edge);padding:9px 13px;display:flex;gap:9px;
align-items:center;flex-wrap:wrap;backdrop-filter:blur(8px)}
.brand{font-weight:700;letter-spacing:2.5px;font-size:14px}
.brand span{color:var(--cyan)}
.spacer{flex:1}
.chip{border:1px solid var(--edge2);border-radius:999px;padding:3px 10px;
font-size:11.5px;color:var(--dim);white-space:nowrap}
.chip.on{color:var(--green);border-color:#1d6b50;background:var(--green-d)}
.chip.warn{color:var(--yellow);border-color:#6a5522;background:#2f2612}
.chip.bad{color:var(--red);border-color:#78262e;background:var(--red-d)}
.chip.info{color:var(--cyan);border-color:#245c6f;background:#0d2a33}

/* layout */
.wrap{padding:13px;display:grid;gap:12px;grid-template-columns:370px 1fr}
@media(max-width:1000px){.wrap{grid-template-columns:1fr}}
.col{display:grid;gap:12px;align-content:start;min-width:0}
.card{background:var(--panel);border:1px solid var(--edge);border-radius:11px;
padding:12px;box-shadow:var(--shadow);min-width:0}
.card>h2{font-size:10px;color:var(--dim);text-transform:uppercase;
letter-spacing:1.6px;margin-bottom:10px;display:flex;gap:8px;align-items:center}
.card>h2 .hint{margin-left:auto;text-transform:none;letter-spacing:0;
font-size:11px;color:var(--mute)}

/* buttons */
button{background:var(--panel2);border:1px solid var(--edge2);color:var(--fg);
border-radius:8px;padding:9px 12px;font:inherit;cursor:pointer;transition:.11s;
white-space:nowrap}
button:hover{border-color:var(--cyan);background:#1c2637}
button:active{transform:translateY(1px)}
button:disabled{opacity:.35;cursor:not-allowed}
button.sm{padding:5px 9px;font-size:12px;border-radius:6px}
button.tiny{padding:3px 7px;font-size:10.5px;border-radius:5px}
button.wide{width:100%}
button.on{background:var(--cyan);border-color:var(--cyan);color:#05202a;font-weight:700}
button.buy.on{background:var(--green);border-color:var(--green);color:#04140d}
button.sell.on{background:var(--red);border-color:var(--red);color:#180406}
button.danger{color:var(--red);border-color:#5a2028}
button.danger:hover{background:var(--red-d);border-color:var(--red)}
button.ghost{background:transparent;color:var(--dim)}
button.ghost:hover{color:var(--fg)}
button.solid-red{background:var(--red);border-color:var(--red);color:#180406;font-weight:700}
button.solid-red:hover{filter:brightness(1.1);background:var(--red)}
.btnrow{display:flex;gap:6px;flex-wrap:wrap}

/* inputs */
label{font-size:10px;color:var(--dim);display:block;margin:9px 0 4px;
text-transform:uppercase;letter-spacing:1.1px}
input,select{background:#0b101a;border:1px solid var(--edge2);color:var(--fg);
border-radius:8px;padding:8px 10px;font:inherit;width:100%}
input:focus,select:focus{outline:0;border-color:var(--cyan)}
input:disabled{opacity:.3}
.stepper{display:flex;gap:6px;align-items:center}
.stepper input{text-align:center;font-size:20px;font-weight:700;padding:6px}
.stepper button{width:42px;font-size:18px;padding:5px 0}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.seg{display:flex;border:1px solid var(--edge2);border-radius:8px;overflow:hidden}
.seg button{border:0;border-radius:0;flex:1;background:transparent}
.seg button+button{border-left:1px solid var(--edge2)}

/* instrument picker */
.pick{border:1px solid var(--edge2);border-radius:7px;padding:5px 9px;cursor:pointer;
font-size:12px;background:var(--panel2);color:var(--dim);transition:.11s;
display:inline-flex;gap:5px;align-items:center}
.pick:hover{border-color:var(--cyan);color:var(--fg)}
.pick.on{background:var(--cyan);border-color:var(--cyan);color:#05202a;font-weight:700}
.pick.star{color:var(--yellow);border-color:#6a5522}
.pick.star.on{background:var(--yellow);border-color:var(--yellow);color:#2a2005}
.chiplist{display:flex;gap:5px;flex-wrap:wrap;margin-top:5px}
#instrBox{max-height:184px;overflow-y:auto;border:1px solid var(--edge);
border-radius:8px;padding:7px;margin-top:6px;background:#0b101a}
.grp{font-size:9.5px;color:var(--mute);text-transform:uppercase;letter-spacing:1.2px;
margin:7px 0 3px}
.grp:first-child{margin-top:0}
#selected{font-size:17px;font-weight:700;letter-spacing:.5px;margin-top:7px;
display:flex;align-items:center;gap:8px}
#selected .none{color:var(--mute);font-size:13px;font-weight:400}
.starbtn{cursor:pointer;color:var(--mute);font-size:15px;user-select:none}
.starbtn.on{color:var(--yellow)}

#ticket.buy{border-color:#1d6b50}
#ticket.sell{border-color:#78262e}
#submit{width:100%;padding:15px;font-size:15px;font-weight:700;letter-spacing:1.2px;
margin-top:11px}
#submit.buy{background:var(--green);border-color:var(--green);color:#04140d}
#submit.sell{background:var(--red);border-color:var(--red);color:#180406}
#submit:hover:not(:disabled){filter:brightness(1.12)}
#tNote{text-align:center;color:var(--dim);font-size:11px;margin-top:7px;min-height:15px}

/* tables */
.tblwrap{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th{color:var(--dim);text-align:left;font-weight:400;font-size:9.5px;letter-spacing:1px;
text-transform:uppercase;border-bottom:1px solid var(--edge);padding:5px 6px;white-space:nowrap}
td{padding:6px;border-bottom:1px solid #141a26;vertical-align:middle;white-space:nowrap}
tr:last-child td{border-bottom:0}
tr.unmanaged td{opacity:.5}
.pos{color:var(--green)}.neg{color:var(--red)}.dim{color:var(--dim)}
.num{text-align:right;font-variant-numeric:tabular-nums}
.tag{font-size:9.5px;padding:2px 6px;border-radius:4px;border:1px solid var(--edge2);color:var(--dim)}
.rtag{margin-left:6px;white-space:nowrap}
.tag.lead{color:var(--cyan);border-color:#245c6f;background:#0d2a33}
.tag.fol{color:var(--violet);border-color:#443c76;background:#1a1730}
.tag.rr{color:var(--yellow);border-color:#6a5522;background:#2a2211}
.tag.bad{color:var(--red);border-color:#78262e;background:var(--red-d)}
.roleset{display:flex;gap:3px}
.roleset button{padding:2px 6px;font-size:10px;border-radius:4px}

/* aggregate tiles */
#tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(104px,1fr));gap:7px}
.tile{background:var(--panel2);border:1px solid var(--edge);border-radius:8px;padding:8px 9px}
.tile .k{font-size:9px;color:var(--dim);text-transform:uppercase;letter-spacing:1px}
.tile .v{font-size:17px;font-weight:700;margin-top:2px;font-variant-numeric:tabular-nums}
.tile.good .v{color:var(--green)}
.tile.bad{border-color:#78262e;background:var(--red-d)}
.tile.bad .v{color:var(--red)}
.banner{margin-top:9px;border:1px solid #78262e;background:var(--red-d);color:#ffc0c5;
border-radius:8px;padding:8px 10px;font-size:12px}
.banner b{color:var(--red)}
.led{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:5px}
.led.g{background:var(--green)}.led.y{background:var(--yellow)}
.led.r{background:var(--red)}.led.d{background:var(--mute)}
.sizecell{cursor:pointer;border-bottom:1px dotted var(--edge2)}
.sizecell:hover{color:var(--cyan)}

#feed{max-height:210px;overflow-y:auto;font-size:12px}
#feed div{padding:2px 0;border-bottom:1px solid #131926;display:flex;gap:8px}
#feed div:last-child{border-bottom:0}
#feed .t{color:var(--mute);flex-shrink:0}
.empty{color:var(--mute);font-size:12px;padding:9px 2px;text-align:center}

#veil{position:fixed;inset:0;background:rgba(3,5,9,.8);display:none;z-index:60;
padding:20px;overflow-y:auto;backdrop-filter:blur(3px)}
#veil.show{display:block}
#modal{max-width:600px;margin:0 auto;background:var(--panel);
border:1px solid var(--edge2);border-radius:12px;padding:16px;box-shadow:var(--shadow)}
#modal h3{font-size:13px;letter-spacing:1.3px}
#modal .sub{color:var(--dim);font-size:11.5px;margin:3px 0 12px}
.fieldset{border-top:1px solid var(--edge);padding-top:10px;margin-top:12px}
.fieldset:first-of-type{border-top:0;margin-top:0}
.fold{border:1px solid var(--edge);border-radius:8px;margin-top:6px}
.foldhead{display:flex;gap:6px;align-items:center;padding:7px 9px;cursor:pointer;
user-select:none;font-size:12px}
.foldhead:hover{color:var(--fg)}
.foldhead .arr{color:var(--dim);width:10px;flex:none}
.foldhead .fsum{color:var(--dim);margin-left:auto;font-size:11px;text-align:right}
.foldbody{padding:0 9px 9px;border-top:1px solid var(--edge)}

#toast{position:fixed;left:50%;bottom:18px;transform:translateX(-50%);
background:#171f2d;border:1px solid var(--cyan);border-radius:9px;padding:10px 16px;
display:none;max-width:92vw;z-index:99;box-shadow:var(--shadow);font-size:12.5px}
#toast.bad{border-color:var(--red);color:#ffb9be}
#toast.good{border-color:var(--green);color:#a4ecca}
#toast.warn{border-color:var(--yellow);color:var(--yellow)}
#toast.info{border-color:var(--cyan);color:var(--cyan)}

/* ---- P&L calendar tab ---- */
.hide{display:none!important}
.tabs{display:flex;border:1px solid var(--edge2);border-radius:8px;overflow:hidden;
margin-left:8px}
.tabs button{border:0;border-radius:0;padding:5px 13px;font-size:11px;
letter-spacing:1.6px;background:transparent;color:var(--dim)}
.tabs button+button{border-left:1px solid var(--edge2)}
.tabs button.on{background:var(--cyan);color:#05202a;font-weight:700}
.pwrap{padding:13px;display:grid;gap:12px;max-width:1240px;margin:0 auto}
.pnav{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.pnav .pmonth{font-size:16px;font-weight:700;letter-spacing:1.2px;
min-width:172px;text-align:center}
.phero{margin-left:auto;text-align:right}
.phero .k{font-size:9px;color:var(--dim);text-transform:uppercase;letter-spacing:1.5px}
.phero .v{font-size:29px;font-weight:700;line-height:1.15}
.ptiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(116px,1fr));gap:7px}
.pacct{display:flex;gap:7px;align-items:center;flex-wrap:wrap}
.pacct .k{font-size:9px;color:var(--dim);text-transform:uppercase;
letter-spacing:1.5px;margin-right:3px}
.pacct button{padding:5px 11px;font-size:11.5px;border-radius:999px;
background:transparent;color:var(--dim);border:1px solid var(--edge2)}
.pacct button:hover{color:var(--fg)}
.pacct button.on{background:var(--cyan);color:#05202a;font-weight:700;
border-color:var(--cyan)}
.pacct .amt{font-size:10px;opacity:.74;margin-left:7px;font-variant-numeric:tabular-nums}

#pcal{overflow-x:auto}
.pcal-head,.pcal-week{display:grid;gap:7px;min-width:460px;
grid-template-columns:repeat(5,1fr) minmax(96px,.72fr)}
.pcal-head{margin-bottom:7px}
.pcal-head div{font-size:9.5px;color:var(--mute);text-transform:uppercase;
letter-spacing:1.3px;text-align:center}
.pcal-week{margin-bottom:7px}
.pcal-week:last-child{margin-bottom:0}
.dcell{position:relative;border:1px solid var(--edge);border-radius:9px;
background:var(--panel2);min-height:78px;padding:7px 9px;display:flex;
flex-direction:column;align-items:flex-start;gap:2px;font:inherit;color:var(--fg);
cursor:pointer;transition:.12s;text-align:left}
.dcell:hover{border-color:var(--cyan);transform:translateY(-1px)}
.dcell:focus-visible{outline:2px solid var(--cyan);outline-offset:1px}
.dcell.off{background:transparent;border-color:transparent;visibility:hidden}
.dcell:disabled{opacity:1;cursor:default}
.dcell.mute,.dcell.future{cursor:default}
.dcell.mute:hover,.dcell.future:hover{border-color:var(--edge);transform:none}
.dcell.future{opacity:.32}
.dcell.today{box-shadow:inset 0 0 0 1px #245c6f}
.dcell.sel{border-color:var(--cyan);box-shadow:0 0 0 1px var(--cyan)}
.dnum{font-size:10px;color:var(--dim)}
.dpnl{font-size:14.5px;font-weight:700;letter-spacing:.3px}
.dsub{font-size:10px;color:var(--dim)}
.wcell{border:1px solid var(--edge);border-radius:9px;background:#0b101a;
min-height:78px;padding:7px 9px;display:flex;flex-direction:column;gap:2px}
.wcell .dnum{text-transform:uppercase;letter-spacing:1.1px;color:var(--mute)}
.wcell .dpnl{font-size:12.5px}

.eq svg{display:block;width:100%;height:auto}
.pgrid3{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(250px,1fr))}
.psec{font-size:10px;color:var(--dim);text-transform:uppercase;
letter-spacing:1.6px;margin:14px 0 7px}
.pday-title{font-size:14px;font-weight:700;letter-spacing:.5px}
.bbar{position:relative;height:8px;border-radius:4px;background:#0b101a;
min-width:64px;overflow:hidden}
.bbar i{position:absolute;top:0;bottom:0}
.bbar i.pos{background:var(--green);border-radius:0 4px 4px 0}
.bbar i.neg{background:var(--red);border-radius:4px 0 0 4px}
.bbar em{position:absolute;top:0;bottom:0;left:50%;width:1px;background:var(--edge2)}
#ptip{position:fixed;z-index:80;background:#171f2d;border:1px solid var(--edge2);
border-radius:8px;padding:8px 11px;font-size:11.5px;pointer-events:none;
box-shadow:var(--shadow);max-width:280px}
#ptip .tr{display:flex;justify-content:space-between;gap:12px;padding:1px 0}
#ptip .tv{font-weight:700}
#ptip .tk{color:var(--dim)}
@media(max-width:640px){
  .phero .v{font-size:23px}
  .dcell,.wcell{min-height:62px;padding:5px 6px}
  .dpnl{font-size:12px}
  .dsub{font-size:9px}
  .pcal-head,.pcal-week{gap:5px;min-width:430px;
    grid-template-columns:repeat(5,1fr) minmax(74px,.72fr)}
}
/* ---- open / close effects: digital rain on first open, CRT switch-off
   when the app goes away. Overlays only; the page under them is untouched.
   Honour reduced-motion. ---- */
#fxrain{position:fixed;inset:0;z-index:200;background:var(--bg);opacity:1;
  transition:opacity .45s ease;pointer-events:none}
#fxrain.out{opacity:0}
/* Always in the DOM and fully transparent when off — a display:none
   element has no start state for its transitions to run from. */
#fxtv{position:fixed;inset:0;z-index:201;pointer-events:none;background:transparent}
#fxtv .band{position:absolute;left:0;right:0;background:#000;height:0;
  transition:height .32s cubic-bezier(.6,0,.9,.4)}
#fxtv .top{top:0}#fxtv .bot{bottom:0}
#fxtv .line{position:absolute;left:50%;top:50%;height:3px;width:100%;transform:translate(-50%,-50%);
  background:#fff;box-shadow:0 0 18px 4px #fff,0 0 40px 10px rgba(180,255,220,.6);opacity:0;
  transition:width .28s ease-in .3s,opacity .1s linear .3s,height .18s ease .58s}
#fxtv.on .band.top{height:50%}#fxtv.on .band.bot{height:50%}
#fxtv.on .line{opacity:1;width:0;height:0}
#fxtv .after{position:absolute;inset:0;background:#000;opacity:0;transition:opacity .2s linear .7s}
#fxtv.on .after{opacity:1}
#fxtv .msg{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);color:var(--dim);
  font:12px ui-monospace,Menlo,Consolas,monospace;letter-spacing:.2em;opacity:0;transition:opacity .4s linear 1s}
#fxtv.on .msg{opacity:1}
@media (prefers-reduced-motion:reduce){#fxrain{display:none}#fxtv .band,#fxtv .line,#fxtv .after{transition:none}}
</style></head><body>

<div id="top">
  <div class="brand">SOCKET<span>TRADER</span></div>
  <div class="tabs"><button class="on" id="tabTrade">TRADE</button><button
    id="tabPnl">P&amp;L</button></div>
  <span class="chip" id="chState">connecting…</span>
  <span class="chip" id="chReady"></span>
  <span class="chip" id="chNt"></span>
  <span class="chip" id="chAtm"></span>
  <span class="chip" id="chMicro"></span>
  <div class="spacer"></div>
  <span class="chip dim" id="chCount"></span>
  <span class="chip info" id="chUpdate" style="display:none;cursor:pointer"></span>
  <button class="sm" id="btnPause">PAUSE</button>
  <button class="sm solid-red" id="btnFlatten">FLATTEN ALL</button>
</div>

<div class="wrap" id="viewTrade">
  <div class="col">

    <div class="card" id="ticket">
      <h2>Order ticket <span class="hint" id="tFan"></span></h2>

      <div class="row2">
        <button class="buy" id="sideB">BUY / LONG</button>
        <button class="sell" id="sideS">SELL / SHORT</button>
      </div>

      <label>Instrument</label>
      <div id="favRow" class="chiplist"></div>
      <input id="instrSearch" placeholder="search NQ, gold, CL…" autocomplete="off">
      <div id="instrBox"></div>
      <div id="selected"><span class="none">nothing selected</span></div>
      <div id="altMonths" class="chiplist"></div>

      <label>Contracts</label>
      <div class="stepper">
        <button id="qtyMinus">&minus;</button>
        <input id="tQty" type="number" min="1" max="1000" value="1">
        <button id="qtyPlus">+</button>
      </div>
      <div class="chiplist" id="qtyChips"></div>

      <div class="row2">
        <div>
          <label>Type</label>
          <div class="seg"><button id="typeM">MARKET</button><button id="typeL">LIMIT</button></div>
        </div>
        <div>
          <label>Limit price</label>
          <input id="tPrice" type="number" step="0.25" disabled placeholder="—">
        </div>
      </div>

      <label>ATM template</label>
      <select id="tAtm"></select>

      <button id="submit" class="buy">SUBMIT</button>
      <div id="tNote"></div>
    </div>

    <div class="card">
      <h2>Session</h2>
      <div class="btnrow">
        <button class="sm" id="btnReconnect">RECONNECT</button>
        <button class="sm" id="btnMicro">MICROS</button>
        <button class="sm" id="btnResetVerify">RESET VERIFY</button>
        <button class="sm" id="btnResetPnl">RESET P&amp;L</button>
        <button class="sm ghost" id="btnStrategy">STRATEGY…</button>
      </div>
      <div id="rrline" class="dim" style="margin-top:8px;font-size:11px"></div>
    </div>

    <div class="card">
      <h2>Activity</h2>
      <div id="feed"></div>
    </div>

  </div>

  <div class="col">

    <div class="card">
      <h2>Copy health <span class="hint" id="liveHint"></span></h2>
      <div id="tiles"></div>
      <div id="syncWarn"></div>
    </div>

    <div class="card">
      <h2>Accounts — live from NinjaTrader
        <span class="hint" id="acctHint"></span></h2>
      <div class="tblwrap" id="acctWrap"></div>
    </div>

    <div class="card">
      <h2>Open positions <span class="hint" id="posHint"></span></h2>
      <div class="tblwrap" id="posWrap"></div>
    </div>

  </div>
</div>

<div class="pwrap hide" id="viewPnl">
  <div class="card pnav">
    <button class="sm" id="pmPrev" title="previous month">&lsaquo;</button>
    <div class="pmonth" id="pmTitle">&mdash;</div>
    <button class="sm" id="pmNext" title="next month">&rsaquo;</button>
    <button class="sm ghost" id="pmToday">TODAY</button>
    <button class="sm ghost" id="pmRebuild" title="Rebuild this month's trade rows from NinjaTrader's own log (fills, prices, strategies)">REBUILD</button>
    <div class="phero">
      <div class="k">Month net P&amp;L</div>
      <div class="v" id="pmNet">&mdash;</div>
    </div>
  </div>
  <div class="card pacct hide" id="pAccts"></div>
  <div class="card">
    <h2>Month statistics <span class="hint" id="pmHint"></span></h2>
    <div class="ptiles" id="pmTiles"></div>
  </div>
  <div class="card">
    <h2>Equity curve — cumulative daily P&amp;L
      <span class="hint" id="peqHint"></span></h2>
    <div class="eq" id="pmEq"></div>
  </div>
  <div class="card">
    <h2>Daily P&amp;L — trading days, session-close dated
      <span class="hint" id="pcalHint"></span></h2>
    <div id="pcal"></div>
  </div>
  <div class="card hide" id="pday"></div>
</div>

<div id="veil"><div id="modal"></div></div>
<div id="ptip" class="hide"></div>
<div id="toast"></div>
<canvas id="fxrain"></canvas>
<div id="fxtv"><div class="band top"></div><div class="band bot"></div><div class="line"></div>
  <div class="after"></div><div class="msg">SOCKETTRADER OFFLINE</div></div>

<script>
"use strict";
const TOKEN="__ST_TOKEN__";
const $=id=>document.getElementById(id);
let S=null,L=null,side="long",otype="market",instrument="",modalOpen=false,busy=false;

/* ---- safe DOM (never innerHTML with server data) ---- */
function el(tag,cls,text){const e=document.createElement(tag);
  if(cls)e.className=cls; if(text!=null)e.textContent=String(text); return e}
function clear(n){while(n.firstChild)n.removeChild(n.firstChild)}

/* Panels are rebuilt from scratch rather than diffed, so re-rendering on
   every poll would tear the DOM down twice a second: buttons visibly
   flicker, hover is lost, and an open inline editor disappears mid-use.
   Each panel therefore renders only when its own data actually changed. */
const _sig={};
function changed(key,data){
  const s=JSON.stringify(data);
  if(_sig[key]===s)return false;
  _sig[key]=s; return true}
function invalidate(key){delete _sig[key]}
let sizeEditOpen=false;
function btn(label,cls,fn){const b=el("button",cls,label);b.onclick=fn;return b}
function td(cls,text){return el("td",cls,text)}

function toast(m,kind){const t=$("toast");t.textContent=m;t.className=kind||"";
  t.style.display="block";clearTimeout(t._h);
  t._h=setTimeout(()=>t.style.display="none",5000)}

/* One request at a time — but a second click while one is in flight is
   refused OUT LOUD: silently dropping it read as a dead button. A request
   that takes longer than a beat says so (a flatten confirms against
   NinjaTrader before it answers), and a slow answer shows how long it
   took, so "sluggish" is at least never "silent". */
let busyLabel="";
async function api(path,body,label){
  if(busy){toast("still working on "+(busyLabel||"the previous request")+"…","warn");
    return{ok:false}}
  busy=true;busyLabel=label||path.replace("/api/","").replace(/_/g," ");
  const t0=performance.now();
  const slow=setTimeout(()=>toast(busyLabel+" — working… (confirming with NinjaTrader)","info"),600);
  try{
    const r=await fetch(path,{method:"POST",headers:{
      "Content-Type":"application/json","X-ST-Token":TOKEN},body:JSON.stringify(body||{})});
    const j=await r.json();
    clearTimeout(slow);
    const ms=performance.now()-t0;
    toast(j.message+(ms>1500?"  ("+(ms/1000).toFixed(1)+"s)":""),j.ok?"good":"bad");
    refresh();liveBurst();
    return j;
  }catch(e){clearTimeout(slow);toast("request failed: "+e,"bad");return{ok:false}}
  finally{busy=false;busyLabel=""}
}
async function get(path){
  const r=await fetch(path,{headers:{"X-ST-Token":TOKEN}});
  if(r.status===403){
    // The token is minted per app process, so a tab left open across a
    // restart holds a dead one and every poll 403s forever. Reload once to
    // pick up the new token instead of sitting there looking broken.
    if(!sessionStorage.getItem("st-reloaded")){
      sessionStorage.setItem("st-reloaded","1");
      location.reload();
    }
    throw new Error("stale session — reload the page");
  }
  sessionStorage.removeItem("st-reloaded");
  if(!r.ok)throw new Error(r.status);
  return r.json();
}
function fmt(v,d){return v==null?"—":Number(v).toLocaleString(undefined,
  {minimumFractionDigits:d==null?2:d,maximumFractionDigits:d==null?2:d})}
function signed(v){return v==null?"—":(v>=0?"+":"")+fmt(v)}

/* ================= order ticket ================= */
function setSide(s){side=s;
  $("sideB").classList.toggle("on",s==="long");
  $("sideS").classList.toggle("on",s==="short");
  $("ticket").classList.toggle("buy",s==="long");
  $("ticket").classList.toggle("sell",s==="short");
  $("submit").classList.toggle("buy",s==="long");
  $("submit").classList.toggle("sell",s==="short");
  note()}
function setType(t){otype=t;
  $("typeM").classList.toggle("on",t==="market");
  $("typeL").classList.toggle("on",t==="limit");
  $("tPrice").disabled=(t!=="limit");
  if(t!=="limit")$("tPrice").value="";
  note()}
function qty(){return Math.max(1,Math.min(1000,parseInt($("tQty").value||"1",10)||1))}
function bumpQty(d){$("tQty").value=qty()+d;renderQty();note()}

function pickInstrument(code){
  instrument=code;
  renderPicker();renderAlt();renderSelected();note()}

/* The ticket's chips are rebuilt only when what they show changes — the
   state poll used to tear every one of them down twice a second, which
   reset hover under the cursor and could swallow the click in flight. */
function renderSelected(){
  if(!changed("selected",[instrument,S&&S.favorites]))return;
  const box=$("selected");clear(box);
  if(!instrument){box.appendChild(el("span","none","nothing selected"));return}
  box.appendChild(el("span",null,instrument));
  const fav=(S&&S.favorites||[]).includes(instrument);
  const star=el("span","starbtn"+(fav?" on":""),fav?"★":"☆");
  star.title=fav?"unpin":"pin to favourites";
  star.onclick=()=>{
    const cur=(S&&S.favorites||[]).slice();
    const i=cur.indexOf(instrument);
    if(i<0)cur.unshift(instrument);else cur.splice(i,1);
    api("/api/favorites",{favorites:cur})};
  box.appendChild(star)}

function renderAlt(){
  if(!changed("alt",[instrument,S&&S.catalog]))return;
  const box=$("altMonths");clear(box);
  if(!instrument||!S)return;
  const root=instrument.split(" ")[0];
  for(const p of S.catalog){
    const roots=[p.root].concat(p.micro?[p.micro]:[]);
    if(!roots.includes(root))continue;
    const isMicro=(root===p.micro);
    p.contracts.forEach(c=>{
      const code=isMicro?c.replace(p.root,p.micro):c;
      if(code===instrument)return;
      box.appendChild(mkPick(code,code.split(" ")[1],false))});
    if(p.micro){
      const other=isMicro?p.root:p.micro;
      const code=instrument.replace(root,other);
      box.appendChild(mkPick(code,other,false))}
    break}}

function mkPick(code,label,star){
  const b=el("div","pick"+(star?" star":"")+(code===instrument?" on":""),label||code);
  b.onclick=()=>pickInstrument(code);
  return b}

function renderFavs(){
  if(!changed("favs",[S&&S.favorites,instrument]))return;
  const row=$("favRow");clear(row);
  const favs=(S&&S.favorites)||[];
  favs.forEach(c=>row.appendChild(mkPick(c,"★ "+c,true)))}

function renderPicker(){
  const box=$("instrBox");
  if(document.activeElement&&document.activeElement.closest("#instrBox"))return;
  const q=$("instrSearch").value.trim().toLowerCase();
  if(!changed("picker",[S&&S.catalog,instrument,q]))return;
  clear(box);
  if(!S||!S.catalog)return;
  const groups={};
  S.catalog.forEach(p=>{
    const hay=(p.root+" "+p.name+" "+p.micro+" "+p.group).toLowerCase();
    if(q&&!hay.includes(q))return;
    (groups[p.group]=groups[p.group]||[]).push(p)});
  const names=Object.keys(groups);
  if(!names.length){box.appendChild(el("div","empty","no match"));return}
  names.forEach(g=>{
    box.appendChild(el("div","grp",g));
    const row=el("div","chiplist");
    groups[g].forEach(p=>{
      const front=p.contracts[0];
      row.appendChild(mkPick(front,p.root+" "+front.split(" ")[1],false));
      if(p.micro)row.appendChild(mkPick(front.replace(p.root,p.micro),
        p.micro+" "+front.split(" ")[1],false))});
    box.appendChild(row)})}

function renderQty(){
  if(!changed("qtychips",qty()))return;
  const q=$("qtyChips");clear(q);
  [1,2,3,5,10].forEach(n=>{
    const b=el("div","pick"+(qty()===n?" on":""),String(n));
    b.onclick=()=>{$("tQty").value=n;renderQty();note()};
    q.appendChild(b)})}

function note(){
  const p=otype==="limit"&&$("tPrice").value?(" @ "+$("tPrice").value):"";
  $("submit").textContent=instrument
    ?((side==="long"?"BUY ":"SELL ")+qty()+" "+instrument+p)
    :"SELECT AN INSTRUMENT";
  const n=S?S.accounts.length:0;
  let msg="";
  if(!S)msg="";
  else if(!S.trade_ready)msg="system not ready — check directory, account, strategy";
  else if(S.hard_stopped)msg="session hard-locked";
  else msg="fans out to "+n+" managed account"+(n===1?"":"s")+
    (S.micro_mode?" · micro mode will convert to the micro contract":"");
  $("tNote").textContent=msg;
  $("submit").disabled=!instrument||!S||!S.trade_ready||S.hard_stopped}

function submitOrder(){
  if(!instrument)return toast("pick an instrument first","bad");
  api("/api/trade",{side:side,instrument:instrument,qty:qty(),order_type:otype,
    limit_price:$("tPrice").value,atm:$("tAtm").value})}

/* ================= accounts ================= */
const ROLES=[["L","leader"],["F","follower"],["R","round-robin"],["–","off"]];

/* Sizing label mirrors the profile rule so the grid reads like the editor. */
function sizeLabel(name){
  const p=(S&&S.profiles&&S.profiles[name])||{};
  const r=Object.assign({},(S&&S.rule_defaults)||{},p.default||{});
  if(r.qty_mode==="fixed")return String(parseInt(r.qty_value||1,10));
  if(r.qty_mode==="multiple")return "×"+(+r.qty_value||1);
  return "copy"}

/* A per-account multiplier on the leader's contract count is the standard
   futures copy-trading control, so it is editable inline. */
function sizeCell(a){
  const cell=el("td","num");
  const span=el("span","sizecell",sizeLabel(a.name));
  span.title="click to change this account's contract sizing";
  span.onclick=()=>{
    clear(cell);
    sizeEditOpen=true;   // freeze the table so the poll can't wipe this
    const box=el("div","chiplist");
    const close=()=>{sizeEditOpen=false;invalidate("accounts");renderAccounts()};
    const opt=(label,mode,value)=>{
      const b=el("div","pick",label);
      b.onclick=()=>{sizeEditOpen=false;
        api("/api/sizing",{account:a.name,mode:mode,value:value})};
      box.appendChild(b)};
    opt("copy","copy",0);
    [0.5,1,2,3].forEach(m=>opt("×"+m,"multiple",m));
    [1,2,3,5].forEach(n=>opt(String(n),"fixed",n));
    const x=el("div","pick","✕");x.onclick=close;
    box.appendChild(x);
    cell.appendChild(box)};
  cell.appendChild(span);
  return cell}

const SYNC_LED={"in-sync":"g","out-of-sync":"y","leader":"g","rotation":"d","":"d"};

function renderTiles(){
  if(!changed("tiles",L&&L.totals))return;
  const box=$("tiles");clear(box);
  const w=$("syncWarn");clear(w);
  if(!L||!L.totals)return;
  const T=L.totals;
  const tile=(k,v,cls)=>{const d=el("div","tile"+(cls?" "+cls:""));
    d.appendChild(el("div","k",k));d.appendChild(el("div","v",v));box.appendChild(d)};

  // Hedge first: prop firms liquidate for opposite positions across
  // accounts, so it outranks every other number on the panel.
  const hedges=T.hedges||[];
  if(hedges.length)tile("HEDGE",hedges.length,"bad");
  const syncOk=T.followers===0||T.in_sync===T.followers;
  tile("In sync",T.followers?(T.in_sync+" / "+T.followers):"n/a",
    syncOk?"good":"bad");
  tile("Accounts",T.accounts);
  tile("Realized",signed(T.realized),T.realized>=0?"good":"bad");
  tile("Session P&L",signed(T.session_pnl),T.session_pnl>=0?"good":"bad");
  tile("Contracts",T.contracts||"flat");
  tile("Working",T.working||"—");

  hedges.forEach(h=>{
    const b=el("div","banner");
    b.appendChild(el("b","","⚠ OPPOSITE POSITIONS — "+h.root+": "));
    b.appendChild(el("span",null,
      "long on "+(h.long.join(", ")||"—")+" · short on "+(h.short.join(", ")||"—")+
      ". Prop firms treat offsetting positions across accounts as hedging and "+
      "may liquidate for it — micro and full-size count as the same underlying."));
    w.appendChild(b)});
  if(T.out_of_sync&&T.out_of_sync.length){
    const b=el("div","banner");
    b.appendChild(el("b","","OUT OF SYNC: "));
    b.appendChild(el("span",null,T.out_of_sync.join(", ")+
      " — position does not match the leader. A copy leg was rejected or an exit did not land."));
    w.appendChild(b)}
  if(T.locked&&T.locked.length){
    const b=el("div","banner");
    b.appendChild(el("b","","LOCKED: "));
    b.appendChild(el("span",null,T.locked.join(", ")+" — session stop or target hit."));
    w.appendChild(b)}}

/* Numbers change on every fill; the buttons in the row must not. The
   table is rebuilt only when its SHAPE changes — which accounts, their
   roles, which markets each holds and on which side, sync state — and
   cash, P&L, working-order counts and position sizes are written into
   the existing cells, so a Flat or role button never disappears under
   the cursor mid-click. */
const acctCells={};
/* NinjaTrader reports every account its connections have ever listed —
   closed evaluations and accounts on connections that are not up — so an
   unmanaged account is folded away when NinjaTrader says it is not
   connected, or when the operator hid it. A managed account is always
   shown: it is being traded, so a disconnected one is news, not clutter. */
let showHiddenAccts=false;
try{showHiddenAccts=sessionStorage.getItem("st-show-hidden")==="1"}catch(e){}
/* An unmanaged account with no cash, no position and no working order is
   an empty shell — a closed evaluation NinjaTrader still lists — whatever
   its connection status says (an AddOn build without the status field
   reports none). It folds along with the hidden and disconnected ones. */
function acctEmpty(a){return !(a.positions&&a.positions.length)&&!a.working&&
  (a.cash==null||Math.abs(a.cash)<0.005)&&(a.realized==null||Math.abs(a.realized)<0.005)}
function acctFolded(a){return !a.managed&&(a.hidden||(a.status&&a.status!=="Connected")||acctEmpty(a))}
function liveAcct(name){return (L&&L.accounts||[]).find(x=>x.name===name)}
function acctStructure(){
  return [L&&L.ok,S&&S.profiles,showHiddenAccts,(L&&L.accounts||[]).map(a=>[a.name,a.role,a.managed,
    a.stop,a.profile,a.sync,a.sync_detail,a.status,a.hidden,acctEmpty(a),
    a.positions.map(p=>p.instrument+(p.qty>0?"+":"-"))])]}
function posText(p){return (p.qty>0?"+":"")+p.qty+" "+p.instrument+
  (p.avg_price?" @"+fmt(p.avg_price):"")}
function numCls(v){return "num "+(v==null?"dim":v>=0?"pos":"neg")}
/* Write only what differs: assigning an unchanged textContent still
   replaces the text node, which is a DOM mutation per cell per poll. */
function setText(n,v,cls){if(n.textContent!==v)n.textContent=v;
  if(cls!=null&&n.className!==cls)n.className=cls}
function updateAccountNumbers(){
  (L&&L.accounts||[]).forEach(a=>{const c=acctCells[a.name];if(!c)return;
    setText(c.cash,fmt(a.cash));
    setText(c.realized,signed(a.realized),numCls(a.realized));
    setText(c.session,signed(a.session_pnl),numCls(a.session_pnl));
    setText(c.work,String(a.working||"—"),"num"+(a.working?"":" dim"));
    a.positions.forEach((p,i)=>{if(c.pos[i])setText(c.pos[i],posText(p))})})}
function renderAccounts(){
  if(sizeEditOpen)return;                 // never yank an open inline editor
  if(!changed("accounts",acctStructure())){updateAccountNumbers();return}
  for(const k in acctCells)delete acctCells[k];
  const w=$("acctWrap");clear(w);
  if(!L){w.appendChild(el("div","empty","connecting to NinjaTrader…"));return}
  if(!L.ok){w.appendChild(el("div","empty",
    "NinjaTrader ATI not reachable — check NT is running and the ATI port"));return}
  if(!L.accounts.length){w.appendChild(el("div","empty","no accounts reported"));return}
  const folded=L.accounts.filter(acctFolded),shown=showHiddenAccts?L.accounts:L.accounts.filter(a=>!acctFolded(a));
  $("acctHint").textContent=shown.length+" account"+(shown.length===1?"":"s")+
    (folded.length?" · "+folded.length+" hidden":"");

  const t=el("table"),h=el("thead"),hr=el("tr");
  [["Account",""],["Role",""],["Size","num"],["Sync",""],["Cash","num"],
   ["Realized","num"],["Session","num"],["Position",""],["Work","num"],["",""]]
    .forEach(([x,c])=>hr.appendChild(el("th",c,x)));
  h.appendChild(hr);t.appendChild(h);
  const tb=el("tbody");
  shown.forEach(a=>{
    const tr=el("tr",a.managed?"":"unmanaged");
    const nameTd=td(null,a.name);
    nameTd.style.cursor="pointer";
    nameTd.title="edit limits and profile";
    /* Look the account up afresh at click time: this row is rebuilt only
       when acctStructure() changes, and limits are not part of that — so
       the `a` captured here still carried the limits from the last rebuild
       and the modal reopened on "0 / 0" after a SAVE LIMITS had saved. */
    nameTd.onclick=()=>accountModal(liveAcct(a.name)||a);
    tr.appendChild(nameTd);

    const rt=el("td");const rs=el("div","roleset");
    ROLES.forEach(([lbl,role])=>{
      const cur=(a.role||"off")===role;
      const b=btn(lbl,cur?"on tiny":"tiny ghost",()=>api("/api/role",
        {account:a.name,role:role}));
      b.title=role;rs.appendChild(b)});
    rt.appendChild(rs);tr.appendChild(rt);

    tr.appendChild(a.managed?sizeCell(a):td("dim","—"));

    const sy=el("td");
    if(a.sync){
      sy.appendChild(el("span","led "+(SYNC_LED[a.sync]||"d")));
      sy.appendChild(el("span",a.sync==="out-of-sync"?"":"dim",
        a.sync==="out-of-sync"?"OUT OF SYNC":a.sync));
      if(a.sync_detail)sy.title=a.sync_detail}
    tr.appendChild(sy);

    const cells={pos:[]};acctCells[a.name]=cells;
    tr.appendChild(cells.cash=td("num",fmt(a.cash)));
    tr.appendChild(cells.realized=td(numCls(a.realized),signed(a.realized)));
    tr.appendChild(cells.session=td(numCls(a.session_pnl),signed(a.session_pnl)));

    const pt=el("td");
    if(a.positions.length){
      a.positions.forEach(p=>{
        const d=el("div",p.qty>0?"pos":"neg",posText(p));
        cells.pos.push(d);pt.appendChild(d)})}
    else pt.appendChild(el("span","dim","flat"));
    tr.appendChild(pt);

    tr.appendChild(cells.work=td("num"+(a.working?"":" dim"),a.working||"—"));

    const at=el("td");at.style.textAlign="right";
    if(a.stop)at.appendChild(el("span","tag bad",a.stop.toUpperCase()));
    if(a.status&&a.status!=="Connected")at.appendChild(el("span","tag bad",a.status.toUpperCase()));
    if(!a.managed){
      const hb=btn(a.hidden?"Unhide":"Hide","tiny ghost",()=>api("/api/hide_account",
        {account:a.name,hidden:!a.hidden}));
      hb.title=a.hidden?"show this account in the grid again":"fold this account away (display only)";
      at.appendChild(hb)}
    at.appendChild(btn("Flat","tiny danger",()=>{
      if(confirm("Flatten "+a.name+"?"))api("/api/flatten_account",{account:a.name})}));
    tr.appendChild(at);
    tb.appendChild(tr)});
  t.appendChild(tb);w.appendChild(t);
  if(folded.length){
    const fr=el("div","btnrow");fr.style.marginTop="6px";
    fr.appendChild(btn((showHiddenAccts?"hide ":"show ")+folded.length+" hidden / empty / disconnected account"+
      (folded.length===1?"":"s"),"tiny ghost",()=>{showHiddenAccts=!showHiddenAccts;
        try{sessionStorage.setItem("st-show-hidden",showHiddenAccts?"1":"0")}catch(e){}
        renderAccounts();renderPositions()}));
    w.appendChild(fr)}}

/* Same split as the account grid: the Rev/Close buttons survive a size
   or average-price change; only a new or closed position rebuilds. */
const posCells=[];
function renderPositions(){
  /* A position on a folded account (hidden, or not connected per
     NinjaTrader) folds with it — the "show hidden" toggle brings both back. */
  const foldedNames=new Set(((L&&L.accounts)||[]).filter(acctFolded).map(a=>a.name));
  const all=(L&&L.positions)||[];
  const list=showHiddenAccts?all:all.filter(p=>!foldedNames.has(p.account));
  const foldedN=all.length-list.length;
  if(!changed("positions",[L&&L.ok,showHiddenAccts,list.map(p=>p.account+"|"+p.instrument+"|"+(p.qty>0?"L":"S"))])){
    list.forEach((p,i)=>{const c=posCells[i];if(!c)return;
      setText(c.qty,String(Math.abs(p.qty)));
      setText(c.avg,p.avg_price?fmt(p.avg_price):"—")});
    return}
  posCells.length=0;
  const w=$("posWrap");clear(w);
  $("posHint").textContent=(list.length?(list.length+" open"):"")+
    (foldedN?(list.length?" · ":"")+foldedN+" on hidden accounts":"");
  if(!list.length){w.appendChild(el("div","empty",
    foldedN?"flat on every shown account":"flat across all accounts"));return}
  const t=el("table"),h=el("thead"),hr=el("tr");
  [["Account",""],["Instrument",""],["Side",""],["Qty","num"],["Avg","num"],["",""]]
    .forEach(([x,c])=>hr.appendChild(el("th",c,x)));
  h.appendChild(hr);t.appendChild(h);
  const tb=el("tbody");
  list.forEach(p=>{
    const tr=el("tr"),c={};posCells.push(c);
    tr.appendChild(td(null,p.account));
    tr.appendChild(td(null,p.instrument));
    tr.appendChild(td(p.qty>0?"pos":"neg",p.qty>0?"LONG":"SHORT"));
    tr.appendChild(c.qty=td("num",Math.abs(p.qty)));
    tr.appendChild(c.avg=td("num",p.avg_price?fmt(p.avg_price):"—"));
    const act=el("td");act.style.textAlign="right";
    const grp=el("div","btnrow");grp.style.justifyContent="flex-end";
    grp.appendChild(btn("Rev","tiny",()=>{
      if(confirm("Reverse "+p.instrument+" on "+p.account+
        "?\n\nCloses "+(p.qty>0?"long":"short")+" "+Math.abs(p.qty)+
        " and opens the same size the other way."))
        api("/api/reverse_position",{account:p.account,instrument:p.instrument})}));
    grp.appendChild(btn("Close","tiny danger",()=>{
      if(confirm("Close "+p.instrument+" on "+p.account+"?"))
        api("/api/close_position",{account:p.account,instrument:p.instrument})}));
    act.appendChild(grp);
    tr.appendChild(act);tb.appendChild(tr)});
  t.appendChild(tb);w.appendChild(t)}

/* ================= modals ================= */
function openModal(title,sub,build){
  modalOpen=true;const m=$("modal");clear(m);
  m.appendChild(el("h3",null,title));
  if(sub)m.appendChild(el("div","sub",sub));
  build(m);
  const f=el("div","btnrow");f.style.marginTop="14px";
  f.appendChild(btn("CLOSE","ghost sm",closeModal));
  m.appendChild(f);
  $("veil").classList.add("show")}
function closeModal(){modalOpen=false;$("veil").classList.remove("show")}
$("veil").onclick=e=>{if(e.target===$("veil"))closeModal()};

function pickGroup(parent,options,current,onpick){
  const wrap=el("div","chiplist");const state={value:current};
  options.forEach(o=>{
    const b=el("div","pick"+(o.value===current?" on":""),o.label);
    b.onclick=()=>{state.value=o.value;
      [...wrap.children].forEach(c=>c.classList.remove("on"));
      b.classList.add("on");if(onpick)onpick(o.value)};
    wrap.appendChild(b)});
  parent.appendChild(wrap);return state}

function numField(parent,text,value){
  parent.appendChild(el("label",null,text));
  const i=el("input");i.type="number";i.value=value;parent.appendChild(i);return i}

/* Number input where an empty box means "inherit" (key absent from the
   scoped rule) rather than zero. */
function optNumField(parent,text,value){
  parent.appendChild(el("label",null,text));
  const i=el("input");i.type="number";i.placeholder="inherit";
  if(value!=null)i.value=value;parent.appendChild(i);return i}

/* Shared warning under a Direction picker, shown while INVERT is chosen. */
function invertWarn(parent){
  const w=el("div","sub");w.style.color="var(--yellow)";w.style.display="none";
  w.textContent="⚠ INVERT fades the signal: BUY↔SELL flipped, limit/stop entries "+
    "skipped, publisher CHANGE orders dropped — this side's own ATM manages its "+
    "stops. Inverting some accounts or strategies while others trade them straight "+
    "makes the fan-out hedge itself: fine when fading on your own broker account, "+
    "an account-closure event on a prop firm (the hedge guard will warn).";
  parent.appendChild(w);return w}

function fold(parent,open){
  const w=el("div","fold"),hd=el("div","foldhead"),bd=el("div","foldbody");
  const arr=el("span","arr",open?"▾":"▸"),ttl=el("span"),sum=el("span","fsum");
  hd.appendChild(arr);hd.appendChild(ttl);hd.appendChild(sum);
  if(!open)bd.style.display="none";
  hd.onclick=()=>{const vis=bd.style.display!=="none";
    bd.style.display=vis?"none":"";arr.textContent=vis?"▸":"▾"};
  w.appendChild(hd);w.appendChild(bd);parent.appendChild(w);
  return {body:bd,title:ttl,sum:sum}}

/* Mirror of Python atm_base_key: link a wire strategy name to its ATM
   template by stripping a '<known root>-' prefix and normalizing away
   case and separators, so 'GC-MacroZoneB' ≡ 'macro_zone_b'. */
function stratBase(n){
  n=(""+n).trim();const i=n.indexOf("-");
  if(i>0&&n.slice(i+1).trim()){const roots=new Set();
    (S.catalog||[]).forEach(p=>{roots.add(p.root);if(p.micro)roots.add(p.micro)});
    Object.entries(S.micro_map||{}).forEach(([k,v])=>{roots.add(k);if(v)roots.add(v)});
    if(roots.has(n.slice(0,i).trim().toUpperCase()))n=n.slice(i+1)}
  return n.toLowerCase().replace(/[^a-z0-9]/g,"")}
/* Mirror of Python strategy_names_match: same full name, or the same
   base when at most ONE side carries an instrument prefix — 'GC-MacroZoneB'
   covers 'macro_zone_b', but 'ES-ChopFade' is not 'NQ-ChopFade'. */
function stratFull(n){return (""+n).toLowerCase().replace(/[^a-z0-9]/g,"")}
function stratPrefixed(n){return stratFull(n)!==stratBase(n)}
function stratMatch(k,n){
  if((""+k).toLowerCase()===(""+n).toLowerCase())return true;
  if(stratPrefixed(k)&&stratPrefixed(n)&&stratFull(k)!==stratFull(n))return false;
  const b=stratBase(k);return !!b&&b===stratBase(n)}
function stratLabel(k){
  const c=(S.strategy_choices||[]).find(c=>c.kind==="atm"&&stratMatch(c.name,k));
  return c?c.name:k}

function accountModal(a){
  const prof=(S.profiles&&S.profiles[a.name])||{};
  const rule=Object.assign({},S.rule_defaults,prof.default||{});
  const lim=a.limits||{};
  openModal(a.name,"Risk limits and trade profile.",m=>{
    const L1=el("div","fieldset");
    const tv=numField(L1,"Session target ($)",lim.target||0);
    const tm=pickGroup(L1,[{label:"OFF",value:"off"},{label:"SOFT",value:"soft"},
      {label:"HARD",value:"hard"}],lim.target_mode||"off");
    const sv=numField(L1,"Session stop ($)",lim.stop||0);
    const sm=pickGroup(L1,[{label:"OFF",value:"off"},{label:"SOFT",value:"soft"},
      {label:"HARD",value:"hard"}],lim.stop_mode||"off");
    L1.appendChild(btn("SAVE LIMITS","wide sm",()=>api("/api/limits",
      {account:a.name,target:tv.value,target_mode:tm.value,
       stop:sv.value,stop_mode:sm.value})));
    m.appendChild(L1);

    const P=el("div","fieldset");
    P.appendChild(el("label",null,"Symbols this account trades (none = all)"));
    const allowed=(prof.symbols_allowed||[]).slice();
    const sw=el("div","chiplist");
    (S.catalog||[]).forEach(p=>{
      const b=el("div","pick"+(allowed.includes(p.root)?" on":""),p.root);
      b.onclick=()=>{const i=allowed.indexOf(p.root);
        if(i<0)allowed.push(p.root);else allowed.splice(i,1);
        b.classList.toggle("on")};
      sw.appendChild(b)});
    P.appendChild(sw);

    P.appendChild(el("label",null,"Entries"));
    const en=pickGroup(P,[{label:"ON",value:true},{label:"OFF — exits only",value:false}],
      rule.enabled!==false,()=>{if(typeof drawRules==="function")drawRules()});
    P.appendChild(el("label",null,"Contract size"));
    const sz=pickGroup(P,[{label:"INHERIT",value:"inherit"},{label:"MICROS",value:"micros"},
      {label:"FULL",value:"full"}],rule.size||"inherit");
    P.appendChild(el("label",null,"Contracts"));
    const qm=pickGroup(P,[{label:"COPY",value:"copy"},{label:"FIXED",value:"fixed"},
      {label:"MULTIPLE",value:"multiple"}],rule.qty_mode||"copy");
    const qv=numField(P,"Value (count, or multiplier)",rule.qty_value!=null?rule.qty_value:1);
    const cap=numField(P,"Max contracts per entry (0 = none)",rule.max_contracts||0);
    P.appendChild(el("label",null,"Direction"));
    const dir=pickGroup(P,[{label:"NORMAL",value:"normal"},{label:"INVERT",value:"invert"}],
      rule.direction||"normal",v=>{dwarn.style.display=v==="invert"?"":"none"});
    const dwarn=invertWarn(P);
    if((rule.direction||"normal")==="invert")dwarn.style.display="";
    const dl=numField(P,"Entry delay ms",rule.delay_ms||0);
    const stg=numField(P,"Stagger tranches (1 = off)",rule.stagger_entries||1);
    P.appendChild(el("label",null,"ATM override (blank = session)"));
    const at=el("select");at.appendChild(el("option","",""));
    (S.atm_available||[]).forEach(n=>{const o=el("option",null,n);o.value=n;at.appendChild(o)});
    at.value=rule.atm||"";P.appendChild(at);
    if(rule.ai)P.appendChild(el("div","sub","AI gate: "+rule.ai.provider+
      " — configure from the terminal"));
    P.appendChild(el("label",null,"Reset verify (opposite-direction reset)"));
    const rv=pickGroup(P,[{label:"GLOBAL",value:"inherit"},{label:"ON",value:"on"},
      {label:"OFF",value:"off"}],rule.reset_verify||"inherit");

    /* ---- Scoped rules: per-symbol / per-strategy exceptions. Mirrors the
       terminal's S → 8 → account → R editor; each rule carries only the
       keys it overrides, everything else inherits from the default above.
       _ai_idx marks which served rule an edited rule descends from so the
       server can carry terminal-configured AI gates across reorders. ---- */
    const rf=fold(P,false);
    rf.title.textContent="Scoped rules";
    const rules=JSON.parse(JSON.stringify(prof.rules||[]));
    rules.forEach((r,i)=>r._ai_idx=i);
    const RB=rf.body;
    RB.appendChild(el("div","sub",
      "Exceptions to the profile above for specific symbols and/or publisher "+
      "strategies — the FIRST matching rule wins, so order matters. INHERIT "+
      "fields fall back to the account default. Exits are never blocked."));
    const rrows=el("div");RB.appendChild(rrows);
    const lower=s=>(""+s).toLowerCase();
    function rsum(){rf.sum.textContent=rules.length
      ?rules.length+" rule"+(rules.length>1?"s":"")+" — first match wins":"none"}
    /* A rule with neither symbols nor strategies has no scope: it is not
       "any symbol · any strategy", it is a second default that shadows every
       rule after it — the server refuses to save one. Say so in its title. */
    const hasScope=r=>!!((r.symbols&&r.symbols.length)||(r.strategies&&r.strategies.length));
    function ruleScope(r){
      if(!hasScope(r))return "\u26a0 NO SCOPE \u2014 pick symbols or strategies";
      return ((r.symbols||[]).join(", ")||"any symbol")+" · "+
             ((r.strategies||[]).join(", ")||"any strategy")}
    /* Entries INHERIT on an ENTRIES-OFF profile = the rule never enters
       (it still shapes exits). Said everywhere the rule is shown, because a
       strategy listed in such a rule looks enabled and is not. */
    const neverEnters=r=>!("enabled"in r)&&en.value===false;
    function ruleBits(r){
      const b=[];
      if(!hasScope(r))b.push("\u26a0 NO SCOPE \u2014 will not save");
      if(neverEnters(r))b.push("\u26a0 NEVER ENTERS (inherits entries OFF)");
      if(r.enabled===false)b.push("entries OFF");
      if(r.enabled===true)b.push("entries on");
      if(r.direction)b.push(r.direction==="invert"?"INVERT":"normal");
      if(r.size)b.push(r.size==="inherit"?"size global":r.size);
      if(r.qty_mode==="copy")b.push("qty copy");
      if(r.qty_mode==="fixed")b.push("qty "+(r.qty_value!=null?r.qty_value:1));
      if(r.qty_mode==="multiple")b.push("qty ×"+(r.qty_value!=null?r.qty_value:1));
      if("max_contracts"in r)b.push("cap "+r.max_contracts);
      if("delay_ms"in r)b.push("delay "+r.delay_ms+"ms");
      if("stagger_entries"in r)b.push("stagger "+r.stagger_entries);
      if(r.atm!=null)b.push("ATM "+(r.atm||"session"));
      if(r.reset_verify)b.push("reset verify "+r.reset_verify);
      if(r.ai)b.push("AI:"+(r.ai.provider||"on"));
      return b.join(" · ")||"no overrides yet"}
    function drawRules(openIdx){
      rrows.textContent="";rsum();
      if(!rules.length)rrows.appendChild(el("div","sub",
        "No scoped rules — the profile above covers every signal."));
      rules.forEach((r,idx)=>{
        const fr=fold(rrows,idx===openIdx);
        const refresh=()=>{fr.title.textContent=(idx+1)+". "+ruleScope(r);
          fr.sum.textContent=ruleBits(r)};
        refresh();
        const B=fr.body;
        const set=(key,val,unset)=>{if(unset)delete r[key];else r[key]=val;refresh()};
        const numSet=(input,key,parse)=>{input.oninput=()=>{
          const v=parse(input.value);
          set(key,v,input.value.trim()===""||isNaN(v))}};

        B.appendChild(el("label",null,
          "Symbols it applies to (none = any — micro twins included, NQ covers MNQ)"));
        const sw2=el("div","chiplist");
        const roots=[...new Set([...(S.catalog||[]).map(p=>p.root),...(r.symbols||[])])];
        roots.forEach(root=>{
          const b=el("div","pick"+((r.symbols||[]).includes(root)?" on":""),root);
          b.onclick=()=>{const cur=r.symbols||[];const i=cur.indexOf(root);
            if(i<0)cur.push(root);else cur.splice(i,1);
            if(cur.length)r.symbols=cur;else delete r.symbols;
            b.classList.toggle("on");refresh()};
          sw2.appendChild(b)});
        B.appendChild(sw2);

        B.appendChild(el("label",null,
          "Publisher strategies it applies to (none = any) — matched by the exact name the wire sends"));
        const gw=el("div","chiplist");
        const names=[];
        [...(r.strategies||[]),...(S.strategies_seen||[])].forEach(n=>{
          if(!names.some(x=>lower(x)===lower(n)))names.push(n)});
        if(!names.length)B.appendChild(el("div","sub",
          "No strategies seen from the publisher yet — type one below."));
        names.forEach(name=>{
          const on=(r.strategies||[]).some(x=>lower(x)===lower(name));
          const b=el("div","pick"+(on?" on":""),name);
          b.onclick=()=>{const cur=r.strategies||[];
            const i=cur.findIndex(x=>lower(x)===lower(name));
            if(i<0)cur.push(name);else cur.splice(i,1);
            if(cur.length)r.strategies=cur;else delete r.strategies;
            b.classList.toggle("on");refresh()};
          gw.appendChild(b)});
        B.appendChild(gw);
        const srow=el("div","btnrow");srow.style.marginTop="6px";
        const si=el("input");si.placeholder="or type a strategy name";
        si.style.maxWidth="180px";srow.appendChild(si);
        srow.appendChild(btn("ADD","sm",()=>{
          const n=si.value.trim().replace(/;/g,"");if(!n)return;
          const cur=r.strategies||[];
          if(!cur.some(x=>lower(x)===lower(n)))cur.push(n);
          r.strategies=cur;drawRules(idx)}));
        B.appendChild(srow);

        B.appendChild(el("label",null,"Entries"));
        const enNote=el("div","sub");
        const enRefresh=()=>{enNote.textContent=neverEnters(r)
          ?"\u26a0 INHERIT resolves to OFF here (the profile above is ENTRIES OFF) — "+
           "this rule will never place an entry. Pick ON if these strategies should trade."
          :"";enNote.style.display=neverEnters(r)?"":"none"};
        pickGroup(B,[{label:"INHERIT",value:"i"},{label:"ON",value:true},
          {label:"OFF — exits only",value:false}],
          "enabled"in r?r.enabled:"i",v=>{set("enabled",v,v==="i");enRefresh()});
        B.appendChild(enNote);enRefresh();
        B.appendChild(el("label",null,"Contract size (GLOBAL = session micro toggle)"));
        pickGroup(B,[{label:"INHERIT",value:"i"},{label:"MICROS",value:"micros"},
          {label:"FULL",value:"full"},{label:"GLOBAL",value:"inherit"}],
          "size"in r?r.size:"i",v=>set("size",v,v==="i"));
        B.appendChild(el("label",null,"Contracts"));
        pickGroup(B,[{label:"INHERIT",value:"i"},{label:"COPY",value:"copy"},
          {label:"FIXED",value:"fixed"},{label:"MULTIPLE",value:"multiple"}],
          "qty_mode"in r?r.qty_mode:"i",v=>set("qty_mode",v,v==="i"));
        numSet(optNumField(B,"Value (count, or multiplier)",
          "qty_value"in r?r.qty_value:null),"qty_value",parseFloat);
        numSet(optNumField(B,"Max contracts per entry (0 = none)",
          "max_contracts"in r?r.max_contracts:null),"max_contracts",
          v=>parseInt(v,10));
        B.appendChild(el("label",null,"Direction"));
        let rw;
        pickGroup(B,[{label:"INHERIT",value:"i"},{label:"NORMAL",value:"normal"},
          {label:"INVERT",value:"invert"}],
          "direction"in r?r.direction:"i",
          v=>{set("direction",v,v==="i");rw.style.display=v==="invert"?"":"none"});
        rw=invertWarn(B);
        if(r.direction==="invert")rw.style.display="";
        numSet(optNumField(B,"Entry delay ms","delay_ms"in r?r.delay_ms:null),
          "delay_ms",v=>parseInt(v,10));
        numSet(optNumField(B,"Stagger tranches (1 = off)",
          "stagger_entries"in r?r.stagger_entries:null),
          "stagger_entries",v=>parseInt(v,10));
        B.appendChild(el("label",null,"ATM override"));
        const at2=el("select");
        const oi=el("option",null,"inherit");oi.value="__inh";at2.appendChild(oi);
        if(r.atm===""){const o=el("option",null,"session default");o.value="";
          at2.appendChild(o)}
        (S.atm_available||[]).forEach(n=>{const o=el("option",null,n);o.value=n;
          at2.appendChild(o)});
        if(r.atm&&!(S.atm_available||[]).includes(r.atm)){
          const o=el("option",null,r.atm+" (missing)");o.value=r.atm;
          at2.appendChild(o)}
        at2.value="atm"in r?r.atm:"__inh";
        at2.onchange=()=>set("atm",at2.value,at2.value==="__inh");
        B.appendChild(at2);
        B.appendChild(el("label",null,"Reset verify"));
        pickGroup(B,[{label:"INHERIT",value:"i"},{label:"ON",value:"on"},
          {label:"OFF",value:"off"}],
          "reset_verify"in r?r.reset_verify:"i",
          v=>set("reset_verify",v,v==="i"));
        if(r.ai)B.appendChild(el("div","sub","AI gate: "+(r.ai.provider||"configured")+
          " — configure from the terminal; deleting this rule discards it"));

        const xr=el("div","btnrow");xr.style.marginTop="8px";
        xr.appendChild(btn("▲ EARLIER","sm",()=>{if(idx>0){
          rules.splice(idx-1,0,rules.splice(idx,1)[0]);drawRules(idx-1)}}));
        xr.appendChild(btn("▼ LATER","sm",()=>{if(idx<rules.length-1){
          rules.splice(idx+1,0,rules.splice(idx,1)[0]);drawRules(idx+1)}}));
        xr.appendChild(btn("DELETE RULE","sm danger",()=>{
          rules.splice(idx,1);drawRules()}));
        B.appendChild(xr)})}
    const arow=el("div","btnrow");arow.style.marginTop="8px";
    /* _ai_idx:-1 = "new rule": keeps the payload marker-aware so the server
       never falls back to positional AI-gate matching for this account. */
    arow.appendChild(btn("ADD RULE","sm",()=>{rules.push({_ai_idx:-1});
      drawRules(rules.length-1)}));
    RB.appendChild(arow);
    drawRules();

    P.appendChild(el("label",null,"Prop firm account (one trade at a time · flat by close)"));
    const pr=pickGroup(P,[{label:"OFF",value:false},{label:"PROP",value:true}],!!prof.prop);
    P.appendChild(el("label",null,"Prop firm (apex, topstep, mffu, tpt, tradeify, …) — sets safe close times"));
    const pfirm=el("input");pfirm.value=prof.prop_firm||"";P.appendChild(pfirm);
    P.appendChild(el("label",null,"Flat-by-close ET HH:MM (blank = firm preset)"));
    const pflat=el("input");pflat.value=prof.prop_flat_et||"";P.appendChild(pflat);
    P.appendChild(el("label",null,"Entry cutoff ET HH:MM (blank = firm preset)"));
    const pcut=el("input");pcut.value=prof.prop_cutoff_et||"";P.appendChild(pcut);

    P.appendChild(btn("SAVE PROFILE","wide on",()=>{
      /* Refuse a rule with no scope: it would apply to EVERY signal, and on
         an ENTRIES-OFF profile with Entries ON it turns the account back
         into "take everything" (1632306, 2026-11-03). A rule with no
         settings at all is simply dropped below; one with settings but no
         scope is a mistake the operator has to see. */
      const noScope=rules.map((r,i)=>({r,i})).filter(x=>!hasScope(x.r)&&
        Object.keys(x.r).some(k=>k!=="_ai_idx"&&k!=="ai"));
      if(noScope.length){
        alert("Not saved \u2014 rule "+noScope.map(x=>x.i+1).join(", ")+" has no symbols and no "+
          "strategies, so it would apply to every signal.\n\nPick a strategy or symbol for it, "+
          "or delete it (the DEFAULT rule above already covers every signal).");
        return}
      const inert=rules.filter(r=>neverEnters(r)&&(r.strategies||r.symbols));
      if(inert.length&&!confirm(inert.length+" scoped rule"+(inert.length>1?"s":"")+
         " will NEVER enter (Entries INHERIT on an ENTRIES-OFF profile): "+
         inert.map(ruleScope).join("; ")+"\n\nSave anyway?"))return;
      const profiles=JSON.parse(JSON.stringify(S.profiles||{}));
      const e=profiles[a.name]||{};const d=e.default||{};
      d.enabled=en.value;d.size=sz.value;d.qty_mode=qm.value;
      d.qty_value=parseFloat(qv.value||"1");d.max_contracts=parseInt(cap.value||"0",10);
      d.direction=dir.value;d.delay_ms=parseInt(dl.value||"0",10);
      d.stagger_entries=parseInt(stg.value||"1",10);
      d.reset_verify=rv.value;
      if(at.value)d.atm=at.value;else delete d.atm;
      e.default=d;
      if(allowed.length)e.symbols_allowed=allowed;else delete e.symbols_allowed;
      /* Drop rules with no real content (scope or override) — the server
         drops the same ones, which keeps the _ai_idx lists aligned. The
         masked `ai` marker is display-only and never counts as content. */
      const keepRules=rules.filter(r=>
        Object.keys(r).some(k=>k!=="_ai_idx"&&k!=="ai"));
      if(keepRules.length)e.rules=keepRules;else delete e.rules;
      if(pr.value){e.prop=true;
        if(pfirm.value.trim())e.prop_firm=pfirm.value.trim();else delete e.prop_firm;
        if(pflat.value.trim())e.prop_flat_et=pflat.value.trim();else delete e.prop_flat_et;
        if(pcut.value.trim())e.prop_cutoff_et=pcut.value.trim();else delete e.prop_cutoff_et}
      else{delete e.prop;delete e.prop_firm;delete e.prop_flat_et;delete e.prop_cutoff_et}
      profiles[a.name]=e;
      /* only: the server touches this account alone — a stale or empty
         S.profiles on this page can never wipe the others. */
      api("/api/profiles",{profiles:profiles,only:a.name}).then(closeModal)}));
    P.appendChild(btn("RESET PROFILE","wide sm danger",()=>{
      const profiles=JSON.parse(JSON.stringify(S.profiles||{}));
      delete profiles[a.name];
      api("/api/profiles",{profiles:profiles,only:a.name}).then(closeModal)}));

    /* ---- Export / import: a setup proven on one account moves to another
       — or to another machine — as a JSON file, or straight from another
       account. S.profiles is masked (no gate endpoints reach the page), so
       a file exported here carries no AI gates and the server drops any
       gate in an uploaded one; an account-to-account copy happens server
       side and keeps the source's gate. Both replace the target whole, so
       the modal (built from the old profile) closes on success. ---- */
    const X=fold(P,false);
    X.title.textContent="Export / import";
    X.sum.textContent="move this setup to a file or another account";
    const XB=X.body;
    const hasProf=Object.keys(prof).length>0;
    const hasAi=o=>!!o&&typeof o==="object"&&(Array.isArray(o)?o.some(hasAi)
      :Object.keys(o).some(k=>k==="ai"?!!o[k]:hasAi(o[k])));
    const fname="SocketTrader-profile-"+a.name.replace(/[^A-Za-z0-9._-]+/g,"_")+".json";
    XB.appendChild(el("div","sub",
      "EXPORT writes this profile as a JSON file; IMPORT replaces it with one "+
      "exported earlier — from any account, on any machine. Risk limits stay put."));
    const xrow=el("div","btnrow");
    xrow.appendChild(btn("EXPORT FILE","sm",async()=>{
      if(!hasProf){toast(a.name+" has no profile to export","warn");return}
      try{
        const doc=await get("/api/profile_export?account="+encodeURIComponent(a.name));
        const u=URL.createObjectURL(new Blob([JSON.stringify(doc,null,2)+"\n"],
          {type:"application/json"}));
        const l=el("a");l.href=u;l.download=fname;document.body.appendChild(l);
        l.click();l.remove();setTimeout(()=>URL.revokeObjectURL(u),2000);
        toast("exported "+fname+(hasAi(prof)?" — without its AI gate (export from the "+
          "terminal to carry that)":""),hasAi(prof)?"warn":"good");
      }catch(e){toast("export failed: "+e,"bad")}}));
    const fi=el("input");fi.type="file";fi.accept=".json,application/json";
    fi.style.display="none";XB.appendChild(fi);
    fi.onchange=async()=>{
      const f=fi.files&&fi.files[0];fi.value="";if(!f)return;
      let doc;
      try{doc=JSON.parse(await f.text())}
      catch(e){toast(f.name+" is not valid JSON","bad");return}
      /* Preview first: the file's setup next to the live one, with where
         and when it was exported, so an old export is recognised before
         it replaces a live profile. */
      let pv=null;
      try{const r=await fetch("/api/profile_import",{method:"POST",headers:{
          "Content-Type":"application/json","X-ST-Token":TOKEN},
          body:JSON.stringify({account:a.name,data:doc,preview:true})});
        const j=await r.json();
        if(!j||!j.ok||!j.preview){toast((j&&j.message)||"could not read that profile","bad");return}
        pv=j.preview}catch(e){toast("preview failed: "+e,"bad");return}
      const origin=(pv.exported_from?"exported from "+pv.exported_from:"origin unknown")+
        (pv.exported_at?" on "+pv.exported_at:"")+(pv.app_version?" (v"+pv.app_version+")":"");
      const strats=(pv.incoming_strategies||[]).length
        ?"\nStrategies in its rules: "+pv.incoming_strategies.join(", "):"";
      if(!confirm("Replace "+a.name+"'s profile with "+f.name+"?\n\n"+
        "NOW:  "+pv.current+"\nFILE: "+pv.incoming+strats+"\n("+origin+")"))return;
      api("/api/profile_import",{account:a.name,data:doc},"import profile")
        .then(j=>{if(j.ok)closeModal()})};
    xrow.appendChild(btn("IMPORT FILE","sm",()=>fi.click()));
    XB.appendChild(xrow);
    XB.appendChild(el("label",null,"Or copy another account's profile onto "+a.name));
    const others=Object.keys(S.profiles||{}).filter(n=>n!==a.name).sort();
    if(!others.length)XB.appendChild(el("div","sub","No other account has a profile yet."));
    const cw=el("div","chiplist");
    others.forEach(n=>{
      const c=el("div","pick",n);
      const row=(S.accounts||[]).find(x=>x.name===n);
      c.title=row?row.profile:"";
      c.onclick=()=>{
        if(hasProf&&!confirm("Replace "+a.name+"'s profile with a copy of "+n+"'s?"))return;
        api("/api/profile_copy",{account:a.name,source:n},"copy profile")
          .then(j=>{if(j.ok)closeModal()})};
      cw.appendChild(c)});
    XB.appendChild(cw);
    m.appendChild(P)})}

function strategyModal(){
  openModal("STRATEGY","ATM template applied to entries.",m=>{
    const f1=fold(m,false);
    f1.title.textContent="Session ATM template";
    f1.sum.textContent=(S.atm_strategy||"—")+(S.follow_publisher_strategy?" · follow":"");
    const f=f1.body;
    f.appendChild(el("label",null,"Session ATM template"));
    let chosen;
    const list=S.atm_available||[];
    if(list.length)chosen=pickGroup(f,list.map(n=>({label:n,value:n})),S.atm_strategy);
    else{const i=el("input");i.value=S.atm_strategy||"";f.appendChild(i);
      chosen={get value(){return i.value}}}
    f.appendChild(el("label",null,"Publisher strategy"));
    const mode=pickGroup(f,[{label:"LOCKED — always mine",value:false},
      {label:"FOLLOW publisher",value:true}],S.follow_publisher_strategy);
    f.appendChild(btn("SAVE","wide on",()=>api("/api/strategy",
      {name:chosen.value,follow_publisher:mode.value}).then(closeModal)));

    const f2=fold(m,false);
    f2.title.textContent="Strategy → symbol filters";
    const G=f2.body;
    G.appendChild(el("div","sub",
      "A listed strategy only ENTERS trades on its symbols, on every account — matched by its ATM template, so the filter holds whatever name the wire uses. Exits are never filtered."));
    const map=JSON.parse(JSON.stringify(S.strategy_symbols||{}));
    const rows=el("div");G.appendChild(rows);
    const addw=el("div");
    function nFilters(){const n=Object.keys(map).length;
      f2.sum.textContent=n?n+" filter"+(n>1?"s":""):"none"}
    function redraw(openKey){
      rows.textContent="";nFilters();
      const keys=Object.keys(map).sort();
      if(!keys.length)rows.appendChild(el("div","sub","No filters — every strategy trades every symbol."));
      keys.forEach(k=>{
        const fr=fold(rows,k===openKey);
        const lbl=stratLabel(k);
        fr.title.textContent=lbl+(lbl.toLowerCase()!==k?" · "+k:"");
        const sum=()=>fr.sum.textContent=map[k].length
          ?("→ "+map[k].join(", ")):"no symbols — row is dropped on save";
        sum();
        fr.body.appendChild(el("div","sub","Symbols this strategy may enter — micro twins included (GC covers MGC)."));
        const sw=el("div","chiplist");
        const roots=[...new Set([...(S.catalog||[]).map(p=>p.root),...map[k]])];
        roots.forEach(r=>{
          const b=el("div","pick"+(map[k].includes(r)?" on":""),r);
          b.onclick=()=>{const i=map[k].indexOf(r);
            if(i<0)map[k].push(r);else map[k].splice(i,1);
            b.classList.toggle("on");sum()};
          sw.appendChild(b)});
        fr.body.appendChild(sw);
        const xr=el("div","btnrow");xr.style.marginTop="8px";
        const ci=el("input");ci.placeholder="other root, e.g. 6C";ci.style.maxWidth="130px";
        xr.appendChild(ci);
        xr.appendChild(btn("ADD SYMBOL","sm",()=>{
          const r=ci.value.trim().toUpperCase().replace(/[^A-Z0-9]/g,"");
          if(r&&!map[k].includes(r)){map[k].push(r);redraw(k)}}));
        xr.appendChild(btn("REMOVE FILTER","sm danger",()=>{delete map[k];redraw();redrawAdd()}));
        fr.body.appendChild(xr)})}
    G.appendChild(addw);
    function redrawAdd(){
      addw.textContent="";
      addw.appendChild(el("label",null,"Add a strategy — ★ installed ATM template, others were seen from the server"));
      const keys=Object.keys(map);
      const av=(S.strategy_choices||[]).filter(c=>!keys.some(k=>stratMatch(k,c.name)));
      if(av.length){
        const cw=el("div","chiplist");
        av.forEach(c=>{
          const b=el("div","pick"+(c.kind==="atm"?" star":""),
            (c.kind==="atm"?"★ ":"")+c.name);
          b.onclick=()=>{const k=c.name.toLowerCase();
            if(!map[k])map[k]=[];redraw(k);redrawAdd()};
          cw.appendChild(b)});
        addw.appendChild(cw)}
      const ar=el("div","btnrow");ar.style.marginTop="6px";
      const gi=el("input");gi.placeholder="or type a strategy name";ar.appendChild(gi);
      ar.appendChild(btn("ADD","sm",()=>{
        const k=gi.value.trim().toLowerCase().replace(/;/g,"");
        if(!k)return;
        const dup=Object.keys(map).find(x=>x===k||stratMatch(x,k));
        if(dup){redraw(dup);return}   // already filtered under another spelling — open it
        map[k]=[];redraw(k);redrawAdd()}));
      addw.appendChild(ar)}
    redraw();redrawAdd();
    G.appendChild(btn("SAVE FILTERS","wide on",()=>api("/api/strategy_symbols",
      {strategy_symbols:map}).then(closeModal)))})}

/* ================= P&L calendar ================= */
/* Standalone daily record served by /api/pnl — built from the app's own
   trade tracking, no extra account data. Day net (balance-based, less any
   money that crossed the account boundary) is the authoritative number;
   per-trade rows are the drill-down and can still differ from the net by
   attribution drift, which is shown as "fees / unattributed". Deposits and
   withdrawals are never P&L and appear only under "transfers". */
const P={month:"",data:null,sel:null,timer:null,acct:null};

function pdate(s){const p=s.split("-");return new Date(+p[0],+p[1]-1,+p[2])}
function monthAdd(m,d){const p=m.split("-");
  const x=new Date(+p[0],+p[1]-1+d,1);
  return x.getFullYear()+"-"+String(x.getMonth()+1).padStart(2,"0")}
function monthLabel(m){return pdate(m+"-01")
  .toLocaleDateString(undefined,{month:"long",year:"numeric"})}
function dayLabel(s){return pdate(s)
  .toLocaleDateString(undefined,{weekday:"long",month:"long",day:"numeric"})}
function usd(v){return v==null?"—":(v<0?"-$":"+$")+Math.abs(v)
  .toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2})}
function usdc(v){const m=Math.abs(v),s=v<0?"-$":"+$";
  if(m>=1e6)return s+(m/1e6).toFixed(2)+"M";
  if(m>=1e4)return s+(m/1e3).toFixed(1)+"K";
  if(m>=1e3)return s+(m/1e3).toFixed(2)+"K";
  return s+m.toFixed(0)}
function pct(v){return v==null?"—":Math.round(v*100)+"%"}
function held(sec){if(sec==null||sec<0)return "—";
  if(sec<90)return Math.round(sec)+"s";
  if(sec<5400)return Math.round(sec/60)+"m";
  return Math.floor(sec/3600)+"h "+Math.round(sec%3600/60)+"m"}
function pnlCls(v){return v>0?"pos":v<0?"neg":"dim"}

/* ---- tooltip (enhances only — every value is also printed in a cell,
   tile or table, so nothing is gated behind hover) ---- */
function tipShow(e,rows){const t=$("ptip");clear(t);
  rows.forEach(([v,k])=>{const r=el("div","tr");
    r.appendChild(el("span","tv",v));
    if(k!=null)r.appendChild(el("span","tk",k));
    t.appendChild(r)});
  t.classList.remove("hide");tipMove(e)}
function tipMove(e){const t=$("ptip");if(t.classList.contains("hide"))return;
  const w=t.offsetWidth,h=t.offsetHeight;
  let x=e.clientX+14,y=e.clientY+12;
  if(x+w>innerWidth-8)x=e.clientX-w-10;
  if(y+h>innerHeight-8)y=e.clientY-h-10;
  t.style.left=x+"px";t.style.top=y+"px"}
function tipHide(){$("ptip").classList.add("hide")}

/* ---- per-day / per-slice statistics ---- */
function tradeStats(tr){
  /* Every statistic that describes a TRADE is built from the rows that
     were observed as one. An `unseen` row is a bare amount with no market,
     side or size — counting it is what let a session-rollover artifact
     stand as both the largest win and the largest loss of the month.
     `sum` is the deliberate exception and stays over every row: the
     "Fees / unattr" tile is exactly the remainder between the balance and
     the rows, so hiding a row from it would invent drift that isn't
     there. */
  const ob=tr.filter(t=>!t.unseen);
  const wins=ob.filter(t=>t.pnl>0),losses=ob.filter(t=>t.pnl<0);
  const gw=wins.reduce((s,t)=>s+t.pnl,0),gl=losses.reduce((s,t)=>s+t.pnl,0);
  const decided=wins.length+losses.length;
  const holds=ob.filter(t=>t.opened_ts!=null).map(t=>t.ts-t.opened_ts);
  return{n:ob.length,wins:wins.length,losses:losses.length,gw:gw,gl:gl,
    sum:tr.reduce((s,t)=>s+t.pnl,0),
    wr:decided?wins.length/decided:null,
    pf:gl<0?gw/-gl:(gw>0?Infinity:null),
    avgW:wins.length?gw/wins.length:null,
    avgL:losses.length?gl/losses.length:null,
    maxW:wins.length?Math.max.apply(null,wins.map(t=>t.pnl)):null,
    maxL:losses.length?Math.min.apply(null,losses.map(t=>t.pnl)):null,
    exp:ob.length?ob.reduce((s,t)=>s+t.pnl,0)/ob.length:null,
    longs:ob.filter(t=>t.side==="LONG"),
    shorts:ob.filter(t=>t.side==="SHORT"),
    hold:holds.length?holds.reduce((a,b)=>a+b,0)/holds.length:null}}

function ptile(box,k,v,cls){const d=el("div","tile");
  d.appendChild(el("div","k",k));
  d.appendChild(el("div","v "+(cls||""),v));
  box.appendChild(d)}

function fmtPf(pf){return pf==null?"—":pf===Infinity?"∞":pf.toFixed(2)}

/* ---- sparkline: 2px line + 10% area wash + zero hairline; crosshair
   snaps to the nearest point and drives the tooltip ---- */
function spark(parent,pts,color){
  clear(parent);
  if(pts.length<2){parent.appendChild(el("div","empty",
    "needs at least two data points"));return}
  const W=Math.max(320,parent.clientWidth||640),H=120,px=8,py=12;
  let lo=Math.min(0,...pts.map(p=>p.v)),hi=Math.max(0,...pts.map(p=>p.v));
  if(hi===lo){hi+=1;lo-=1}
  const xs=i=>px+i*(W-2*px)/(pts.length-1);
  const ys=v=>py+(hi-v)*(H-2*py)/(hi-lo);
  const ns="http://www.w3.org/2000/svg";
  const S_=(tag,at)=>{const n=document.createElementNS(ns,tag);
    for(const k in at)n.setAttribute(k,at[k]);return n};
  const svg=S_("svg",{viewBox:"0 0 "+W+" "+H});
  const zero=ys(0);
  svg.appendChild(S_("line",{x1:px,x2:W-px,y1:zero,y2:zero,
    stroke:"#212a3b","stroke-width":1}));
  let dLine="",dArea="";
  pts.forEach((p,i)=>{const c=(i?"L":"M")+xs(i).toFixed(1)+","+ys(p.v).toFixed(1);
    dLine+=c;dArea+=c});
  dArea+="L"+xs(pts.length-1).toFixed(1)+","+zero.toFixed(1)+
    "L"+xs(0).toFixed(1)+","+zero.toFixed(1)+"Z";
  svg.appendChild(S_("path",{d:dArea,fill:color,"fill-opacity":.1}));
  svg.appendChild(S_("path",{d:dLine,fill:"none",stroke:color,
    "stroke-width":2,"stroke-linejoin":"round","stroke-linecap":"round"}));
  const endV=pts[pts.length-1].v,endY=ys(endV);
  const endDot=S_("circle",{cx:xs(pts.length-1),cy:endY,
    r:4,fill:color,stroke:"#10151f","stroke-width":2});
  svg.appendChild(endDot);
  const endLbl=S_("text",{x:xs(pts.length-1)-9,
    y:endY<H/2?endY+16:endY-9,"text-anchor":"end",
    fill:"#dde4ef","font-size":11,"font-weight":700});
  endLbl.textContent=usd(endV);
  svg.appendChild(endLbl);
  const hair=S_("line",{y1:py-4,y2:H-py+4,stroke:"#2d394f",
    "stroke-width":1,visibility:"hidden"});
  const dot=S_("circle",{r:4,fill:color,stroke:"#10151f","stroke-width":2,
    visibility:"hidden"});
  svg.appendChild(hair);svg.appendChild(dot);
  svg.style.touchAction="none";
  svg.addEventListener("pointermove",e=>{
    const r=svg.getBoundingClientRect();
    const fx=(e.clientX-r.left)*W/r.width;
    let i=Math.round((fx-px)*(pts.length-1)/(W-2*px));
    i=Math.max(0,Math.min(pts.length-1,i));
    hair.setAttribute("x1",xs(i));hair.setAttribute("x2",xs(i));
    hair.setAttribute("visibility","visible");
    dot.setAttribute("cx",xs(i));dot.setAttribute("cy",ys(pts[i].v));
    dot.setAttribute("visibility","visible");
    tipShow(e,pts[i].rows||[[usd(pts[i].v),pts[i].k]])});
  svg.addEventListener("pointerleave",()=>{
    hair.setAttribute("visibility","hidden");
    dot.setAttribute("visibility","hidden");tipHide()});
  parent.appendChild(svg)}

/* ---- diverging mini-bar: grows right (profit) or left (loss) from a
   shared center baseline; rounded at the data end, square at center ---- */
function bbar(v,max){const w=el("div","bbar");w.appendChild(el("em"));
  const i=el("i",v>=0?"pos":"neg");
  const half=Math.min(50,max?Math.abs(v)/max*50:0);
  if(v>=0){i.style.left="50%";i.style.width=half+"%"}
  else{i.style.right="50%";i.style.width=half+"%"}
  w.appendChild(i);return w}

/* A trade with no staged label never went through the app's dispatch
   path — every surface that fires an order writes its own name. Watching
   the position open anyway means it came straight off a NinjaTrader
   chart, so it is Manual. Blank with no open timestamp is different: that
   is a position adopted at restart, whose label is lost rather than
   absent, and calling it Manual would be a guess.
   Dispatch also records the leg's part in the signal: a follower's copy
   of the leader's entry, or the one round-robin draw. The strategy stays
   the publisher's name on every account, so a strategy adds up across
   the group, and the tag beside it says which leg this row was. */
const ROLE_TAG={"follower":"copy","round-robin":"round robin"};
function roleOf(t){return t.role?(ROLE_TAG[t.role]||t.role):""}
function stratOf(t){
  if(t.strategy)return t.strategy;
  if(t.role)return roleOf(t);
  return !t.unseen&&t.opened_ts!=null?"Manual":""}

/* ---- account filter ----
   P.acct null means every managed account. Every number the page shows is
   read through these four, so one account and "all" walk the same code
   path and cannot drift apart. The payload already carries per-account
   P&L and tags each trade with its account, so filtering never refetches. */
/* `ar`, never `a` — "a." is reserved for live account rows, and the web
   UI guard checks every a.<field> against what /api/live actually sends. */
function dayPnl(rec){if(!P.acct)return rec.pnl||0;
  const ar=(rec.accounts||{})[P.acct];
  return ar&&ar.pnl!=null?ar.pnl:0}
function dayAdj(rec){if(!P.acct)return rec.adj||0;
  const ar=(rec.accounts||{})[P.acct];return ar?(ar.adj||0):0}
function dayTrades(rec){const t=rec.trades||[];
  return P.acct?t.filter(x=>x.account===P.acct):t}
/* A day the selected account sat out is not one of ITS trading days, so
   it must not count toward its day win rate or dilute its averages. */
function dayActive(rec){
  return dayTrades(rec).length>0||Math.abs(dayPnl(rec))>=0.005}

function netFor(d,acct){
  const days=d.days||{};
  return Object.keys(days).reduce((s,k)=>{
    const rec=days[k];
    if(!acct)return s+(rec.pnl||0);
    const ar=(rec.accounts||{})[acct];
    return s+(ar&&ar.pnl!=null?ar.pnl:0)},0)}

function renderAccts(d){
  const box=$("pAccts");clear(box);
  const names=d.accounts||[];
  /* One account is not a choice — don't spend a row of screen on it. */
  if(names.length<2){box.classList.add("hide");return}
  box.classList.remove("hide");
  box.appendChild(el("span","k","Account"));
  const chip=(label,val)=>{
    const b=el("button",P.acct===val?"on":null,label);
    const n=netFor(d,val);
    const amt=el("span","amt "+(P.acct===val?"":pnlCls(n)),usdc(n));
    b.appendChild(amt);
    b.onclick=()=>{P.acct=val;
      /* The drill-down may be showing a day this account sat out; re-pick
         against the new filter (pickDefaultDay reads P.acct, now set). */
      if(!P.sel||!d.days[P.sel]||!dayActive(d.days[P.sel]))
        P.sel=pickDefaultDay(d);
      renderPnl()};
    box.appendChild(b)};
  chip("All",null);
  names.forEach(n=>chip(n,n))}

function breakdown(tr,key){
  const m={};
  tr.forEach(t=>{const k=(key(t)||"unattributed");
    (m[k]=m[k]||[]).push(t)});
  return Object.keys(m).map(k=>{
    const s=tradeStats(m[k]);
    return{name:k,n:s.n,wr:s.wr,pnl:s.sum}})
    .sort((x,y)=>y.pnl-x.pnl)}

function breakTable(parent,title,rows){
  const box=el("div");
  box.appendChild(el("div","psec",title));
  if(!rows.length){box.appendChild(el("div","empty","no trades"));
    parent.appendChild(box);return}
  const max=Math.max(...rows.map(r=>Math.abs(r.pnl)));
  const t=el("table"),h=el("thead"),hr=el("tr");
  [["",""],["Trades","num"],["Win %","num"],["",""],["P&L","num"]]
    .forEach(([x,c])=>hr.appendChild(el("th",c,x)));
  h.appendChild(hr);t.appendChild(h);
  const tb=el("tbody");
  rows.forEach(r=>{
    const tr=el("tr");
    tr.appendChild(td(null,r.name));
    tr.appendChild(td("num dim",r.n));
    tr.appendChild(td("num dim",pct(r.wr)));
    const bc=el("td");bc.style.width="30%";bc.appendChild(bbar(r.pnl,max));
    tr.appendChild(bc);
    tr.appendChild(td("num "+pnlCls(r.pnl),usd(r.pnl)));
    tb.appendChild(tr)});
  t.appendChild(tb);
  const w=el("div","tblwrap");w.appendChild(t);box.appendChild(w);
  parent.appendChild(box)}

/* ---- month view ---- */
function pickDefaultDay(d){
  const keys=Object.keys(d.days||{}).sort().filter(k=>dayActive(d.days[k]));
  if(!keys.length)return null;
  if(d.session&&keys.indexOf(d.session)>=0)return d.session;
  const past=keys.filter(k=>k<=d.today);
  return past.length?past[past.length-1]:keys[keys.length-1]}

async function pnlLoad(){
  if(!P.month)P.month=localMonth();
  try{
    const d=await get("/api/pnl?month="+P.month);
    P.data=d;
    /* A month this account never traded in has no chip to stay on. */
    if(P.acct&&(d.accounts||[]).indexOf(P.acct)<0)P.acct=null;
    if(P.sel==null||!(d.days&&d.days[P.sel])||!dayActive(d.days[P.sel]))
      P.sel=pickDefaultDay(d);
    renderPnl();
  }catch(e){$("pcalHint").textContent="app offline";}}

function renderPnl(){
  const d=P.data;
  if(!d||d.month!==P.month)return;
  if(!changed("pnl",[d.month,d.days,P.sel,P.acct]))return;
  tipHide();
  $("pmTitle").textContent=monthLabel(P.month);
  const nowMonth=(d.today||"").slice(0,7);
  $("pmNext").disabled=nowMonth&&P.month>=nowMonth;
  $("pmPrev").disabled=!!(d.first_month&&P.month<=d.first_month);
  renderAccts(d);
  const days=d.days||{};
  const keys=Object.keys(days).sort().filter(k=>dayActive(days[k]));
  const allTrades=keys.reduce((acc,k)=>acc.concat(dayTrades(days[k])),[]);
  const net=keys.reduce((s,k)=>s+dayPnl(days[k]),0);

  /* hero + stat tiles */
  const hero=$("pmNet");
  hero.textContent=keys.length?usd(net):"—";
  hero.className="v "+(keys.length?pnlCls(net):"dim");
  $("pmHint").textContent=keys.length?""
    :(P.acct?"nothing recorded for "+P.acct+" this month"
            :"no trading days recorded yet");
  const tiles=$("pmTiles");clear(tiles);
  const green=keys.filter(k=>dayPnl(days[k])>0);
  const red=keys.filter(k=>dayPnl(days[k])<0);
  const ts=tradeStats(allTrades);
  const dayVals=keys.map(k=>dayPnl(days[k]));
  let streak=0;
  for(let i=keys.length-1;i>=0;i--){const v=dayPnl(days[keys[i]]);
    if(!streak){streak=v>0?1:v<0?-1:0;if(!streak)break}
    else if(streak>0&&v>0)streak++;
    else if(streak<0&&v<0)streak--;
    else break}
  ptile(tiles,"Trading days",keys.length||"—");
  ptile(tiles,"Green days",green.length,green.length?"pos":"dim");
  ptile(tiles,"Red days",red.length,red.length?"neg":"dim");
  ptile(tiles,"Day win rate",keys.length?pct(green.length/keys.length):"—");
  ptile(tiles,"Trades",ts.n||"—");
  ptile(tiles,"Trade win rate",pct(ts.wr));
  ptile(tiles,"Profit factor",fmtPf(ts.pf),
    ts.pf==null?"dim":ts.pf>=1?"pos":"neg");
  /* Profit factor and win rate are built from the trade rows; the hero net
     is built from account balances. Without this tile the two can disagree
     in sign (a positive factor over a losing month) with nothing on screen
     to say why — so the remainder between them is always shown. */
  const drift=net-ts.sum;
  ptile(tiles,"Fees / unattr",
    !keys.length?"—":Math.abs(drift)<0.005?"$0.00":usd(drift),
    !keys.length||Math.abs(drift)<0.005?"dim":pnlCls(drift));
  ptile(tiles,"Avg day",keys.length?usd(net/keys.length):"—",
    keys.length?pnlCls(net):"dim");
  ptile(tiles,"Best day",dayVals.length?usd(Math.max(...dayVals)):"—","pos");
  ptile(tiles,"Worst day",dayVals.length?usd(Math.min(...dayVals)):"—","neg");
  ptile(tiles,"Streak",streak?Math.abs(streak)+(streak>0?" green":" red"):"—",
    streak>0?"pos":streak<0?"neg":"dim");
  /* Deposits and withdrawals, held out of every P&L number above. Kept
     deliberately neutral in colour — funding an account is not a green
     day and pulling money out is not a red one. */
  const xfer=P.acct?((d.transfers_accounts||{})[P.acct]||0):(d.transfers||0);
  ptile(tiles,"Transfers",Math.abs(xfer)<0.005?"—":usd(xfer),"dim");

  /* equity curve */
  let cum=0;
  const pts=keys.map(k=>{cum+=dayPnl(days[k]);
    const lbl=pdate(k).toLocaleDateString(undefined,{month:"short",day:"numeric"});
    return{v:cum,k:lbl,rows:[[usd(cum),"cumulative"],
      [usd(dayPnl(days[k])),"day P&L"],
      [lbl,dayTrades(days[k]).length+" trades"]]}});
  $("peqHint").textContent=pts.length?"final "+usd(cum):"";
  spark($("pmEq"),pts,"#4bb2d1");

  /* calendar grid — Mon–Fri plus a week-total column (CME session dates
     are weekdays; Sunday's overnight belongs to Monday's session) */
  const cal=$("pcal");clear(cal);
  const head=el("div","pcal-head");
  ["Mon","Tue","Wed","Thu","Fri","Week"].forEach(x=>head.appendChild(el("div",null,x)));
  cal.appendChild(head);
  const first=pdate(P.month+"-01");
  const dim_=new Date(first.getFullYear(),first.getMonth()+1,0).getDate();
  const start=new Date(first);
  start.setDate(1-((first.getDay()+6)%7));   // back to Monday
  let wk=0;
  for(let ws=new Date(start);ws<=new Date(first.getFullYear(),first.getMonth(),dim_);
      ws.setDate(ws.getDate()+7)){
    wk++;
    const row=el("div","pcal-week");
    let wPnl=0,wTr=0,wAny=false;
    for(let i=0;i<7;i++){
      const dt=new Date(ws);dt.setDate(ws.getDate()+i);
      const iso=dt.getFullYear()+"-"+String(dt.getMonth()+1).padStart(2,"0")+
        "-"+String(dt.getDate()).padStart(2,"0");
      /* Filtered out for this account, so the cell is blank rather than
         showing somebody else's day. */
      const rec=days[iso]&&dayActive(days[iso])?days[iso]:null;
      const inMonth=dt.getMonth()===first.getMonth();
      if(rec&&inMonth){wPnl+=dayPnl(rec);wTr+=dayTrades(rec).length;wAny=true}
      if(i>=5)continue;                       // Sat/Sun fold into the week cell
      const cell=el("button","dcell");
      if(!inMonth){cell.className="dcell off";cell.disabled=true;
        row.appendChild(cell);continue}
      cell.appendChild(el("span","dnum",dt.getDate()));
      if(iso===d.today)cell.classList.add("today");
      if(rec){
        const dp=dayPnl(rec);
        const maxAbs=Math.max(...dayVals.map(Math.abs),1);
        const heat=(0.08+0.34*Math.min(1,Math.abs(dp)/maxAbs)).toFixed(3);
        if(dp>0)cell.style.background="rgba(47,191,132,"+heat+")";
        else if(dp<0)cell.style.background="rgba(239,88,101,"+heat+")";
        cell.appendChild(el("span","dpnl",usdc(dp)));
        const st=tradeStats(dayTrades(rec));
        cell.appendChild(el("span","dsub",
          st.n+(st.n===1?" trade":" trades")+(st.wr!=null?" · "+pct(st.wr):"")));
        if(iso===P.sel)cell.classList.add("sel");
        /* A click must visibly land somewhere: the drill-down renders in
           the card BELOW the calendar, which sits off-screen on most
           windows — without the scroll, clicking the (often already
           auto-selected) day looks like it did nothing. */
        cell.onclick=()=>{P.sel=iso;renderPnl();
          const pd=$("pday");
          if(!pd.classList.contains("hide"))
            pd.scrollIntoView({behavior:"smooth",block:"start"})};
        const rows=[[usd(dp),"net P&L"],[String(st.n),"trades"],
          [pct(st.wr),"win rate"]];
        /* Only worth breaking out when looking at the accounts together. */
        if(!P.acct)Object.keys(rec.accounts||{}).slice(0,4).forEach(n=>{
          const ap=rec.accounts[n].pnl;
          if(ap!=null)rows.push([usd(ap),n])});
        cell.addEventListener("pointerenter",e=>tipShow(e,rows));
        cell.addEventListener("pointermove",tipMove);
        cell.addEventListener("pointerleave",tipHide);
        cell.addEventListener("focus",e=>{const r=cell.getBoundingClientRect();
          tipShow({clientX:r.right,clientY:r.top},rows)});
        cell.addEventListener("blur",tipHide);
      }else{
        cell.disabled=true;
        cell.classList.add(iso>d.today?"future":"mute");
        if(iso<=d.today)cell.title="no trading recorded this day"}
      row.appendChild(cell)}
    const wc=el("div","wcell");
    wc.appendChild(el("span","dnum","Week "+wk));
    if(wAny){
      wc.appendChild(el("span","dpnl "+pnlCls(wPnl),usdc(wPnl)));
      wc.appendChild(el("span","dsub",wTr+(wTr===1?" trade":" trades")))}
    else wc.appendChild(el("span","dsub","—"));
    row.appendChild(wc);
    cal.appendChild(row)}
  $("pcalHint").textContent=keys.length
    ?keys.length+" trading day"+(keys.length>1?"s":"")
    :"records build as you trade";

  renderDayPanel(
    P.sel&&days[P.sel]&&dayActive(days[P.sel])?days[P.sel]:null,P.sel)}

/* ---- day drill-down ---- */
function renderDayPanel(day,date){
  const box=$("pday");clear(box);
  if(!day){box.classList.add("hide");return}
  box.classList.remove("hide");
  const tr=dayTrades(day).slice().sort((x,y)=>x.ts-y.ts);
  const s=tradeStats(tr);
  const dnet=dayPnl(day);
  const h=el("h2");
  h.appendChild(el("span","pday-title",dayLabel(date)
    +(P.acct?" · "+P.acct:"")));
  const hint=el("span","hint",usd(dnet)+" net · "+s.n+
    (s.n===1?" trade":" trades"));
  h.appendChild(hint);
  box.appendChild(h);

  const tiles=el("div","ptiles");
  ptile(tiles,"Net P&L",usd(dnet),pnlCls(dnet));
  ptile(tiles,"Trades",s.n||"—");
  ptile(tiles,"Win rate",pct(s.wr));
  ptile(tiles,"Profit factor",fmtPf(s.pf),
    s.pf==null?"dim":s.pf>=1?"pos":"neg");
  ptile(tiles,"Avg trade",usd(s.exp),pnlCls(s.exp||0));
  ptile(tiles,"Avg win",s.avgW==null?"—":usd(s.avgW),"pos");
  ptile(tiles,"Avg loss",s.avgL==null?"—":usd(s.avgL),"neg");
  ptile(tiles,"Largest win",s.maxW==null?"—":usd(s.maxW),"pos");
  ptile(tiles,"Largest loss",s.maxL==null?"—":usd(s.maxL),"neg");
  ptile(tiles,"Gross profit",usd(s.gw),s.gw>0?"pos":"dim");
  ptile(tiles,"Gross loss",usd(s.gl),s.gl<0?"neg":"dim");
  const drift=dnet-s.sum;
  ptile(tiles,"Fees / unattr",Math.abs(drift)<0.005?"$0.00":usd(drift),
    Math.abs(drift)<0.005?"dim":pnlCls(drift));
  /* Only on the days it actually happened — a transfer is the exception
     and earns a tile when present rather than a "$0.00" on every day. */
  const dxf=dayAdj(day);
  if(Math.abs(dxf)>=0.005)ptile(tiles,"Transfers",usd(dxf),"dim");
  ptile(tiles,"Longs",s.longs.length+(s.longs.length?" · "+usdc(
    s.longs.reduce((a,t)=>a+t.pnl,0)):""),
    pnlCls(s.longs.reduce((a,t)=>a+t.pnl,0)));
  ptile(tiles,"Shorts",s.shorts.length+(s.shorts.length?" · "+usdc(
    s.shorts.reduce((a,t)=>a+t.pnl,0)):""),
    pnlCls(s.shorts.reduce((a,t)=>a+t.pnl,0)));
  ptile(tiles,"Avg hold",held(s.hold));
  box.appendChild(tiles);

  if(tr.length>=2){
    /* This curve sums trade rows, while the Net P&L tile right above it
       comes from the balance. Letting it end on a number that silently
       contradicts that tile is exactly how "why does it say -207.74"
       happens — so when they differ, the heading says by how much. */
    const lbl="Intraday cumulative P&L (per closed trade)";
    const gap=dnet-s.sum;
    box.appendChild(el("div","psec",Math.abs(gap)<0.005?lbl
      :lbl+" — ends at "+usd(s.sum)+", "+usd(gap)+" unattributed"));
    let c=0;
    const pts=tr.map(t=>{c+=t.pnl;
      const when=new Date(t.ts*1000).toLocaleTimeString();
      return{v:c,k:when,rows:[[usd(c),"cumulative"],[usd(t.pnl),
        t.symbol+" "+t.side],[when,t.account]]}});
    const eq=el("div","eq");box.appendChild(eq);
    spark(eq,pts,"#4bb2d1")}

  const grid=el("div","pgrid3");
  breakTable(grid,"By symbol",breakdown(tr,t=>t.symbol));
  breakTable(grid,"By strategy",breakdown(tr,stratOf));
  const acctRows=Object.keys(day.accounts||{})
    .filter(n=>!P.acct||n===P.acct)
    .map(n=>{
      const mine=tr.filter(t=>t.account===n);
      return{name:n,n:mine.length,wr:tradeStats(mine).wr,
        pnl:day.accounts[n].pnl!=null?day.accounts[n].pnl:0}})
    .sort((x,y)=>y.pnl-x.pnl);
  breakTable(grid,"By account",acctRows);
  box.appendChild(grid);

  /* Where the rows come from: NinjaTrader's own fills when its log is in
     view, the 2 s snapshot diff when it is not (an ATI-only setup, or NT
     on another machine). */
  const d=P.data||{};
  box.appendChild(el("div","psec","Trade log \u00b7 "+(d.engine==="fills"
    ?"rows from NinjaTrader fills"
    :d.nt_log?"rows from snapshots (NinjaTrader log not in view)"
    :"rows from snapshots (no NinjaTrader log here)")));
  if(!tr.length){box.appendChild(el("div","empty",
    "no round-trips recorded — the day net came from balance changes"));return}
  const t=el("table"),th=el("thead"),hr=el("tr");
  [["Time",""],["Account",""],["Symbol",""],["Side",""],["Qty","num"],
   ["Strategy",""],["Entry \u2192 Exit","num"],["Held","num"],["P&L","num"]]
    .forEach(([x,c])=>hr.appendChild(el("th",c,x)));
  th.appendChild(hr);t.appendChild(th);
  const tb=el("tbody");
  tr.forEach(x=>{
    const r=el("tr");
    r.appendChild(td("dim",new Date(x.ts*1000).toLocaleTimeString()));
    r.appendChild(td(null,x.account));
    /* An `unseen` row is NinjaTrader's realized P&L for a fill no poll
       ever saw. The amount is real; the market, side and size are not
       known, so they are dashes rather than plausible-looking values. */
    r.appendChild(td(x.unseen?"dim":null,x.symbol||"—"));
    r.appendChild(td(x.unseen?"dim":x.side==="LONG"?"pos":"neg",
      x.unseen?"—":x.side));
    r.appendChild(td("num"+(x.unseen?" dim":""),x.unseen?"—":x.qty));
    const sc=td("dim",stratOf(x)||(x.unseen?"unobserved fill":"unattributed"));
    if(x.strategy&&x.role)sc.appendChild(el("span","tag rtag",roleOf(x)));
    /* A row cut from NinjaTrader's fills says what took it out. */
    if(x.exit_kind&&x.exit_kind!=="manual")sc.appendChild(el("span","tag",x.exit_kind));
    r.appendChild(sc);
    r.appendChild(td("num dim",x.entry!=null?fmt(x.entry)+(x.exit!=null?" \u2192 "+fmt(x.exit):""):"—"));
    r.appendChild(td("num dim",
      !x.unseen&&x.opened_ts!=null?held(x.ts-x.opened_ts):"—"));
    const pc=td("num "+pnlCls(x.pnl),
      usd(x.pnl)+(x.approx||x.late?" ≈":""));
    if(x.late)pc.title="includes P&L that reached the balance after the "+
      "position had already closed — reconciled against NinjaTrader's own "+
      "realized total for the session";
    else if(x.unseen)pc.title="NinjaTrader's realized P&L moved while no poll "+
      "saw the position — a truncated dump, an outage or a restart. The "+
      "amount is NT's own; the market, side and size are unknown.";
    else if(x.approx)pc.title="several markets closed in the same poll window — "+
      "the cash move was split by contracts closed";
    r.appendChild(pc);
    tb.appendChild(r)});
  t.appendChild(tb);
  const w=el("div","tblwrap");w.appendChild(t);box.appendChild(w)}

/* ---- tab plumbing ---- */
function showView(v){
  $("viewTrade").classList.toggle("hide",v==="pnl");
  $("viewPnl").classList.toggle("hide",v!=="pnl");
  $("tabTrade").classList.toggle("on",v!=="pnl");
  $("tabPnl").classList.toggle("on",v==="pnl");
  try{sessionStorage.setItem("st-view",v)}catch(e){}
  clearInterval(P.timer);P.timer=null;
  if(v==="pnl"){pnlLoad();
    P.timer=setInterval(pnlLoad,15000)}
  else tipHide()}
function localMonth(){const n=new Date();
  return n.getFullYear()+"-"+String(n.getMonth()+1).padStart(2,"0")}
function pnlNav(delta){
  const nowMonth=((P.data&&P.data.today)||"").slice(0,7)||localMonth();
  const next=delta===0?nowMonth:monthAdd(P.month||nowMonth,delta);
  if(next>nowMonth)return;
  /* The archive knows where it begins, so stop there rather than let the
     reader page back through empty months forever looking for data. */
  const firstM=(P.data&&P.data.first_month)||"";
  if(firstM&&next<firstM)return;
  P.month=next;P.sel=null;P.data=null;
  invalidate("pnl");pnlLoad()}

/* ================= render ================= */
function renderChips(){
  const st=$("chState");st.textContent=S.status_text||S.state;
  st.className="chip "+(S.hard_stopped?"bad":S.paused?"warn":"on");
  const rd=$("chReady");rd.textContent=S.trade_ready?"READY":"NOT READY";
  rd.className="chip "+(S.trade_ready?"on":"bad");
  if(S.loop_stalled_s>0){
    const m=Math.floor(S.loop_stalled_s/60);
    st.textContent="MAIN LOOP STALLED "+(m>=1?m+" min":S.loop_stalled_s+" s")+" — restart SocketTrader";
    st.className="chip bad";st.title="The trading loop has not run since "+
      new Date((S.ts-S.loop_stalled_s)*1000).toLocaleTimeString()+
      ". A click inside the console window (QuickEdit) does this: press Esc there, or close and start again."}
  const nt=$("chNt");
  nt.textContent=(L&&L.ok)?"NT LINKED":"NT OFFLINE";
  nt.className="chip "+((L&&L.ok)?"info":"bad");
  const mc=$("chMicro");mc.textContent=S.micro_mode?"MICROS ON":"micros off";
  mc.className="chip "+(S.micro_mode?"info":"");
  const rvb=$("btnResetVerify");if(rvb){rvb.textContent="RESET VERIFY: "+
    ((S.reset_verify||"off")==="on"?"ON":"OFF");
    rvb.className="sm "+((S.reset_verify||"off")==="on"?"on":"")}
  $("chAtm").textContent="ATM "+(S.atm_strategy||"—")+
    (S.follow_publisher_strategy?" · follow":"");
  $("chCount").textContent=S.signal_count+" signals · v"+S.version;
  const up=$("chUpdate");
  if(up){const u=S.update;
    if(u){up.style.display="";up.textContent="⬆ v"+u.version+(u.installable?" — UPDATE":" available");
      up.className="chip info";up.title=u.installable
        ?"Download the verified installer, stop and restart on the new version"
        :"Open the release page";
      up.onclick=()=>{if(u.installable){
          if(confirm("Install SocketTrader v"+u.version+" now?\n\nThe app stops cleanly, the installer runs silently and SocketTrader starts again. Do this between trades."))
            api("/api/update",{action:"install"},"update")}
        else window.open(u.url,"_blank","noopener")}}
    else{up.style.display="none";up.onclick=null}}
  const p=$("btnPause");
  p.textContent=S.paused?"▶ RESUME":"⏸ PAUSE";
  p.className="sm "+(S.paused?"on":"");
  const rr=$("rrline");
  rr.textContent=S.rr.pool.length
    ?("rotation "+S.rr.pool.join(" → ")+" · owed: "+
      (S.rr.remaining.length?S.rr.remaining.join(", "):"(reshuffles next)")):""}

function renderFeed(){
  if(!changed("feed",S.events))return;
  const f=$("feed");clear(f);
  const ev=(S.events||[]).slice().reverse();
  if(!ev.length){f.appendChild(el("div","empty","waiting for signals…"));return}
  ev.forEach(e=>{const d=el("div");
    d.appendChild(el("span","t",new Date(e.ts*1000).toLocaleTimeString()));
    d.appendChild(el("span",null,e.text));f.appendChild(d)})}

function renderAtm(){
  const sel=$("tAtm");
  if(document.activeElement===sel)return;
  if(!changed("atm",[S.atm_available,S.atm_strategy]))return;
  const cur=sel.value||S.atm_strategy;clear(sel);
  const opts=(S.atm_available||[]).slice();
  if(S.atm_strategy&&!opts.includes(S.atm_strategy))opts.unshift(S.atm_strategy);
  opts.forEach(n=>{const o=el("option",null,n);o.value=n;sel.appendChild(o)});
  if(cur&&opts.includes(cur))sel.value=cur;else if(S.atm_strategy)sel.value=S.atm_strategy}

function render(){if(!S)return;
  renderChips();renderFeed();renderAtm();
  if(!modalOpen){renderFavs();renderPicker();renderSelected();renderAlt();renderQty()}
  note()}

/* Polls never queue behind a slow one: a tick that finds the previous
   request still in flight is skipped, so a NinjaTrader stall cannot pile
   up requests that then all land at once. */
let stateInFlight=false,liveInFlight=false,burstUntil=0;
async function refresh(){
  if(stateInFlight)return;
  stateInFlight=true;
  try{S=await get("/api/state");
    fxOnline();
    if(!instrument&&S.last_manual&&S.last_manual.instrument)
      instrument=S.last_manual.instrument;
    render()}
  catch(e){const st=$("chState");st.textContent="app offline";st.className="chip bad";
    fxOffline()}
  finally{stateInFlight=false}}

/* ---- open / close effects ----
   Rain: a canvas overlay for ~1.2 s on the first open of a browser
   session, then fades out and is removed (a reload mid-day does not
   replay it). TV-off: when the app stops answering after having been
   online — the trading window closed — the page collapses to a line, the
   line to a dot. Both are skipped under prefers-reduced-motion, both are
   overlays, nothing else on the page is touched. */
const FX_REDUCED=matchMedia&&matchMedia("(prefers-reduced-motion: reduce)").matches;
let fxSeenOnline=false,fxOfflineShown=false;
function fxRain(){
  const cv=$("fxrain");if(!cv)return;
  let seen=false;try{seen=sessionStorage.getItem("st-fx-rain")==="1"}catch(e){}
  if(seen||FX_REDUCED){cv.remove();return}
  try{sessionStorage.setItem("st-fx-rain","1")}catch(e){}
  const ctx=cv.getContext("2d");const W=cv.width=innerWidth,H=cv.height=innerHeight;
  const fs=14,cols=Math.ceil(W/fs);
  const y=Array.from({length:cols},()=>Math.random()*H/fs|0);
  const spd=Array.from({length:cols},()=>0.6+Math.random()*0.9);
  const G="01ABCDEFGHJKLMNPQRSTUVWXYZ23456789$#@%&+=*<>/|";
  const t0=performance.now(),dur=1250;
  ctx.fillStyle="#080b11";ctx.fillRect(0,0,W,H);ctx.font=fs+"px ui-monospace,Menlo,Consolas,monospace";
  function tick(){
    const el=performance.now()-t0;
    ctx.fillStyle="rgba(8,11,17,0.22)";ctx.fillRect(0,0,W,H);
    for(let i=0;i<cols;i++){
      if(Math.random()<el/dur*0.6)continue;              // thin out toward the end
      const ch=G[Math.random()*G.length|0],x=i*fs,yy=(y[i]|0)*fs;   // whole cells: no half-overlapped glyphs
      ctx.fillStyle="#2fbf84";ctx.fillText(ch,x,yy-fs);
      ctx.fillStyle="#e8fff3";ctx.fillText(ch,x,yy);
      y[i]+=spd[i];if(y[i]*fs>H+fs*4)y[i]=-Math.random()*20}
    if(el<dur)requestAnimationFrame(tick);
    else{cv.classList.add("out");setTimeout(()=>cv.remove(),500)}}
  requestAnimationFrame(tick)}
function fxOffline(){
  if(!fxSeenOnline||fxOfflineShown||FX_REDUCED)return;
  fxOfflineShown=true;$("fxtv").classList.add("on")}
function fxOnline(){
  fxSeenOnline=true;
  if(fxOfflineShown){fxOfflineShown=false;$("fxtv").classList.remove("on")}}
fxRain();

async function refreshLive(){
  if(liveInFlight)return;
  liveInFlight=true;
  try{L=await get("/api/live");
    // Outside the panel guards: the tables only redraw when their data
    // changes, but this timestamp must keep ticking so a frozen table is
    // visibly "unchanged" rather than "stopped".
    $("liveHint").textContent="updated "+new Date(L.ts*1000).toLocaleTimeString()+
      (L.stale?" · stale":"");
    if(!modalOpen){renderTiles();renderAccounts();renderPositions()}
    if(S)renderChips()}
  catch(e){$("liveHint").textContent="NinjaTrader link lost"}
  finally{liveInFlight=false}}

/* After a click NinjaTrader's state is about to change: poll the live
   view every 400ms for a few seconds so the fill or close shows the
   moment the app sees it, instead of on the next 2s tick. The live read
   is served from the app's shared snapshot stream, so this costs
   NinjaTrader nothing. */
function liveBurst(){burstUntil=performance.now()+6000;refreshLive()}
setInterval(()=>{if(performance.now()<burstUntil)refreshLive()},400);

/* ---- wiring ---- */
$("sideB").onclick=()=>setSide("long");
$("sideS").onclick=()=>setSide("short");
$("typeM").onclick=()=>setType("market");
$("typeL").onclick=()=>setType("limit");
$("qtyMinus").onclick=()=>bumpQty(-1);
$("qtyPlus").onclick=()=>bumpQty(1);
$("tQty").oninput=()=>{renderQty();note()};
$("tPrice").oninput=note;
$("instrSearch").oninput=renderPicker;
$("submit").onclick=submitOrder;
$("btnPause").onclick=()=>api("/api/pause",{paused:!S.paused});
$("btnFlatten").onclick=()=>{if(confirm("Flatten ALL positions on every managed account?"))
  api("/api/close_all",{})};
$("btnReconnect").onclick=()=>api("/api/reconnect",{});
$("btnMicro").onclick=()=>api("/api/micro",{});
$("btnResetVerify").onclick=()=>api("/api/reset_verify",{});
$("btnResetPnl").onclick=()=>{if(confirm("Reset session P&L and re-snapshot balances?"))
  api("/api/reset_pnl",{})};
$("btnStrategy").onclick=()=>{if(S)strategyModal()};
$("tabTrade").onclick=()=>showView("trade");
$("tabPnl").onclick=()=>showView("pnl");
$("pmPrev").onclick=()=>pnlNav(-1);
$("pmNext").onclick=()=>pnlNav(1);
$("pmToday").onclick=()=>pnlNav(0);
$("pmRebuild").onclick=async()=>{
  const m=P.month||localMonth();
  const last=new Date(Number(m.slice(0,4)),Number(m.slice(5,7)),0).getDate();
  if(!confirm("Rebuild every trade row of "+monthLabel(m)+" from NinjaTrader's log?\n\n"+
    "Rows are re-cut from the fills NinjaTrader logged (exact prices, sizes and strategies) "+
    "and reconciled to each day's recorded balance. The month file is backed up first."))return;
  const j=await api("/api/pnl_rebuild",{from:m+"-01",to:m+"-"+String(last).padStart(2,"0")},"rebuild");
  if(j&&j.ok){P.data=null;invalidate("pnl");pnlLoad()}};
addEventListener("resize",()=>{
  if(!$("viewPnl").classList.contains("hide")){invalidate("pnl");renderPnl()}});
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&modalOpen)closeModal()});

setSide("long");setType("market");renderQty();
try{if(sessionStorage.getItem("st-view")==="pnl")showView("pnl")}catch(e){}
refresh();refreshLive();
setInterval(refresh,1500);
setInterval(refreshLive,2000);
</script></body></html>
"""


# ---------- One data home: instance lock + legacy migration ----------
# With Windows and WSL runs sharing one data home, the one thing that must
# never happen is two SocketTraders writing it at once: each holds the live
# month in memory and writes it back whole, and the config is read-modify-
# write. The lock file carries a heartbeat (not a PID — a WSL PID means
# nothing to Windows and vice versa); a holder that stopped beating for
# INSTANCE_LOCK_STALE_S is a crash, not a peer, and is taken over.
INSTANCE_LOCK_NAME = ".voidorigin.lock"
INSTANCE_LOCK_STALE_S = 45.0
INSTANCE_LOCK_BEAT_S = 10.0
INSTANCE_LOCK_IGNORE_ENV = "SOCKETTRADER_IGNORE_LOCK"
_instance_lock_owned = False
_instance_lock_last_beat = 0.0
_instance_lock_id = secrets.token_hex(8)


def _instance_lock_path() -> Path:
    return CONFIG_FILE.parent / INSTANCE_LOCK_NAME


def _instance_record() -> dict:
    return {"id": _instance_lock_id, "pid": os.getpid(), "os": _platform_tag(),
            "host": socket.gethostname(), "version": __version__,
            "beat": time.time()}


def _pid_alive(pid: int) -> bool | None:
    """Whether a process of THIS OS is running; None when it cannot be told."""
    try:
        if IS_WINDOWS:
            import ctypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = k32.OpenProcess(0x1000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                # ERROR_INVALID_PARAMETER (87): no such process. Anything
                # else — ERROR_ACCESS_DENIED (5) for an elevated or another
                # user's SocketTrader above all — means it may well be
                # running, and "cannot tell" must not read as "dead": that
                # would let a second instance start against the same home.
                return False if ctypes.get_last_error() == 87 else None
            try:
                code = ctypes.c_ulong()
                if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return None
                return code.value == 259                        # STILL_ACTIVE
            finally:
                k32.CloseHandle(handle)
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except (PermissionError, OSError, ValueError, AttributeError):
        return None


def instance_lock_holder() -> dict | None:
    """The live holder of the data home, or None (absent, stale, ours).

    Liveness is the heartbeat's age, taken as the YOUNGER of the stamp
    inside the file and the file's own mtime: WSL2's clock drifts minutes
    behind the host after a sleep, and the mtime is set by the filesystem,
    so a lagging WSL holder still reads as live from Windows. A holder on
    THIS OS whose pid is gone is dead whatever its stamps say — closing a
    console window skips the release — so a relaunch is not refused."""
    path = _instance_lock_path()
    try:
        with open(path, "r", encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict) or rec.get("id") == _instance_lock_id:
        return None
    now = time.time()
    ages = []
    try:
        ages.append(now - float(rec.get("beat")))
    except (TypeError, ValueError):
        pass
    try:
        ages.append(now - os.stat(path).st_mtime)
    except OSError:
        pass
    if not ages:
        return None
    age = max(0.0, min(ages))          # a stamp from the future is "now"
    if age >= INSTANCE_LOCK_STALE_S:
        return None
    if rec.get("os") == _platform_tag() and rec.get("host") == socket.gethostname():
        try:
            if _pid_alive(int(rec.get("pid"))) is False:
                return None
        except (TypeError, ValueError):
            pass
    return rec


def acquire_instance_lock() -> tuple[bool, str]:
    """Claim the data home. (False, why) when another SocketTrader holds it."""
    global _instance_lock_owned, _instance_lock_last_beat
    holder = instance_lock_holder()
    if holder and not os.environ.get(INSTANCE_LOCK_IGNORE_ENV):
        where = f"{holder.get('os', '?')} pid {holder.get('pid', '?')}"
        return False, (f"another SocketTrader ({where}) is already running against "
                       f"{CONFIG_FILE.parent} — close it first (it stops counting as "
                       f"live {int(INSTANCE_LOCK_STALE_S)} s after it exits or dies). "
                       f"Set {INSTANCE_LOCK_IGNORE_ENV}=1 to override.")
    try:
        _write_atomic(_instance_lock_path(), json.dumps(_instance_record()), ".stlock")
    except OSError as exc:
        logger.warning(f"INSTANCE LOCK  could not be written ({exc}) — running unlocked")
        return True, ""
    _instance_lock_owned = True
    _instance_lock_last_beat = time.monotonic()
    return True, ""


def instance_lock_beat(force: bool = False) -> None:
    """Refresh the heartbeat (cheap no-op between beats)."""
    global _instance_lock_last_beat
    if not _instance_lock_owned:
        return
    if not force and time.monotonic() - _instance_lock_last_beat < INSTANCE_LOCK_BEAT_S:
        return
    try:
        _write_atomic(_instance_lock_path(), json.dumps(_instance_record()), ".stlock")
    except OSError as exc:
        logger.warning(f"INSTANCE LOCK  heartbeat failed ({exc})")
    _instance_lock_last_beat = time.monotonic()


def release_instance_lock() -> None:
    global _instance_lock_owned
    if not _instance_lock_owned:
        return
    _instance_lock_owned = False
    try:
        with open(_instance_lock_path(), "r", encoding="utf-8") as f:
            rec = json.load(f)
        if isinstance(rec, dict) and rec.get("id") == _instance_lock_id:
            os.unlink(_instance_lock_path())
    except (OSError, ValueError):
        pass


WSL_LEGACY_SCAN_KEY = "wsl_legacy_scanned"   # config: Windows looked inside WSL for old data (once)


def _wsl_distros_from_windows() -> list[str]:
    """Installed WSL distributions, as `wsl.exe -l -q` lists them. Its
    output is UTF-16; an absent WSL answers with an error, i.e. []."""
    wsl_exe = win_system_exe("wsl.exe")
    if not wsl_exe:
        return []
    try:
        result = subprocess.run([wsl_exe, "-l", "-q"], capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    if result.returncode != 0:
        return []
    raw = result.stdout or b""
    try:
        text = raw.decode("utf-16-le") if b"\x00" in raw else raw.decode("utf-8")
    except UnicodeDecodeError:
        return []
    return [ln.strip().lstrip("\ufeff") for ln in text.splitlines() if ln.strip().strip("\x00")]


def _wsl_legacy_homes_from_windows() -> list[Path]:
    r"""Old WSL-side installs reachable from Windows: every
    \\wsl$\<distro>\home\<user> (and /root) holding a config or P&L
    folder. Touching \\wsl$ starts a stopped distribution, so the caller
    does this once and records it."""
    found: list[Path] = []
    for distro in _wsl_distros_from_windows():
        base = Path(f"\\\\wsl$\\{distro}")
        roots: list[Path] = []
        try:
            home = base / "home"
            if home.is_dir():
                roots.extend(p for p in home.iterdir() if p.is_dir())
            roots.append(base / "root")
        except OSError:
            continue
        for r in roots:
            try:
                if (r / ".voidorigin_config.json").is_file() or (r / ".voidorigin_pnl").is_dir() \
                        or (r / ".voidorigin_pnl_history.json").is_file():
                    found.append(r)
            except OSError:
                continue
    return found


def migrate_legacy_home() -> list[str]:
    """Fold pre-shared-home installs into the data home, once.

    From WSL that is its own /home/<you>; from Windows it is every WSL
    distribution's /home/<user> reached through the \\wsl$ share (looked at once,
    then remembered in the config), so whichever side starts first after
    the upgrade brings the other's history in. The shared config, when it
    exists, is kept as is (the Windows side is the one that was in use) and
    the WSL copy is set aside; P&L months are MERGED day by day and trade
    by trade, so the calendar shows both machines' history. Old files are
    renamed `.migrated`, never deleted — a trading record is not something
    a migration eats. Returns the lines to show the operator."""
    sources: list[Path] = []
    scanned_wsl = False
    if IS_WSL:
        legacy = Path.home()
        try:
            if legacy.resolve() != DATA_HOME.resolve():
                sources.append(legacy)
        except OSError:
            pass
    elif IS_WINDOWS:
        if not load_config().get(WSL_LEGACY_SCAN_KEY):
            sources.extend(_wsl_legacy_homes_from_windows())
            scanned_wsl = True
    notes: list[str] = []
    for legacy in sources:
        notes.extend(_migrate_legacy_from(legacy, adopt_config=IS_WSL))
    if scanned_wsl:
        cfg = load_config()
        cfg[WSL_LEGACY_SCAN_KEY] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        save_config(cfg)
    return notes


def _migrate_legacy_from(legacy: Path, adopt_config: bool = True) -> list[str]:
    """Fold one old install directory into the data home (see above).

    `adopt_config=False` (the Windows side reading WSL distributions) merges
    the P&L history only: a config is the trust root — signal server, auth
    token, order folder, bridge secret — and a file found inside some WSL
    distribution is not something to start trading from unseen. It is set
    aside next to its origin with a note telling the operator where it is."""
    notes: list[str] = []
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")

    old_cfg = legacy / ".voidorigin_config.json"
    if old_cfg.is_file():
        set_aside = False
        if CONFIG_FILE.exists():
            notes.append(f"kept the shared config at {CONFIG_FILE}; the WSL copy was set aside")
            set_aside = True
        elif not adopt_config:
            # Not adopted, so not renamed either: an old WSL-side install
            # that is still started now and then keeps its own config.
            notes.append(f"a WSL config was found at {old_cfg} — NOT adopted (review it by hand; "
                         "the Windows side keeps its own settings)")
        else:
            try:
                with open(old_cfg, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
            except (OSError, ValueError) as exc:
                notes.append(f"WSL config could not be read ({exc}) — left in place")
                cfg = None
            if isinstance(cfg, dict):
                if save_config(_sanitize_cfg(cfg)):
                    notes.append(f"moved the WSL config to {CONFIG_FILE}")
                    set_aside = True
                else:
                    notes.append(f"WSL config could NOT be written to {CONFIG_FILE} — "
                                 "left in place; nothing else was migrated")
                    return notes
            elif cfg is not None:
                notes.append("WSL config is not a JSON object — left in place")
        if set_aside:
            # Only once the shared home holds a config: the old file is the
            # only copy of the token and accounts until then.
            try:
                old_cfg.rename(old_cfg.with_name(f"{old_cfg.name}.migrated-{stamp}"))
            except OSError:
                pass

    merged_rows = 0
    months: set[str] = set()
    skipped: list[str] = []

    def fold(month: str, days: dict):
        nonlocal merged_rows
        if not _PNL_SHARD_RE.match(month) or not isinstance(days, dict):
            return
        if not _pnl_shard_readable(month):
            # The shared month exists but will not parse: it is a damaged
            # record, not an empty one, and merging "into" it would replace
            # the Windows side's trades with the WSL rows alone.
            skipped.append(month)
            return
        target = _pnl_read_shard(month)
        added = _pnl_merge_days(target, days)
        if added or not _pnl_shard(month).exists():
            if _pnl_write_shard(month, json.dumps({"v": 2, "days": target})):
                merged_rows += added
                months.add(month)

    old_dir = legacy / ".voidorigin_pnl"
    if old_dir.is_dir():
        for shard in sorted(old_dir.glob("*.json")):
            if not _PNL_SHARD_RE.match(shard.stem):
                continue
            try:
                with open(shard, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError) as exc:
                notes.append(f"{shard.name} could not be read ({exc}) — not merged; it "
                             "moves with the .migrated folder")
                continue
            fold(shard.stem, (data or {}).get("days") or {})
        corr = old_dir / PNL_CORRECTIONS_FILE
        if corr.is_file() and not (PNL_DIR / PNL_CORRECTIONS_FILE).exists():
            try:
                shutil.copy2(corr, PNL_DIR / PNL_CORRECTIONS_FILE)
            except OSError:
                pass
        try:
            old_dir.rename(old_dir.with_name(f"{old_dir.name}.migrated-{stamp}"))
        except OSError:
            pass

    old_hist = legacy / ".voidorigin_pnl_history.json"
    if old_hist.is_file():
        try:
            with open(old_hist, "r", encoding="utf-8") as f:
                data = json.load(f)
            by_month: dict[str, dict] = {}
            for date, rec in ((data or {}).get("days") or {}).items():
                if isinstance(date, str) and len(date) >= 7:
                    by_month.setdefault(date[:7], {})[date] = rec
            for month, days in by_month.items():
                fold(month, days)
            old_hist.rename(old_hist.with_name(f"{old_hist.name}.migrated-{stamp}"))
        except (OSError, ValueError) as exc:
            notes.append(f"{old_hist.name} could not be migrated ({exc}) — left in place")

    if months:
        notes.append(f"merged WSL P&L history into {PNL_DIR}: {len(months)} month(s), "
                     f"{merged_rows} new record(s)")
    if skipped:
        notes.append(f"NOT merged — the shared file for {', '.join(sorted(set(skipped)))} is "
                     f"damaged; repair it, then merge the WSL copy from the .migrated folder")
    for line in notes:
        logger.info(f"DATA HOME  {line}")
    return notes


# ---------- Main ----------
async def main():
    global output_directory, active_account, atm_strategy, follow_publisher_strategy, nt_port
    global follower_accounts, roundrobin_accounts, micro_mode, micro_map, atm_aliases

    # The lock comes first: a WSL launch while the Windows instance is live
    # must not touch the month that instance holds in memory, not even to
    # migrate into it.
    apply_windows_app_identity()
    disable_console_quick_edit()
    ok, why = acquire_instance_lock()
    if not ok:
        print(Fore.RED + f"\n  ✖  {why}\n" + Style.RESET_ALL)
        logger.error(f"INSTANCE LOCK  refused to start: {why}")
        _hold_window_open("SocketTrader is already running — this window can be closed.")
        return
    # Only the instance that owns the lock holds the installer's AppMutex.
    # Taken before the lock, a refused "already running" window left open
    # would hold it too, and a silent Setup (the in-app update) then quits
    # at its running-app check with nothing installed.
    _hold_app_mutex()
    report_last_update_attempt()
    notes = migrate_legacy_home()
    fx_matrix_rain()
    for line in notes:
        print(Fore.CYAN + f"  ↻  {line}" + Style.RESET_ALL)

    token, cfg = setup()
    instance_lock_beat(force=True)      # setup() can sit at a prompt longer than the stale window
    install_console_close_handler()     # the X on the console window: orderly stop + switch-off effect
    active_account = sanitize_ati(str(cfg.get("account") or "").strip())
    follower_accounts = cfg_account_list(cfg.get("follower_accounts", []), exclude=active_account)
    roundrobin_accounts = sanitize_roundrobin(
        cfg.get("roundrobin_accounts", []), active_account, follower_accounts)
    atm_strategy = str(cfg.get("atm_strategy") or "NQ_Med").strip() or "NQ_Med"
    follow_publisher_strategy = bool(cfg.get("follow_publisher_strategy", False))
    raw_aliases = cfg.get("atm_aliases")
    atm_aliases = ({str(k).strip(): str(v).strip() for k, v in raw_aliases.items()
                    if str(k).strip() and str(v).strip()}
                   if isinstance(raw_aliases, dict) else {})
    micro_mode = bool(cfg.get("micro_mode", False))
    micro_map = load_micro_map(cfg)
    nt_port = cfg_port(cfg.get("nt_port", 36973), 36973)
    strategy_symbols.clear()
    strategy_symbols.update(load_strategy_symbols(cfg))
    if strategy_symbols:
        logger.info(f"STRATEGY FILTERS LOADED  {strategy_symbols}")
    pub_strategies_seen.clear()
    pub_strategies_seen.extend(
        sanitize_ati(str(s).strip()) for s in (cfg.get("strategies_seen") or [])
        if isinstance(s, str) and sanitize_ati(str(s).strip()))
    del pub_strategies_seen[MAX_SEEN_STRATEGIES:]
    account_profiles.clear()
    account_profiles.update(load_account_profiles(cfg))
    if account_profiles:
        logger.info(f"PROFILES LOADED  accounts={sorted(account_profiles)}")
        log_profile_digest("loaded from " + str(CONFIG_FILE))
    _restore_replay_guard(cfg)
    if _recent_signal_ids or _recent_fired:
        logger.info(f"REPLAY GUARD RESTORED  ids={len(_recent_signal_ids)}  "
                    f"fired={len(_recent_fired)}")
    _restore_fast_retry(cfg)
    if _quick_retry_s != QUICK_RETRY_S:
        logger.info(f"FAST RETRY RESTORED  wait={_quick_retry_s}s")
    load_front_months(cfg)
    if front_months:
        logger.info(f"FRONT MONTHS LOADED  {len(front_months)} roots "
                    f"(synced {_front_months_date or 'unknown'}) — bridge "
                    "refresh replaces on connect; calendar guards staleness")
    # Live-monitor settings, then the files the AddOn reads (token, port,
    # bind) — the folder and the port must be known before they are written.
    bridge_startup(cfg)

    # One NinjaTrader state stream for everything that reads it — started
    # before the web UI so its first poll has a dump to answer with.
    start_snapshot_poller()
    web_url = start_web_ui(asyncio.get_running_loop(), cfg)
    if web_url:
        print(Fore.CYAN + f"  🌐  Web UI  →  {web_url}" + Style.RESET_ALL)

    while True:
        global _kb_stop
        _kb_stop = False
        shutdown.clear()
        reconnect_event.clear()

        tasks = [
            asyncio.create_task(listen(token)),
            asyncio.create_task(keyboard_loop()),
            asyncio.create_task(pause_indicator()),
            asyncio.create_task(balance_monitor()),
            asyncio.create_task(live_bridge_task()),
            asyncio.create_task(pnl_tracker_task()),
            asyncio.create_task(bracket_guard_task()),
            asyncio.create_task(update_check_task()),
        ]

        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)

        # Stop keyboard thread so it releases stdin for input()
        _kb_stop = True
        shutdown.set()

        # Take the web server down FIRST. Any request that arrives after the
        # loop stops would block its thread waiting for work the loop will
        # never run, and the browser polls twice a second — so this is the
        # difference between quitting instantly and quitting in ~20s.
        stop_web_ui()

        # Cancel remaining tasks — including in-flight deferred profile
        # legs (delayed/staggered entries) — and wait for threads to drain
        leg_tasks = list(_leg_tasks)
        for t in list(pending) + leg_tasks:
            t.cancel()
        await asyncio.gather(*pending, *leg_tasks, return_exceptions=True)

        # Check if auth failed
        result = None
        for t in done:
            try:
                result = t.result()
            except Exception:
                pass

        if result == "auth_failed":
            # Re-prompt for token — stdin is now free
            show_cursor()
            cfg = load_config()
            token = ask_token(cfg, force=True)
            cfg["token"] = token
            save_config(cfg)
            print(Fore.GREEN + "  ✔  Token updated. Reconnecting..." + Style.RESET_ALL)
            continue
        else:
            break

    stop_web_ui()
    stop_snapshot_poller()
    try:
        config_flush_pending()          # a save the disk refused earlier gets its last chance
    except Exception:
        pass
    release_instance_lock()


def print_exit_summary():
    unpin_layout()
    try:
        fx_tv_off()
    except Exception:
        pass            # a cosmetic must never block the exit path
    clear()
    show_cursor()
    log_str = str(LOG_FILE)
    inner = 41  # fixed box inner width (45 total - 4 for │  ...│)
    print(f"\r\033[K" + Fore.CYAN + f"\n\r\033[K  ┌─ SESSION SUMMARY ─────────────────────────┐" + Style.RESET_ALL)
    sig_text = f"Signals received: {signal_count}"[:inner]
    print(f"\r\033[K" + Fore.CYAN + f"  │  {sig_text.ljust(inner)}│" + Style.RESET_ALL)
    # Show final P&L from cached balance (no ATI call on exit)
    if active_account and active_account in session_start_balances:
        final_bal = session_current_balances.get(active_account)
        if final_bal is not None:
            pnl = session_pnl(active_account, final_bal)
            pnl_str = f"${pnl:+,.2f}"
            pnl_color = Fore.GREEN if pnl >= 0 else Fore.RED
            pnl_line = f"Session P&L: {pnl_str}"[:inner]
            print(f"\r\033[K" + Fore.CYAN + f"  │  " + pnl_color + f"{pnl_line.ljust(inner)}" + Fore.CYAN + f"│" + Style.RESET_ALL)
    log_line = f"Log: {log_str}"[:inner]
    print(f"\r\033[K" + Fore.CYAN + f"  │  {log_line.ljust(inner)}│" + Style.RESET_ALL)
    print(f"\r\033[K" + Fore.CYAN + f"  └───────────────────────────────────────────┘" + Style.RESET_ALL)
    logger.info(f"SESSION END  signals={signal_count}")


if __name__ == "__main__":
    logger.info(f"SESSION START  v{__version__} ({'installed app' if FROZEN else 'script'}, {sys.platform})")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    finally:
        # Restore terminal before printing summary
        if os.name != "nt" and _saved_termios is not None:
            _restore_termios()
        release_instance_lock()
        print_exit_summary()
