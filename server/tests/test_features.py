import pytest
from starlette.websockets import WebSocketDisconnect


def test_features_defaults(client, alice):
    headers, _ = alice
    res = client.get("/api/features")
    assert res.status_code == 200
    assert res.json() == {
        "ai_coach": True,
        "tabletop": True,
        "invites": True,
        "oidc": False,
        "games": ["riftbound", "magic"],
    }
    caps = client.get("/api/me", headers=headers).json()["capabilities"]
    assert caps["ai_coach"] is True
    assert caps["manage_invites"] is True
    assert caps["tabletop"] is True
    assert caps["games"] == ["riftbound", "magic"]


def test_disable_ai_coach(client, alice, monkeypatch):
    headers, _ = alice
    deck_id = client.post("/api/decks", headers=headers, json={"name": "Test"}).json()["id"]
    monkeypatch.setenv("FEATURE_AI_COACH", "0")

    assert client.get("/api/features").json()["ai_coach"] is False
    assert client.get("/api/me", headers=headers).json()["capabilities"]["ai_coach"] is False
    assert client.post(f"/api/decks/{deck_id}/coach", headers=headers, json={"message": "hi"}).status_code == 403
    assert client.post(
        f"/api/decks/{deck_id}/coach/apply",
        headers=headers,
        json={"revision": "0" * 64, "changes": [{"op": "add", "add": {"card_id": "ogn-002", "zone": "main", "qty": 1}}]},
    ).status_code == 403


def test_disable_tabletop(client, alice, monkeypatch):
    headers, _ = alice
    table = client.post("/api/tables", headers=headers, json={"name": "Match", "game": "riftbound"}).json()
    monkeypatch.setenv("FEATURE_TABLETOP", "false")

    assert client.get("/api/features").json()["tabletop"] is False
    assert client.get("/api/me", headers=headers).json()["capabilities"]["tabletop"] is False
    assert client.get("/api/tables", headers=headers).status_code == 404
    assert client.post("/api/tables", headers=headers, json={"name": "Blocked", "game": "riftbound"}).status_code == 404
    assert client.get(f"/api/tables/{table['id']}", headers=headers).status_code == 404
    assert client.post("/api/tables/spectate", headers=headers, json={"invite_code": table["invite_code"]}).status_code == 404
    assert client.put(f"/api/tables/{table['id']}/sleeve", headers=headers, json={"sleeve": "crimson"}).status_code == 404
    assert client.get("/api/matches", headers=headers).status_code == 404

    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(f"/ws/tables/{table['id']}", headers=headers) as ws:
            ws.receive_json()
    assert exc.value.code == 4404


def test_disable_invites(client, alice, monkeypatch):
    headers, _ = alice
    code = client.post("/api/admin/invites", headers=headers, json={"label": "Friend"}).json()["code"]
    monkeypatch.setenv("FEATURE_INVITES", "off")

    assert client.get("/api/features").json()["invites"] is False
    assert client.get("/api/me", headers=headers).json()["capabilities"]["manage_invites"] is False
    assert client.get("/api/admin/invites", headers=headers).status_code == 404
    assert client.post("/api/admin/invites", headers=headers, json={}).status_code == 404

    # Existing invite code cannot be redeemed when invites are disabled (SIGNUP_CODE still works).
    r = client.post("/api/auth/signup", json={
        "username": "newfriend", "display_name": "Friend", "password": "password1", "signup_code": code,
    })
    assert r.status_code == 403


def test_disable_oidc_override(client, monkeypatch):
    monkeypatch.setenv("OIDC_ISSUER", "https://auth.example.com")
    monkeypatch.setenv("OIDC_CLIENT_ID", "deckbound")
    monkeypatch.setenv("OIDC_CLIENT_SECRET", "secret")
    assert client.get("/api/auth/oidc/config").json()["enabled"] is True

    monkeypatch.setenv("FEATURE_OIDC", "0")
    assert client.get("/api/auth/oidc/config").json()["enabled"] is False
    assert client.get("/api/features").json()["oidc"] is False
    assert client.get("/api/auth/oidc/start", follow_redirects=False).status_code == 404


def test_disable_magic_game(client, alice, monkeypatch):
    headers, _ = alice
    monkeypatch.setenv("FEATURE_MAGIC", "0")

    assert client.get("/api/features").json()["games"] == ["riftbound"]
    assert client.get("/api/me", headers=headers).json()["capabilities"]["games"] == ["riftbound"]
    status = client.get("/api/catalog/status", headers=headers).json()["games"]
    assert list(status.keys()) == ["riftbound"]
    assert client.post("/api/tables", headers=headers, json={"name": "MTG", "game": "magic"}).status_code == 404


def test_disable_both_games_falls_back_to_riftbound(client, monkeypatch):
    monkeypatch.setenv("FEATURE_RIFTBOUND", "0")
    monkeypatch.setenv("FEATURE_MAGIC", "0")
    assert client.get("/api/features").json()["games"] == ["riftbound"]
