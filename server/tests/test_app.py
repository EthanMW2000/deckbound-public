import pytest

from conftest import signup  # noqa: F401


def test_auth_required_and_bad_code(client):
    assert client.get("/api/cards").status_code == 401
    r = client.post("/api/auth/signup", json={"username": "x1", "display_name": "X", "password": "password1",
                                              "signup_code": "nope"})
    assert r.status_code == 403


def test_search_cards(client, alice):
    h, _ = alice
    r = client.get("/api/cards", params={"q": "jinx"}, headers=h)
    assert {c["id"] for c in r.json()} == {"ogn-001", "ogn-002", "ogn-031"}
    r = client.get("/api/cards", params={"type": "Battlefield"}, headers=h)
    assert len(r.json()) == 4
    assert client.get("/api/cards/ogn-002", headers=h).json()["price"] == 1.5


def test_shared_binder_add_ignores_manual_ownership(client, alice, bob):
    eh, _ = alice
    mh, mid = bob
    r = client.post("/api/copies", json={"card_id": "ogn-002", "qty": 3, "owner_id": mid}, headers=eh)
    assert r.status_code == 201 and r.json()["owner_id"] is None
    copy_id = r.json()["id"]
    assert len(client.get("/api/copies", headers=mh).json()) == 1
    r = client.post(f"/api/copies/{copy_id}/move", json={"qty": 1, "owner_id": mid}, headers=eh)
    assert r.json()["owner_id"] is None and r.json()["qty"] == 3
    # Adding the same card again merges into the stack.
    client.post("/api/copies", json={"card_id": "ogn-002", "qty": 1}, headers=eh)
    assert {(c["owner_name"], c["qty"]) for c in client.get("/api/copies", headers=mh).json()} == {(None, 4)}
    summary = {s["owner_name"]: s for s in client.get("/api/collection/summary", headers=eh).json()}
    assert summary["Unassigned"]["cards"] == 4 and summary["Unassigned"]["value"] == 6.0
    assert "added 1× Jinx, Rebel" in [a["message"] for a in client.get("/api/activity", headers=eh).json()]


def legal_deck():
    return {"name": "Jinx Aggro", "legend_id": "ogn-001", "champion_id": "ogn-002", "cards": [
        *[{"card_id": f"ogn-{10 + i:03d}", "zone": "main", "qty": 3} for i in range(13)],
        {"card_id": "ogn-002", "zone": "main", "qty": 2},
        {"card_id": "ogn-003", "zone": "rune", "qty": 6}, {"card_id": "ogn-004", "zone": "rune", "qty": 6},
        {"card_id": "ogn-040", "zone": "battlefield", "qty": 1}, {"card_id": "ogn-041", "zone": "battlefield", "qty": 1},
        {"card_id": "ogn-042", "zone": "battlefield", "qty": 1},
    ]}


def test_legal_deck(client, alice):
    h, _ = alice
    r = client.post("/api/decks", json=legal_deck(), headers=h)
    assert r.status_code == 201
    assert r.json()["problems"] == []
    summary = client.get("/api/decks", headers=h).json()[0]
    assert summary["legal"] and summary["count"] == 42


def test_deck_value_uses_sleeved_finish(client, alice):
    h, _ = alice
    client.post("/api/copies", json={"card_id": "ogn-002", "qty": 3}, headers=h)
    deck = client.post("/api/decks", json={"name": "Sleeved finish", "status": "built",
                                           "cards": [{"card_id": "ogn-002", "zone": "main", "qty": 3}]}, headers=h).json()
    assert deck["value"] == 1.5 * 3
    client.post("/api/copies", json={"card_id": "ogn-002", "finish": "foil", "deck_id": deck["id"]}, headers=h)
    assert client.get(f"/api/decks/{deck['id']}", headers=h).json()["value"] == 5.0 + 1.5 * 2
    # A foil-only printing is always recorded as foil.
    assert client.post("/api/copies", json={"card_id": "ogn-001"}, headers=h).json()["finish"] == "foil"


def test_deck_rule_problems(client, alice):
    h, _ = alice
    deck = legal_deck()
    deck["cards"] = [e for e in deck["cards"] if e["card_id"] != "ogn-010"]
    deck["cards"] += [{"card_id": "ogn-030", "zone": "main", "qty": 1},
                      {"card_id": "ogn-011", "zone": "main", "qty": 1},
                      {"card_id": "ogn-032", "zone": "main", "qty": 1},
                      {"card_id": "ogn-043", "zone": "battlefield", "qty": 1}]
    probs = " | ".join(p["message"] for p in client.post("/api/decks", json=deck, headers=h).json()["problems"])
    assert "Calm Unit is outside" in probs
    assert "4 copies of Fury Unit 1" in probs
    assert "Other Signature is a Signature card for another champion" in probs
    assert "3 battlefields" in probs
    assert "Star Spring is banned" in probs


def test_deck_missing_and_sleeved(client, alice, bob):
    eh, _ = alice
    mh, mid = bob
    deck = client.post("/api/decks", json=legal_deck(), headers=eh).json()
    total = deck["missing"]
    cid = client.post("/api/copies", json={"card_id": "ogn-010", "qty": 3, "owner_id": mid}, headers=mh).json()["id"]
    assert client.get(f"/api/decks/{deck['id']}", headers=eh).json()["missing"] == total - 3
    assert client.post(f"/api/copies/{cid}/move", json={"qty": 2, "deck_id": deck["id"]}, headers=mh).status_code == 409
    line = next(x for x in client.get(f"/api/decks/{deck['id']}", headers=eh).json()["cards"]
                if x["card"]["id"] == "ogn-010")
    assert line["have"] == 3 and line["sleeved"] == 0
    # A Theory deck has no physical copies, so an attempted move leaves them in the binder.
    client.delete(f"/api/decks/{deck['id']}", headers=eh)
    assert all(c["deck_id"] is None for c in client.get("/api/copies", headers=eh).json())


def test_owned_deck_and_collection_track_binder_claims(client, alice, bob):
    eh, eid = alice
    mh, mid = bob
    card = {"card_id": "ogn-002", "finish": "foil"}
    stack = client.post("/api/copies", headers=mh, json=card).json()
    deck = client.post("/api/decks", headers=eh, json={
        "name": "Alice's deck", "status": "built", "champion_id": card["card_id"],
    }).json()
    did = deck["id"]
    assert deck["owner_id"] == eid and deck["collection_verified"]

    def listed(**params):
        return client.get("/api/copies", headers=eh, params={"q": "Jinx, Rebel", **params}).json()

    assert listed(owner_id=eid)[0]["id"] == stack["id"]
    assert not listed(owner_id=mid)
    assert not listed(deck_id=did)
    moved = client.post(f"/api/copies/{stack['id']}/move", headers=eh, json={"deck_id": did}).json()
    assert listed(deck_id=did, owner_id=eid) == [moved]


