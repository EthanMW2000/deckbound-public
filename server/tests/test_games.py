import pytest


@pytest.fixture()
def magic_catalog(client):
    from app.main import db

    with db() as conn:
        conn.execute("INSERT INTO sets (code, name, game) VALUES ('MTG', 'Magic Test', 'magic')")
        conn.execute("INSERT INTO cards (id, game, name, clean_name, type, set_code, extra) "
                     "VALUES ('magic-island', 'magic', 'Island', 'Island', 'Land', 'MTG', ?)",
                     ('{"color_identity":["U"],"collector_number":"1a"}',))
        conn.execute("INSERT INTO prices (card_id, finish, market) VALUES ('magic-island', 'normal', 2.5)")


def test_game_filters_and_card_metadata(client, alice, magic_catalog):
    headers, _ = alice
    assert {c["game"] for c in client.get("/api/cards", headers=headers).json()} == {"riftbound"}
    cards = client.get("/api/cards?game=magic", headers=headers).json()
    assert [c["id"] for c in cards] == ["magic-island"]
    assert cards[0]["extra"] == {"color_identity": ["U"], "collector_number": "1a"}
    assert client.get("/api/cards/ogn-002", headers=headers).json()["extra"] == {}
    assert [s["code"] for s in client.get("/api/sets", headers=headers).json()] == ["OGN"]
    assert [s["code"] for s in client.get("/api/sets?game=magic", headers=headers).json()] == ["MTG"]
    assert client.get("/api/cards?game=unknown", headers=headers).status_code == 422

    for card_id, qty in (("magic-island", 5), ("ogn-002", 3)):
        assert client.post("/api/copies", headers=headers, json={"card_id": card_id, "qty": qty}).status_code == 201
    assert [c["card"]["id"] for c in client.get("/api/copies", headers=headers).json()] == ["ogn-002"]
    assert [c["card"]["id"] for c in client.get("/api/copies?game=magic", headers=headers).json()] == ["magic-island"]
    riftbound, = [s for s in client.get("/api/collection/summary", headers=headers).json() if s["owner_id"] is None]
    magic, = [s for s in client.get("/api/collection/summary?game=magic", headers=headers).json() if s["owner_id"] is None]
    assert (riftbound["cards"], riftbound["unique"], riftbound["value"]) == (3, 1, 4.5)
    assert (magic["cards"], magic["unique"], magic["value"]) == (5, 1, 12.5)


def test_magic_deck_formats_without_automated_legality(client, alice, magic_catalog):
    headers, _ = alice
    r = client.post("/api/decks", headers=headers, json={"name": "Riftbound default"})
    assert r.status_code == 201, r.text
    assert (r.json()["game"], r.json()["format"], r.json()["status"]) == ("riftbound", "standard", "idea")
    assert r.json()["problems"]

    cards = [{"card_id": "magic-island", "zone": "main", "qty": 25}]
    r = client.post("/api/decks", headers=headers, json={"name": "Constructed", "game": "magic",
                                                         "format": "constructed", "cards": cards})
    assert r.status_code == 201, r.text
    deck = r.json()
    assert deck["format"] == "constructed" and deck["problems"] == [] and deck["cards"][0]["qty"] == 25
    r = client.put(f"/api/decks/{deck['id']}", headers=headers, json={"name": "Renamed", "cards": cards})
    assert r.status_code == 200, r.text
    assert (r.json()["game"], r.json()["format"]) == ("magic", "constructed")
    assert client.put(f"/api/decks/{deck['id']}", headers=headers,
                      json={"name": "Changed", "game": "riftbound"}).status_code == 400

    r = client.post("/api/decks", headers=headers, json={"name": "Commander", "game": "magic",
        "cards": [{"card_id": "magic-island", "zone": "commander", "qty": 1}]})
    assert r.status_code == 201, r.text
    assert r.json()["format"] == "commander" and r.json()["cards"][0]["zone"] == "commander"
    assert [d["name"] for d in client.get("/api/decks", headers=headers).json()] == ["Riftbound default"]
    assert {d["name"]: d["legal"] for d in client.get("/api/decks?game=magic", headers=headers).json()} == {
        "Renamed": None, "Commander": None,
    }


