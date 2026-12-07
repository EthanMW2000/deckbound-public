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


def test_shared_collection_and_passing_cards(client, alice, bob):
    ah, aid = alice
    bh, bid = bob
    r = client.post("/api/copies", json={"card_id": "ogn-002", "qty": 3}, headers=ah)
    assert r.status_code == 201 and r.json()["owner_name"] == "Alice"
    copy_id = r.json()["id"]
    # Bob sees Alice's cards and Alice hands her one.
    assert len(client.get("/api/copies", headers=bh).json()) == 1
    r = client.post(f"/api/copies/{copy_id}/move", json={"qty": 1, "owner_id": bid}, headers=ah)
    assert r.json()["owner_name"] == "Bob" and r.json()["qty"] == 1
    stacks = {(c["owner_name"], c["qty"]) for c in client.get("/api/copies", headers=bh).json()}
    assert stacks == {("Alice", 2), ("Bob", 1)}
    # Adding the same card again merges into the stack.
    client.post("/api/copies", json={"card_id": "ogn-002", "qty": 1}, headers=ah)
    assert {(c["owner_name"], c["qty"]) for c in client.get("/api/copies", headers=bh).json()} == {("Alice", 3), ("Bob", 1)}
    summary = {s["owner_name"]: s for s in client.get("/api/collection/summary", headers=ah).json()}
    assert summary["Alice"]["cards"] == 3 and summary["Alice"]["value"] == 4.5
    assert "gave 1× Jinx, Rebel to Bob" in [a["message"] for a in client.get("/api/activity", headers=ah).json()]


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
    deck = client.post("/api/decks", json=legal_deck(), headers=h).json()
    # Foil-only Legend falls back to its foil price; the champion and 2 main copies use the normal price.
    assert deck["value"] == 4.0 + 1.5 * 3
    client.post("/api/copies", json={"card_id": "ogn-002", "finish": "foil", "deck_id": deck["id"]}, headers=h)
    assert client.get(f"/api/decks/{deck['id']}", headers=h).json()["value"] == 4.0 + 5.0 + 1.5 * 2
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
    ah, _ = alice
    bh, bid = bob
    deck = client.post("/api/decks", json=legal_deck(), headers=ah).json()
    total = deck["missing"]
    cid = client.post("/api/copies", json={"card_id": "ogn-010", "qty": 3, "owner_id": bid}, headers=bh).json()["id"]
    assert client.get(f"/api/decks/{deck['id']}", headers=ah).json()["missing"] == total - 3
    client.post(f"/api/copies/{cid}/move", json={"qty": 2, "deck_id": deck["id"]}, headers=bh)
    line = next(x for x in client.get(f"/api/decks/{deck['id']}", headers=ah).json()["cards"]
                if x["card"]["id"] == "ogn-010")
    assert line["have"] == 3 and line["sleeved"] == 2
    # Deleting the deck returns sleeved cards to the binder.
    client.delete(f"/api/decks/{deck['id']}", headers=ah)
    assert all(c["deck_id"] is None for c in client.get("/api/copies", headers=ah).json())


def test_coach_without_key(client, alice, monkeypatch):
    h, _ = alice
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    deck = client.post("/api/decks", json=legal_deck(), headers=h).json()
    assert client.post(f"/api/decks/{deck['id']}/coach", json={"message": "hi"}, headers=h).status_code == 503


def test_coach_prompt(client, alice, monkeypatch):
    h, _ = alice
    from app import ai
    seen = {}

    async def fake(user_id, deck, suggestions, holders, history, message):
        seen.update(deck=deck, suggestions=suggestions, holders=holders)
        return "Play more **Fury Unit 1**."
    monkeypatch.setattr(ai, "coach", fake)
    client.post("/api/copies", json={"card_id": "ogn-030"}, headers=h)
    client.post("/api/copies", json={"card_id": "ogn-012"}, headers=h)
    deck = client.post("/api/decks", json=legal_deck(), headers=h).json()
    r = client.post(f"/api/decks/{deck['id']}/coach", json={"message": "what should I cut?"}, headers=h)
    assert r.json()["reply"].startswith("Play more")
    assert [p["card"]["clean_name"] for p in seen["suggestions"]["picks"]] == []  # Fury Unit 2 is already at 3 copies
    assert seen["holders"] == {"Calm Unit": "Alice 1", "Fury Unit 2": "Alice 1"}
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
    other = client.post("/api/decks", json={**legal_deck(), "name": "Other"}, headers=h).json()["id"]
    client.post("/api/copies", json={"card_id": "ogn-023", "deck_id": other}, headers=h)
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
    h, aid = alice
    _, bid = bob
    r = client.post("/api/copies", json={"card_id": "ogn-012", "qty": 2, "unassigned": True}, headers=h).json()
    assert r["owner_id"] is None and r["owner_name"] is None
    again = client.post("/api/copies", json={"card_id": "ogn-012", "unassigned": True}, headers=h).json()
    assert again["id"] == r["id"] and again["qty"] == 3
    assert [c["qty"] for c in client.get("/api/copies", params={"owner_id": "none"}, headers=h).json()] == [3]
    summary = client.get("/api/collection/summary", headers=h).json()
    assert summary[-1]["owner_id"] is None and summary[-1]["owner_name"] == "Unassigned" and summary[-1]["cards"] == 3
    moved = client.post(f"/api/copies/{r['id']}/move", json={"qty": 1, "owner_id": bid}, headers=h).json()
    assert moved["owner_id"] == bid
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