@pytest.mark.parametrize("action", ["add", "move"])
def test_deck_placement_rejects_excess(client, alice, action):
    headers, _ = alice
    card_id = "ogn-002"
    stack = client.post("/api/copies", headers=headers, json={"card_id": card_id, "qty": 3}).json()
    deck = client.post("/api/decks", headers=headers, json={
        "name": "One champion", "status": "built", "champion_id": card_id,
    }).json()
    did = deck["id"]
    before = client.get("/api/copies", headers=headers).json()
    assigned, = [copy for copy in before if copy["owner_id"] is not None]
    assert assigned["qty"] == 1
    binder, = [copy for copy in before if copy["owner_id"] is None]
    assert binder["id"] == stack["id"] and binder["qty"] == 2

    path, body = ("/api/copies", {"card_id": card_id}) if action == "add" else (f"/api/copies/{binder['id']}/move", {})
    result = client.post(path, headers=headers, json={**body, "deck_id": did, "qty": 2})
    assert result.status_code == 409, result.text
    assert "1 open slot" in result.json()["detail"]
    assert client.get("/api/copies", headers=headers).json() == before

    placed = client.post(f"/api/copies/{binder['id']}/move", headers=headers, json={"deck_id": did})
    assert placed.status_code == 200
    assert placed.json()["deck_id"] == did and placed.json()["qty"] == 1
    full = client.post("/api/copies", headers=headers, json={"card_id": card_id, "deck_id": did})
    assert full.status_code == 409 and "0 open slots" in full.json()["detail"]


def test_collection_sorts_filtered_stacks_by_exact_unit_finish_price(client, alice, bob):
    from app.main import db

    eh, eid = alice
    mh, _ = bob
    with db() as conn:
        conn.execute("INSERT INTO prices (card_id, finish, market) VALUES ('ogn-002', 'etched', 3)")
        conn.execute("INSERT INTO prices (card_id, finish, market) VALUES ('ogn-010', 'normal', 99)")

    def add(headers, card, finish, qty):
        response = client.post("/api/copies", headers=headers,
                               json={"card_id": card, "finish": finish, "qty": qty})
        assert response.status_code == 201
        return response.json()["id"]

    normal = add(eh, "ogn-002", "normal", 2)
    foil = add(eh, "ogn-002", "foil", 1)
    etched = add(eh, "ogn-002", "etched", 1)
    unpriced = add(eh, "ogn-010", "foil", 1)
    did = client.post("/api/decks", headers=eh, json={"name": "Price test", "status": "built", "cards": [
        {"card_id": "ogn-002", "zone": "main", "qty": 4}, {"card_id": "ogn-010", "zone": "main", "qty": 1},
    ]}).json()["id"]

    def sleeve(cid, qty):
        return client.post(f"/api/copies/{cid}/move", headers=eh, json={"deck_id": did, "qty": qty}).json()["id"]

    normal, foil, etched, unpriced = sleeve(normal, 2), sleeve(foil, 1), sleeve(etched, 1), sleeve(unpriced, 1)
    add(mh, "ogn-002", "foil", 1)
    add(eh, "ogn-002", "normal", 1)

    def order(sort):
        response = client.get("/api/copies", headers=eh, params={"owner_id": eid, "deck_id": did, "sort": sort})
        assert response.status_code == 200
        return [copy["id"] for copy in response.json()]

    assert order("price_asc") == [normal, etched, foil, unpriced]
    assert order("price_desc") == [foil, etched, normal, unpriced]


def test_collection_search_finds_owned_in_deck_kaisa_with_or_without_apostrophe(client, alice, bob):
    from app.catalog import store
    from app.main import db
    from conftest import card

    eh, eid = alice
    mh, _ = bob
    # Origins Kai'Sa, Survivor and its alternate-art printing, as named by RiftHunt.
    base = {**card("ogn-039", "Kai'Sa, Survivor", supertype="Champion"), "id": "ogn-039-298",
            "printing_id": "b7866da8-0d23-4c62-8e4f-147cf97b8440", "finishes": ["foil"]}
    alternate = {**base, "id": "ogn-039a-298", "printing_id": "bb2b8d2e-b51a-4ee7-b0cd-15df6a2ff327",
                 "name": "Kai'Sa, Survivor (Alternate Art)", "variant": "alternate"}
    with db() as conn:
        store(conn, {"cards": [base, alternate]}, None)

    def add(headers, printing, deck_id=None):
        result = client.post("/api/copies", headers=headers, json={"card_id": printing, "deck_id": deck_id})
        assert result.status_code == 201
        return result.json()

    add(eh, alternate["id"])
    add(eh, "ogn-010")
    result = client.post("/api/decks", headers=eh, json={
        "name": "Zed test deck", "status": "built", "champion_id": base["id"],
        "cards": [{"card_id": "ogn-010", "zone": "main", "qty": 1}],
    })
    assert result.status_code == 201 and result.json()["collection_verified"]
    did = result.json()["id"]
    copy = add(eh, alternate["id"], did)
    add(mh, base["id"])
    add(eh, "ogn-010", did)

    def listed(**params):
        result = client.get("/api/copies", headers=eh, params={"owner_id": eid, **params})
        assert result.status_code == 200
        return result.json()

    assert copy in listed()
    assert copy in listed(deck_id=did)
    for query in ("Kai'Sa", "Kai’Sa", "Kaisa survivor"):
        assert listed(q=query, deck_id=did) == [copy], query
        assert copy in listed(q=query), query


def test_card_search_ignores_punctuation_accents_and_case(client, alice):
    from app.catalog import store
    from app.main import db
    from conftest import card

    h, _ = alice
    with db() as conn:
        store(conn, {"cards": [card("ogn-039", "Kai'Sa, Survivor", supertype="Champion"),
                               card("ogn-040", "Kai’Sa, Evolutionary", supertype="Champion"),
                               card("ogn-041", "Jötun Grunt", tags=["Rek'Sai"])]}, None)

    def found(q):
        return {c["id"] for c in client.get("/api/cards", params={"q": q}, headers=h).json()}

    for q in ("Kaisa", "kai'sa", "KAI’SA", "kai sa", "kaisa,"):
        assert {"ogn-039", "ogn-040"} <= found(q), q
    assert found("kaisa survivor") == {"ogn-039"}
    assert found("jotun") == {"ogn-041"}
    assert found("reksai") == {"ogn-041"}
    assert {"ogn-001", "ogn-002", "ogn-031"} <= found("jinx")


def test_search_name_backfills_existing_catalog(client, alice):
    from app.main import db, init_db

    h, _ = alice
    with db() as conn:
        conn.execute("UPDATE cards SET search_name = ''")
    init_db()
    assert {c["id"] for c in client.get("/api/cards", params={"q": "jinx"}, headers=h).json()} == {
        "ogn-001", "ogn-002", "ogn-031"}


def test_card_grid_quick_adjust(client, alice, bob):
    eh, _ = alice
    mh, _ = bob

    def adjust(delta, headers=eh, card_id="ogn-010"):
        return client.post(f"/api/cards/{card_id}/adjust", json={"delta": delta}, headers=headers)

    r = adjust(-1)
    assert r.status_code == 409
    r = adjust(1)
    assert r.status_code == 200 and r.json()["owned"] == 1
    assert adjust(1).json()["owned"] == 2
    copies = client.get("/api/copies", headers=eh).json()
    assert [(k["card"]["id"], k["qty"], k["finish"], k["deck_id"]) for k in copies] == [("ogn-010", 2, "normal", None)]
    assert client.get("/api/cards/ogn-010", headers=eh).json()["owned"] == 2
    assert adjust(0).status_code == 422 and adjust(2).status_code == 422
    assert adjust(1, card_id="nope").status_code == 404

    # A sleeved copy in an Owned deck is only removed once the binder is empty.
    deck = client.post("/api/decks", headers=eh, json={
        "name": "Quick", "status": "built", "cards": [{"card_id": "ogn-010", "zone": "main", "qty": 1}]}).json()
    sleeved = client.post("/api/copies", headers=eh, json={"card_id": "ogn-010", "deck_id": deck["id"]}).json()
    assert adjust(-1).json()["owned"] == 2
    assert adjust(-1).json()["owned"] == 1
    remaining = client.get("/api/copies", headers=eh).json()
    assert [(k["id"], k["deck_id"]) for k in remaining] == [(sleeved["id"], deck["id"])]
    assert adjust(-1).json()["owned"] == 0
    assert adjust(-1).status_code == 409

    # Copies are per workspace.
    assert adjust(1, headers=mh).json()["owned"] in (1, 2)


