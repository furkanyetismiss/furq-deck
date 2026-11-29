"""Windows side effects: launching, key injection, media keys, audio control.

All COM audio work runs on one dedicated worker thread (COM apartment rules).
"""
from __future__ import annotations

import ctypes
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes

log = logging.getLogger(__name__)

# ---------------------------------------------------------------- keyboard
KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1
VK = {
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "tab": 0x09,
    "enter": 0x0D, "esc": 0x1B, "space": 0x20, "printscreen": 0x2C,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "delete": 0x2E,
    **{f"f{i}": 0x6F + i for i in range(1, 25)},
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
}
MEDIA_VK = {"play_pause": 0xB3, "next": 0xB0, "prev": 0xB1}


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("_pad", ctypes.c_byte * 32)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def _key_event(vk: int, up: bool) -> _INPUT:
    flags = KEYEVENTF_KEYUP if up else 0
    return _INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=_KEYBDINPUT(vk, 0, flags, 0, 0)))


def _send(events: list[_INPUT]) -> None:
    arr = (_INPUT * len(events))(*events)
    sent = ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))
    if sent != len(events):
        raise OSError(f"SendInput sent {sent}/{len(events)} events")


def send_keys(keys: list[str]) -> None:
    """Press keys in order, release in reverse (a chord)."""
    codes = [VK[k] for k in keys]
    _send([_key_event(c, False) for c in codes] + [_key_event(c, True) for c in reversed(codes)])


def media_key(op: str) -> None:
    vk = MEDIA_VK[op]
    _send([_key_event(vk, False), _key_event(vk, True)])


# ---------------------------------------------------------------- mouse / text
INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSE_BUTTONS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
KEYEVENTF_UNICODE = 0x0004
TYPE_KEYS = {"enter": 0x0D, "backspace": 0x08, "tab": 0x09, "esc": 0x1B, "space": 0x20,
             "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "delete": 0x2E}
MAX_MOVE = 400  # px per message, guards against garbage input
MAX_TEXT = 500


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> _INPUT:
    inp = _INPUT(type=INPUT_MOUSE)
    ctypes.memmove(ctypes.byref(inp.u), ctypes.byref(_MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)),
                   ctypes.sizeof(_MOUSEINPUT))
    return inp


def _clamp(v: float, limit: int) -> int:
    return int(max(-limit, min(limit, v)))


def mouse_move(dx: float, dy: float) -> None:
    _send([_mouse(MOUSEEVENTF_MOVE, _clamp(dx, MAX_MOVE), _clamp(dy, MAX_MOVE))])


def mouse_button(button: str, action: str = "click") -> None:
    down, up = MOUSE_BUTTONS[button]
    events = {"click": [down, up], "down": [down], "up": [up]}[action]
    _send([_mouse(f) for f in events])


def mouse_scroll(dy: float, dx: float = 0) -> None:
    events = []
    if dy:
        events.append(_mouse(MOUSEEVENTF_WHEEL, data=_clamp(dy, 1200)))
    if dx:
        events.append(_mouse(MOUSEEVENTF_HWHEEL, data=_clamp(dx, 1200)))
    if events:
        _send(events)


def type_text(text: str) -> None:
    events = []
    for ch in text[:MAX_TEXT]:
        for unit in _utf16_units(ch):
            events.append(_INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=_KEYBDINPUT(0, unit, KEYEVENTF_UNICODE, 0, 0))))
            events.append(_INPUT(type=INPUT_KEYBOARD,
                                 u=_INPUTUNION(ki=_KEYBDINPUT(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0))))
    if events:
        _send(events)


def _utf16_units(ch: str) -> list[int]:
    raw = ch.encode("utf-16-le")
    return [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]


def press_key(name: str) -> None:
    vk = TYPE_KEYS[name]
    _send([_key_event(vk, False), _key_event(vk, True)])


# ---------------------------------------------------------------- power
POWER_OPS = ("shutdown", "restart", "sleep", "lock")


def power(op: str) -> None:
    import subprocess
    if op == "lock":
        ctypes.windll.user32.LockWorkStation()
    elif op == "sleep":
        ctypes.windll.powrprof.SetSuspendState(False, False, False)
    elif op == "shutdown":
        subprocess.run(["shutdown", "/s", "/t", "5"], check=True)
    elif op == "restart":
        subprocess.run(["shutdown", "/r", "/t", "5"], check=True)
    else:
        raise ValueError(f"bad power op {op!r}")


