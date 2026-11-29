"""Deck configuration (schema v2): pages of tiles, theme, settings, pairing token.

v1 files (a flat ``tiles`` list) are migrated into a single page on load.
"""
from __future__ import annotations

import json
import re
import secrets
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2
TILE_KINDS = {"launch", "hotkey", "media", "mic_toggle", "mute_toggle", "power", "macro", "windows",
              "slider", "live", "folder", "output_toggle", "timer", "window_op"}
LIVE_SOURCES = {"clock", "date", "cpu", "gpu", "ram", "media"}
WINDOW_OPS = {"always_on_top", "move_monitor", "snap_left", "snap_right", "maximize"}
MAX_TIMER_SECONDS = 86_400
_SLIDER_RE = re.compile(r"^(master|mic|app:[^\s:][^:]{0,63}|brightness:\d)$")
MAX_FOLDER_TILES = 24
MAX_AUTO_APPS = 20
MEDIA_OPS = {"play_pause", "next", "prev"}
POWER_OPS = {"shutdown", "restart", "sleep", "lock"}
MACRO_STEPS = {"launch", "hotkey", "media", "delay", "type"}
ALLOWED_KEYS = {
    "ctrl", "shift", "alt", "win", "tab", "enter", "esc", "space",
    "printscreen", "home", "end", "pageup", "pagedown", "delete",
    *(f"f{i}" for i in range(1, 25)),
    *"abcdefghijklmnopqrstuvwxyz0123456789",
}
_ID_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_TILES = 48
MAX_PAGES = 12
MAX_MACRO_STEPS = 20
MAX_DELAY_MS = 10_000
MAX_TYPE_TEXT = 200
DEFAULT_ACCENT = "#40e0d0"  # RGB turquoise (64, 224, 208)
THEME_PRESETS = ("nebula", "studio", "ceramic", "nord", "mocha")
DEFAULT_THEME = {"accent": DEFAULT_ACCENT, "mode": "auto", "preset": "nebula"}
DEFAULT_SETTINGS = {"idle_minutes": 5, "pc_name": "", "columns": 4, "screensaver": ""}
SCREENSAVER_EXTS = (".mp4", ".webm", ".gif", ".png", ".jpg", ".jpeg", ".webp")


class ConfigError(ValueError):
    """Raised when a config payload is invalid."""


# ---------------------------------------------------------------- field helpers
def _require_str(obj: dict, key: str, max_len: int = 300, where: str = "") -> str:
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > max_len:
        raise ConfigError(f"{where}'{key}' must be a non-empty string (≤{max_len})")
    return value.strip()


def _color(value: Any, default: str) -> str:
    return value if isinstance(value, str) and _COLOR_RE.match(value) else default


def _keys(raw: Any, where: str) -> list[str]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= 4:
        raise ConfigError(f"{where}'keys' must list 1-4 keys")
    keys = [str(k).lower() for k in raw]
    bad = [k for k in keys if k not in ALLOWED_KEYS]
    if bad:
        raise ConfigError(f"{where}unsupported keys {bad}")
    return keys


def _choice(raw: dict, key: str, options: set[str], where: str) -> str:
    if raw.get(key) not in options:
        raise ConfigError(f"{where}'{key}' must be one of {sorted(options)}")
    return raw[key]


# ---------------------------------------------------------------- tiles
def validate_step(raw: Any, where: str) -> dict:
    if not isinstance(raw, dict) or raw.get("type") not in MACRO_STEPS:
        raise ConfigError(f"{where}step type must be one of {sorted(MACRO_STEPS)}")
    kind = raw["type"]
    if kind == "launch":
        return {"type": kind, "target": _require_str(raw, "target", where=where)}
    if kind == "hotkey":
        return {"type": kind, "keys": _keys(raw.get("keys"), where)}
    if kind == "media":
        return {"type": kind, "op": _choice(raw, "op", MEDIA_OPS, where)}
    if kind == "delay":
        ms = raw.get("ms")
        if not isinstance(ms, int) or not 0 < ms <= MAX_DELAY_MS:
            raise ConfigError(f"{where}delay 'ms' must be 1-{MAX_DELAY_MS}")
        return {"type": kind, "ms": ms}
    return {"type": kind, "text": _require_str(raw, "text", MAX_TYPE_TEXT, where)}


