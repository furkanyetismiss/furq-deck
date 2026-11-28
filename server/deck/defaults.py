"""Machine-specific first-run layout: only apps/games that are actually installed.

Pages: Ana (apps only), Oyunlar (launchers + Steam/Epic/Xbox games), Kodlama,
Kontrol, Güç. Games never land on Ana so it stays uncluttered.
"""
from __future__ import annotations

import logging
import re

from . import games as game_scan

log = logging.getLogger(__name__)
MAX_GAME_TILES = 24

# (regex matched against the Start-menu app *name*, tile id, label). Anchored on
# purpose: a loose "obs" would also match "Obsidian".
KNOWN_APPS = [
    (r"^Discord$", "discord", "Discord"),
    (r"^Spotify\b", "spotify", "Spotify"),
    (r"^Prime Video\b", "prime", "Prime Video"),
    (r"^Netflix\b", "netflix", "Netflix"),
    (r"^Disney\+?", "disney", "Disney+"),
    (r"^WhatsApp\b", "whatsapp", "WhatsApp"),
    (r"^OBS Studio\b", "obs", "OBS"),
]
GAME_LAUNCHERS = [
    (r"^Steam$", "steam", "Steam"),
    (r"^Epic Games Launcher$", "epic", "Epic Games"),
    (r"^Xbox$", "xbox", "Xbox"),
]
CODING_APPS = [
    (r"^Claude$", "claude", "Claude"),
    (r"^Visual Studio Code\b", "vscode", "VS Code"),
    (r"^Cursor$", "cursor", "Cursor"),
    (r"^Antigravity IDE$", "antigravity", "Antigravity"),
    (r"^Terminal$", "terminal", "Terminal"),
    (r"^GitHub Desktop$", "github", "GitHub Desktop"),
]
NEBULA_APP_ICONS = {
    "discord": "nebula_app-discord.png",
    "spotify": "nebula_app-spotify.png",
    "whatsapp": "nebula_app-whatsapp.png",
    "obs": "nebula_app-obs.png",
    "steam": "nebula_app-steam.png",
    "xbox": "nebula_app-xbox.png",
}
WEB_TILES = [
    {"id": "youtube", "kind": "launch", "label": "YouTube", "icon": "nebula_web-youtube.png",
     "target": "https://www.youtube.com"},
]
WINDOW_TILES = [
    {"id": "windows", "kind": "windows", "label": "Pencereler", "icon": "ph_app-window.svg"},
    {"id": "alt-tab", "kind": "hotkey", "label": "Önceki pencere", "icon": "ph_stack.svg", "keys": ["alt", "tab"]},
]
CONTROL_TILES = [
    {"id": "mic", "kind": "mic_toggle", "label": "Mikrofon", "icon": "nebula_mic-on.png"},
    {"id": "mute", "kind": "mute_toggle", "label": "Ses", "icon": "nebula_audio-mixer-audio-on.png"},
    {"id": "discord-mute", "kind": "hotkey", "label": "Discord sustur", "icon": "ph_microphone-slash.svg",
     "keys": ["ctrl", "shift", "f9"]},
    {"id": "discord-deafen", "kind": "hotkey", "label": "Discord sağırlaştır", "icon": "ph_headphones.svg",
     "keys": ["ctrl", "shift", "f10"]},
    {"id": "clip", "kind": "hotkey", "label": "Klip (son 30 sn)", "icon": "nebula_clip-create.png",
     "keys": ["ctrl", "shift", "s"]},
    {"id": "shot", "kind": "hotkey", "label": "Ekran görüntüsü", "icon": "nebula_screenshot.png", "keys": ["win", "shift", "s"]},
    {"id": "desktop", "kind": "hotkey", "label": "Masaüstü", "icon": "nebula_app-windows.png", "keys": ["win", "d"]},
    {"id": "taskmgr", "kind": "hotkey", "label": "Görev Yön.", "icon": "nebula_cpu-usage.png", "keys": ["ctrl", "shift", "esc"]},
]
SLIDER_TILES = [
    {"id": "discord-vol", "kind": "slider", "label": "Discord sesi", "icon": "ph_headphones.svg", "target": "app:Discord"},
    {"id": "mic-vol", "kind": "slider", "label": "Mikrofon seviyesi", "icon": "ph_microphone.svg", "target": "mic"},
    {"id": "bright-1", "kind": "slider", "label": "Monitör parlaklığı", "icon": "ph_sun.svg", "target": "brightness:0"},
]
LIVE_GAME_TILES = [
    {"id": "live-cpu", "kind": "live", "label": "CPU", "icon": "ph_cpu.svg", "source": "cpu"},
    {"id": "live-gpu", "kind": "live", "label": "GPU", "icon": "ph_gauge.svg", "source": "gpu"},
]
AUTO_RULES = {
    "oyunlar": ["@games", "steam.exe", "steamwebhelper.exe", "EpicGamesLauncher.exe"],
    "kodlama": ["Code.exe", "Cursor.exe", "Antigravity.exe", "WindowsTerminal.exe", "claude.exe"],
}

