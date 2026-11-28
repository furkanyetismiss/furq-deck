"""Now-playing info + per-session control via Windows SMTC.

Session choice: a source the user pinned (tap on the card cycles sources),
otherwise the first *playing* session, otherwise Windows' current session.
Controls go to that exact session, not to a global media key, so the card
and the buttons always agree.
"""
from __future__ import annotations

import asyncio
import base64
import logging

from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as SessionManager,
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
)
from winrt.windows.storage.streams import Buffer, InputStreamOptions

log = logging.getLogger(__name__)
_THUMB_MAX = 512 * 1024
THUMB_TIMEOUT = 3.0
MEDIA_OPS = ("play_pause", "next", "prev")


async def _read_thumbnail(ref) -> str:
    if ref is None:
        return ""
    stream = await ref.open_read_async()
    size = min(int(stream.size), _THUMB_MAX)
    buf = Buffer(size)
    await stream.read_async(buf, size, InputStreamOptions.READ_AHEAD)
    data = bytes(memoryview(buf))[: buf.length]
    if not data:
        return ""
    mime = "image/png" if data.startswith(b"\x89PNG") else "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(data).decode()


def _read_thumbnail_sync(ref) -> str:
    """WinRT stream reads can stall on the server's event loop; run them on their own loop."""
    return asyncio.run(_read_thumbnail(ref))


def _is_playing(session) -> bool:
    try:
        return session.get_playback_info().playback_status == Status.PLAYING
    except OSError:
        return False


def pick_session(sessions: list, current, pinned: str | None):
    """Pure selection rule (unit-tested with fakes)."""
    if pinned:
        for s in sessions:
            if s.source_app_user_model_id == pinned:
                return s
    for s in sessions:
        if _is_playing(s):
            return s
    return current or (sessions[0] if sessions else None)


def app_label(app_id: str) -> str:
    name = app_id.split("!")[-1].split("\\")[-1].removesuffix(".exe")
    return {"spotify": "Spotify", "brave": "Brave", "chrome": "Chrome", "msedge": "Edge",
            "firefox": "Firefox"}.get(name.lower(), name)


class NowPlaying:
    """Tracks the shown session; caches thumbnails per track."""

    def __init__(self) -> None:
        self._manager = None
        self._pinned: str | None = None
        self._shown_id = ""
        self._last_key = ""
        self._last_thumb = ""

    async def _sessions(self):
        if self._manager is None:
            self._manager = await SessionManager.request_async()
        return list(self._manager.get_sessions()), self._manager.get_current_session()

    async def snapshot(self) -> dict | None:
        try:
            sessions, current = await self._sessions()
            session = pick_session(sessions, current, self._pinned)
            if session is None:
                self._shown_id = ""
                return None
            self._shown_id = session.source_app_user_model_id
            props = await session.try_get_media_properties_async()
            tl = session.get_timeline_properties()
            key = f"{self._shown_id}|{props.title}|{props.artist}"
            if key != self._last_key or not self._last_thumb:
                # Players often publish the thumbnail a moment after the title,
                # so an empty read is retried on the next poll instead of cached.
                try:
                    self._last_thumb = await asyncio.wait_for(
                        asyncio.to_thread(_read_thumbnail_sync, props.thumbnail), THUMB_TIMEOUT)
                except (OSError, asyncio.TimeoutError):
                    log.warning("thumbnail read failed for %s", self._shown_id)
                    self._last_thumb = ""
                self._last_key = key
            return {
                "app": app_label(self._shown_id),
                "sources": len(sessions),
                "source_list": await self._source_list(sessions),
                "source_id": self._shown_id,
                "pinned": self._pinned is not None,
                "title": props.title or "",
                "artist": props.artist or "",
                "playing": _is_playing(session),
                "position": tl.position.total_seconds() if tl else 0,
                "duration": tl.end_time.total_seconds() if tl else 0,
                "updated": tl.last_updated_time.timestamp() if tl else 0,
                "thumb": self._last_thumb,
            }
        except Exception:
            log.warning("now-playing failed", exc_info=True)
            self._manager = None
            return None

    async def _source_list(self, sessions: list) -> list[dict]:
        items = []
        for s in sessions:
            try:
                props = await s.try_get_media_properties_async()
                title = props.title or ""
            except OSError:
                title = ""
            items.append({"id": s.source_app_user_model_id, "app": app_label(s.source_app_user_model_id),
                          "title": title, "playing": _is_playing(s)})
        return items

    def pin(self, source_id: str | None) -> None:
        """Show/control one source (None = automatic: whatever is playing)."""
        self._pinned = source_id or None

    async def control(self, op: str) -> None:
        if op not in MEDIA_OPS:
            raise ValueError("bad media op")
        sessions, current = await self._sessions()
        target = next((s for s in sessions if s.source_app_user_model_id == self._shown_id), None)
        target = target or pick_session(sessions, current, self._pinned)
        if target is None:
            raise ValueError("çalan medya yok")
        if op == "play_pause":
            ok = await target.try_toggle_play_pause_async()
        elif op == "next":
            ok = await target.try_skip_next_async()
        else:
            ok = await target.try_skip_previous_async()
        if not ok:
            raise ValueError(f"{app_label(target.source_app_user_model_id)} bu komutu desteklemiyor")

    async def cycle_source(self) -> None:
        """Pin the next session; wrapping past the last one unpins (auto mode)."""
        sessions, _ = await self._sessions()
        ids = [s.source_app_user_model_id for s in sessions]
        if not ids:
            self._pinned = None
            return
        if self._pinned not in ids:
            start = ids.index(self._shown_id) if self._shown_id in ids else -1
            self._pinned = ids[(start + 1) % len(ids)]
        else:
            nxt = ids.index(self._pinned) + 1
            self._pinned = ids[nxt] if nxt < len(ids) else None