def test_coach_without_key(client, alice, monkeypatch):
    h, _ = alice
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    deck = client.post("/api/decks", json=legal_deck(), headers=h).json()
    assert client.post(f"/api/decks/{deck['id']}/coach", json={"message": "hi"}, headers=h).status_code == 503


def test_coach_prompt(client, alice, monkeypatch):
    h, _ = alice
    from app import ai
    seen = {}

    async def fake(user_id, deck, suggestions, holders, history, message, search_collection, search_catalog, lookup_trade_market=None):
        seen.update(deck=deck, suggestions=suggestions, holders=holders)
        return ai.CoachResult("Play more **Fury Unit 1**.")
    monkeypatch.setattr(ai, "coach", fake)
    client.post("/api/copies", json={"card_id": "ogn-030"}, headers=h)
    client.post("/api/copies", json={"card_id": "ogn-012"}, headers=h)
    deck = client.post("/api/decks", json=legal_deck(), headers=h).json()
    r = client.post(f"/api/decks/{deck['id']}/coach", json={"message": "what should I cut?"}, headers=h)
    assert r.json()["reply"].startswith("Play more")
    assert [p["card"]["clean_name"] for p in seen["suggestions"]["picks"]] == []  # Fury Unit 2 is already at 3 copies
    assert seen["holders"] == {"Calm Unit": "unassigned binder 1", "Fury Unit 2": "unassigned binder 1"}
    text = ai._deck_text(seen["deck"])
    assert "Legend:" in text and "Rune deck" not in text and "Runes (12)" in text
    assert "Deck stats (computed)" in ai._suggestions_text(seen["suggestions"], seen["holders"])


def test_suggestions_rank_synergy_and_tournament_staples(client, alice, monkeypatch):
    h, _ = alice
    from app import main, meta
    calls = []

    async def staples(legend):
        calls.append(legend)
        return {"total": 10, "cards": {"ogn-023": [80, 2.5]}}
    monkeypatch.setattr(meta, "fetch", staples)
    body = legal_deck()
    body["cards"].append({"card_id": "ogn-050", "zone": "main", "qty": 1})
    deck = client.post("/api/decks", json=body, headers=h).json()
    for cid in ("ogn-051", "ogn-030"):
        client.post("/api/copies", json={"card_id": cid}, headers=h)
    s = client.get(f"/api/decks/{deck['id']}/suggestions", headers=h).json()
    picks = {p["card"]["clean_name"]: p for p in s["picks"]}
    assert set(picks) == {"Clockwork"}  # Calm Unit is off-domain; Fury Unit 13 isn't owned
    assert picks["Clockwork"]["reasons"] == ["Mech for Mech Lover"]
    staple = s["staples"][0]
    assert len(s["staples"]) == 1 and staple["card"]["clean_name"] == "Fury Unit 13" and staple["have"] == 0
    assert staple["play_rate"] == 80 and staple["reasons"][0].startswith("in 80%") and s["tournament_decks"] == 10
    assert s["stats"]["types"] == {"Unit": 43} and s["stats"]["runes"] == {"Fury": 6, "Chaos": 6}
    client.get(f"/api/decks/{deck['id']}/suggestions", headers=h)
    assert calls == ["Jinx, Loose Cannon"]  # cached for a day
    # Every copy held by another built deck: not a buy, so not a staple either.
    seed = client.post("/api/copies", json={"card_id": "ogn-023"}, headers=h).json()
    other = client.post("/api/decks", json={"name": "Other", "status": "built",
                                            "cards": [{"card_id": "ogn-023", "zone": "main", "qty": 1}]}, headers=h).json()["id"]
    assert client.post(f"/api/copies/{seed['id']}/move", json={"deck_id": other}, headers=h).status_code == 200
    assert client.get(f"/api/decks/{deck['id']}/suggestions", headers=h).json()["staples"] == []


def test_card_text_and_synergy_profile():
    from app import riftbound_kb as kb, synergy
    assert kb.plain("Pay :rb_energy_2::rb_rune_fury: and :rb_rune_rainbow:: +1 :rb_might:") == \
        "Pay {2 energy}{Fury power} and {any-domain power}: +1 Might"
    maker = {"clean_name": "Frisky Hunter", "type": "Unit", "tags": ["Dog"], "might": 2,
             "text": "[Deflect] (reminder) When you play me, play a 1 Might Bird unit token with [Deflect] here."}
    provides, wants = synergy.profile(maker, {"Bird", "Dog", "Mech"})
    assert {"tag:bird", "tag:dog", "kw:deflect"} <= provides and not wants
    fan = {"clean_name": "Brush", "type": "Battlefield", "tags": [], "text": "Bird and Dog units here have +1 Might."}
    assert synergy.profile(fan, {"Bird", "Dog", "Mech"})[1] == {"tag:bird", "tag:dog"}


def test_unassigned_copies(client, alice, bob):
    h, _ = alice
    _, mid = bob
    r = client.post("/api/copies", json={"card_id": "ogn-012", "qty": 2, "unassigned": True}, headers=h).json()
    assert r["owner_id"] is None and r["owner_name"] is None
    again = client.post("/api/copies", json={"card_id": "ogn-012", "unassigned": True}, headers=h).json()
    assert again["id"] == r["id"] and again["qty"] == 3
    assert [c["qty"] for c in client.get("/api/copies", params={"owner_id": "none"}, headers=h).json()] == [3]
    summary = client.get("/api/collection/summary", headers=h).json()
    assert summary[-1]["owner_id"] is None and summary[-1]["owner_name"] == "Unassigned" and summary[-1]["cards"] == 3
    moved = client.post(f"/api/copies/{r['id']}/move", json={"qty": 1, "owner_id": mid}, headers=h).json()
    assert moved["owner_id"] is None
    back = client.post(f"/api/copies/{moved['id']}/move", json={"qty": 1, "unowned": True}, headers=h).json()
    assert back["id"] == r["id"] and back["qty"] == 3 and back["owner_id"] is None


def test_migrates_not_null_owner(tmp_path, monkeypatch):
    import importlib
    import sqlite3
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("CREATE TABLE copies (id TEXT PRIMARY KEY, card_id TEXT NOT NULL, finish TEXT NOT NULL DEFAULT 'normal', "
                      "owner_id TEXT NOT NULL, deck_id TEXT, qty INTEGER NOT NULL CHECK (qty > 0), "
                      "notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);"
                      "INSERT INTO copies VALUES ('k1', 'c1', 'normal', 'u1', NULL, 2, '', 't', 't');")
    old.close()
    monkeypatch.setenv("DECKBOUND_DB", str(path))
    from app import main
    importlib.reload(main)
    main.init_db()
    conn = sqlite3.connect(path)
    cols = {r[1]: r[3] for r in conn.execute("PRAGMA table_info(copies)")}
    assert cols["owner_id"] == 0 and conn.execute("SELECT owner_id, qty FROM copies").fetchall() == [("u1", 2)]


