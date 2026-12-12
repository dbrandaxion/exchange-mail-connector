"""End to end: Claude-style OAuth sign-in, then MCP calls over Streamable HTTP."""
import base64
import hashlib
import json
import secrets
from urllib.parse import parse_qs, urlparse

import pytest
from starlette.testclient import TestClient

from connector import oauth
from connector.oauth import ExchangeOAuthProvider
from connector.server import build_app
from fake_ews import FakeExchange

BASE = "https://connector.example.com"
CALLBACK = "https://claude.ai/api/mcp/auth_callback"
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@pytest.fixture
def client(settings):
    with TestClient(build_app(settings, transport=FakeExchange()), base_url=BASE) as c:
        yield c


def _pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


def _register(client, redirect=CALLBACK):
    return client.post("/register", json={
        "client_name": "Claude", "redirect_uris": [redirect],
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    })


def _start_auth(client, client_id, challenge):
    r = client.get("/authorize", params={
        "response_type": "code", "client_id": client_id, "redirect_uri": CALLBACK,
        "code_challenge": challenge, "code_challenge_method": "S256", "state": "xyz",
        "resource": BASE + "/mcp",
    }, follow_redirects=False)
    assert r.status_code == 302, r.text
    login = urlparse(r.headers["location"])
    assert login.path == "/login"
    return parse_qs(login.query)["request"][0]


def _sign_in(client):
    client_id = _register(client).json()["client_id"]
    verifier, challenge = _pkce()
    request_id = _start_auth(client, client_id, challenge)
    r = client.post("/login", data={"request": request_id, "password": "correct horse battery"},
                    follow_redirects=False)
    assert r.status_code == 302
    back = urlparse(r.headers["location"])
    assert f"{back.scheme}://{back.netloc}{back.path}" == CALLBACK
    q = parse_qs(back.query)
    assert q["state"] == ["xyz"]
    r = client.post("/token", data={
        "grant_type": "authorization_code", "code": q["code"][0], "redirect_uri": CALLBACK,
        "client_id": client_id, "code_verifier": verifier, "resource": BASE + "/mcp",
    })
    assert r.status_code == 200, r.text
    return client_id, r.json()


def _rpc(client, token, method, params=None, id_=1):
    body = {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}
    headers = dict(MCP_HEADERS, Authorization=f"Bearer {token}")
    return client.post("/mcp", headers=headers, content=json.dumps(body))


def _initialize(client, token):
    r = _rpc(client, token, "initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"}})
    assert r.status_code == 200, r.text
    return r


def _call(client, token, name, args):
    _initialize(client, token)
    r = _rpc(client, token, "tools/call", {"name": name, "arguments": args}, id_=2)
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert not result.get("isError"), result
    return result["structuredContent"]


# ── Discovery and protection ─────────────────────────────────────────────────

def test_metadata_is_published(client):
    prm = client.get("/.well-known/oauth-protected-resource/mcp").json()
    assert prm["resource"] == BASE + "/mcp"
    meta = client.get("/.well-known/oauth-authorization-server").json()
    assert meta["registration_endpoint"] == BASE + "/register"
    assert "S256" in meta["code_challenge_methods_supported"]


def test_mcp_requires_a_token(client):
    r = client.post("/mcp", headers=MCP_HEADERS, content="{}")
    assert r.status_code == 401
    assert "resource_metadata" in r.headers["www-authenticate"]
    r = client.post("/mcp", headers=dict(MCP_HEADERS, Authorization="Bearer made-up"), content="{}")
    assert r.status_code == 401


def test_only_claude_callbacks_can_register(client):
    r = _register(client, redirect="https://attacker.example/callback")
    assert r.status_code == 400
    assert r.json()["error"] == "invalid_redirect_uri"


def test_wrong_password_is_refused_then_locked(client):
    client_id = _register(client).json()["client_id"]
    request_id = _start_auth(client, client_id, _pkce()[1])
    page = client.get("/login", params={"request": request_id})
    assert page.status_code == 200 and "Claude" in page.text and "claude.ai" in page.text
    assert page.headers["x-frame-options"] == "DENY"
    for _ in range(4):
        r = client.post("/login", data={"request": request_id, "password": "guess"}, follow_redirects=False)
        assert r.status_code == 401
    r = client.post("/login", data={"request": request_id, "password": "guess"}, follow_redirects=False)
    assert r.status_code == 403
    # The sign-in request is gone even with the right password now
    r = client.post("/login", data={"request": request_id, "password": "correct horse battery"},
                    follow_redirects=False)
    assert r.status_code == 400


def _count(provider, table):
    return provider.store.run(f"SELECT COUNT(*) FROM {table}")[0][0]


