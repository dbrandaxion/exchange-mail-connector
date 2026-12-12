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

from .config import ConfigError, load_settings


def main(argv: list[str]) -> int:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    command = argv[1] if len(argv) > 1 else "serve"
    try:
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

    if command == "serve":
        import uvicorn

        from .server import build_app

        uvicorn.run(build_app(settings), host=os.environ.get("HOST", "0.0.0.0"),
                    port=int(os.environ.get("PORT", "8000")), proxy_headers=True,
                    forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1"))
        return 0

    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
