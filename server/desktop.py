"""Furq! deck desktop app: tray icon + editor window + the phone server.

Threads:
  - main:   pywebview editor window (needs a single-threaded COM apartment)
  - server: uvicorn + all deck modules, imported there under a multithreaded
            apartment (WinRT media reads hang in an STA without a message pump)
  - tray:   pystray icon (its own thread)
"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
import time
import urllib.request
import winreg
from pathlib import Path

APP_NAME = "Furq! deck"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "Furq Deck"
PORT = 8765
EDITOR_URL = f"http://127.0.0.1:{PORT}/admin"
ACCENT = (64, 224, 208)

log = logging.getLogger("furqdeck")


# ---------------------------------------------------------------- single instance
def already_running() -> bool:
    """Named mutex: a second launch just opens the editor of the running one."""
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\FurqDeckSingleton")
    return ctypes.windll.kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


# ---------------------------------------------------------------- autostart
def launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    return f'"{pythonw}" "{Path(__file__).resolve()}" --minimized'


def autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, RUN_VALUE)
            return True
    except OSError:
        return False


def set_autostart(enabled: bool) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass


# ---------------------------------------------------------------- firewall
FIREWALL_RULE = "Furq! deck"
DISCOVERY_PORT = 8766


def _norm_path(s: str) -> str:
    return s.replace("İ", "i").replace("I", "i").lower()


def firewall_rule_exists() -> bool:
    """True only if an allow rule names *this* exe path (the exe may have been moved)."""
    import subprocess
    result = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={FIREWALL_RULE}", "verbose"],
                            capture_output=True, creationflags=0x08000000)  # CREATE_NO_WINDOW
    if result.returncode != 0:
        return False
    output = _norm_path(result.stdout.decode("oem", errors="ignore"))
    return _norm_path(sys.executable) in output


def ensure_firewall() -> None:
    """Phones must reach this exe on the LAN. Windows' first-run prompt is easy to
    dismiss, which silently creates *block* rules, so ask once and fix it with UAC:
    drop Windows' auto rules for this exe and allow TCP 8765 + UDP 8766 from
    private LAN ranges (RFC 1918) so mesh/dual-band routers work reliably."""
    if not getattr(sys, "frozen", False) or firewall_rule_exists():
        return
    answer = ctypes.windll.user32.MessageBoxW(
        None,
        "Telefonun bu bilgisayara bağlanabilmesi için Windows Güvenlik Duvarı'nda izin gerekiyor.\n\n"
        "İzin sadece yerel ağdaki (ev/ofis Wi-Fi) cihazlara verilir. Şimdi ayarlansın mı?\n"
        "(Windows yönetici onayı isteyecek.)",
        APP_NAME, 0x24)  # MB_YESNO | MB_ICONQUESTION
    if answer != 6:  # IDYES
        return
    exe = sys.executable
    auto_rule = Path(exe).name.lower()
    lan_ranges = "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
    commands = " & ".join([
        f'netsh advfirewall firewall delete rule name="{auto_rule}"',
        f'netsh advfirewall firewall delete rule name="{Path(exe).stem}"',
        f'netsh advfirewall firewall add rule name="{FIREWALL_RULE}" dir=in action=allow program="{exe}" '
        f'protocol=TCP localport={PORT} remoteip={lan_ranges} profile=any',
        f'netsh advfirewall firewall add rule name="{FIREWALL_RULE}" dir=in action=allow program="{exe}" '
        f'protocol=UDP localport={DISCOVERY_PORT} remoteip={lan_ranges} profile=any',
    ])
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", f"/c {commands}", None, 0)
    if rc <= 32:
        log.warning("firewall setup was cancelled or failed (code %s)", rc)


# ---------------------------------------------------------------- server thread
def run_server(ready: threading.Event, failed: list[str]) -> None:
    sys.coinit_flags = 0  # MTA for this thread, set before deck imports comtypes
    try:
        import uvicorn

        from deck.app import create_app
        app = create_app(port=PORT)
        config = uvicorn.Config(app, host="0.0.0.0", port=PORT, log_level="warning", log_config=None)
        server = uvicorn.Server(config)
        threading.Thread(target=_signal_when_up, args=(ready,), daemon=True).start()
        server.run()
    except Exception as exc:  # surfaced to the user by the main thread
        log.exception("server failed")
        failed.append(str(exc))
        ready.set()


def _signal_when_up(ready: threading.Event) -> None:
    for _ in range(120):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/info", timeout=1).read()
            ready.set()
            return
        except OSError:
            time.sleep(0.5)
    ready.set()


# ---------------------------------------------------------------- tray
def tray_image():
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((2, 2, 62, 62), radius=16, fill=ACCENT + (255,))
    try:
        font = ImageFont.truetype("segoeuib.ttf", 30)
    except OSError:
        font = ImageFont.load_default()
    d.text((32, 33), "F!", fill=(15, 42, 42, 255), font=font, anchor="mm")
    return img


def start_tray(show_editor, quit_app):
    import pystray

    def toggle_autostart(icon, item):
        set_autostart(not autostart_enabled())

    menu = pystray.Menu(
        pystray.MenuItem("Düzenleyiciyi aç", lambda icon, item: show_editor(), default=True),
        pystray.MenuItem("Windows ile başlat", toggle_autostart, checked=lambda item: autostart_enabled()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Çıkış", lambda icon, item: quit_app()),
    )
    icon = pystray.Icon("furqdeck", tray_image(), APP_NAME, menu)
    icon.run_detached()
    return icon


# ---------------------------------------------------------------- main
def main() -> None:
    minimized = "--minimized" in sys.argv
    data_dir = Path(os.environ.get("APPDATA", Path.home())) / "Furq Deck"
    data_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=data_dir / "furqdeck.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if already_running():
        import webbrowser
        webbrowser.open(EDITOR_URL)
        return

    ensure_firewall()
    ready, failed = threading.Event(), []
    threading.Thread(target=run_server, args=(ready, failed), daemon=True, name="server").start()
    ready.wait(timeout=60)
    if failed:
        ctypes.windll.user32.MessageBoxW(None, f"Sunucu başlatılamadı:\n{failed[0]}\n\nBaşka bir Furq! deck açık olabilir.",
                                         APP_NAME, 0x10)
        return

    import webview
    window = webview.create_window(APP_NAME, EDITOR_URL, width=1280, height=820, min_size=(900, 600), hidden=minimized)
    state = {"quitting": False}

    def on_closing():
        if state["quitting"]:
            return True
        window.hide()  # closing the window keeps the deck running in the tray
        return False

    def show_editor():
        window.show()
        window.restore()

    def quit_app():
        state["quitting"] = True
        tray.stop()
        window.destroy()

    window.events.closing += on_closing
    tray = start_tray(show_editor, quit_app)
    webview.start(private_mode=False, storage_path=str(data_dir / "webview"))
    os._exit(0)  # stop the daemon server thread immediately


if __name__ == "__main__":
    main()