def test_magic_deck_count_includes_commanders_but_not_sideboard(client, alice, magic_catalog):
    headers, _ = alice
    r = client.post("/api/decks", headers=headers, json={
        "name": "Commander deck", "game": "magic", "cards": [
            {"card_id": "magic-island", "zone": "main", "qty": 99},
            {"card_id": "magic-island", "zone": "commander", "qty": 1},
            {"card_id": "magic-island", "zone": "side", "qty": 2},
        ],
    })
    assert r.status_code == 201, r.text
    summary, = client.get("/api/decks?game=magic", headers=headers).json()
    assert summary["count"] == 100


@pytest.mark.parametrize(("fields", "status", "message"), [
    ({"format": "commander"}, 422, "Invalid deck format"),
    ({"game": "magic", "format": "standard"}, 422, "Invalid deck format"),
    ({"cards": [{"card_id": "ogn-002", "zone": "commander", "qty": 1}]}, 422, "Invalid deck zone"),
    ({"game": "magic", "cards": [{"card_id": "magic-island", "zone": "rune", "qty": 1}]}, 422, "Invalid deck zone"),
    ({"cards": [{"card_id": "ogn-002", "zone": "main", "qty": 13}]}, 422, "quantity cannot exceed 12"),
    ({"cards": [{"card_id": "magic-island", "zone": "main", "qty": 1}]}, 400, "same game"),
    ({"legend_id": "magic-island"}, 400, "same game"),
    ({"game": "magic", "champion_id": "ogn-002"}, 422, "only available for Riftbound"),
])
def test_invalid_game_specific_decks_are_not_saved(client, alice, magic_catalog, fields, status, message):
    headers, _ = alice
    r = client.post("/api/decks", headers=headers, json={"name": "Invalid", **fields})
    assert r.status_code == status, r.text
    assert message in r.json()["detail"]
    assert client.get("/api/decks", headers=headers).json() == []
    assert client.get("/api/decks?game=magic", headers=headers).json() == []


def test_magic_deck_rejects_riftbound_tools_and_inventory(client, alice, magic_catalog):
    headers, _ = alice
    r = client.post("/api/decks", headers=headers, json={"name": "Magic", "game": "magic"})
    assert r.status_code == 201, r.text
    deck_id = r.json()["id"]
    for r in (
        client.get(f"/api/decks/{deck_id}/suggestions", headers=headers),
        client.post("/api/decks/autobuild", headers=headers, json={"game": "magic", "legend_id": "ogn-001"}),
        client.post("/api/decks/autobuild", headers=headers, json={"legend_id": "magic-island"}),
        client.get("/api/guide?game=magic", headers=headers),
    ):
        assert r.status_code == 400, r.text
        assert "only available for Riftbound" in r.json()["detail"]

    copy = {"card_id": "ogn-002", "qty": 3}
    assert client.post("/api/copies", headers=headers, json={**copy, "deck_id": deck_id}).status_code == 400
    r = client.post("/api/copies", headers=headers, json=copy)
    assert r.status_code == 201, r.text
    path = f"/api/copies/{r.json()['id']}/move"
    assert client.post(path, headers=headers, json={"deck_id": deck_id}).status_code == 400
    original, = client.get("/api/copies", headers=headers).json()
    assert (original["qty"], original["deck_id"]) == (3, None)


def test_card_extra_migration_keeps_existing_printings(client, alice):
    from app.main import db, init_db

    with db() as conn:
        conn.execute("ALTER TABLE cards DROP COLUMN extra")
    init_db()
    headers, _ = alice
    r = client.get("/api/cards/ogn-002", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Jinx, Rebel" and r.json()["extra"] == {}
