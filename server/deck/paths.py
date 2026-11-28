"""Where things live, both from source and inside the PyInstaller bundle.

- Bundled, read-only: static UI + built-in icons (``assets/icons``).
- Per-user, writable: config + extracted app/game icons. Packaged builds use
  %APPDATA%\\PC Deck; running from source keeps everything in ``server/``.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
STATIC = BUNDLE / "static"
BUILTIN_ICONS = BUNDLE / "assets" / "icons"


def data_dir() -> Path:
    override = os.environ.get("PCDECK_DATA")
    if override:
        return Path(override)
    if FROZEN:
        return Path(os.environ.get("APPDATA", Path.home())) / "Furq Deck"
    return BUNDLE


DATA = data_dir()
USER_ICONS = DATA / "icons"
CONFIG = DATA / "config.json"


def find_icon(name: str) -> Path | None:
    """Resolve an icon file name (no paths allowed) in user then built-in dirs."""
    if not name or name != Path(name).name:
        return None
    candidates = [name]
    if name.startswith("nebula_") and name.lower().endswith(".jpg"):
        candidates.append(Path(name).with_suffix(".png").name)
    for cname in candidates:
        for base in (USER_ICONS, BUILTIN_ICONS):
            candidate = base / cname
            if candidate.is_file():
                return candidate
    return None


def all_icons() -> list[str]:
    names = set()
    for base in (USER_ICONS, BUILTIN_ICONS):
        if base.is_dir():
            names.update(p.name for p in base.iterdir() if p.suffix.lower() in {".svg", ".png", ".jpg"})
    return sorted(names)