_GENERIC_APP_TOKENS = frozenset({
    "app", "exe", "pwa", "client", "launcher", "desktop", "main", "start", "game", "helper", "host",
})


def _appsfolder_hint(target: str) -> str:
    """Extract a specific executable stem hint from a shell:AppsFolder target, or '' if generic."""
    rest = target.split("\\", 1)[1] if "\\" in target else ""
    if not rest:
        return ""
    part = rest.split("!")[-1].rsplit("\\", 1)[-1]
    if part.lower().endswith(".exe"):
        part = part[:-4]
    tail = part.rsplit(".", 1)[-1]
    key = re.sub(r"[^a-z0-9]", "", tail.lower())
    if len(key) < 4 or key in _GENERIC_APP_TOKENS:
        return ""
    return key


def _relaunch_running_app(hint: str) -> bool:
    """Fallback ONLY when os.startfile(target) fails: wake an already-running non-system exe by exact stem."""
    import subprocess
    from pathlib import Path
    import psutil

    if len(hint) < 4 or hint in _GENERIC_APP_TOKENS:
        return False
    for proc in psutil.process_iter(["name", "exe"]):
        try:
            pname = (proc.info.get("name") or "").lower()
            pexe = proc.info.get("exe") or ""
            if not pexe or not pname.endswith(".exe"):
                continue
            low_exe = pexe.lower()
            if "\\windows\\" in low_exe or "\\windowsapps\\" in low_exe:
                continue
            stem = re.sub(r"[^a-z0-9]", "", pname[:-4])
            if stem != hint:
                continue
            exe_path = Path(pexe)
            # Squirrel/Electron apps live in ...\app-x.y.z\App.exe with Update.exe in parent
            update_exe = exe_path.parent.parent / "Update.exe"
            if exe_path.parent.name.lower().startswith("app-") and update_exe.is_file():
                subprocess.Popen(
                    [str(update_exe), "--processStart", exe_path.name],
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            else:
                os.startfile(pexe)  # noqa: S606
            return True
        except (psutil.Error, OSError):
            continue
    return False


def launch(target: str) -> None:
    """Open a configured target (exe path, steam:// URL, URI scheme)."""
    try:
        os.startfile(target)  # noqa: S606 - target comes only from local admin config
    except OSError:
        if target.lower().startswith("shell:appsfolder\\"):
            hint = _appsfolder_hint(target)
            if hint and _relaunch_running_app(hint):
                return
        raise


# ---------------------------------------------------------------- audio
def _com_init() -> None:
    import comtypes
    comtypes.CoInitialize()


_audio = ThreadPoolExecutor(max_workers=1, thread_name_prefix="audio", initializer=_com_init)


def _endpoint(device) -> object:
    if hasattr(device, "EndpointVolume"):
        return device.EndpointVolume
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioEndpointVolume
    iface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return iface.QueryInterface(IAudioEndpointVolume)


def _speakers():
    from pycaw.pycaw import AudioUtilities
    return _endpoint(AudioUtilities.GetSpeakers())


def _mic():
    from pycaw.pycaw import AudioUtilities
    return _endpoint(AudioUtilities.GetMicrophone())


def _device_id(dev) -> str:
    return getattr(dev, "id", None) or dev.GetId()


def _devices(capture: bool) -> list[dict]:
    """Active playback (or capture) devices; `default` marks the Windows default."""
    from pycaw.constants import DEVICE_STATE, EDataFlow
    from pycaw.pycaw import AudioUtilities
    flow = EDataFlow.eCapture if capture else EDataFlow.eRender
    default = AudioUtilities.GetMicrophone() if capture else AudioUtilities.GetSpeakers()
    default_id = _device_id(default) if default else ""
    devices = AudioUtilities.GetAllDevices(flow.value, DEVICE_STATE.ACTIVE.value)
    return [{"id": d.id, "name": d.FriendlyName or "Bilinmeyen cihaz", "default": d.id == default_id}
            for d in devices]


def _outputs() -> list[dict]:
    return _devices(capture=False)


def _set_default(device_id: str, capture: bool) -> None:
    from pycaw.constants import ERole
    from pycaw.pycaw import AudioUtilities
    if device_id not in {d["id"] for d in _devices(capture)}:
        raise ValueError("bilinmeyen ses cihazı")
    AudioUtilities.SetDefaultDevice(device_id, [ERole.eConsole, ERole.eMultimedia, ERole.eCommunications])


def _set_output(device_id: str) -> None:
    _set_default(device_id, capture=False)


def _toggle_output(preferred: list[str] | None = None) -> str:
    """Switch between two configured outputs (id or name substring), or cycle all active outputs."""
    outputs = _devices(capture=False)
    if len(outputs) < 2:
        raise ValueError("geçiş için en az 2 ses çıkışı gerekli")
    candidates = outputs
    if preferred:
        matched = []
        for pref in preferred:
            pl = pref.lower()
            found = next((d for d in outputs if d["id"].lower() == pl or pl in d["name"].lower()), None)
            if found and found not in matched:
                matched.append(found)
        if len(matched) >= 2:
            candidates = matched
    cur_idx = next((i for i, d in enumerate(candidates) if d["default"]), -1)
    nxt = candidates[(cur_idx + 1) % len(candidates)]
    _set_default(nxt["id"], capture=False)
    return nxt["name"]


def _mic_level() -> float:
    """Current microphone peak 0..1 (for a live level meter)."""
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
    dev = AudioUtilities.GetMicrophone()
    raw = getattr(dev, "_dev", dev)
    meter = raw.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None)
    return float(meter.QueryInterface(IAudioMeterInformation).GetPeakValue())


