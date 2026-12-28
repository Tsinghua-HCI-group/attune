"""Private child server. The desktop process owns stdin and the data directory."""
import asyncio
import os
import socket
import sys
from pathlib import Path

from aiohttp import web
from attune.server import create_app, ATTUNE_APP_KEY


async def serve():
    directory = Path(sys.argv[1])
    directory.mkdir(parents=True, exist_ok=True)
    os.environ["MPLCONFIGDIR"] = str(directory / "matplotlib")
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", 18765))
    except OSError:
        sock.bind(("127.0.0.1", 0))
    host = "127.0.0.1:%d" % sock.getsockname()[1]

    @web.middleware
    async def local_only(request, handler):
        if request.host != host or request.headers.get("Origin", "http://" + host) != "http://" + host:
            raise web.HTTPForbidden()
        return await handler(request)

    app = create_app(db_path=directory / "attune.db")
    app.middlewares.insert(0, local_only)
    runner = web.AppRunner(app, shutdown_timeout=2)
    await runner.setup()
    try:
        await web.SockSite(runner, sock).start()
        print("READY", host, app[ATTUNE_APP_KEY].vision.algorithm, flush=True)
        await asyncio.to_thread(sys.stdin.buffer.read, 1)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(serve())