def validate_tile(raw: Any, nested: bool = False) -> dict:
    """Return a normalized copy of a tile or raise ConfigError (folders cannot nest)."""
    if not isinstance(raw, dict):
        raise ConfigError("tile must be an object")
    tile_id = raw.get("id")
    if not isinstance(tile_id, str) or not _ID_RE.match(tile_id):
        raise ConfigError(f"invalid tile id: {tile_id!r}")
    where = f"tile '{tile_id}': "
    kind = raw.get("kind")
    if kind not in TILE_KINDS:
        raise ConfigError(f"{where}unknown kind {kind!r}")

    tile = {
        "id": tile_id,
        "kind": kind,
        "label": _require_str(raw, "label", 40, where),
        "icon": raw.get("icon") if isinstance(raw.get("icon"), str) else "",
        # "" = follow the theme accent, so changing the theme recolours every tile
        "color": _color(raw.get("color"), ""),
    }
    if kind == "launch":
        tile["target"] = _require_str(raw, "target", where=where)
    elif kind == "hotkey":
        tile["keys"] = _keys(raw.get("keys"), where)
    elif kind == "media":
        tile["op"] = _choice(raw, "op", MEDIA_OPS, where)
    elif kind == "power":
        tile["op"] = _choice(raw, "op", POWER_OPS, where)
    elif kind == "macro":
        steps = raw.get("steps")
        if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_MACRO_STEPS:
            raise ConfigError(f"{where}'steps' must list 1-{MAX_MACRO_STEPS} steps")
        tile["steps"] = [validate_step(s, where) for s in steps]
    elif kind == "slider":
        target = raw.get("target")
        if not isinstance(target, str) or not _SLIDER_RE.match(target):
            raise ConfigError(f"{where}slider 'target' must be master, mic, app:<name> or brightness:<n>")
        tile["target"] = target
    elif kind == "live":
        tile["source"] = _choice(raw, "source", LIVE_SOURCES, where)
    elif kind == "folder":
        if nested:
            raise ConfigError(f"{where}folders cannot contain folders")
        inner = raw.get("tiles")
        if not isinstance(inner, list) or not 1 <= len(inner) <= MAX_FOLDER_TILES:
            raise ConfigError(f"{where}folder 'tiles' must list 1-{MAX_FOLDER_TILES} tiles")
        tile["tiles"] = [validate_tile(t, nested=True) for t in inner]
    elif kind == "output_toggle":
        devs = raw.get("devices", [])
        if not isinstance(devs, list) or len(devs) > 2 or not all(isinstance(d, str) and len(d) <= 120 for d in devs):
            raise ConfigError(f"{where}output_toggle 'devices' must list up to 2 device names/ids")
        tile["devices"] = [d.strip() for d in devs if d.strip()]
    elif kind == "timer":
        sec = raw.get("seconds", 1500)
        if isinstance(sec, bool) or not isinstance(sec, int) or not 0 <= sec <= MAX_TIMER_SECONDS:
            raise ConfigError(f"{where}timer 'seconds' must be 0-{MAX_TIMER_SECONDS}")
        tile["seconds"] = sec
    elif kind == "window_op":
        tile["op"] = _choice(raw, "op", WINDOW_OPS, where)
    return tile


def _flatten(tiles: list[dict]) -> list[dict]:
    """Tiles plus the tiles inside folders (one level)."""
    out = []
    for t in tiles:
        out.append(t)
        out.extend(t.get("tiles", []) if t["kind"] == "folder" else [])
    return out


def validate_tiles(raw: Any) -> list[dict]:
    if not isinstance(raw, list) or len(raw) > MAX_TILES:
        raise ConfigError(f"tiles must be a list of at most {MAX_TILES}")
    return [validate_tile(t) for t in raw]


# ---------------------------------------------------------------- pages / theme / settings
def validate_pages(raw: Any) -> list[dict]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_PAGES:
        raise ConfigError(f"pages must be a list of 1-{MAX_PAGES}")
    pages, page_ids, tile_ids = [], set(), set()
    for p in raw:
        if not isinstance(p, dict):
            raise ConfigError("page must be an object")
        pid = p.get("id")
        if not isinstance(pid, str) or not _ID_RE.match(pid) or pid in page_ids:
            raise ConfigError(f"invalid or duplicate page id: {pid!r}")
        page_ids.add(pid)
        tiles = validate_tiles(p.get("tiles", []))
        for t in _flatten(tiles):
            if t["id"] in tile_ids:
                raise ConfigError(f"tile id '{t['id']}' is used more than once")
            tile_ids.add(t["id"])
        auto = p.get("auto", [])
        if not isinstance(auto, list) or len(auto) > MAX_AUTO_APPS or \
                not all(isinstance(a, str) and 0 < len(a.strip()) <= 64 for a in auto):
            raise ConfigError(f"page '{pid}': 'auto' must list up to {MAX_AUTO_APPS} app names")
        pages.append({"id": pid, "name": _require_str(p, "name", 24, f"page '{pid}': "),
                      "icon": p.get("icon") if isinstance(p.get("icon"), str) else "",
                      "auto": [a.strip() for a in auto], "tiles": tiles})
    return pages


