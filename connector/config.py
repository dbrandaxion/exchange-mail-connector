"""Settings, read once from environment variables (or a .env file next to the app).

Nothing secret is ever logged or returned to a client.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

# Claude's OAuth callback addresses for custom connectors.
DEFAULT_REDIRECT_URIS = (
    "https://claude.ai/api/mcp/auth_callback",
    "https://claude.com/api/mcp/auth_callback",
)


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader: KEY=VALUE lines, no shell expansion. Real env wins."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


class ConfigError(RuntimeError):
    pass


# What SETTINGS_FILE may set. Where the server listens and who may connect stay
# in the environment, out of reach of whatever writes the file.
SETTINGS_FILE_KEYS = ("EXCHANGE_URL", "EXCHANGE_USERNAME", "EXCHANGE_PASSWORD", "EXCHANGE_AUTH",
                      "VERIFY_SSL", "TIMEZONE", "CONNECTOR_PASSWORD")


def _read_settings_file(path: str) -> dict[str, str]:
    """A JSON object of settings, written by another program. Missing means not set up yet."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise ConfigError(f"Could not read SETTINGS_FILE ({type(exc).__name__})") from None
    if not isinstance(data, dict):
        raise ConfigError("SETTINGS_FILE must hold a JSON object")
    return {k: str(data[k]) for k in SETTINGS_FILE_KEYS if data.get(k) not in (None, "")}


@dataclass(frozen=True)
class Settings:
    # Exchange
    exchange_url: str
    exchange_username: str
    exchange_password: str = field(repr=False)
    exchange_auth: str = "ntlm"            # ntlm | basic
    verify_ssl: bool = True
    timezone: str = "UTC"

    # Connector
    public_url: str = ""                   # e.g. https://mail-connector.example.com
    connector_password: str = field(default="", repr=False)
    data_dir: str = "/data"
    allowed_redirect_uris: tuple[str, ...] = DEFAULT_REDIRECT_URIS
    access_token_ttl: int = 3600
    refresh_token_ttl: int = 60 * 60 * 24 * 30
    max_body_chars: int = 20000

    @property
    def ews_endpoint(self) -> str:
        """Accepts an OWA URL, a server root, or the EWS URL itself."""
        parsed = urlparse(self.exchange_url)
        if parsed.path.lower().endswith("/ews/exchange.asmx"):
            return self.exchange_url
        return f"{parsed.scheme}://{parsed.netloc}/EWS/Exchange.asmx"

    @property
    def public_host(self) -> str:
        return urlparse(self.public_url).netloc


def load_settings(env_file: str | os.PathLike | None = ".env") -> Settings:
    if env_file:
        _load_dotenv(Path(env_file))
    env = dict(os.environ)
    if env.get("SETTINGS_FILE"):
        env.update(_read_settings_file(env["SETTINGS_FILE"]))

    missing = [k for k in ("EXCHANGE_URL", "EXCHANGE_USERNAME", "EXCHANGE_PASSWORD",
                           "PUBLIC_URL", "CONNECTOR_PASSWORD") if not env.get(k)]
    if missing:
        raise ConfigError("Missing required settings: " + ", ".join(missing))

    public_url = env["PUBLIC_URL"].rstrip("/")
    if not public_url.startswith("https://") and not _bool(env.get("ALLOW_HTTP_PUBLIC_URL"), False):
        raise ConfigError("PUBLIC_URL must start with https:// (Claude only connects over HTTPS)")

    password = env["CONNECTOR_PASSWORD"]
    if len(password) < 12:
        raise ConfigError("CONNECTOR_PASSWORD must be at least 12 characters")

    auth = env.get("EXCHANGE_AUTH", "ntlm").strip().lower()
    if auth not in ("ntlm", "basic"):
        raise ConfigError("EXCHANGE_AUTH must be 'ntlm' or 'basic'")

    redirects = tuple(u.strip() for u in env.get("ALLOWED_REDIRECT_URIS", "").split(",") if u.strip())

    return Settings(
        exchange_url=env["EXCHANGE_URL"].strip(),
        exchange_username=env["EXCHANGE_USERNAME"].strip(),
        exchange_password=env["EXCHANGE_PASSWORD"],
        exchange_auth=auth,
        verify_ssl=_bool(env.get("VERIFY_SSL"), True),
        timezone=env.get("TIMEZONE", "UTC").strip() or "UTC",
        public_url=public_url,
        connector_password=password,
        data_dir=env.get("DATA_DIR", "/data"),
        allowed_redirect_uris=redirects or DEFAULT_REDIRECT_URIS,
        access_token_ttl=int(env.get("ACCESS_TOKEN_TTL", "3600")),
        refresh_token_ttl=int(env.get("REFRESH_TOKEN_TTL", str(60 * 60 * 24 * 30))),
        max_body_chars=int(env.get("MAX_BODY_CHARS", "20000")),
    )