def test_deck_owner_change_and_release_sleeved_copies(client, alice, bob):
    eh, eid = alice
    mh, mid = bob
    card = {"card_id": "ogn-002", "finish": "foil", "notes": "Bob's favorite"}
    client.post("/api/copies", headers=mh, json=card)
    body = {"name": "Sleeved", "status": "built", "owner_id": eid,
            "cards": [{"card_id": card["card_id"], "zone": "main", "qty": 1}]}
    deck = client.post("/api/decks", headers=eh, json=body).json()
    path = f"/api/decks/{deck['id']}"

    def locations():
        return sorted((c["deck_id"] or "", c["owner_id"] or "", c["qty"], c["notes"])
                      for c in client.get("/api/copies", headers=mh).json())

    sleeve = client.post("/api/copies", headers=mh, json={**card, "deck_id": deck["id"], "owner_id": mid})
    assert (sleeve.json()["owner_id"], sleeve.json()["deck_id"]) == (eid, deck["id"])
    assert client.put(path, headers=eh, json={**body, "owner_id": mid}).json()["value"] == 5.0
    assert locations() == [("", "", 1, card["notes"]), (deck["id"], mid, 1, card["notes"])]
    shared = client.put(path, headers=eh, json={**body, "owner_id": None}).json()
    assert shared["owner_id"] is None and shared["status"] == "built"
    assert locations() == [("", "", 2, card["notes"])]
    assert client.post("/api/copies", headers=mh, json={**card, "deck_id": deck["id"]}).status_code == 409

    client.put(path, headers=eh, json=body)
    copy = next(c for c in client.get("/api/copies", headers=eh).json() if c["owner_id"] == eid)
    moved = client.post(f"/api/copies/{copy['id']}/move", headers=mh, json={"deck_id": deck["id"]}).json()
    assert moved["owner_id"] == eid and moved["deck_id"] == deck["id"]
    assert client.put(path, headers=eh, json={**body, "status": "idea"}).status_code == 200
    assert all(not deck_id and not owner for deck_id, owner, _, _ in locations())


def test_removing_cards_or_deleting_a_deck_reallocates_released_stock(client, alice, bob):
    from app.main import db

    eh, eid = alice
    mh, mid = bob
    card = "ogn-002"
    first = client.post("/api/copies", headers=eh, json={"card_id": card, "qty": 3, "notes": "Keep this note"}).json()
    body = {"name": "Older", "status": "built", "owner_id": eid, "champion_id": card,
            "cards": [{"card_id": card, "zone": "main", "qty": 1}]}
    older = client.post("/api/decks", headers=eh, json=body).json()["id"]
    with db() as conn:
        conn.execute("UPDATE decks SET created_at = '2025-01' WHERE id = ?", (older,))
    assert client.post("/api/decks", headers=mh, json={**body, "name": "Newer", "owner_id": mid}).status_code == 201
    path = f"/api/decks/{older}"
    assert client.put(path, headers=eh, json=body).status_code == 200

    def totals():
        copies = client.get("/api/copies", headers=eh).json()
        assert all(c["notes"] == first["notes"] for c in copies)
        return {owner: sum(c["qty"] for c in copies if c["owner_id"] == owner) for owner in (eid, mid, None)}

    assert totals() == {eid: 2, mid: 1, None: 0}
    owned = next(c for c in client.get("/api/copies", headers=eh).json() if c["owner_id"] == eid)
    move = client.post(f"/api/copies/{owned['id']}/move", headers=eh, json={"deck_id": older, "qty": 2})
    assert move.status_code == 200, move.text
    assert move.json()["qty"] == 2 and move.json()["deck_id"] == older
    assert client.put(path, headers=eh, json={**body, "cards": []}).status_code == 200
    assert totals() == {eid: 1, mid: 2, None: 0}
    assert client.get("/api/copies", headers=eh, params={"deck_id": older}).json()[0]["qty"] == 1
    assert client.delete(path, headers=eh).status_code == 204
    assert totals() == {eid: 0, mid: 2, None: 1}
    assert all(c["deck_id"] is None for c in client.get("/api/copies", headers=eh).json())


def test_reconcile_preserves_deck_value_with_extra_sleeved_finishes(client, alice, bob):
    from app.main import db, init_db

    headers, eid = alice
    _, mid = bob
    card_id = "ogn-002"
    seed = client.post("/api/copies", headers=headers, json={"card_id": card_id, "qty": 3}).json()["id"]
    deck = client.post("/api/decks", headers=headers, json={
        "name": "Price stability", "status": "built", "cards": [{"card_id": card_id, "zone": "main", "qty": 1}],
    }).json()
    path = f"/api/decks/{deck['id']}"
    foil = client.post("/api/copies", headers=headers, json={"card_id": card_id, "finish": "foil", "qty": 2}).json()["id"]
    with db() as conn:
        conn.execute("UPDATE copies SET owner_id = ?, deck_id = ? WHERE id IN (?, ?)", (mid, deck["id"], seed, foil))
    before = client.get(path, headers=headers).json()
    init_db()
    after = client.get(path, headers=headers).json()
    assert before["value"] == after["value"] == 5.0
    copies = client.get("/api/copies", headers=headers).json()
    assert {(c["finish"], c["qty"], c["deck_id"], c["owner_id"]) for c in copies} == {
        ("foil", 1, deck["id"], eid), ("foil", 1, None, None), ("normal", 3, None, None),
    }
    init_db()
    assert client.get("/api/copies", headers=headers).json() == copies


def test_owned_deck_save_assigns_binder_slots_without_sleeving(client, alice, bob):
    eh, eid = alice
    _, mid = bob
    for copy in ({"card_id": "ogn-001"}, {"card_id": "ogn-002", "finish": "foil"},
                 {"card_id": "ogn-003", "qty": 4}):
        assert client.post("/api/copies", headers=eh, json=copy).status_code == 201
    body = {"name": "Zed", "owner_id": eid, "legend_id": "ogn-001", "champion_id": "ogn-002",
            "cards": [{"card_id": "ogn-003", "zone": "rune", "qty": 2}]}
    deck = client.post("/api/decks", headers=eh, json=body).json()
    assert deck["status"] == "idea"

    def save(**changes):
        response = client.put(f"/api/decks/{deck['id']}", headers=eh, json={**body, "status": "built", **changes})
        assert response.status_code == 200, response.text
        return response.json()

    activated = save()
    assert activated["collection_verified"] and activated["value"] == deck["value"]
    save(owner_id=mid, cards=[{"card_id": "ogn-003", "zone": "rune", "qty": 3}])
    copies = client.get("/api/copies", headers=eh).json()
    assert all(c["deck_id"] is None for c in copies)
    assert {(c["card"]["id"], c["finish"], c["owner_id"], c["qty"]) for c in copies} == {
        ("ogn-001", "foil", mid, 1), ("ogn-002", "foil", mid, 1),
        ("ogn-003", "normal", mid, 3), ("ogn-003", "normal", None, 1),
    }


