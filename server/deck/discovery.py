"""LAN discovery: phones broadcast ``PCDECK?`` on UDP 8766, the PC answers with
its name and HTTP port. Only that exact probe is answered; pairing still needs
the 6-digit code, so discovery reveals nothing that grants control.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable

log = logging.getLogger(__name__)
DISCOVERY_PORT = 8766
PROBE = b"PCDECK?"


class _Responder(asyncio.DatagramProtocol):
    def __init__(self, get_info: Callable[[], dict]) -> None:
        self.get_info = get_info
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport) -> None:
        self.transport = transport

    def datagram_received(self, data: bytes, addr) -> None:
        if data.strip() != PROBE or self.transport is None:
            return
        reply = json.dumps({"app": "pcdeck", **self.get_info()}, ensure_ascii=False).encode()
        self.transport.sendto(reply, addr)


async def start_discovery(get_info: Callable[[], dict]) -> asyncio.DatagramTransport | None:
    """Start answering probes; returns None (and logs) if the port is taken."""
    loop = asyncio.get_running_loop()
    try:
        transport, _ = await loop.create_datagram_endpoint(
            lambda: _Responder(get_info), local_addr=("0.0.0.0", DISCOVERY_PORT))
        return transport
    except OSError:
        log.warning("discovery port %d unavailable; phones must enter the IP manually", DISCOVERY_PORT)
        return None
