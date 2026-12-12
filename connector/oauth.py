"""A small, single-user OAuth 2.1 authorization server for the connector.

Claude custom connectors sign in with OAuth: Claude registers itself
(Dynamic Client Registration), sends the browser to /authorize, and swaps the
returned code for tokens (with PKCE). The MCP SDK provides those endpoints;
this module supplies the storage and the one page a person sees: a sign-in
form that asks for CONNECTOR_PASSWORD.

Safeguards:
- Only Claude's own callback addresses can be registered (ALLOWED_REDIRECT_URIS),
  so nobody can use this server to hand tokens to another site.
- Tokens, codes and refresh tokens are stored only as SHA-256 hashes.
- Wrong passwords are limited per sign-in attempt and server-wide.
- Anyone can register or open a sign-in page, so what that stores is bounded:
  clients nobody signed in with expire, and only the newest are kept.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from .config import Settings

SCOPE = "exchange.read"
LOGIN_PATH = "/login"
PENDING_TTL = 600          # seconds a sign-in page stays valid
CODE_TTL = 300             # seconds an authorization code stays valid
MAX_TRIES_PER_REQUEST = 5
LOCKOUT_FAILURES = 10      # server-wide failures ...
LOCKOUT_WINDOW = 900       # ... within this many seconds lock sign-in ...
LOCKOUT_SECONDS = 900      # ... for this long
UNUSED_CLIENT_TTL = 86400  # seconds a client is kept if nobody signs in with it
MAX_UNUSED_CLIENTS = 500   # ... and at most this many, newest first
MAX_PENDING = 500          # open sign-in pages, newest first
MAX_CLIENT_INFO = 8192     # characters of registration data per client


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class Store:
    """SQLite storage. One file, created under DATA_DIR."""

    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS clients (id TEXT PRIMARY KEY, info TEXT NOT NULL, created REAL,
                                                    approved INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS pending (id TEXT PRIMARY KEY, client_id TEXT, params TEXT,
                                                    tries INTEGER DEFAULT 0, created REAL);
                CREATE TABLE IF NOT EXISTS codes (hash TEXT PRIMARY KEY, data TEXT, expires REAL);
                CREATE TABLE IF NOT EXISTS tokens (hash TEXT PRIMARY KEY, kind TEXT, client_id TEXT,
                                                   scopes TEXT, resource TEXT, expires REAL, grant_id TEXT);
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                """
            )

    def run(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()


class ExchangeOAuthProvider:
    """Implements the SDK's OAuthAuthorizationServerProvider protocol."""

    def __init__(self, settings: Settings, store: Store | None = None):
        self.settings = settings
        self.store = store or Store(str(Path(settings.data_dir) / "connector.db"))
        self.resource_url = settings.public_url + "/mcp"
        self._failures: list[float] = []
        self._locked_until = 0.0

    # ── Clients (Dynamic Client Registration) ──────────────────────────────
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        rows = self.store.run("SELECT info FROM clients WHERE id = ?", (client_id,))
        return OAuthClientInformationFull.model_validate_json(rows[0][0]) if rows else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = [str(u) for u in (client_info.redirect_uris or [])]
        if not uris:
            raise RegistrationError("invalid_redirect_uri", "redirect_uris is required")
        bad = [u for u in uris if u not in self.settings.allowed_redirect_uris]
        if bad:
            raise RegistrationError(
                "invalid_redirect_uri",
                "This connector only accepts Claude's callback addresses (see ALLOWED_REDIRECT_URIS).",
            )
        info = client_info.model_dump_json()
        if len(info) > MAX_CLIENT_INFO:
            raise RegistrationError("invalid_client_metadata", "Registration data is too long")
        self._purge()
        self.store.run(
            "INSERT OR REPLACE INTO clients (id, info, created) VALUES (?, ?, ?)",
            (client_info.client_id, info, time.time()),
        )
        self.store.run(
            "DELETE FROM clients WHERE approved = 0 AND id NOT IN "
            "(SELECT id FROM clients WHERE approved = 0 ORDER BY created DESC, rowid DESC LIMIT ?)",
            (MAX_UNUSED_CLIENTS,),
        )

    # ── Authorization ──────────────────────────────────────────────────────
    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if params.resource and params.resource.rstrip("/") not in (self.resource_url, self.settings.public_url):
            raise AuthorizeError("invalid_target", "Unknown resource")
        self._purge()
        request_id = secrets.token_urlsafe(32)
        self.store.run(
            "INSERT INTO pending (id, client_id, params, created) VALUES (?, ?, ?, ?)",
            (request_id, client.client_id, params.model_dump_json(), time.time()),
        )
        self.store.run(
            "DELETE FROM pending WHERE id NOT IN "
            "(SELECT id FROM pending ORDER BY created DESC, rowid DESC LIMIT ?)", (MAX_PENDING,))
        return f"{self.settings.public_url}{LOGIN_PATH}?request={request_id}"

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str):
        rows = self.store.run("SELECT data, expires FROM codes WHERE hash = ?", (_hash(authorization_code),))
        if not rows or rows[0][1] < time.time():
            return None
        code = AuthorizationCode.model_validate_json(rows[0][0])
        if code.client_id != client.client_id:
            return None
        return code.model_copy(update={"code": authorization_code})

    async def exchange_authorization_code(self, client: OAuthClientInformationFull,
                                          authorization_code: AuthorizationCode) -> OAuthToken:
        deleted = self.store.run("DELETE FROM codes WHERE hash = ? RETURNING hash",
                                 (_hash(authorization_code.code),))
        if not deleted:
            raise TokenError("invalid_grant", "Authorization code already used")
        return self._issue(client.client_id, authorization_code.scopes,
                           authorization_code.resource or self.resource_url)

    # ── Tokens ─────────────────────────────────────────────────────────────
    def _issue(self, client_id: str, scopes: list[str], resource: str) -> OAuthToken:
        now = time.time()
        grant_id = secrets.token_hex(16)
        access = secrets.token_urlsafe(32)
        refresh = secrets.token_urlsafe(48)
        scope_str = " ".join(scopes)
        self.store.run(
            "INSERT INTO tokens VALUES (?, 'access', ?, ?, ?, ?, ?)",
            (_hash(access), client_id, scope_str, resource, now + self.settings.access_token_ttl, grant_id),
        )
        self.store.run(
            "INSERT INTO tokens VALUES (?, 'refresh', ?, ?, ?, ?, ?)",
            (_hash(refresh), client_id, scope_str, resource, now + self.settings.refresh_token_ttl, grant_id),
        )
        return OAuthToken(access_token=access, expires_in=self.settings.access_token_ttl,
                          scope=scope_str, refresh_token=refresh)

    def _load(self, token: str, kind: str):
        rows = self.store.run(
            "SELECT client_id, scopes, resource, expires FROM tokens WHERE hash = ? AND kind = ?",
            (_hash(token), kind),
        )
        if not rows or rows[0][3] < time.time():
            return None
        client_id, scopes, resource, expires = rows[0]
        cls = AccessToken if kind == "access" else RefreshToken
        return cls(token=token, client_id=client_id, scopes=scopes.split() if scopes else [],
                   expires_at=int(expires), resource=resource, subject="owner")

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str):
        token = self._load(refresh_token, "refresh")
        return token if token and token.client_id == client.client_id else None

    async def exchange_refresh_token(self, client: OAuthClientInformationFull,
                                     refresh_token: RefreshToken, scopes: list[str]) -> OAuthToken:
        # Rotate: the old refresh token and its access token stop working.
        rows = self.store.run("SELECT grant_id FROM tokens WHERE hash = ? AND kind = 'refresh'",
                              (_hash(refresh_token.token),))
        if not rows:
            raise TokenError("invalid_grant", "Refresh token is no longer valid")
        self.store.run("DELETE FROM tokens WHERE grant_id = ?", (rows[0][0],))
        granted = [s for s in (scopes or refresh_token.scopes) if s in refresh_token.scopes]
        return self._issue(client.client_id, granted or refresh_token.scopes,
                           refresh_token.resource or self.resource_url)

    async def load_access_token(self, token: str) -> AccessToken | None:
        return self._load(token, "access")

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        rows = self.store.run("SELECT grant_id FROM tokens WHERE hash = ?", (_hash(token.token),))
        if rows:
            self.store.run("DELETE FROM tokens WHERE grant_id = ?", (rows[0][0],))

    # ── Housekeeping ───────────────────────────────────────────────────────
    def _purge(self) -> None:
        now = time.time()
        self.store.run("DELETE FROM pending WHERE created < ?", (now - PENDING_TTL,))
        self.store.run("DELETE FROM codes WHERE expires < ?", (now,))
        self.store.run("DELETE FROM tokens WHERE expires < ?", (now,))
        self.store.run("DELETE FROM clients WHERE approved = 0 AND created < ?", (now - UNUSED_CLIENT_TTL,))

    def revoke_all(self) -> int:
        """Sign every connected client out (used by the `revoke` command)."""
        n = len(self.store.run("SELECT hash FROM tokens"))
        for table in ("tokens", "codes", "pending"):
            self.store.run(f"DELETE FROM {table}")
        return n

    def revoke_if_owner_changed(self) -> bool:
        """Sign everyone out if the mailbox or the connector password changed since last time.

        Otherwise an old sign-in would keep working after a password change, or
        carry over to a different mailbox.
        """
        owner = f"{self.settings.exchange_username.lower()}\0{self.settings.connector_password}".encode()

        def digest(salt: str) -> str:
            return hashlib.scrypt(owner, salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()

        rows = self.store.run("SELECT value FROM meta WHERE key = 'owner'")
        if rows:
            salt, known = rows[0][0].split(":")
            if hmac.compare_digest(digest(salt), known):
                return False
            self.revoke_all()
        salt = secrets.token_hex(16)
        self.store.run("INSERT OR REPLACE INTO meta VALUES ('owner', ?)", (f"{salt}:{digest(salt)}",))
        return bool(rows)

    # ── The sign-in page ───────────────────────────────────────────────────
    def _pending(self, request_id: str):
        rows = self.store.run(
            "SELECT client_id, params, tries, created FROM pending WHERE id = ?", (request_id,))
        if not rows or rows[0][3] < time.time() - PENDING_TTL:
            return None
        return rows[0]

    def _locked(self) -> bool:
        now = time.time()
        self._failures = [t for t in self._failures if t > now - LOCKOUT_WINDOW]
        return now < self._locked_until

    def _record_failure(self, request_id: str) -> None:
        now = time.time()
        self._failures.append(now)
        if len(self._failures) >= LOCKOUT_FAILURES:
            self._locked_until = now + LOCKOUT_SECONDS
            self._failures.clear()
        self.store.run("UPDATE pending SET tries = tries + 1 WHERE id = ?", (request_id,))
        self.store.run("DELETE FROM pending WHERE id = ? AND tries >= ?", (request_id, MAX_TRIES_PER_REQUEST))

    async def login_page(self, request: Request) -> Response:
        if request.method == "GET":
            request_id = request.query_params.get("request", "")
            pending = self._pending(request_id)
            if not pending:
                return _page("This sign-in link has expired. Go back to Claude and connect again.", status=400)
            client = await self.get_client(pending[0])
            return _login_form(request_id, client, error=None)

        form = await request.form()
        request_id = str(form.get("request", ""))
        password = str(form.get("password", ""))
        pending = self._pending(request_id)
        if not pending:
            return _page("This sign-in link has expired. Go back to Claude and connect again.", status=400)
        client = await self.get_client(pending[0])
        if self._locked():
            return _page("Too many wrong passwords. Sign-in is paused for 15 minutes.", status=429)
        if not hmac.compare_digest(password.encode(), self.settings.connector_password.encode()):
            self._record_failure(request_id)
            if not self._pending(request_id):
                return _page("Too many wrong passwords for this sign-in. Go back to Claude and connect again.",
                             status=403)
            return _login_form(request_id, client, error="That password is not right.", status=401)

        params = AuthorizationParams.model_validate_json(pending[1])
        # Approved clients are kept for good: Claude reuses its client id when it reconnects.
        self.store.run("UPDATE clients SET approved = 1 WHERE id = ?", (pending[0],))
        self.store.run("DELETE FROM pending WHERE id = ?", (request_id,))
        code = secrets.token_urlsafe(32)
        auth_code = AuthorizationCode(
            code="",  # stored hashed; the real value is only in the redirect
            scopes=[SCOPE],
            expires_at=time.time() + CODE_TTL,
            client_id=pending[0],
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource or self.resource_url,
            subject="owner",
        )
        self.store.run("INSERT INTO codes VALUES (?, ?, ?)",
                       (_hash(code), auth_code.model_dump_json(), auth_code.expires_at))
        target = construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)
        return RedirectResponse(target, status_code=302, headers=_SECURITY_HEADERS)


_SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}

_STYLE = (
    "body{font-family:system-ui,sans-serif;max-width:26rem;margin:4rem auto;padding:0 1rem;color:#222}"
    "input{width:100%;padding:.6rem;font-size:1rem;margin:.5rem 0 1rem;box-sizing:border-box}"
    "button{padding:.6rem 1.2rem;font-size:1rem}.err{color:#b00020}.muted{color:#666;font-size:.9rem}"
)


def _page(message: str, status: int = 200) -> HTMLResponse:
    body = (f"<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' "
            f"content='width=device-width,initial-scale=1'><title>Mail connector</title>"
            f"<style>{_STYLE}</style></head><body><p>{html.escape(message)}</p></body></html>")
    return HTMLResponse(body, status_code=status, headers=_SECURITY_HEADERS)


def _login_form(request_id: str, client: OAuthClientInformationFull | None, error: str | None,
                status: int = 200) -> HTMLResponse:
    name = (client.client_name if client and client.client_name else "An app")
    host = ""
    if client and client.redirect_uris:
        host = urlparse(str(client.redirect_uris[0])).netloc
    err = f"<p class='err'>{html.escape(error)}</p>" if error else ""
    body = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>Connect your work mail</title><style>{_STYLE}</style></head><body>"
        "<h2>Connect your work mail</h2>"
        f"<p><b>{html.escape(name)}</b> wants to read the mail, calendar and contacts on this server."
        + (f" You will be sent back to <b>{html.escape(host)}</b>." if host else "")
        + "</p>" + err
        + "<form method='post' action='" + LOGIN_PATH + "'>"
        f"<input type='hidden' name='request' value='{html.escape(request_id, quote=True)}'>"
        "<label>Connector password<input type='password' name='password' autocomplete='current-password' "
        "autofocus required></label>"
        "<button type='submit'>Allow</button></form>"
        "<p class='muted'>Only continue if you started this from Claude.</p>"
        "</body></html>"
    )
    return HTMLResponse(body, status_code=status, headers=_SECURITY_HEADERS)
