"""The HTTP transport: NTLM breaks if two requests share a session at once."""
import threading
from collections import Counter
from types import SimpleNamespace

import pytest
import requests

from connector.ews import requests_transport
from connector.parse import EwsError


def test_simultaneous_requests_never_share_a_session(settings, monkeypatch):
    both_in_flight = threading.Barrier(2, timeout=5)
    used = []

    def post(self, *args, **kwargs):
        used.append(self)
        both_in_flight.wait()
        return SimpleNamespace(status_code=200, text="ok")

    monkeypatch.setattr(requests.Session, "post", post)
    send = requests_transport(settings)
    for _ in range(3):
        threads = [threading.Thread(target=send, args=("<x/>",)) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    assert len(used) == 6
    for pair in (used[0:2], used[2:4], used[4:6]):
        assert pair[0] is not pair[1]
    assert sorted(Counter(map(id, used)).values()) == [3, 3]  # and idle sessions are reused


def test_a_session_is_dropped_after_a_rejected_sign_in(settings, monkeypatch):
    used = []

    def post(self, *args, **kwargs):
        used.append(self)
        return SimpleNamespace(status_code=401 if len(used) == 1 else 200, text="ok")

    monkeypatch.setattr(requests.Session, "post", post)
    send = requests_transport(settings)
    with pytest.raises(EwsError, match="rejected the sign-in"):
        send("<x/>")
    assert send("<x/>") == "ok"
    assert used[0] is not used[1]