def test_reconcile_backfills_oldest_deck_first_and_is_idempotent(client, alice, bob):
    from app.main import db, init_db

    eh, eid = alice
    mh, mid = bob
    card_id = "ogn-002"
    older, middle, newer = [
        client.post("/api/decks", headers=headers, json={"name": name, "status": "built"}).json()["id"]
        for name, headers in (("Older", eh), ("Middle", mh), ("Newer", eh))
    ]
    copies = [
        client.post("/api/copies", headers=eh, json={
            "card_id": card_id, "finish": finish, "notes": notes,
        }).json()["id"]
        for finish, notes in (("foil", "first"), ("normal", "second"), ("normal", "third"), ("normal", "extra"))
    ]
    with db() as conn:
        for index, (did, cid) in enumerate(zip((older, middle, newer), copies), 1):
            stamp = f"2025-01-0{index}"
            conn.execute("UPDATE decks SET created_at = ? WHERE id = ?", (stamp, did))
            conn.execute("UPDATE copies SET created_at = ?, owner_id = ? WHERE id = ?", (stamp, mid, cid))
            conn.execute("INSERT INTO deck_cards VALUES (?, ?, 'main', 1)", (did, card_id))
        conn.execute("UPDATE copies SET owner_id = ? WHERE id = ?", (eid, copies[-1]))
    init_db()
    result = client.get("/api/copies", headers=eh).json()
    assert {c["notes"]: c["owner_id"] for c in result} == {"first": eid, "second": mid, "third": eid, "extra": None}
    init_db()
    assert client.get("/api/copies", headers=eh).json() == result


def owned_line(qty=3):
    return {"name": "Owned test", "cards": [{"card_id": "ogn-010", "zone": "main", "qty": qty}]}


def test_owned_decks_enforce_collection_and_verify_live(client, alice):
    eh, _ = alice
    body = {"name": "Theory first", "status": "idea", "cards": [{"card_id": "ogn-010", "zone": "main", "qty": 2}]}
    deck = client.post("/api/decks", json=body, headers=eh).json()
    assert deck["collection_verified"] is False

    r = client.put(f"/api/decks/{deck['id']}", json={**body, "status": "built"}, headers=eh)
    assert r.status_code == 409 and "Short: 2× Fury Unit 0" in r.json()["detail"]

    copy_id = client.post("/api/copies", json={"card_id": "ogn-010", "qty": 2}, headers=eh).json()["id"]
    r = client.put(f"/api/decks/{deck['id']}", json={**body, "status": "built"}, headers=eh)
    assert r.status_code == 200, r.text
    assert r.json()["collection_verified"] is True
    assert next(d for d in client.get("/api/decks", headers=eh).json() if d["id"] == deck["id"])["collection_verified"] is True

    too_many = {"name": body["name"], "cards": [{"card_id": "ogn-010", "zone": "main", "qty": 3}]}
    r = client.put(f"/api/decks/{deck['id']}", json=too_many, headers=eh)
    assert r.status_code == 409 and "Short: 1× Fury Unit 0" in r.json()["detail"]
    assert client.get(f"/api/decks/{deck['id']}", headers=eh).json()["cards"][0]["qty"] == 2

    assert client.delete(f"/api/copies/{copy_id}", headers=eh).status_code == 204
    assert client.get(f"/api/decks/{deck['id']}", headers=eh).json()["collection_verified"] is False
    added = client.post("/api/copies", headers=eh, json={"card_id": "ogn-010", "notes": "Scanned"}).json()
    assert added["owner_id"] is None and added["deck_id"] is None
    renamed = {"name": "Renamed while short", "cards": body["cards"]}
    r = client.put(f"/api/decks/{deck['id']}", json=renamed, headers=eh)
    assert r.status_code == 200 and r.json()["collection_verified"] is False


def test_owned_suggestions_mark_fully_used_copies_unaddable(client, alice):
    eh, _ = alice
    deck = client.post("/api/decks", json={"name": "Owned", "status": "built"}, headers=eh).json()
    client.post("/api/copies", json={"card_id": "ogn-051"}, headers=eh)
    body = {"name": "Owned", "cards": [{"card_id": "ogn-051", "zone": "main", "qty": 1}]}
    assert client.put(f"/api/decks/{deck['id']}", json=body, headers=eh).status_code == 200

    def clockwork():
        picks = client.get(f"/api/decks/{deck['id']}/suggestions", headers=eh).json()["picks"]
        return next(p for p in picks if p["card"]["clean_name"] == "Clockwork")
    assert (clockwork()["have"], clockwork()["in_deck"], clockwork()["can_add"]) == (1, 1, False)
    client.put(f"/api/decks/{deck['id']}", json={**body, "status": "idea"}, headers=eh)
    assert clockwork()["can_add"] is True


def test_built_decks_reserve_sleeved_copies(client, alice):
    eh, eid = alice
    zed = client.post("/api/decks", json={"name": "Zed", "status": "built"}, headers=eh).json()["id"]
    other = client.post("/api/decks", json={"name": "Other", "status": "idea",
                                            "cards": [{"card_id": "ogn-010", "zone": "main", "qty": 3}]}, headers=eh).json()["id"]
    client.post("/api/copies", json={"card_id": "ogn-010", "qty": 3}, headers=eh)
    client.post("/api/copies", json={"card_id": "ogn-010", "qty": 1}, headers=eh)
    r = client.put(f"/api/decks/{zed}", json={**owned_line(), "owner_id": eid}, headers=eh)
    assert r.status_code == 200, r.text
    stack, = client.get("/api/copies", headers=eh, params={"owner_id": eid}).json()
    assert client.post(f"/api/copies/{stack['id']}/move", json={"deck_id": zed, "qty": 3}, headers=eh).status_code == 200

    def line(did):
        return next(x for x in client.get(f"/api/decks/{did}", headers=eh).json()["cards"] if x["card"]["id"] == "ogn-010")
    assert (line(zed)["have"], line(zed)["reserved"]) == (4, 0)
    assert (line(other)["have"], line(other)["reserved"]) == (1, 3)
    r = client.put(f"/api/decks/{other}", json={**owned_line(), "name": "Other", "status": "built"}, headers=eh)
    assert r.status_code == 409 and "Short: 2× Fury Unit 0" in r.json()["detail"]
    # Switching to Theory releases the sleeves; saves without status keep it Theory.
    client.put(f"/api/decks/{zed}", json={**owned_line(), "status": "idea"}, headers=eh)
    client.put(f"/api/decks/{zed}", json=owned_line(), headers=eh)
    assert client.get(f"/api/decks/{zed}", headers=eh).json()["status"] == "idea"
    assert (line(other)["have"], line(other)["reserved"]) == (4, 0)
    assert next(d for d in client.get("/api/decks", headers=eh).json() if d["id"] == zed)["status"] == "idea"


