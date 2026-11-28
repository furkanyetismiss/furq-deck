"""Installed games from Steam, Epic Games and Xbox (Game Pass / Microsoft Store).

Each game: {source, id, name, last_played, target, icon, icon_source}
  - icon:        a ready icon file name (Steam cover) or "" to be resolved later
  - icon_source: what the shell can extract an icon from (exe path / AppsFolder id)
"""
from __future__ import annotations

import json
import logging
import os
import re
import string
from pathlib import Path
from urllib.parse import quote

log = logging.getLogger(__name__)
EPIC_MANIFESTS = (Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
                  / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests")
_STEAM_SKIP = re.compile(r"Steamworks|Redistributable|Proton|Steam Linux Runtime|SteamVR", re.I)


# ---------------------------------------------------------------- steam
def steam_root() -> Path | None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            path = Path(winreg.QueryValueEx(key, "SteamPath")[0])
    except OSError:
        return None
    return path if path.exists() else None


_EXE_SKIP = re.compile(r"crash|unins|redist|setup|vc_|dxsetup|launcher|helper|report|easyanticheat|battleye|ue4prereq|"
                       r"dotnet|vconsole|watchdog|createdump|codegenerator|workshop|anticheat|installer", re.I)
EXE_SEARCH_DEPTH = 4


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _initials(name: str) -> str:
    """'Counter-Strike 2' -> 'cs2' (word initials, numbers kept whole)."""
    return "".join(w if w.isdigit() else w[0] for w in re.findall(r"[A-Za-z]+|\d+", name)).lower()


def main_exe(install_dir: Path, game_name: str = "") -> str:
    """The game's own executable: name match first (Bannerlord.exe, cs2.exe),
    then the shallowest exe, then the largest; tool/installer exes are ignored."""
    if not install_dir.is_dir():
        return ""
    wanted = {w for w in (_norm(game_name), _norm(install_dir.name), _initials(game_name)) if w}
    base_depth = len(install_dir.parts)
    best, best_key = None, None
    for exe in install_dir.rglob("*.exe"):
        depth = len(exe.parts) - base_depth
        if depth > EXE_SEARCH_DEPTH or _EXE_SKIP.search(exe.name):
            continue
        stem = _norm(exe.stem)
        match = 1 if stem and any(stem == w or (len(stem) > 3 and stem in w) for w in wanted) else 0
        try:
            key = (match, -depth, exe.stat().st_size)
        except OSError:
            continue
        if best_key is None or key > best_key:
            best, best_key = exe, key
    return str(best) if best else ""


def steam_games() -> list[dict]:
    root = steam_root()
    if root is None:
        return []
    libraries = {root / "steamapps"}
    vdf = root / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        for m in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="ignore")):
            libraries.add(Path(m.group(1).replace("\\\\", "\\")) / "steamapps")
    games: dict[str, tuple[str, int, Path]] = {}
    for lib in libraries:
        for acf in lib.glob("appmanifest_*.acf"):
            text = acf.read_text(encoding="utf-8", errors="ignore")
            appid = re.search(r'"appid"\s+"(\d+)"', text)
            name = re.search(r'"name"\s+"([^"]+)"', text)
            played = re.search(r'"LastPlayed"\s+"(\d+)"', text)
            folder = re.search(r'"installdir"\s+"([^"]+)"', text)
            if appid and name and not _STEAM_SKIP.search(name.group(1)):
                games[appid.group(1)] = (name.group(1), int(played.group(1)) if played else 0,
                                         lib / "common" / (folder.group(1) if folder else ""))
    ordered = sorted(games.items(), key=lambda kv: (-kv[1][1], kv[1][0].lower()))
    # icon "" + icon_source = the game's own exe icon (Lumia-style logo tiles, not cover art)
    return [{"source": "steam", "id": appid, "name": name, "last_played": played,
             "target": f"steam://rungameid/{appid}", "icon": "", "icon_source": main_exe(folder, name)}
            for appid, (name, played, folder) in ordered]


# ---------------------------------------------------------------- epic
def epic_games() -> list[dict]:
    if not EPIC_MANIFESTS.is_dir():
        return []
    games = []
    for item in EPIC_MANIFESTS.glob("*.item"):
        try:
            data = json.loads(item.read_text(encoding="utf-8", errors="ignore"))
        except ValueError:
            continue
        ns, cat, app = data.get("CatalogNamespace"), data.get("CatalogItemId"), data.get("AppName")
        name = data.get("DisplayName")
        if not (ns and cat and app and name) or data.get("bIsIncompleteInstall"):
            continue
        exe = Path(data.get("InstallLocation", "")) / data.get("LaunchExecutable", "")
        launch_id = quote(f"{ns}:{cat}:{app}", safe="")
        games.append({"source": "epic", "id": app, "name": name, "last_played": 0,
                      "target": f"com.epicgames.launcher://apps/{launch_id}?action=launch&silent=true",
                      "icon": "", "icon_source": str(exe) if exe.is_file() else ""})
    return sorted(games, key=lambda g: g["name"].lower())


# ---------------------------------------------------------------- xbox
def _xbox_identities() -> list[tuple[str, str]]:
    """(package identity, display name) from <drive>:\\XboxGames\\*\\Content\\MicrosoftGame.config."""
    found = []
    for letter in string.ascii_uppercase:
        base = Path(f"{letter}:\\XboxGames")
        try:
            if not base.is_dir():
                continue
            for cfg in base.glob("*/Content/MicrosoftGame.config"):
                text = cfg.read_text(encoding="utf-8", errors="ignore")
                ident = re.search(r'<Identity[^>]*\bName="([^"]+)"', text)
                shown = re.search(r'DefaultDisplayName="([^"]+)"', text)
                if ident:
                    found.append((ident.group(1), shown.group(1) if shown else cfg.parent.parent.name))
        except OSError:
            continue
    return found


def xbox_games(installed_apps: list[dict]) -> list[dict]:
    games = []
    for identity, display in _xbox_identities():
        prefix = f"shell:appsfolder\\{identity.lower()}_"
        app = next((a for a in installed_apps if a["target"].lower().startswith(prefix)), None)
        if app:
            games.append({"source": "xbox", "id": identity, "name": app["name"] or display, "last_played": 0,
                          "target": app["target"], "icon": "", "icon_source": app["target"]})
    return sorted(games, key=lambda g: g["name"].lower())


def all_games(installed_apps: list[dict]) -> list[dict]:
    """Steam (most recently played first), then Epic, then Xbox; scan errors are logged, not raised."""
    result = []
    scans = (("steam", steam_games), ("epic", epic_games), ("xbox", lambda: xbox_games(installed_apps)))
    for name, scan in scans:
        try:
            result.extend(scan())
        except Exception:
            log.warning("%s game scan failed", name, exc_info=True)
    return result
