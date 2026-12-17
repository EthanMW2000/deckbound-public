from urllib.parse import parse_qs, urlparse

from app import oidc
from conftest import signup


def _enable_oidc(monkeypatch, user_map="alice=alice_user"):
    oidc.clear_state()
    monkeypatch.setenv("OIDC_ISSUER", "https://auth.example.test")
    monkeypatch.setenv("OIDC_CLIENT_ID", "deckbound")
    monkeypatch.setenv("OIDC_CLIENT_SECRET", "top-secret")
    monkeypatch.setenv("OIDC_USER_MAP", user_map)

    async def fake_discovery(issuer: str):
        return {
            "authorization_endpoint": f"{issuer}/api/oidc/authorization",
            "token_endpoint": f"{issuer}/api/oidc/token",
            "userinfo_endpoint": f"{issuer}/api/oidc/userinfo",
        }

    monkeypatch.setattr(oidc, "fetch_discovery", fake_discovery)


def test_oidc_disabled_by_default(client, monkeypatch):
    oidc.clear_state()
    monkeypatch.delenv("OIDC_ISSUER", raising=False)
    r = client.get("/api/auth/oidc/config")
    assert r.status_code == 200
    assert r.json() == {"enabled": False, "name": "SSO"}
    assert client.get("/api/auth/oidc/start", follow_redirects=False).status_code == 404
    assert client.post("/api/auth/oidc/exchange", json={"code": "abc"}).status_code == 404


def test_oidc_full_flow_with_user_map(client, monkeypatch):
    signup(client, "alice_user", "Alice")
    _enable_oidc(monkeypatch)

    seen: dict[str, str] = {}

    async def fake_exchange(cfg, code, code_verifier, redirect_uri):
        seen["code"] = code
        seen["code_verifier"] = code_verifier
        seen["redirect_uri"] = redirect_uri
        return {"sub": "sub-123", "preferred_username": "alice", "email": "alice@example.test"}

    monkeypatch.setattr(oidc, "exchange_code", fake_exchange)

    cfg_r = client.get("/api/auth/oidc/config")
    assert cfg_r.status_code == 200
    assert cfg_r.json() == {"enabled": True, "name": "SSO"}

    start_r = client.get("/api/auth/oidc/start", follow_redirects=False)
    assert start_r.status_code == 302
    loc = urlparse(start_r.headers["location"])
    assert loc.netloc == "auth.example.test"
    qs = parse_qs(loc.query)
    assert qs["client_id"] == ["deckbound"]
    assert qs["code_challenge_method"] == ["S256"]
    assert qs["redirect_uri"] == ["http://testserver/api/auth/oidc/callback"]
    state = qs["state"][0]
    assert start_r.cookies.get(oidc.STATE_COOKIE) == state

    cb_r = client.get(
        "/api/auth/oidc/callback",
        params={"code": "auth-code-1", "state": state},
        follow_redirects=False,
    )
    assert cb_r.status_code == 302
    frag = urlparse(cb_r.headers["location"]).fragment
    assert frag.startswith("oidc=")
    exchange_code = frag.split("=", 1)[1]
    assert seen["code"] == "auth-code-1"
    assert oidc._pkce_challenge(seen["code_verifier"]) == qs["code_challenge"][0]

    assert cb_r.cookies.get(oidc.EXCHANGE_COOKIE) == exchange_code

    # Another browser without the exchange cookie cannot redeem the code.
    saved_cookie = client.cookies.get(oidc.EXCHANGE_COOKIE)
    client.cookies.delete(oidc.EXCHANGE_COOKIE)
    assert client.post("/api/auth/oidc/exchange", json={"code": exchange_code}).status_code == 401
    client.cookies.set(oidc.EXCHANGE_COOKIE, saved_cookie)

    ex_r = client.post("/api/auth/oidc/exchange", json={"code": exchange_code})
    assert ex_r.status_code == 200
    body = ex_r.json()
    assert body["user"]["username"] == "alice_user"
    assert client.get("/api/me", headers={"Authorization": f"Bearer {body['token']}"}).status_code == 200

    # Exchange code is single-use.
    assert client.post("/api/auth/oidc/exchange", json={"code": exchange_code}).status_code == 401


def test_oidc_rejects_state_cookie_mismatch(client, monkeypatch):
    signup(client, "alice_user", "Alice")
    _enable_oidc(monkeypatch)

    start_r = client.get("/api/auth/oidc/start", follow_redirects=False)
    state = parse_qs(urlparse(start_r.headers["location"]).query)["state"][0]
    client.cookies.clear()

    cb_r = client.get(
        "/api/auth/oidc/callback",
        params={"code": "auth-code-1", "state": state},
        follow_redirects=False,
    )
    assert cb_r.status_code == 302
    assert urlparse(cb_r.headers["location"]).fragment == "oidc_error=invalid_state"


def test_oidc_rejects_unknown_account(client, monkeypatch):
    signup(client, "alice_user", "Alice")
    _enable_oidc(monkeypatch)

    async def fake_exchange(cfg, code, code_verifier, redirect_uri):
        return {"sub": "sub-999", "preferred_username": "stranger"}

    monkeypatch.setattr(oidc, "exchange_code", fake_exchange)

    start_r = client.get("/api/auth/oidc/start", follow_redirects=False)
    state = parse_qs(urlparse(start_r.headers["location"]).query)["state"][0]
    cb_r = client.get(
        "/api/auth/oidc/callback",
        params={"code": "auth-code-2", "state": state},
        follow_redirects=False,
    )
    assert cb_r.status_code == 302
    assert urlparse(cb_r.headers["location"]).fragment == "oidc_error=no_account"


def test_oidc_provider_error_redirects(client, monkeypatch):
    _enable_oidc(monkeypatch)
    cb_r = client.get(
        "/api/auth/oidc/callback",
        params={"error": "access_denied"},
        follow_redirects=False,
    )
    assert cb_r.status_code == 302
    assert urlparse(cb_r.headers["location"]).fragment == "oidc_error=cancelled"