def _audio_state() -> dict:
    from pycaw.pycaw import AudioUtilities
    spk = _speakers()
    state = {"volume": round(spk.GetMasterVolumeLevelScalar() * 100),
             "muted": bool(spk.GetMute()), "mic_muted": None, "apps": [], "outputs": [], "inputs": []}
    try:
        state["outputs"] = _devices(capture=False)
        state["inputs"] = _devices(capture=True)
    except Exception:
        log.warning("listing audio devices failed", exc_info=True)
    try:
        mic = _mic()
        state["mic_muted"] = bool(mic.GetMute())
        state["mic_volume"] = round(mic.GetMasterVolumeLevelScalar() * 100)
    except Exception:  # no capture device
        log.debug("no microphone", exc_info=True)
    seen: dict[str, dict] = {}
    for s in AudioUtilities.GetAllSessions():
        if not s.Process:
            continue
        name = s.Process.name().removesuffix(".exe")
        if name in seen:
            continue
        vol = s.SimpleAudioVolume
        seen[name] = {"name": name, "volume": round(vol.GetMasterVolume() * 100),
                      "muted": bool(vol.GetMute())}
    state["apps"] = sorted(seen.values(), key=lambda a: a["name"].lower())
    return state


def _set_volume(value: int) -> None:
    _speakers().SetMasterVolumeLevelScalar(max(0, min(100, value)) / 100, None)


def _toggle_mute() -> None:
    spk = _speakers()
    spk.SetMute(0 if spk.GetMute() else 1, None)


def _toggle_mic() -> None:
    mic = _mic()
    mic.SetMute(0 if mic.GetMute() else 1, None)


def _set_app_volume(name: str, value: int) -> None:
    from pycaw.pycaw import AudioUtilities
    for s in AudioUtilities.GetAllSessions():
        if s.Process and s.Process.name().removesuffix(".exe") == name:
            s.SimpleAudioVolume.SetMasterVolume(max(0, min(100, value)) / 100, None)


def audio_state() -> dict:
    return _audio.submit(_audio_state).result(timeout=5)


def set_volume(value: int) -> None:
    _audio.submit(_set_volume, value).result(timeout=5)


def toggle_mute() -> None:
    _audio.submit(_toggle_mute).result(timeout=5)


def toggle_mic() -> None:
    _audio.submit(_toggle_mic).result(timeout=5)


def set_app_volume(name: str, value: int) -> None:
    _audio.submit(_set_app_volume, name, value).result(timeout=5)


def set_output(device_id: str) -> None:
    _audio.submit(_set_output, device_id).result(timeout=5)


def toggle_output(preferred: list[str] | None = None) -> str:
    return _audio.submit(_toggle_output, preferred).result(timeout=5)


def notify_beep() -> None:
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONASTERISK)
    except Exception:
        pass


def _set_mic_volume(value: int) -> None:
    _mic().SetMasterVolumeLevelScalar(max(0, min(100, value)) / 100, None)


def set_mic_volume(value: int) -> None:
    _audio.submit(_set_mic_volume, value).result(timeout=5)


def set_input(device_id: str) -> None:
    _audio.submit(_set_default, device_id, True).result(timeout=5)


def mic_level() -> float:
    return _audio.submit(_mic_level).result(timeout=2)
