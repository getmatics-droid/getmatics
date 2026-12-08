import time

from getmatics.auth import tokens


def test_round_trip():
    token = tokens.sign({"uid": "abc"}, 60, "session")
    assert tokens.verify(token, "session")["uid"] == "abc"


def test_wrong_purpose_rejected():
    token = tokens.sign({"n": "x"}, 60, "state")
    assert tokens.verify(token, "session") is None


def test_tampered_payload_rejected():
    token = tokens.sign({"uid": "abc"}, 60, "session")
    raw, mac = token.split(".")
    forged = tokens.sign({"uid": "evil"}, 60, "session").split(".")[0]
    assert tokens.verify(f"{forged}.{mac}", "session") is None
    assert tokens.verify(raw + "x." + mac, "session") is None


def test_expired_rejected(monkeypatch):
    token = tokens.sign({"uid": "abc"}, 1, "session")
    real = time.time
    monkeypatch.setattr(tokens.time, "time", lambda: real() + 10)
    assert tokens.verify(token, "session") is None


def test_garbage_rejected():
    for value in (None, "", "abc", "a.b.c", "!!!.???"):
        assert tokens.verify(value, "session") is None
