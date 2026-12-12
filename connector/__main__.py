"""Run the connector:  python -m connector [serve|check|revoke]

serve   start the server (default)
check   test the Exchange sign-in once and exit
revoke  sign every connected Claude account out (they must connect again)
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
from pathlib import Path

from .config import ConfigError, load_settings


log = logging.getLogger("connector")


def _contents(path: str) -> bytes | None:
    try:
        return Path(path).read_bytes()
    except OSError:
        return None


def serve(poll_seconds: float = 2.0) -> int:
    """Run the server. With SETTINGS_FILE, start again by itself whenever that file changes."""
    import uvicorn

    from .oauth import ExchangeOAuthProvider
    from .server import build_app, build_setup_app

    path = os.environ.get("SETTINGS_FILE")
    while True:
        seen = _contents(path) if path else None
        try:
            settings = load_settings()
        except ConfigError as exc:
            if not path:
                raise
            log.warning("Waiting for SETTINGS_FILE: %s", exc)
            app = build_setup_app()
        else:
            provider = ExchangeOAuthProvider(settings)
            if provider.revoke_if_owner_changed():
                log.info("Mailbox or connector password changed: everyone was signed out")
            app = build_app(settings, provider=provider)

        server = uvicorn.Server(uvicorn.Config(
            app, host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "8000")),
            proxy_headers=True, forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1"),
            timeout_graceful_shutdown=10))
        changed, stopped = threading.Event(), threading.Event()

        def watch() -> None:
            while not stopped.wait(poll_seconds):
                if _contents(path) != seen:
                    changed.set()
                    server.should_exit = True
                    return

        if path:
            threading.Thread(target=watch, daemon=True).start()
        server.run()
        stopped.set()
        if not changed.is_set():
            return 0
        log.info("SETTINGS_FILE changed: starting again with the new settings")


def main(argv: list[str]) -> int:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    command = argv[1] if len(argv) > 1 else "serve"
    try:
        if command == "serve":
            return serve()
        settings = load_settings()
    except ConfigError as exc:
        print(f"Configuration problem: {exc}", file=sys.stderr)
        return 2

    if command == "check":
        from .ews import Exchange, EwsError

        try:
            asyncio.run(Exchange(settings).check_access())
        except EwsError as exc:
            print(f"Exchange check failed: {exc}", file=sys.stderr)
            return 1
        print(f"Exchange sign-in works ({settings.ews_endpoint}).")
        return 0

    if command == "revoke":
        from .oauth import ExchangeOAuthProvider

        n = ExchangeOAuthProvider(settings).revoke_all()
        print(f"Removed {n} tokens. Connected apps will need to connect again.")
        return 0

    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
