"""Start PC Deck server: python run.py [--port 8765]."""
from __future__ import annotations

import argparse
import logging
import sys

# Must run before anything imports comtypes: comtypes would otherwise make the
# main (event-loop) thread a single-threaded COM apartment with no message pump,
# and WinRT media calls (e.g. thumbnail reads) bound to it would hang forever.
sys.coinit_flags = 0  # COINIT_MULTITHREADED

import uvicorn  # noqa: E402

from deck.app import create_app  # noqa: E402

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = create_app(port=args.port)
    uvicorn.run(app, host="0.0.0.0", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
