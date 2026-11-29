"""FastAPI app: phone WebSocket, local-only admin API, state broadcast, discovery."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import re
import secrets
import socket
import time
import urllib.parse
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import actions, icons, paths, system, windows
from .config import ConfigError, DeckConfig, new_token
from .discovery import start_discovery
from .macros import run_macro
from .media import NowPlaying

log = logging.getLogger(__name__)
LOCAL_HOSTS = {"127.0.0.1", "::1"}
ADMIN_HEADER = "x-pcdeck-admin"
FAIL_LIMIT, FAIL_WINDOW = 5, 300  # 5 bad codes per 5 min per IP
POLL_SECONDS = 1.0
METER_SECONDS = 0.15
MAX_ICON_BYTES = 1_000_000
MAX_SCREENSAVER_BYTES = 50_000_000
ICON_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml"}
SCREENSAVER_TYPES = {
    ".mp4": "video/mp4", ".webm": "video/webm", ".gif": "image/gif",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
}
VERSION = "1.0.0"


def _phone_ui_hash() -> str:
    h = hashlib.sha1()
    for name in ("index.html", "deck.css", "deck.js"):
        p = paths.STATIC / "phone" / name
        if p.is_file():
            h.update(p.read_bytes())
    return h.hexdigest()[:10]


class Hub:
    """Connected phones + last broadcast state."""

    def __init__(self, cfg: DeckConfig) -> None:
        self.cfg = cfg
        self.clients: set[WebSocket] = set()
        self.meter_clients: set[WebSocket] = set()
        self.state: dict = {}
        self.media = NowPlaying()
        self.failures: dict[str, list[float]] = {}
        self.last_foreground = ""
        self.ui_hash = _phone_ui_hash()

    def blocked(self, ip: str) -> bool:
        now = time.time()
        hits = [t for t in self.failures.get(ip, []) if now - t < FAIL_WINDOW]
        self.failures[ip] = hits
        return len(hits) >= FAIL_LIMIT

    def record_failure(self, ip: str) -> None:
        self.failures.setdefault(ip, []).append(time.time())

    async def send(self, ws: WebSocket, message: dict) -> None:
        await ws.send_text(json.dumps(message, ensure_ascii=False))

    async def send_all(self, message: dict, targets: set[WebSocket] | None = None) -> None:
        payload = json.dumps(message, ensure_ascii=False)
        for ws in list(self.clients if targets is None else targets):
            try:
                await ws.send_text(payload)
            except Exception:
                self.clients.discard(ws)
                self.meter_clients.discard(ws)

    async def collect(self) -> dict:
        audio, perf = await asyncio.gather(asyncio.to_thread(actions.audio_state),
                                           asyncio.to_thread(system.perf))
        return {"audio": audio, "media": await self.media.snapshot(), "perf": perf}

    async def push_now(self) -> None:
        """Send fresh state immediately (after a user action)."""
        await asyncio.sleep(0.15)  # let the player/device apply the change
        self.state = await self.collect()
        await self.send_all({"type": "state", **self.state})

    async def poll_forever(self) -> None:
        while True:
            try:
                if self.clients:
                    state = await self.collect()
                    if state != self.state:
                        self.state = state
                        await self.send_all({"type": "state", **state})
                    await self.follow_foreground()
            except Exception:
                log.warning("poll failed", exc_info=True)
            await asyncio.sleep(POLL_SECONDS)

    async def follow_foreground(self) -> None:
        """Auto page: when the front app changes to one a page claims, tell phones to switch."""
        exe = await asyncio.to_thread(windows.foreground_exe)
        if exe == self.last_foreground:
            return
        self.last_foreground = exe
        page = windows.match_auto_page(exe, self.cfg.pages)
        if page:
            await self.send_all({"type": "goto", "page": page})

    async def meter_forever(self) -> None:
        while True:
            if self.meter_clients:
                try:
                    level = await asyncio.to_thread(actions.mic_level)
                    await self.send_all({"type": "meter", "level": round(level, 3)}, self.meter_clients)
                except Exception:
                    log.debug("meter failed", exc_info=True)
            await asyncio.sleep(METER_SECONDS)

    def layout(self) -> dict:
        return {"type": "layout", "ui": self.ui_hash, **self.cfg.to_public()}


# ---------------------------------------------------------------- commands
def run_tile(tile: dict) -> str | None:
    """Synchronous tile actions (run in a worker thread); optional short status message."""
    kind = tile["kind"]
    if kind == "launch":
        actions.launch(tile["target"])
    elif kind == "hotkey":
        actions.send_keys(tile["keys"])
    elif kind == "mic_toggle":
        actions.toggle_mic()
    elif kind == "mute_toggle":
        actions.toggle_mute()
    elif kind == "output_toggle":
        return actions.toggle_output(tile.get("devices"))
    elif kind == "window_op":
        return windows.window_op(tile["op"])
    elif kind == "power":
        actions.power(tile["op"])
    return None


async def press(hub: Hub, tile: dict) -> str | None:
    note = None
    if tile["kind"] == "media":
        await hub.media.control(tile["op"])
    elif tile["kind"] == "macro":
        await run_macro(tile["steps"], hub.media.control)
    else:
        note = await asyncio.to_thread(run_tile, tile)
    if tile["kind"] in ("media", "mic_toggle", "mute_toggle", "output_toggle"):
        await hub.push_now()
    return note


def _mouse(msg: dict) -> None:
    cmd = msg["cmd"]
    if cmd == "mouse_move":
        actions.mouse_move(float(msg.get("dx", 0)), float(msg.get("dy", 0)))
    elif cmd == "mouse_button":
        button, action = msg.get("button", "left"), msg.get("action", "click")
        if button not in actions.MOUSE_BUTTONS or action not in ("click", "down", "up"):
            raise ValueError("bad mouse button")
        actions.mouse_button(button, action)
    else:
        actions.mouse_scroll(float(msg.get("dy", 0)), float(msg.get("dx", 0)))


async def run_command(hub: Hub, ws: WebSocket, msg: dict) -> str | None:
    cmd = msg.get("cmd")
    if cmd == "press":
        tile = hub.cfg.find_tile(str(msg.get("id", "")))
        if tile is None:
            raise ValueError("unknown tile")
        return await press(hub, tile)
    elif cmd == "notify":
        await asyncio.to_thread(actions.notify_beep)
        return None
    elif cmd == "ping":
        await hub.send(ws, {"type": "pong"})
        return None
    elif cmd in ("mouse_move", "mouse_button", "mouse_scroll"):
        _mouse(msg)
    elif cmd == "type":
        await asyncio.to_thread(actions.type_text, str(msg.get("text", "")))
    elif cmd == "key":
        if msg.get("key") not in actions.TYPE_KEYS:
            raise ValueError("bad key")
        actions.press_key(msg["key"])
    elif cmd == "volume":
        await asyncio.to_thread(actions.set_volume, int(msg["value"]))
    elif cmd == "mic_volume":
        await asyncio.to_thread(actions.set_mic_volume, int(msg["value"]))
    elif cmd == "app_volume":
        await asyncio.to_thread(actions.set_app_volume, str(msg["name"]), int(msg["value"]))
    elif cmd in ("mute", "mic"):
        await asyncio.to_thread(actions.toggle_mute if cmd == "mute" else actions.toggle_mic)
        await hub.push_now()
    elif cmd in ("output", "input"):
        setter = actions.set_output if cmd == "output" else actions.set_input
        await asyncio.to_thread(setter, str(msg.get("device", "")))
        await hub.push_now()
    elif cmd == "media":
        await hub.media.control(str(msg.get("op")))
        await hub.push_now()
    elif cmd == "media_source":
        await hub.media.cycle_source()
        await hub.push_now()
    elif cmd == "media_pick":
        source = msg.get("source")
        hub.media.pin(str(source) if source else None)
        await hub.push_now()
    elif cmd == "meter":
        (hub.meter_clients.add if msg.get("on") else hub.meter_clients.discard)(ws)
    elif cmd == "windows":
        await hub.send(ws, {"type": "windows", "windows": await asyncio.to_thread(windows.list_windows)})
    elif cmd == "focus":
        await asyncio.to_thread(windows.focus, int(msg.get("hwnd", 0)))
    elif cmd == "monitors":
        await hub.send(ws, {"type": "monitors", "monitors": await asyncio.to_thread(system.monitors)})
    elif cmd == "brightness":
        await asyncio.to_thread(system.set_brightness, int(msg.get("index", -1)), int(msg.get("value", 0)))
    elif cmd == "set_theme":
        preset = str(msg.get("preset", "")).strip().lower()
        hub.cfg.replace_layout({
            "pages": hub.cfg.pages,
            "settings": hub.cfg.settings,
            "theme": {**hub.cfg.theme, "preset": preset, "mode": "light" if preset == "ceramic" else "dark"},
        })
        await hub.send_all(hub.layout())
    else:
        raise ValueError(f"unknown cmd {cmd!r}")


# ---------------------------------------------------------------- icons
STEAM_COVER = "https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/library_600x900.jpg"


def _download_steam_cover(appid: str) -> str:
    name = f"steam_{appid}.jpg"
    if paths.find_icon(name) is None:
        data = urllib.request.urlopen(STEAM_COVER.format(appid=appid), timeout=10).read()
        paths.USER_ICONS.mkdir(parents=True, exist_ok=True)
        (paths.USER_ICONS / name).write_bytes(data)
    return name


def _icon_for(tile: dict) -> str | None:
    """Best icon for a launch tile whose icon is missing on disk."""
    steam = re.fullmatch(r"steam://rungameid/(\d{1,10})", tile["target"])
    if steam:
        from .games import steam_games
        game = next((g for g in steam_games() if g["id"] == steam.group(1)), None)
        if game and game["icon_source"]:  # the game's own icon (logo tile), not cover art
            paths.USER_ICONS.mkdir(parents=True, exist_ok=True)
            return icons.extract_icon(game["icon_source"], paths.USER_ICONS)
        return _download_steam_cover(steam.group(1))
    source = icons.icon_source_for(tile["target"])
    if source:
        paths.USER_ICONS.mkdir(parents=True, exist_ok=True)
        return icons.extract_icon(source, paths.USER_ICONS)
    return None


def _with_icon(tile: dict) -> dict:
    """Same tile, with its app's real icon when it is a launch tile missing one."""
    if tile["kind"] == "folder":
        return {**tile, "tiles": [_with_icon(t) for t in tile["tiles"]]}
    if tile["kind"] != "launch" or paths.find_icon(tile.get("icon", "")) is not None or _is_emoji(tile.get("icon", "")):
        return tile
    try:
        found = _icon_for(tile)
    except Exception:
        log.warning("icon lookup failed for %s", tile["target"], exc_info=True)
        return tile
    return {**tile, "icon": found} if found else tile


