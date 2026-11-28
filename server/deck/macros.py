"""Run a validated macro (list of steps) sequentially, off the event loop."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from . import actions

log = logging.getLogger(__name__)


async def run_macro(steps: list[dict], media_control: Callable[[str], Awaitable[None]]) -> None:
    """Steps were validated by config.validate_step; one failing step stops the macro."""
    for index, step in enumerate(steps, start=1):
        kind = step["type"]
        try:
            if kind == "delay":
                await asyncio.sleep(step["ms"] / 1000)
            elif kind == "launch":
                await asyncio.to_thread(actions.launch, step["target"])
            elif kind == "hotkey":
                await asyncio.to_thread(actions.send_keys, step["keys"])
            elif kind == "type":
                await asyncio.to_thread(actions.type_text, step["text"])
            elif kind == "media":
                await media_control(step["op"])
        except Exception as exc:
            raise ValueError(f"makro adım {index} ({kind}) başarısız: {exc}") from exc
