import base64
import hashlib
import time

import httpx
import jwt as pyjwt
import pytest

import server


@pytest.fixture
def code():
    c = "test-code"
    server._code_store[c] = {
        "jti": "test-jti", "email": "x@example.com", "code_challenge": "test-challenge",
        "client_redirect_uri": "http://localhost/cb", "client_state": None,
        "read_only": False, "created": time.time(),
    }
    yield c
    server._code_store.pop(c, None)


async def test_token_rejects_multipart_form_values_cleanly(code):
    # Regression coverage (ported from the Gmail sibling project): a client
    # posting /token as multipart/form-data with code_verifier as a file part
    # (instead of a plain field) would otherwise crash _pkce_ok's
    # verifier.encode() with an unhandled AttributeError (UploadFile has no
    # .encode()), returning a 500 instead of a clean 400.
    transport = httpx.ASGITransport(app=server.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.post("/token", data={"code": code}, files={"code_verifier": ("f.txt", b"data")})
    assert r.status_code == 400
    assert r.json() == {"error": "invalid_grant"}


async def test_token_rejects_missing_verifier(code):
    transport = httpx.ASGITransport(app=server.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.post("/token", data={"code": code})
    assert r.status_code == 400
    assert r.json() == {"error": "invalid_grant"}


async def test_token_rejects_unknown_code():
    transport = httpx.ASGITransport(app=server.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.post("/token", data={"code": "does-not-exist", "code_verifier": "x"})
    assert r.status_code == 400
    assert r.json() == {"error": "invalid_grant"}


async def test_token_issues_jwt_with_expected_claims(code):
    verifier = "a-valid-verifier-string-1234567890"
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    server._code_store[code]["code_challenge"] = challenge

    transport = httpx.ASGITransport(app=server.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.post("/token", data={"code": code, "code_verifier": verifier})
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "Bearer"
    payload = pyjwt.decode(body["access_token"], server.JWT_SECRET, algorithms=["HS256"])
    assert payload["jti"] == "test-jti"
    assert payload["email"] == "x@example.com"
    assert payload["read_only"] is False
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["pragma"] == "no-cache"


async def test_token_rejects_mismatched_redirect_uri(code):
    verifier = "a-valid-verifier-string-1234567890"
    digest = hashlib.sha256(verifier.encode()).digest()
    server._code_store[code]["code_challenge"] = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    transport = httpx.ASGITransport(app=server.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.post("/token", data={"code": code, "code_verifier": verifier,
                                         "redirect_uri": "https://evil.example.com/cb"})
    assert r.status_code == 400
    assert r.json() == {"error": "invalid_grant"}


async def test_token_carries_encrypted_refresh_token(code):
    server._token_store["test-jti"] = {"refresh_token": "ms-rt-1", "jwt_exp": time.time() + 600}
    try:
        verifier = "v" * 43
        server._code_store[code]["code_challenge"] = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        transport = httpx.ASGITransport(app=server.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            r = await c.post("/token", data={"code": code, "code_verifier": verifier})
        claims = pyjwt.decode(r.json()["access_token"], server.JWT_SECRET, algorithms=["HS256"])
        assert "ms-rt-1" not in r.text
        assert server._MRT_KEY.decrypt(claims["mrt"].encode()) == b"ms-rt-1"
    finally:
        server._token_store.pop("test-jti", None)


def test_restore_session_rebuilds_a_lost_session():
    payload = {"jti": "lost", "email": "a@example.com", "read_only": True, "exp": 123,
               "mrt": server._MRT_KEY.encrypt(b"ms-rt-2").decode()}
    try:
        server._restore_session(payload)
        d = server._token_store["lost"]
        assert d["refresh_token"] == "ms-rt-2" and d["expiry"] == 0 and d["read_only"] is True
    finally:
        server._token_store.pop("lost", None)


def test_restore_session_refuses_a_bad_token():
    with pytest.raises(server.ReauthRequired):
        server._restore_session({"jti": "x1", "email": "a@example.com", "exp": 1, "mrt": "junk"})
    assert "x1" not in server._token_store
