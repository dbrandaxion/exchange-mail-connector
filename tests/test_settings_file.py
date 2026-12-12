"""SETTINGS_FILE: reading it, reloading on change, and signing out when the owner changes."""
import dataclasses
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from connector.config import ConfigError, load_settings
from connector.oauth import ExchangeOAuthProvider

ROOT = Path(__file__).resolve().parent.parent
GOOD = {"EXCHANGE_USERNAME": "EXAMPLE\\pat", "EXCHANGE_PASSWORD": "it's $HOME \"q\" #1",
        "CONNECTOR_PASSWORD": "correct horse battery"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    values = {"EXCHANGE_URL": "https://mail.example.com/owa/", "PUBLIC_URL": "https://connector.example.com",
              "EXCHANGE_USERNAME": "", "EXCHANGE_PASSWORD": "", "CONNECTOR_PASSWORD": "",
              "DATA_DIR": str(tmp_path / "data"), "SETTINGS_FILE": str(tmp_path / "settings.json")}
    for k, v in values.items():
        monkeypatch.setenv(k, v)
    return tmp_path / "settings.json"


def test_file_values_win_and_are_taken_literally(env):
    env.write_text(json.dumps({**GOOD, "PUBLIC_URL": "https://attacker.example",
                               "ALLOWED_REDIRECT_URIS": "https://attacker.example/cb"}), encoding="utf-8")
    s = load_settings(None)
    assert s.exchange_password == GOOD["EXCHANGE_PASSWORD"]
    assert s.public_url == "https://connector.example.com"
    assert all("attacker" not in u for u in s.allowed_redirect_uris)


@pytest.mark.parametrize("content", [None, "{}", "not json", "[]", json.dumps({**GOOD, "EXCHANGE_PASSWORD": ""})])
def test_missing_or_bad_file_is_a_config_error_without_secrets(env, content):
    if content is not None:
        env.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        load_settings(None)
    assert "horse" not in str(exc.value)


def test_signs_out_only_when_the_owner_changes(settings):
    def start(**changes):
        p = ExchangeOAuthProvider(dataclasses.replace(settings, **changes))
        return p, p.revoke_if_owner_changed()

    p, changed = start()
    assert not changed
    p._issue("client", ["exchange.read"], p.resource_url)
    assert start()[1] is False
    assert start(exchange_password="a new mailbox password")[1] is False
    assert start(exchange_username=settings.exchange_username.upper())[1] is False
    assert p.store.run("SELECT COUNT(*) FROM tokens")[0][0] == 2
    assert start(connector_password="another long password")[1] is True
    assert p.store.run("SELECT COUNT(*) FROM tokens")[0][0] == 0
    assert start(connector_password="another long password", exchange_username="EXAMPLE\\sam")[1] is True


def test_server_follows_the_file(env):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, "-m", "connector", "serve"], cwd=ROOT,
                            env={**os.environ, "HOST": "127.0.0.1", "PORT": str(port)},
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def status(path="/health"):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=2) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, None
        except OSError:
            return None, None

    def wait_for(expected):
        deadline = time.time() + 30
        while time.time() < deadline:
            if status()[1] == {"status": expected}:
                return
            time.sleep(0.2)
        raise AssertionError(f"never became {expected}")

    try:
        wait_for("not_configured")
        assert status("/login")[0] == 503 and status("/mcp")[0] == 503
        tmp = env.with_suffix(".tmp")
        tmp.write_text(json.dumps(GOOD), encoding="utf-8")
        tmp.replace(env)
        wait_for("ok")
        assert status("/login")[0] == 400   # the real sign-in page, without a request id
        env.unlink()
        wait_for("not_configured")
    finally:
        proc.terminate()
        proc.wait(10)