def test_autobuild_fills_legal_idea_deck_from_usable_cards(client, alice):
    eh, _ = alice
    client.post("/api/decks", json=legal_deck(), headers=eh)
    client.post("/api/copies", json={"card_id": "ogn-010", "qty": 3}, headers=eh)
    client.post("/api/copies", json={"card_id": "ogn-051", "qty": 2}, headers=eh)
    client.post("/api/copies", json={"card_id": "ogn-030", "qty": 3}, headers=eh)
    r = client.post("/api/decks/autobuild", json={"legend_id": "ogn-001", "style": "aggressive"}, headers=eh)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["status"] == "idea" and d["problems"] == [] and d["name"] == "Jinx Aggressive"
    assert d["champion"]["id"] == "ogn-002"
    names = {x["card"]["clean_name"]: x for x in d["cards"]}
    assert "Calm Unit" not in names and "Star Spring" not in names and "Other Signature" not in names
    assert names["Clockwork"]["qty"] == 3 and names["Clockwork"]["have"] == 2
    assert client.post("/api/decks/autobuild", json={"legend_id": "ogn-002"}, headers=eh).status_code == 400


def test_guide(client, alice):
    eh, _ = alice
    client.post("/api/copies", json={"card_id": "ogn-051", "qty": 2}, headers=eh)
    g = client.get("/api/guide", headers=eh).json()
    assert any("8 points" in b for b in g["basics"]) and len(g["deck_rules"]) == 1
    assert "Tank" in g["keywords"]
    fury = next(x for x in g["domains"] if x["name"] == "Fury")
    assert [c["clean_name"] for c in fury["examples"]] == ["Clockwork"]


def test_champion_must_share_the_legends_name_tag():
    from app import rules_riftbound
    ziggs = {"id": "z", "clean_name": "Ziggs, Hexplosives Expert", "type": "Legend", "domains": ["Fury", "Chaos"],
             "tags": ["Yordle", "Ziggs"], "supertype": None}
    teemo = {"id": "t", "clean_name": "Teemo, Scout", "type": "Unit", "supertype": "Champion", "domains": ["Chaos"],
             "tags": ["Yordle", "Teemo"]}
    assert any("champion tag" in p["message"] for p in rules_riftbound.check(ziggs, teemo, []))
    assert not any("champion tag" in p["message"]
                   for p in rules_riftbound.check(ziggs, {**teemo, "tags": ["Yordle", "Ziggs"]}, []))


def redeem(client, code, username="friend"):
    return client.post("/api/auth/signup", json={"username": username, "display_name": username.title(),
                                                "password": "password1", "signup_code": code})


def invite_friend(client, admin_headers):
    invite = client.post("/api/admin/invites", headers=admin_headers, json={})
    assert invite.status_code == 201, invite.text
    response = redeem(client, invite.json()["code"])
    assert response.status_code == 201, response.text
    data = response.json()
    return {"Authorization": "Bearer " + data["token"]}, data["user"]


