from conftest import signup


def test_match_history_crud_and_workspace_scoping(client):
    alice, _ = signup(client, "alice", "Alice")
    inv = client.post("/api/admin/invites", headers=alice, json={}).json()
    r = client.post("/api/auth/signup", json={
        "username": "stranger", "display_name": "Stranger", "password": "password1",
        "signup_code": inv["code"],
    })
    assert r.status_code == 201, r.text
    bob_other = {"Authorization": "Bearer " + r.json()["token"]}

    res = client.post("/api/matches", headers=alice, json={
        "game": "riftbound",
        "format": "ffa-4",
        "target_score": 8,
        "duration_seconds": 461,
        "first_player_seat": 3,
        "winner_seat": 3,
        "notes": "Tabletop session",
        "players": [
            {"seat": 0, "name": "Dana", "legend_name": "Kaisa", "domains": ["Chaos", "Fury"], "score": 5, "secondary_score": 2},
            {"seat": 1, "name": "Bob", "legend_name": "Garen", "domains": ["Calm", "Order"], "score": 6, "secondary_score": 0},
            {"seat": 2, "name": "Charlie", "legend_name": "Seraphine", "domains": ["Mind", "Order"], "score": 4, "secondary_score": 0},
            {"seat": 3, "name": "Alice", "legend_name": "Darius", "domains": ["Fury", "Chaos"], "score": 8, "secondary_score": 1},
        ],
    })
    assert res.status_code == 201, res.text
    created = res.json()
    assert created["winner_seat"] == 3
    assert created["winner_name"] == "Alice"
    assert created["duration_seconds"] == 461
    assert len(created["players"]) == 4
    assert [p["is_winner"] for p in created["players"]] == [False, False, False, True]

    # Log a Magic Commander match too
    res_mtg = client.post("/api/matches", headers=alice, json={
        "game": "magic",
        "format": "commander",
        "target_score": 40,
        "duration_seconds": 1820,
        "players": [
            {"seat": 0, "name": "Alice", "score": 14, "secondary_score": 3, "is_winner": True},
            {"seat": 1, "name": "Bob", "score": 0, "secondary_score": 0},
        ],
    })
    assert res_mtg.status_code == 201, res_mtg.text

    # List & game filter
    all_matches = client.get("/api/matches", headers=alice).json()
    assert len(all_matches) == 2
    rb_only = client.get("/api/matches?game=riftbound", headers=alice).json()
    assert len(rb_only) == 1
    assert rb_only[0]["id"] == created["id"]

    # Workspace isolation
    assert client.get("/api/matches", headers=bob_other).json() == []
    assert client.delete(f"/api/matches/{created['id']}", headers=bob_other).status_code == 404

    # Activity entry logged
    acts = client.get("/api/activity", headers=alice).json()
    assert any("Riftbound tabletop session (4P · 07:41) — Alice won" in a["message"] for a in acts)

    # Validation
    bad = client.post("/api/matches", headers=alice, json={
        "game": "riftbound",
        "players": [{"seat": 0, "name": "Solo"}],
    })
    assert bad.status_code == 422

    # Delete
    assert client.delete(f"/api/matches/{created['id']}", headers=alice).status_code == 204
    assert client.delete(f"/api/matches/{created['id']}", headers=alice).status_code == 404
    assert len(client.get("/api/matches", headers=alice).json()) == 1
