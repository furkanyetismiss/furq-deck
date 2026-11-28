"""App discovery + high-res icon extraction via the Windows Shell.

IShellItemImageFactory works for exe paths *and* Store apps
("shell:AppsFolder\\<AppUserModelID>"), so one code path covers both.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import logging
import re
import subprocess
from ctypes import wintypes
from pathlib import Path

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

log = logging.getLogger(__name__)

SIIGBF_BIGGERSIZEOK = 0x1
SIIGBF_ICONONLY = 0x4
ICON_PX = 256
APPS_PREFIX = "shell:AppsFolder\\"


class SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class IShellItemImageFactory(IUnknown):
    _iid_ = GUID("{bcc18b79-ba16-442f-80c4-8a59c30c463b}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetImage",
                  (["in"], SIZE, "size"),
                  (["in"], ctypes.c_int, "flags"),
                  (["out"], ctypes.POINTER(wintypes.HBITMAP), "phbm")),
    ]


class BITMAP(ctypes.Structure):
    _fields_ = [("bmType", ctypes.c_long), ("bmWidth", ctypes.c_long), ("bmHeight", ctypes.c_long),
                ("bmWidthBytes", ctypes.c_long), ("bmPlanes", wintypes.WORD),
                ("bmBitsPixel", wintypes.WORD), ("bmBits", ctypes.c_void_p)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


_shell32 = ctypes.windll.shell32
_gdi32 = ctypes.windll.gdi32
_user32 = ctypes.windll.user32
_shell32.SHCreateItemFromParsingName.argtypes = [
    wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
_shell32.SHCreateItemFromParsingName.restype = HRESULT
_gdi32.GetObjectW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p]
_gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                             ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
_gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
_user32.GetDC.restype = wintypes.HDC
_user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]


def _hbitmap_to_png(hbm: int, out: Path) -> None:
    from PIL import Image
    bmp = BITMAP()
    _gdi32.GetObjectW(hbm, ctypes.sizeof(bmp), ctypes.byref(bmp))
    w, h = bmp.bmWidth, bmp.bmHeight
    header = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    hdc = _user32.GetDC(None)
    try:
        if not _gdi32.GetDIBits(hdc, hbm, 0, h, buf, ctypes.byref(header), 0):
            raise OSError("GetDIBits failed")
    finally:
        _user32.ReleaseDC(None, hdc)
    Image.frombuffer("RGBA", (w, h), buf.raw, "raw", "BGRA", 0, 1).save(out, "PNG")


RPC_E_CHANGED_MODE = -2147417850


def _com_enter() -> bool:
    """Join whatever COM apartment the thread already has; True if we initialised it."""
    try:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        return True
    except OSError as exc:
        if getattr(exc, "winerror", None) == RPC_E_CHANGED_MODE:
            return False  # already STA-initialised: usable as-is
        raise


def extract_icon(parsing_name: str, icons_dir: Path) -> str:
    """Save a 256px PNG for an exe path or shell:AppsFolder\\ID; return the file name."""
    owns_com = _com_enter()
    try:
        ptr = ctypes.c_void_p()
        _shell32.SHCreateItemFromParsingName(
            parsing_name, None, ctypes.byref(IShellItemImageFactory._iid_), ctypes.byref(ptr))
        factory = ctypes.cast(ptr, ctypes.POINTER(IShellItemImageFactory))
        hbm = factory.GetImage(SIZE(ICON_PX, ICON_PX), SIIGBF_ICONONLY | SIIGBF_BIGGERSIZEOK)
        try:
            name = "app_" + hashlib.sha1(parsing_name.lower().encode()).hexdigest()[:12] + ".png"
            _hbitmap_to_png(hbm, icons_dir / name)
        finally:
            _gdi32.DeleteObject(hbm)
            factory.Release()
        return name
    finally:
        if owns_com:
            comtypes.CoUninitialize()


def icon_source_for(target: str) -> str | None:
    """Map a tile launch target to something the shell can render an icon for."""
    if target.lower().startswith(APPS_PREFIX.lower()):
        return target
    if re.match(r"^[a-zA-Z]:\\", target):
        return target
    scheme = re.match(r"^([a-zA-Z][a-zA-Z0-9+.-]*):", target)
    if scheme and scheme.group(1).lower() not in ("http", "https"):
        return _protocol_exe(scheme.group(1))
    return None


def _protocol_exe(scheme: str) -> str | None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{scheme}\shell\open\command") as key:
            cmd = winreg.QueryValue(key, None)
    except OSError:
        return None
    m = re.match(r'^\s*"([^"]+\.exe)"', cmd) or re.match(r"^\s*(\S+\.exe)", cmd, re.I)
    path = m.group(1) if m else None
    return path if path and Path(path).exists() else None


def installed_apps() -> list[dict]:
    """Start-menu apps (classic + Store) as [{name, target}]."""
    ps = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
          "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                         text=True, encoding="utf-8", timeout=20, check=True).stdout
    rows = json.loads(out or "[]")
    rows = rows if isinstance(rows, list) else [rows]
    apps = []
    for r in rows:
        app_id = r.get("AppID") or ""
        if not app_id or app_id.startswith("http"):
            continue
        apps.append({"name": r.get("Name") or app_id, "target": APPS_PREFIX + app_id})
    return sorted(apps, key=lambda a: a["name"].lower())
