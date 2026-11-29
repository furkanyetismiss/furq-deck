"""Open-window switcher: list real top-level app windows and bring one to front."""
from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes
from pathlib import Path

import psutil

from . import icons, paths

log = logging.getLogger(__name__)
_user32 = ctypes.windll.user32
_dwm = ctypes.windll.dwmapi

GW_OWNER = 4
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
DWMWA_CLOAKED = 14
SW_RESTORE = 9
MAX_WINDOWS = 40
_SKIP_EXES = {"textinputhost.exe", "applicationframehost.exe", "shellexperiencehost.exe",
              "searchhost.exe", "startmenuexperiencehost.exe", "lockapp.exe"}

_user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
_EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_icon_cache: dict[str, str] = {}


def _title(hwnd: int) -> str:
    n = _user32.GetWindowTextLengthW(hwnd)
    if not n:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    _user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _cloaked(hwnd: int) -> bool:
    value = ctypes.c_int(0)
    _dwm.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value))
    return value.value != 0


def _is_app_window(hwnd: int) -> bool:
    if not _user32.IsWindowVisible(hwnd) or _user32.GetWindow(hwnd, GW_OWNER):
        return False
    if _user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
        return False
    return not _cloaked(hwnd) and bool(_title(hwnd))


def _exe_for(hwnd: int) -> str:
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        return psutil.Process(pid.value).exe()
    except (psutil.Error, OSError):
        return ""


def _icon_for_exe(exe: str) -> str:
    if not exe:
        return ""
    if exe not in _icon_cache:
        try:
            paths.USER_ICONS.mkdir(parents=True, exist_ok=True)
            _icon_cache[exe] = icons.extract_icon(exe, paths.USER_ICONS)
        except Exception:
            log.debug("no icon for %s", exe, exc_info=True)
            _icon_cache[exe] = ""
    return _icon_cache[exe]


def _handles() -> list[int]:
    found: list[int] = []

    def collect(hwnd, _lp):
        if _is_app_window(hwnd):
            found.append(hwnd)
        return True

    _user32.EnumWindows(_EnumProc(collect), 0)
    return found


def list_windows() -> list[dict]:
    """[{hwnd, title, app, icon}] in Z-order (front-most first)."""
    result = []
    for hwnd in _handles():
        exe = _exe_for(hwnd)
        if Path(exe).name.lower() in _SKIP_EXES:
            continue
        result.append({"hwnd": hwnd, "title": _title(hwnd)[:80],
                       "app": Path(exe).stem if exe else "", "icon": _icon_for_exe(exe)})
        if len(result) >= MAX_WINDOWS:
            break
    return result


GAME_PATH_MARKERS = ("\\steamapps\\common\\", "\\epic games\\", "\\xboxgames\\")


def foreground_exe() -> str:
    """Full exe path of the window the user is looking at ("" if unknown)."""
    hwnd = _user32.GetForegroundWindow()
    return _exe_for(hwnd) if hwnd else ""


def match_auto_page(exe_path: str, pages: list[dict]) -> str | None:
    """First page whose `auto` list matches the exe (name, or @games for game folders)."""
    if not exe_path:
        return None
    lowered = exe_path.lower()
    name = Path(exe_path).name.lower()
    is_game = any(marker in lowered for marker in GAME_PATH_MARKERS)
    for page in pages:
        for rule in page.get("auto", []):
            rule_l = rule.lower()
            if (rule_l == "@games" and is_game) or rule_l in (name, Path(name).stem):
                return page["id"]
    return None


def focus(hwnd: int) -> None:
    """Bring a listed window to the front (restoring it if minimised)."""
    from .actions import send_keys
    if hwnd not in _handles():
        raise ValueError("pencere artık açık değil")
    if _user32.IsIconic(hwnd):
        _user32.ShowWindow(hwnd, SW_RESTORE)
    # Windows only lets the process that received the last input steal focus;
    # a synthetic Alt tap satisfies that rule (best-effort if an elevated window has focus).
    try:
        send_keys(["alt"])
    except OSError:
        pass
    if not _user32.SetForegroundWindow(hwnd):
        raise ValueError("pencere öne getirilemedi")


