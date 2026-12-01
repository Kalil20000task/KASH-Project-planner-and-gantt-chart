"""Start the KASH ingest API (Outlook add-in, Teams action, automatic watcher).

    python run_api.py

Uses HTTPS when the Office dev certificates exist (needed by Outlook add-ins):
    python -m scripts.make_dev_cert   (then trust ca.crt, see INTEGRATIONS.md)
"""
from pathlib import Path

import uvicorn

from core import config

if __name__ == "__main__":
    cert_dir = Path.home() / ".office-addin-dev-certs"
    cert, key = cert_dir / "localhost.crt", cert_dir / "localhost.key"
    ssl = dict(ssl_certfile=str(cert), ssl_keyfile=str(key)) if cert.exists() and key.exists() else {}
    scheme = "https" if ssl else "http"
    token = config.ensure_api_token()
    print(f"\n  KASH API on {scheme}://localhost:{config.API_PORT}")
    print(f"  Outlook add-in page: {scheme}://localhost:{config.API_PORT}/addin/taskpane.html")
    print(f"  API token (paste once into the add-in settings): {token}\n")
    if not ssl:
        print("  NOTE: no dev certificate found -> HTTP only. Outlook needs HTTPS: run "
              "'python -m scripts.make_dev_cert' (see INTEGRATIONS.md) and restart.\n")
    # Listen on IPv4 and IPv6 loopback, because browsers may resolve "localhost" to either.
    import asyncio
    import socket

    from api.server import app

    import os
    hosts = ["127.0.0.1"]
    if os.getenv("API_HOST"):  # e.g. 0.0.0.0 inside Docker (the container port is published to the host only)
        hosts = [os.environ["API_HOST"]]
    elif socket.has_ipv6:
        try:
            with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as probe:
                probe.bind(("::1", 0))
            hosts.append("::1")
        except OSError:
            pass

    async def main():
        servers = [uvicorn.Server(uvicorn.Config(app, host=h, port=config.API_PORT, lifespan="on" if i == 0 else "off",
                                                 **ssl)) for i, h in enumerate(hosts)]
        tasks = [asyncio.create_task(srv.serve()) for srv in servers]
        _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for srv in servers:  # Ctrl+C (or a failure) on one listener stops all of them
            srv.should_exit = True
        await asyncio.gather(*pending, return_exceptions=True)

    asyncio.run(main())
