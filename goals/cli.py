"""goals serve: the pages, on localhost and this PC's Tailscale address (goals.lachlanrush.com tunnels to that)."""
from __future__ import annotations

import argparse
import os


def main() -> None:
    ap = argparse.ArgumentParser(prog="goals")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--hosts", default=os.environ.get("GOALS_HOSTS", "127.0.0.1"),
                   help="comma-separated addresses to listen on")
    s.add_argument("--port", type=int, default=int(os.environ.get("GOALS_PORT", "8790")))
    a = ap.parse_args()

    if a.cmd == "serve":
        import asyncio

        import uvicorn

        from . import jobs
        from .web import create_app

        app = create_app()
        jobs.run_daily()
        servers = [uvicorn.Server(uvicorn.Config(app, host=h.strip(), port=a.port, log_level="info"))
                   for h in a.hosts.split(",") if h.strip()]

        async def run():
            await asyncio.gather(*(s.serve() for s in servers))

        asyncio.run(run())