# ---------------------------------------------------------------- window operations
WS_EX_TOPMOST = 0x00000008
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
SWP_NOZORDER = 0x0004
SW_MAXIMIZE = 3
MONITOR_DEFAULTTONEAREST = 2


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


_MonEnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                  ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
_user32.SetWindowPos.argtypes = [wintypes.HWND, ctypes.c_ssize_t, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, wintypes.UINT]
_user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
_user32.MonitorFromWindow.restype = wintypes.HMONITOR
_user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.IsZoomed.argtypes = [wintypes.HWND]


def _monitor_work_rects() -> list[tuple[int, wintypes.RECT]]:
    mons: list[tuple[int, wintypes.RECT]] = []

    def cb(hmon, _dc, _rc, _lp):
        info = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
        if _user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            mons.append((int(hmon), info.rcWork))
        return True

    _user32.EnumDisplayMonitors(None, None, _MonEnumProc(cb), 0)
    return sorted(mons, key=lambda item: (item[1].left, item[1].top))


def foreground_topmost() -> bool:
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return False
    return bool(_user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST)


def window_op(op: str) -> str:
    """Operate on the foreground window: always_on_top, move_monitor, snap_left/right, maximize."""
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        raise ValueError("aktif pencere yok")
    if op == "always_on_top":
        is_top = bool(_user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST)
        target = HWND_NOTOPMOST if is_top else HWND_TOPMOST
        _user32.SetWindowPos(hwnd, target, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        return "Sabitleme kaldırıldı" if is_top else "Pencere üste sabitlendi"
    if op == "maximize":
        _user32.ShowWindow(hwnd, SW_RESTORE if _user32.IsZoomed(hwnd) else SW_MAXIMIZE)
        return "Pencere boyutu değiştirildi"
    mons = _monitor_work_rects()
    if not mons:
        raise ValueError("monitör bulunamadı")
    cur_hmon = int(_user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST))
    cur_idx = next((i for i, (hm, _) in enumerate(mons) if hm == cur_hmon), 0)
    cur_rc = mons[cur_idx][1]
    if op == "move_monitor":
        if len(mons) < 2:
            raise ValueError("ikinci monitör bulunamadı")
        nxt_rc = mons[(cur_idx + 1) % len(mons)][1]
        was_max = bool(_user32.IsZoomed(hwnd))
        if was_max:
            _user32.ShowWindow(hwnd, SW_RESTORE)
        rc = wintypes.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(rc))
        w = min(rc.right - rc.left, nxt_rc.right - nxt_rc.left)
        h = min(rc.bottom - rc.top, nxt_rc.bottom - nxt_rc.top)
        rx = (rc.left - cur_rc.left) / max(1, cur_rc.right - cur_rc.left)
        ry = (rc.top - cur_rc.top) / max(1, cur_rc.bottom - cur_rc.top)
        nx = int(nxt_rc.left + rx * max(0, (nxt_rc.right - nxt_rc.left) - w))
        ny = int(nxt_rc.top + ry * max(0, (nxt_rc.bottom - nxt_rc.top) - h))
        _user32.SetWindowPos(hwnd, 0, nx, ny, w, h, SWP_NOZORDER)
        if was_max:
            _user32.ShowWindow(hwnd, SW_MAXIMIZE)
        return "Diğer monitöre taşındı"
    if op in ("snap_left", "snap_right"):
        if _user32.IsZoomed(hwnd):
            _user32.ShowWindow(hwnd, SW_RESTORE)
        half = (cur_rc.right - cur_rc.left) // 2
        x = cur_rc.left if op == "snap_left" else cur_rc.left + half
        _user32.SetWindowPos(hwnd, 0, x, cur_rc.top, half, cur_rc.bottom - cur_rc.top, SWP_NOZORDER)
        return "Sola yaslandı" if op == "snap_left" else "Sağa yaslandı"
    raise ValueError(f"bilinmeyen pencere işlemi: {op!r}")