def test_workspace_migration_preserves_legacy_ids_and_sessions(tmp_path, monkeypatch):
    import sqlite3
    import time
    from app import catalog, main
    from conftest import CARDS, PRICES

    path = tmp_path / "legacy.db"
    monkeypatch.setattr(main, "DB_PATH", str(path))
    monkeypatch.setenv("HOUSEHOLD_USERNAMES", " aLiCe, bOb ")
    monkeypatch.setenv("ADMIN_USERNAMES", "bOB")
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                display_name TEXT NOT NULL, password_hash TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL, expires_at INTEGER NOT NULL);
            CREATE TABLE decks (id TEXT PRIMARY KEY, game TEXT, name TEXT, owner_id TEXT REFERENCES users(id),
                legend_id TEXT REFERENCES cards(id), champion_id TEXT REFERENCES cards(id), notes TEXT, status TEXT,
                created_at TEXT, updated_at TEXT);
            CREATE TABLE copies (id TEXT PRIMARY KEY, card_id TEXT NOT NULL REFERENCES cards(id), finish TEXT,
                owner_id TEXT REFERENCES users(id), deck_id TEXT REFERENCES decks(id) ON DELETE SET NULL, qty INTEGER,
                notes TEXT, created_at TEXT, updated_at TEXT);
            CREATE TABLE activity (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, user_id TEXT, message TEXT);
            INSERT INTO users VALUES ('e', 'alice', 'Alice', 'password-hash', '1'),
                ('m', 'bob', 'Bob', 'password-hash', '2'), ('x', 'other', 'Other', 'password-hash', '3');
            INSERT INTO decks VALUES ('deck', 'riftbound', 'Legacy deck', 'm', NULL, NULL, '', 'built', '', '');
            INSERT INTO copies VALUES ('copy', 'ogn-002', 'normal', NULL, 'deck', 3, '', '', '');
            INSERT INTO activity VALUES (1, '', 'e', 'Legacy activity');
        """)
        token = "legacy-test-session"
        conn.execute("INSERT INTO sessions VALUES (?, 'm', '', ?)", (main._token_hash(token), int(time.time()) + 3600))
    main.init_db()
    with main.db() as conn:
        catalog.store(conn, CARDS, PRICES)
        household = main._caller_row(conn, "m").workspace_id
    main.init_db()
    caller = main.caller(f"Bearer {token}")
    assert caller.user_id == "m" and caller.is_admin and caller.workspace_id == household
    assert caller.workspace_member_count == 2 and caller.ai_coach_enabled
    with main.db() as conn:
        other = main._caller_row(conn, "x")
        assert other.workspace_kind == "personal" and not other.is_admin and not other.ai_coach_enabled
        assert main._caller_row(conn, "e").workspace_id == household
        assert tuple(conn.execute("SELECT id, owner_id, workspace_id FROM decks").fetchone()) == ("deck", "m", household)
        assert conn.execute("SELECT format FROM decks WHERE id = 'deck'").fetchone()[0] == "standard"
        assert tuple(conn.execute("SELECT id, owner_id, deck_id, workspace_id FROM copies").fetchone()) == (
            "copy", None, None, household)
        assert conn.execute("SELECT workspace_id FROM activity WHERE id = 1").fetchone()[0] == household
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_admin_invite_lifecycle_and_additive_me(client, alice, bob, monkeypatch):
    from app import main
    h, eid = alice
    mh, _ = bob
    me = client.get("/api/me", headers=h).json()
    assert (me["id"], me["user_id"], me["username"], me["display_name"]) == (eid, eid, "alice", "Alice")
    assert me["workspace"]["kind"] == "household" and me["workspace"]["member_count"] == 2
    assert me["capabilities"] == {
        "ai_coach": True,
        "catalog_sync": True,
        "manage_invites": True,
        "tabletop": True,
        "games": ["riftbound", "magic"],
    }
    for method, path in (("GET", "/api/admin/invites"), ("POST", "/api/admin/invites"),
                         ("DELETE", "/api/admin/invites/missing")):
        assert client.request(method, path, headers=mh).status_code == 403
    monkeypatch.delenv("SIGNUP_CODE")
    invite = client.post("/api/admin/invites", headers=h, json={"label": "Friend"}).json()
    assert invite["max_uses"] == 1 and invite["uses"] == 0 and invite["workspace_id"] is None
    assert invite["code"].isascii() and invite["code"].isalnum()
    pasted = f" \u200b{invite['code'][:10]}\n{invite['code'][10:]}\ufeff "
    response = redeem(client, pasted)
    assert response.status_code == 201
    friend = response.json()["user"]
    assert friend["workspace"]["kind"] == "personal" and friend["workspace"]["member_count"] == 1
    assert friend["workspace"]["id"] != me["workspace"]["id"] and not friend["is_admin"]
    assert friend["capabilities"] == {
        "ai_coach": False,
        "catalog_sync": False,
        "manage_invites": True,
        "tabletop": True,
        "games": ["riftbound", "magic"],
    }
    assert redeem(client, invite["code"], "second").status_code == 403
    listed = client.get("/api/admin/invites", headers=h).json()[0]
    assert listed["id"] == invite["id"] and listed["uses"] == 1 and "code" not in listed and "code_hash" not in listed
    revoke = client.post("/api/admin/invites", headers=h, json={}).json()
    assert client.delete(f"/api/admin/invites/{revoke['id']}", headers=h).status_code == 204
    assert redeem(client, revoke["code"], "revoked").status_code == 403
    expired = client.post("/api/admin/invites", headers=h, json={}).json()
    with main.db() as conn:
        conn.execute("UPDATE invites SET expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (expired["id"],))
    assert redeem(client, expired["code"], "expired").status_code == 403


def test_configured_admin_name_does_not_promote_personal_invitee_on_startup(client, alice, monkeypatch):
    from app import main

    monkeypatch.setenv("ADMIN_USERNAMES", "FRIEND")
    friend_headers, friend = invite_friend(client, alice[0])
    assert friend["workspace"]["kind"] == "personal" and not friend["is_admin"]
    main.init_db()
    me = client.get("/api/me", headers=friend_headers).json()
    assert not me["is_admin"] and not me["capabilities"]["catalog_sync"]
    assert client.get("/api/admin/invites", headers=friend_headers).status_code == 403


def test_household_bootstrap_honors_configured_admin_names(client, monkeypatch):
    from app import main

    monkeypatch.setenv("ADMIN_USERNAMES", " aLiCe ")
    unlisted = redeem(client, "code", "bob")
    assert unlisted.status_code == 201
    data = unlisted.json()
    assert data["user"]["workspace"]["kind"] == "household" and not data["user"]["is_admin"]
    headers = {"Authorization": "Bearer " + data["token"]}
    main.init_db()
    assert client.get("/api/admin/invites", headers=headers).status_code == 403

    listed = redeem(client, "code", "ALICE")
    assert listed.status_code == 201
    assert listed.json()["user"]["is_admin"]


def test_workspace_isolation_for_objects_and_derived_inventory(client, alice, bob, monkeypatch):
    from app import autobuild
    h, eid = alice
    mh, mid = bob
    f, friend = invite_friend(client, h)
    fid = friend["id"]
    private = client.post("/api/decks", headers=h, json={**legal_deck(), "name": "Household deck"}).json()["id"]
    personal = client.post("/api/decks", headers=f, json={"name": "Personal deck", "legend_id": "ogn-001"}).json()["id"]
    stack = client.post("/api/copies", headers=mh,
                        json={"card_id": "ogn-051", "owner_id": eid, "qty": 4}).json()
    sid = stack["id"]
    for method, path, payload in (
        ("GET", f"/api/decks/{private}", None), ("PUT", f"/api/decks/{private}", {"name": "No", "take_cards": True}),
        ("DELETE", f"/api/decks/{private}", None), ("GET", f"/api/decks/{private}/suggestions", None),
        ("GET", f"/api/copies?deck_id={private}", None), ("PATCH", f"/api/copies/{sid}", {"qty": 1}),
        ("POST", f"/api/copies/{sid}/move", {"qty": 1}), ("DELETE", f"/api/copies/{sid}", None),
    ):
        assert client.request(method, path, json=payload, headers=f).status_code == 404, (method, path)
    assert client.get(f"/api/decks/{personal}", headers=h).status_code == 404
    assert client.post("/api/decks", headers=f, json={"name": "No", "owner_id": mid}).status_code == 400
    assert client.put(f"/api/decks/{personal}", headers=f,
                      json={"name": "No", "owner_id": mid, "take_cards": True}).status_code == 400
    assert client.post("/api/decks/autobuild", headers=f, json={"legend_id": "ogn-001", "owner_id": mid}).status_code == 400
    assert client.post("/api/copies", headers=f, json={"card_id": "ogn-051", "owner_id": mid}).status_code == 400
    assert client.post("/api/copies", headers=f, json={"card_id": "ogn-051", "deck_id": private}).status_code == 404
    assert {d["id"] for d in client.get("/api/decks", headers=f).json()} == {personal}
    assert client.get("/api/copies", headers=f).json() == []
    assert client.get("/api/activity", headers=f).json()[0]["message"] == "made the deck Personal deck"
    assert client.get("/api/people", headers=f).json() == [{"id": fid, "display_name": "Friend"}]
    assert {p["id"] for p in client.get("/api/people", headers=mh).json()} == {eid, mid}
    assert client.get("/api/cards/ogn-051", headers=f).json()["owned"] == 0
    assert client.get("/api/cards/ogn-051").status_code == 401
    household_card = client.get("/api/cards/ogn-051", headers=h).json()
    friend_card = client.get("/api/cards/ogn-051", headers=f).json()
    assert household_card["owned"] == 4
    assert friend_card["img_url"] == household_card["img_url"]
    assert friend_card["img_url"].startswith("http://testserver/api/card-images/ogn-051?")
    assert client.get("/api/cards?owned=true", headers=f).json() == []
    assert all(not d["examples"] for d in client.get("/api/guide", headers=f).json()["domains"])
    assert client.get(f"/api/decks/{personal}/suggestions", headers=f).json()["picks"] == []
    binder = {"card_id": "ogn-051", "unassigned": True}
    one = client.post("/api/copies", headers=h, json=binder).json()
    two = client.post("/api/copies", headers=f, json=binder).json()
    assert one["id"] != two["id"]
    own = client.post("/api/copies", headers=f, json={"card_id": "ogn-051", "qty": 2}).json()
    own_path = f"/api/copies/{own['id']}/move"
    assert client.post(own_path, headers=f, json={"deck_id": private}).status_code == 404
    assert client.post(own_path, headers=f, json={"owner_id": eid}).status_code == 400
    merged = client.post(own_path, headers=f, json={"unowned": True}).json()
    assert merged["id"] == two["id"] and merged["qty"] == 3
    assert client.get("/api/cards/ogn-051", headers=f).json()["owned"] == 3
    assert client.get("/api/cards/ogn-051", headers=h).json()["owned"] == 5
    assert {s["owner_id"]: s["cards"] for s in client.get("/api/collection/summary", headers=f).json()} == {fid: 0, None: 3}
    assert client.get(f"/api/decks/{personal}/suggestions", headers=f).json()["picks"][0]["have"] == 3
    real_build = autobuild.build
    seen = []

    def build(legend, cards, owned, *args):
        seen.append(owned)
        return real_build(legend, cards, owned, *args)

    monkeypatch.setattr(autobuild, "build", build)
    assert client.post("/api/decks/autobuild", headers=f, json={"legend_id": "ogn-001"}).status_code == 201
    assert seen == [{"Clockwork": 3}]
    assert client.delete(f"/api/decks/{private}", headers=mh).status_code == 204
    assert client.get("/api/copies", headers=h).json()[0]["deck_id"] is None
    assert client.get("/api/cards/ogn-051", headers=f).json()["owned"] == 3


def test_workspace_sync_and_coach_permissions_precede_external_calls(client, alice, bob, monkeypatch):
    from app import ai, catalog, meta
    from conftest import CARDS, PRICES
    h, _ = alice
    mh, _ = bob
    f, _ = invite_friend(client, h)
    calls = []

    async def fetch():
        calls.append("catalog")
        return CARDS, PRICES

    async def staples(_):
        calls.append("staples")

    async def coach(*args):
        calls.append(args[1]["workspace_kind"])
        return ai.CoachResult("Mock coach reply")

    async def magic():
        calls.append("magic")
        return 0

    monkeypatch.setattr(catalog, "fetch", fetch)
    monkeypatch.setattr(meta, "fetch", staples)
    monkeypatch.setattr(ai, "coach", coach)
    from app import main as main_module
    monkeypatch.setitem(main_module.SYNCS, "magic", (magic, "magic_synced"))
    assert client.post("/api/catalog/sync", headers=f).status_code == 403
    assert client.post("/api/catalog/sync", headers=mh).status_code == 403
    for headers, expected in ((f, 403), (mh, 200)):
        did = client.post("/api/decks", headers=headers, json={"name": "Test", "legend_id": "ogn-001"}).json()["id"]
        response = client.post(f"/api/decks/{did}/coach", headers=headers, json={"message": "Help"})
        assert response.status_code == expected, response.text
        if expected == 403:
            assert calls == []
    assert client.post("/api/catalog/sync", headers=h).status_code == 200
    assert calls == ["staples", "household", "catalog", "magic"]


def test_reconcile_and_edit_merge_duplicate_copy_stacks(client, alice):
    h, eid = alice
    # 3x in binder -> built deck claims 2 (splits into 2x Alice + 1x Unassigned) -> built deck claims all 3 -> merges back into 1 row (3x Alice)
    assert client.post("/api/copies", headers=h, json={"card_id": "ogn-002", "qty": 3}).status_code == 201
    did = client.post("/api/decks", headers=h, json={
        "name": "Cleave Deck", "status": "built", "cards": [{"card_id": "ogn-002", "zone": "main", "qty": 2}],
    }).json()["id"]
    split = [c for c in client.get("/api/copies", headers=h).json() if c["card"]["id"] == "ogn-002"]
    assert {(c["owner_id"], c["qty"]) for c in split} == {(None, 1), (eid, 2)}

    assert client.put(f"/api/decks/{did}", headers=h, json={
        "name": "Cleave Deck", "status": "built", "owner_id": eid, "cards": [{"card_id": "ogn-002", "zone": "main", "qty": 3}],
    }).status_code == 200
    merged = [c for c in client.get("/api/copies", headers=h).json() if c["card"]["id"] == "ogn-002"]
    assert [(c["owner_id"], c["deck_id"], c["qty"]) for c in merged] == [(eid, None, 3)]

    # Removing from deck unsleeves/unassigns back into a single binder stack
    assert client.post("/api/copies", headers=h, json={"card_id": "ogn-003", "qty": 1}).status_code == 201
    assert client.put(f"/api/decks/{did}", headers=h, json={
        "name": "Cleave Deck", "status": "built", "owner_id": eid, "cards": [{"card_id": "ogn-003", "zone": "main", "qty": 1}],
    }).status_code == 200
    sleeved_id = client.post("/api/copies", headers=h, json={
        "card_id": "ogn-003", "deck_id": did, "qty": 1,
    }).json()["id"]
    assert client.delete(f"/api/decks/{did}", headers=h).status_code == 204
    unsleeved = [c for c in client.get("/api/copies", headers=h).json() if c["card"]["id"] == "ogn-003"]
    assert [(c["owner_id"], c["deck_id"], c["qty"]) for c in unsleeved] == [(None, None, 2)]
    assert sleeved_id  # created and reconciled cleanly

    # Editing finish/notes so two stacks match merges them and returns the surviving stack cleanly
    foil = client.post("/api/copies", headers=h, json={"card_id": "ogn-003", "finish": "foil", "qty": 1}).json()
    patched = client.patch(f"/api/copies/{foil['id']}", headers=h, json={"finish": "normal"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["qty"] == 3
    after_patch = [c for c in client.get("/api/copies", headers=h).json() if c["card"]["id"] == "ogn-003"]
    assert len(after_patch) == 1 and after_patch[0]["qty"] == 3

    # Partial delete keeps the remaining stack's ID across a merge so sequential scanner undos succeed
    from app.main import db
    existing = client.post("/api/copies", headers=h, json={"card_id": "ogn-010", "qty": 2}).json()["id"]
    with db() as conn:
        conn.execute("UPDATE copies SET created_at = '2025-01-01T00:00:00+00:00' WHERE id = ?", (existing,))
    assert client.post("/api/decks", headers=h, json={
        "name": "Undo Deck", "status": "built", "owner_id": eid, "cards": [{"card_id": "ogn-010", "zone": "main", "qty": 2}],
    }).status_code == 201
    assert client.delete(f"/api/copies/{existing}", headers=h, params={"qty": 1}).status_code == 204
    scan1 = client.post("/api/copies", headers=h, json={"card_id": "ogn-010", "qty": 1}).json()["id"]
    scan2 = client.post("/api/copies", headers=h, json={"card_id": "ogn-010", "qty": 1}).json()["id"]
    assert scan1 == scan2 and scan1 != existing
    assert client.delete(f"/api/copies/{scan1}", headers=h, params={"qty": 1}).status_code == 204
    assert client.delete(f"/api/copies/{scan1}", headers=h, params={"qty": 1}).status_code == 204
    remaining = [c for c in client.get("/api/copies", headers=h).json() if c["card"]["id"] == "ogn-010"]
    assert len(remaining) == 1 and remaining[0]["qty"] == 1


def test_friends_have_spare_binder_copies_for_short_cards(client, alice, bob):
    from app import main
    h, _ = alice
    f, _ = invite_friend(client, h)
    client.post("/api/copies", headers=h, json={"card_id": "ogn-010", "qty": 3, "unassigned": True})
    held = client.post("/api/copies", headers=h, json={"card_id": "ogn-010", "finish": "foil", "unassigned": True}).json()
    household_deck = client.post("/api/decks", headers=h, json={"name": "Held", "status": "idea"}).json()["id"]
    with main.db() as conn:
        conn.execute("UPDATE copies SET deck_id = ? WHERE id = ?", (household_deck, held["id"]))
    deck = client.post("/api/decks", headers=f, json={"name": "Wants", "status": "idea", "cards": [
        {"card_id": "ogn-010", "zone": "main", "qty": 2}, {"card_id": "ogn-011", "zone": "main", "qty": 1}]}).json()
    lines = {x["card"]["id"]: x for x in deck["cards"]}
    assert lines["ogn-010"]["friends"] == [{"name": "Alice & Bob", "qty": 3}]
    assert lines["ogn-011"]["friends"] == []
    assert client.get("/api/cards/ogn-010/friends", headers=f).json() == [{"name": "Alice & Bob", "qty": 3}]
    assert client.get("/api/cards/ogn-010/friends", headers=h).json() == []
    assert client.get("/api/cards/nope/friends", headers=f).status_code == 404
    client.post("/api/copies", headers=f, json={"card_id": "ogn-010", "qty": 2, "unassigned": True})
    lines = {x["card"]["id"]: x for x in client.get(f"/api/decks/{deck['id']}", headers=f).json()["cards"]}
    assert lines["ogn-010"]["friends"] == []
    assert client.get("/api/cards/ogn-010/friends", headers=h).json() == [{"name": "Friend", "qty": 2}]