POWER_TILES = [
    {"id": "lock", "kind": "power", "label": "Kilitle", "icon": "ph_lock.svg", "op": "lock"},
    {"id": "sleep", "kind": "power", "label": "Uyku", "icon": "ph_moon.svg", "op": "sleep"},
    {"id": "restart", "kind": "power", "label": "Yeniden başlat", "icon": "ph_arrow-clockwise.svg", "op": "restart"},
    {"id": "shutdown", "kind": "power", "label": "Kapat", "icon": "ph_power.svg", "op": "shutdown", "color": "#e11d48"},
]


def _slug(text: str) -> str:
    return (re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "x")[:24]


def _app_tiles(installed: list[dict], known: list[tuple[str, str, str]]) -> list[dict]:
    tiles = []
    for pattern, tile_id, label in known:
        match = next((a for a in installed if re.search(pattern, a["name"].strip(), re.IGNORECASE)), None)
        if match:
            tiles.append({"id": tile_id, "kind": "launch", "label": label,
                          "icon": NEBULA_APP_ICONS.get(tile_id, ""), "target": match["target"]})
    return tiles


def game_tile(game: dict) -> dict:
    """Tile for one scanned game (ids are unique per source)."""
    return {"id": f"{game['source']}-{_slug(game['id'])}"[:32], "kind": "launch", "label": game["name"][:40],
            "icon": game.get("icon", ""), "target": game["target"]}


def build_default_pages(installed: list[dict], games: list[dict]) -> list[dict]:
    game_tiles, seen = [], set()
    for g in games[:MAX_GAME_TILES]:
        tile = game_tile(g)
        if tile["id"] not in seen:
            seen.add(tile["id"])
            game_tiles.append(tile)
    return [
        {"id": "ana", "name": "Ana", "icon": "ph_squares-four.svg",
         "tiles": _app_tiles(installed, KNOWN_APPS) + WEB_TILES},
        {"id": "kontrol", "name": "Kontrol", "icon": "ph_microphone.svg", "tiles": CONTROL_TILES + SLIDER_TILES},
        {"id": "oyunlar", "name": "Oyunlar", "icon": "ph_game-controller.svg", "auto": AUTO_RULES["oyunlar"],
         "tiles": _app_tiles(installed, GAME_LAUNCHERS) + game_tiles + LIVE_GAME_TILES},
        {"id": "kodlama", "name": "Kodlama", "icon": "ph_app-window.svg", "auto": AUTO_RULES["kodlama"],
         "tiles": _app_tiles(installed, CODING_APPS) + WINDOW_TILES},
        {"id": "guc", "name": "Güç", "icon": "ph_power.svg", "tiles": POWER_TILES},
    ]


def _resolve_game_icons(games: list[dict]) -> list[dict]:
    """Epic/Xbox targets are launcher URIs, so extract the icon from the game itself now."""
    from . import icons, paths
    resolved = []
    for g in games:
        if not g.get("icon") and g.get("icon_source"):
            try:
                paths.USER_ICONS.mkdir(parents=True, exist_ok=True)
                g = {**g, "icon": icons.extract_icon(g["icon_source"], paths.USER_ICONS)}
            except Exception:
                log.debug("no icon for %s", g["name"], exc_info=True)
        resolved.append(g)
    return resolved


def scan() -> tuple[list[dict], list[dict]]:
    """(installed start-menu apps, installed games). A failed scan never breaks first run."""
    from .icons import installed_apps
    try:
        installed = installed_apps()
    except Exception:
        log.warning("installed app scan failed", exc_info=True)
        installed = []
    return installed, _resolve_game_icons(game_scan.all_games(installed))


def detect_default_pages() -> list[dict]:
    installed, games = scan()
    return build_default_pages(installed, games)