def test_deck_owner_change_moves_sleeved_copies(client, alice, bob):
    ah, aid = alice
    bh, bid = bob
    deck = client.post("/api/decks", json=legal_deck(), headers=ah).json()
    did = deck["id"]

    def owners():
        return sorted((c["owner_id"] or "", c["qty"]) for c in client.get("/api/copies", headers=ah).json()
                      if c["deck_id"] == did)
    client.post("/api/copies", json={"card_id": "ogn-010", "qty": 2, "deck_id": did}, headers=ah)
    client.post("/api/copies", json={"card_id": "ogn-010", "qty": 1, "deck_id": did, "unassigned": True}, headers=ah)
    client.post("/api/copies", json={"card_id": "ogn-010", "qty": 1, "deck_id": did}, headers=bh)
    body = {**legal_deck(), "name": deck["name"], "owner_id": bid, "take_cards": True}
    client.put(f"/api/decks/{did}", json=body, headers=ah)
    assert owners() == [(bid, 4)]  # merged into the stack Bob already had sleeved
    # A stale editor resending the old owner without picking it doesn't move cards.
    client.put(f"/api/decks/{did}", json={**body, "owner_id": aid, "take_cards": False}, headers=ah)
    assert owners() == [(bid, 4)]
    # Unassigning the deck leaves the cards with their owner.
    client.put(f"/api/decks/{did}", json={**body, "owner_id": None}, headers=ah)
    assert client.get(f"/api/decks/{did}", headers=ah).json()["owner_id"] is None
    assert owners() == [(bid, 4)]
    # From Unassigned, the new owner takes only the unowned copies; Bob's lent cards stay hers.
    client.post("/api/copies", json={"card_id": "ogn-010", "qty": 1, "deck_id": did, "unassigned": True}, headers=ah)
    client.put(f"/api/decks/{did}", json={**body, "owner_id": aid}, headers=ah)
    assert owners() == sorted([(aid, 1), (bid, 4)])


def test_built_decks_reserve_sleeved_copies(client, alice):
    ah, _ = alice
    zed = client.post("/api/decks", json=legal_deck(), headers=ah).json()["id"]
    other = client.post("/api/decks", json={**legal_deck(), "name": "Other"}, headers=ah).json()["id"]
    client.post("/api/copies", json={"card_id": "ogn-010", "qty": 3, "deck_id": zed}, headers=ah)
    client.post("/api/copies", json={"card_id": "ogn-010", "qty": 1}, headers=ah)

    def line(did):
        return next(x for x in client.get(f"/api/decks/{did}", headers=ah).json()["cards"] if x["card"]["id"] == "ogn-010")
    assert (line(zed)["have"], line(zed)["reserved"]) == (4, 0)
    assert (line(other)["have"], line(other)["reserved"]) == (1, 3)
    # An Idea deck's sleeved cards are free for other decks; saves without status keep it.
    client.put(f"/api/decks/{zed}", json={**legal_deck(), "status": "idea"}, headers=ah)
    client.put(f"/api/decks/{zed}", json=legal_deck(), headers=ah)
    assert client.get(f"/api/decks/{zed}", headers=ah).json()["status"] == "idea"
    assert (line(other)["have"], line(other)["reserved"]) == (4, 0)
    assert next(d for d in client.get("/api/decks", headers=ah).json() if d["id"] == zed)["status"] == "idea"


def test_autobuild_fills_legal_idea_deck_from_usable_cards(client, alice):
    ah, _ = alice
    zed = client.post("/api/decks", json=legal_deck(), headers=ah).json()["id"]
    client.post("/api/copies", json={"card_id": "ogn-010", "qty": 3, "deck_id": zed}, headers=ah)
    client.post("/api/copies", json={"card_id": "ogn-051", "qty": 2}, headers=ah)
    client.post("/api/copies", json={"card_id": "ogn-030", "qty": 3}, headers=ah)
    r = client.post("/api/decks/autobuild", json={"legend_id": "ogn-001", "style": "aggressive"}, headers=ah)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["status"] == "idea" and d["problems"] == [] and d["name"] == "Jinx Aggressive"
    assert d["champion"]["id"] == "ogn-002"
    names = {x["card"]["clean_name"]: x for x in d["cards"]}
    assert "Calm Unit" not in names and "Star Spring" not in names and "Other Signature" not in names
    assert names["Clockwork"]["qty"] == 3 and names["Clockwork"]["have"] == 2
    assert client.post("/api/decks/autobuild", json={"legend_id": "ogn-002"}, headers=ah).status_code == 400


def test_guide(client, alice):
    ah, _ = alice
    client.post("/api/copies", json={"card_id": "ogn-051", "qty": 2}, headers=ah)
    g = client.get("/api/guide", headers=ah).json()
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