def test_anonymous_registrations_are_bounded(settings, monkeypatch):
    monkeypatch.setattr(oauth, "MAX_UNUSED_CLIENTS", 5)
    monkeypatch.setattr(oauth, "MAX_PENDING", 3)
    provider = ExchangeOAuthProvider(settings)
    with TestClient(build_app(settings, transport=FakeExchange(), provider=provider), base_url=BASE) as c:
        owner_id, tokens = _sign_in(c)
        ids = [_register(c).json()["client_id"] for _ in range(20)]
        assert _count(provider, "clients") == 5 + 1
        # The newest still works, so a real sign-in gets through a flood
        newest = [_start_auth(c, ids[-1], _pkce()[1]) for _ in range(10)][-1]
        assert _count(provider, "pending") == 3
        assert c.get("/login", params={"request": newest}).status_code == 200

        # Unused clients expire; the one that signed in stays, even after a revoke
        provider.store.run("UPDATE clients SET created = created - ?", (oauth.UNUSED_CLIENT_TTL + 1,))
        fresh = _register(c).json()["client_id"]
        assert {r[0] for r in provider.store.run("SELECT id FROM clients")} == {owner_id, fresh}
        assert _rpc(c, tokens["access_token"], "tools/list").status_code == 200
        provider.revoke_all()
        _start_auth(c, owner_id, _pkce()[1])


def test_oversized_registration_is_refused(client):
    r = client.post("/register", json={"client_name": "x" * 10000, "redirect_uris": [CALLBACK]})
    assert r.status_code == 400
    assert r.json()["error"] == "invalid_client_metadata"


def test_wrong_host_header_is_refused(settings):
    with TestClient(build_app(settings, transport=FakeExchange()), base_url="https://evil.example") as c:
        _, tokens = _sign_in(c)
        r = _rpc(c, tokens["access_token"], "tools/list")
        assert r.status_code in (400, 421)


# ── Signed in ────────────────────────────────────────────────────────────────

def test_code_is_single_use_and_pkce_checked(client):
    client_id = _register(client).json()["client_id"]
    verifier, challenge = _pkce()
    request_id = _start_auth(client, client_id, challenge)
    r = client.post("/login", data={"request": request_id, "password": "correct horse battery"},
                    follow_redirects=False)
    code = parse_qs(urlparse(r.headers["location"]).query)["code"][0]
    bad = client.post("/token", data={"grant_type": "authorization_code", "code": code,
                                      "redirect_uri": CALLBACK, "client_id": client_id,
                                      "code_verifier": "wrong" * 10})
    assert bad.status_code == 400
    ok = client.post("/token", data={"grant_type": "authorization_code", "code": code,
                                     "redirect_uri": CALLBACK, "client_id": client_id,
                                     "code_verifier": verifier})
    assert ok.status_code == 200
    again = client.post("/token", data={"grant_type": "authorization_code", "code": code,
                                        "redirect_uri": CALLBACK, "client_id": client_id,
                                        "code_verifier": verifier})
    assert again.status_code == 400


def test_tools_are_listed_and_read_only(client):
    _, tokens = _sign_in(client)
    _initialize(client, tokens["access_token"])
    r = _rpc(client, tokens["access_token"], "tools/list", id_=2)
    tools = {t["name"]: t for t in r.json()["result"]["tools"]}
    assert set(tools) == {"list_mail_folders", "list_messages", "search_mail", "read_message",
                          "list_events", "get_event", "find_people"}
    assert all(t["annotations"]["readOnlyHint"] for t in tools.values())


def test_tool_calls(client):
    _, tokens = _sign_in(client)
    token = tokens["access_token"]
    msgs = _call(client, token, "list_messages", {"folder": "inbox", "limit": 2})
    assert msgs["messages"][0]["subject"] == "Q4 invoice"
    msg = _call(client, token, "read_message", {"message_id": "MSG-1"})
    assert msg["body_truncated"] is True and msg["attachments"][0]["name"] == "invoice.pdf"
    events = _call(client, token, "list_events", {"start": "2026-12-14"})
    assert events["timezone"] == "America/Boise" and events["events"][0]["subject"] == "Team standup"
    people = _call(client, token, "find_people", {"query": "pat"})
    assert people["people"][0]["email"] == "pat@example.com"
    missing = _call(client, token, "read_message", {"message_id": "MISSING"})
    assert "ErrorItemNotFound" in missing["error"]


def test_refresh_rotates_tokens(client):
    client_id, tokens = _sign_in(client)
    r = client.post("/token", data={"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"],
                                    "client_id": client_id})
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["access_token"] != tokens["access_token"]
    # Old access and refresh tokens stop working
    assert _rpc(client, tokens["access_token"], "tools/list").status_code == 401
    r = client.post("/token", data={"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"],
                                    "client_id": client_id})
    assert r.status_code == 400
    _initialize(client, new["access_token"])


def test_tokens_survive_a_restart(settings):
    with TestClient(build_app(settings, transport=FakeExchange()), base_url=BASE) as c:
        _, tokens = _sign_in(c)
    with TestClient(build_app(settings, transport=FakeExchange()), base_url=BASE) as c:
        _initialize(c, tokens["access_token"])
