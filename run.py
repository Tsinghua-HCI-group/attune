#!/usr/bin/env python3
"""Attune — Local launcher for the floating PC Focus Widget & Work Session Study companion."""

from __future__ import annotations

import argparse
import logging
import shutil
import subprocess
import sys
import tempfile
import webbrowser
from pathlib import Path

from aiohttp import web

from attune.config import DEFAULT_DB_PATH
from attune.demo_seed import seed_pilot_demo_data
from attune.server import ATTUNE_APP_KEY, create_app


def _launch_desktop_widget(url: str) -> None:
    """Open Attune as a sleek compact desktop app window when Chromium/Edge is installed."""
    widget_url = f"{url}/?mode=widget"
    for binary in ("google-chrome", "chromium", "chromium-browser", "msedge", "microsoft-edge"):
        exe = shutil.which(binary)
        if exe:
            try:
                subprocess.Popen(
                    [exe, f"--app={widget_url}", "--window-size=510,660"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
            except Exception:
                pass
    webbrowser.open(url)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run Attune — Low-burden multimodal cognitive fatigue sensing & session study app."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1, local-only)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help="Path to local SQLite database")
    parser.add_argument("--seed-demo", action="store_true", help="Seed realistic 6-participant pilot demo data")
    parser.add_argument("--native-camera", action="store_true", help="Enable direct OpenCV webcam worker thread")
    parser.add_argument("--open-widget", action="store_true", help="Auto-launch compact desktop widget window")
    parser.add_argument("--earth-demo", action="store_true", help="Temporary Earth demo with adjustable time and example AI replies")
    parser.add_argument("--ema-test", action="store_true", help="Isolated local check-in test with simulated triggers")
    args = parser.parse_args()
    if args.ema_test and (getattr(sys, "frozen", False) or args.earth_demo or args.seed_demo or args.host not in ("127.0.0.1", "localhost")):
        parser.error("--ema-test requires a standalone local test server")

    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s %(name)s: %(message)s")

    demo_dir = tempfile.TemporaryDirectory() if args.earth_demo or args.ema_test else None
    db_path = Path(demo_dir.name) / "demo.db" if demo_dir else Path(args.db)
    app = create_app(db_path=db_path, enable_native_camera=args.native_camera, earth_demo=args.earth_demo)
    app[ATTUNE_APP_KEY].earth.ema.dev = args.ema_test
    if args.seed_demo:
        res = seed_pilot_demo_data(app[ATTUNE_APP_KEY].db)
        print(f"Seeded pilot demo dataset: {res}")

    url = f"http://{args.host}:{args.port}"
    print("=" * 64)
    print(f"  Attune.  Local server running at {url}")
    print(f"  Research Studio:     {url}/?mode=studio")
    print(f"  Compact Widget Mode: {url}/?mode=widget")
    print(f"  Earth Edition:       {url}/")
    print(f"  Database (local):    {db_path}")
    print(f"  Vision Backend:      {app[ATTUNE_APP_KEY].vision.algorithm}")
    print("=" * 64)

    if args.open_widget:
        _launch_desktop_widget(url)

    try:
        web.run_app(app, host=args.host, port=args.port, print=None)
    finally:
        if demo_dir:
            demo_dir.cleanup()


if __name__ == "__main__":
    main()