def validate_theme(raw: Any) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    mode = raw.get("mode") if raw.get("mode") in ("light", "dark", "auto") else "auto"
    preset = raw.get("preset") if raw.get("preset") in THEME_PRESETS else "nebula"
    return {"accent": _color(raw.get("accent"), DEFAULT_ACCENT), "mode": mode, "preset": preset}


def validate_settings(raw: Any) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    idle = raw.get("idle_minutes", DEFAULT_SETTINGS["idle_minutes"])
    if not isinstance(idle, int) or not 0 <= idle <= 120:
        raise ConfigError("idle_minutes must be 0-120 (0 = off)")
    name = raw.get("pc_name", "")
    if not isinstance(name, str) or len(name) > 32:
        raise ConfigError("pc_name must be at most 32 characters")
    columns = raw.get("columns", DEFAULT_SETTINGS["columns"])
    if not isinstance(columns, int) or not 3 <= columns <= 6:
        raise ConfigError("columns must be 3-6")
    screensaver = raw.get("screensaver", "")
    if not isinstance(screensaver, str) or len(screensaver) > 96:
        raise ConfigError("screensaver must be a valid filename")
    screensaver = screensaver.strip()
    if screensaver:
        if screensaver != Path(screensaver).name or not screensaver.lower().endswith(SCREENSAVER_EXTS):
            raise ConfigError("unsupported screensaver file")
    return {"idle_minutes": idle, "pc_name": name.strip(), "columns": columns, "screensaver": screensaver}


def migrate(data: dict) -> dict:
    """Bring any stored config dict up to the current schema."""
    if data.get("version") == SCHEMA_VERSION:
        return data
    return {"version": SCHEMA_VERSION, "token": data.get("token", ""),
            "theme": dict(DEFAULT_THEME), "settings": dict(DEFAULT_SETTINGS),
            "pages": [{"id": "ana", "name": "Ana", "icon": "", "tiles": data.get("tiles", [])}]}


# ---------------------------------------------------------------- config object
@dataclass
class DeckConfig:
    path: Path
    token: str = ""
    pages: list[dict] = field(default_factory=list)
    theme: dict = field(default_factory=lambda: dict(DEFAULT_THEME))
    settings: dict = field(default_factory=lambda: dict(DEFAULT_SETTINGS))
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @classmethod
    def load(cls, path: Path, default_pages: list[dict] | None = None) -> "DeckConfig":
        """Load (migrating old files) or create with ``default_pages``."""
        if path.exists():
            data = migrate(json.loads(path.read_text(encoding="utf-8")))
            cfg = cls(path=path, token=str(data.get("token", "")),
                      pages=validate_pages(data["pages"]),
                      theme=validate_theme(data.get("theme")),
                      settings=validate_settings(data.get("settings")))
        else:
            cfg = cls(path=path, pages=validate_pages(default_pages or [{"id": "ana", "name": "Ana", "tiles": []}]))
        if len(cfg.token) < 6:
            cfg.token = new_token()
        cfg.save()
        return cfg

    def to_public(self) -> dict:
        """Everything the phone needs (no token)."""
        return {"pages": self.pages, "theme": self.theme, "settings": self.settings}

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            payload = {"version": SCHEMA_VERSION, "token": self.token, **self.to_public()}
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.path)

    def replace_layout(self, raw: Any) -> None:
        """Validate everything first, then swap atomically (no partial updates)."""
        if not isinstance(raw, dict):
            raise ConfigError("layout must be an object")
        pages = validate_pages(raw.get("pages"))
        theme = validate_theme(raw.get("theme", self.theme))
        settings = validate_settings(raw.get("settings", self.settings))
        self.pages, self.theme, self.settings = pages, theme, settings
        self.save()

    @property
    def tiles(self) -> list[dict]:
        """Every tile, including the ones inside folders."""
        return [t for p in self.pages for t in _flatten(p["tiles"])]

    def find_tile(self, tile_id: str) -> dict | None:
        return next((t for t in self.tiles if t["id"] == tile_id), None)

    def update_tile(self, tile_id: str, **changes: Any) -> None:
        self.pages = [{**p, "tiles": [{**t, **changes} if t["id"] == tile_id else t for t in p["tiles"]]}
                      for p in self.pages]
        self.save()


def new_token() -> str:
    return f"{secrets.randbelow(10**6):06d}"