def fill_missing_icons(cfg: DeckConfig) -> bool:
    """Give launch tiles (folders included) their app's real icon. True if anything changed."""
    pages = [{**page, "tiles": [_with_icon(t) for t in page["tiles"]]} for page in cfg.pages]
    if pages == cfg.pages:
        return False
    cfg.replace_layout({"pages": pages})
    return True


def _is_emoji(icon: str) -> bool:
    return bool(icon) and "." not in icon and len(icon) <= 4


def lan_addresses() -> list[str]:
    addrs = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith(("127.", "169.254.")):
                addrs.add(ip)
    except OSError:
        pass
    return sorted(addrs)


# ---------------------------------------------------------------- app
def create_app(config_path: Path | None = None, port: int = 8765) -> FastAPI:
    config_path = config_path or paths.CONFIG
    if config_path.exists():
        cfg = DeckConfig.load(config_path)
    else:
        from .defaults import detect_default_pages
        cfg = DeckConfig.load(config_path, default_pages=detect_default_pages())
    hub = Hub(cfg)
    own_origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    mac = system.mac_address()

    def info() -> dict:
        return {"name": cfg.settings.get("pc_name") or socket.gethostname(),
                "port": port, "version": VERSION, "mac": mac}

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        async def _fill_icons_bg() -> None:
            try:
                if await asyncio.to_thread(fill_missing_icons, cfg):
                    await hub.send_all(hub.layout())
            except Exception:
                log.warning("background icon fill failed", exc_info=True)

        tasks = [
            asyncio.create_task(_fill_icons_bg()),
            asyncio.create_task(hub.poll_forever()),
            asyncio.create_task(hub.meter_forever()),
        ]
        discovery = await start_discovery(info)
        yield
        for task in tasks:
            task.cancel()
        if discovery:
            discovery.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.hub = hub

    @app.middleware("http")
    async def admin_guard(request: Request, call_next):
        path = request.url.path
        if path.startswith(("/admin", "/api/admin")):
            host = request.client.host if request.client else ""
            if host not in LOCAL_HOSTS:
                return JSONResponse({"error": "admin is local-only"}, status_code=403)
            origin = request.headers.get("origin")
            if origin and origin not in own_origins:
                return JSONResponse({"error": "cross-origin admin request refused"}, status_code=403)
            if path.startswith("/api/admin") and request.headers.get(ADMIN_HEADER) != "1":
                # custom header forces a CORS preflight, which we never grant
                return JSONResponse({"error": "missing admin header"}, status_code=403)
        response = await call_next(request)
        if path == "/" or path.startswith(("/static", "/admin")):
            # UI updates must reach the phone's WebView immediately (never serve stale HTML/JS pairs)
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
            response.headers["Pragma"] = "no-cache"
        return response

    app.mount("/static", StaticFiles(directory=paths.STATIC), name="static")

    @app.get("/")
    async def phone_page():
        html = (paths.STATIC / "phone" / "index.html").read_text(encoding="utf-8")
        html = html.replace("/static/phone/deck.css", f"/static/phone/deck.css?v={hub.ui_hash}")
        html = html.replace("/static/phone/deck.js", f"/static/phone/deck.js?v={hub.ui_hash}")
        return Response(html, media_type="text/html; charset=utf-8")

    @app.get("/admin")
    async def admin_page():
        return FileResponse(paths.STATIC / "admin" / "index.html")

    @app.get("/icons/{name}")
    async def icon(name: str):
        found = paths.find_icon(name)
        if found is None or found.suffix.lower() not in ICON_TYPES:
            raise HTTPException(404, "icon not found")
        return FileResponse(found, media_type=ICON_TYPES[found.suffix.lower()], headers={
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
            "X-Content-Type-Options": "nosniff", "Cache-Control": "public, max-age=86400, immutable"})

    @app.get("/media/screensaver/{name}")
    async def screensaver_file(name: str):
        found = paths.find_icon(name)
        if found is None or found.suffix.lower() not in SCREENSAVER_TYPES:
            raise HTTPException(404, "screensaver not found")
        return FileResponse(found, media_type=SCREENSAVER_TYPES[found.suffix.lower()], headers={
            "X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache"})

    @app.get("/api/info")
    async def public_info():
        return info()

    # ---- admin
    @app.get("/api/admin/config")
    async def get_config():
        return {"token": cfg.token, "port": port, "lan": lan_addresses(), "clients": len(hub.clients),
                "version": VERSION, **cfg.to_public()}

    @app.put("/api/admin/layout")
    async def put_layout(request: Request):
        try:
            cfg.replace_layout(await request.json())
        except (ConfigError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc
        await asyncio.to_thread(fill_missing_icons, cfg)
        await hub.send_all(hub.layout())
        return cfg.to_public()

    @app.post("/api/admin/token")
    async def regen_token():
        cfg.token = new_token()
        cfg.save()
        for ws in list(hub.clients):
            await ws.close(code=4001)
        hub.clients.clear()
        hub.meter_clients.clear()
        return {"token": cfg.token}

    @app.get("/api/admin/apps")
    async def list_apps():
        try:
            return {"apps": await asyncio.to_thread(icons.installed_apps)}
        except Exception as exc:
            raise HTTPException(500, f"uygulama listesi alınamadı: {exc}") from exc

    @app.get("/api/admin/games")
    async def list_games():
        """Installed Steam/Epic/Xbox games, each with a ready-to-use tile."""
        from .defaults import game_tile, scan
        _, games = await asyncio.to_thread(scan)
        return {"games": [{**g, "tile": game_tile(g)} for g in games]}

    @app.get("/api/admin/icons")
    async def list_icons():
        return {"icons": paths.all_icons()}

    @app.post("/api/admin/icons")
    async def upload_icon(request: Request):
        body = await request.json()
        suffix = Path(str(body.get("name", ""))).suffix.lower()
        if suffix not in ICON_TYPES:
            raise HTTPException(400, "sadece png, jpg veya svg")
        try:
            data = base64.b64decode(str(body.get("data", "")), validate=True)
        except ValueError as exc:
            raise HTTPException(400, "geçersiz dosya") from exc
        if not data or len(data) > MAX_ICON_BYTES:
            raise HTTPException(400, "dosya boş ya da 1 MB'tan büyük")
        name = f"user_{secrets.token_hex(6)}{suffix}"
        paths.USER_ICONS.mkdir(parents=True, exist_ok=True)
        (paths.USER_ICONS / name).write_bytes(data)
        return {"icon": name}

    @app.post("/api/admin/screensaver")
    async def upload_screensaver(request: Request):
        raw_name = urllib.parse.unquote(request.headers.get("x-filename", ""))
        suffix = Path(raw_name).suffix.lower()
        if suffix not in SCREENSAVER_TYPES:
            raise HTTPException(400, "sadece mp4, webm, gif, png, jpg veya webp")
        data = await request.body()
        if not data or len(data) > MAX_SCREENSAVER_BYTES:
            raise HTTPException(400, "dosya boş ya da 50 MB'tan büyük")
        paths.USER_ICONS.mkdir(parents=True, exist_ok=True)
        for old in paths.USER_ICONS.glob("screensaver_*"):
            try:
                old.unlink()
            except OSError:
                pass
        name = f"screensaver_{secrets.token_hex(6)}{suffix}"
        (paths.USER_ICONS / name).write_bytes(data)
        cfg.replace_layout({"pages": cfg.pages, "theme": cfg.theme,
                            "settings": {**cfg.settings, "screensaver": name}})
        await hub.send_all(hub.layout())
        return {"screensaver": name}

    @app.delete("/api/admin/screensaver")
    async def clear_screensaver():
        for old in paths.USER_ICONS.glob("screensaver_*"):
            try:
                old.unlink()
            except OSError:
                pass
        cfg.replace_layout({"pages": cfg.pages, "theme": cfg.theme,
                            "settings": {**cfg.settings, "screensaver": ""}})
        await hub.send_all(hub.layout())
        return {"screensaver": ""}

    @app.post("/api/admin/test/{tile_id}")
    async def test_tile(tile_id: str):
        tile = cfg.find_tile(tile_id)
        if tile is None:
            raise HTTPException(404, "unknown tile")
        try:
            await press(hub, tile)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True}

    # ---- phone
    @app.websocket("/ws")
    async def phone_socket(ws: WebSocket):
        ip = ws.client.host if ws.client else "?"
        token = ws.query_params.get("token", "")
        if hub.blocked(ip):
            await ws.accept()
            await ws.close(code=4029)
            return
        if not secrets.compare_digest(token, cfg.token):
            hub.record_failure(ip)
            await ws.accept()
            await ws.close(code=4001)
            return
        await ws.accept()
        hub.clients.add(ws)
        try:
            await hub.send(ws, hub.layout())
            hub.state = await hub.collect()
            await hub.send(ws, {"type": "state", **hub.state})
            while True:
                msg = json.loads(await ws.receive_text())
                try:
                    note = await run_command(hub, ws, msg)
                    cmd_name = str(msg.get("cmd", ""))
                    if not cmd_name.startswith("mouse") and cmd_name != "ping":
                        ack = {"type": "ack", "id": msg.get("id")}
                        if note:
                            ack["message"] = note
                        await hub.send(ws, ack)
                except Exception as exc:
                    log.warning("command failed: %s", msg.get("cmd"), exc_info=True)
                    await hub.send(ws, {"type": "error", "message": str(exc)})
        except WebSocketDisconnect:
            pass
        finally:
            hub.clients.discard(ws)
            hub.meter_clients.discard(ws)

    return app
