import json

import httpx
import pytest


def line(card_id, zone="main", qty=1):
    return {"card_id": card_id, "zone": zone, "qty": qty}


def test_coach_searches_live_workspace_collection(client, alice, bob, monkeypatch):
    from app import ai
    from app.main import db

    headers = alice[0]
    deck_id = client.post("/api/decks", headers=headers, json={"name": "Current deck"}).json()["id"]
    card_id = "ogn-002"
    with db() as conn:
        conn.execute("UPDATE cards SET power = 1 WHERE id = 'ogn-010'")
    assert client.post("/api/copies", headers=headers, json={"card_id": "ogn-010"}).status_code == 201
    assert client.post("/api/copies", headers=headers, json={"card_id": card_id, "qty": 2}).status_code == 201
    other_id = client.post("/api/decks", headers=headers, json={
        "name": "Other deck", "status": "built", "cards": [line(card_id)],
    }).json()["id"]
    assert client.post("/api/copies", headers=headers, json={
        "card_id": card_id, "finish": "foil", "deck_id": other_id,
    }).status_code == 201
    assert client.post("/api/copies", headers=bob[0], json={"card_id": card_id}).status_code == 201
    invite = client.post("/api/admin/invites", headers=headers, json={}).json()["code"]
    foreign = client.post("/api/auth/signup", json={
        "username": "collector", "display_name": "Collector", "password": "password1", "signup_code": invite,
    }).json()
    assert client.post("/api/copies", headers={"Authorization": "Bearer " + foreign["token"]},
                       json={"card_id": card_id, "qty": 9}).status_code == 201
    calls = [
        {"type": "tool_use", "name": "search_collection", "id": "toolu_test",
         "input": {"name": "jinx", "type": "unit", "domain": "fury"}},
        {"type": "tool_use", "name": "search_collection", "id": "toolu_empty",
         "input": {"name": "%"}},
        {"type": "tool_use", "name": "search_collection", "id": "toolu_zero_power",
         "input": {"max_power": 0}},
    ]

    async def post(self, url, *, json, headers):
        if json["messages"][-1]["role"] == "user" and isinstance(json["messages"][-1]["content"], str):
            assert "search_collection" in [tool["name"] for tool in json["tools"]]
            return httpx.Response(200, json={"content": calls, "stop_reason": "tool_use"})
        assert json["messages"][-2] == {"role": "assistant", "content": calls}
        results = json["messages"][-1]["content"]
        assert [result["tool_use_id"] for result in results] == ["toolu_test", "toolu_empty", "toolu_zero_power"]
        found, empty, zero_power = [decode(result["content"]) for result in results]
        assert empty["cards"] == []
        assert [card["card_id"] for card in zero_power["cards"]] == [card_id]
        card, = found["cards"]
        assert card["card_id"] == card_id
        assert (card["owned_qty"], card["binder_qty"]) == (4, 3)
        assert {(stack["finish"], stack["qty"], stack["deck"], stack["owner"]) for stack in card["locations"]} == {
            ("foil", 1, "Other deck", "Alice"), ("normal", 3, None, None),
        }
        return httpx.Response(200, json={"content": [{"type": "text", "text": "The household has four copies."}]})

    decode = json.loads
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")
    monkeypatch.setattr(ai.httpx.AsyncClient, "post", post)
    response = client.post(f"/api/decks/{deck_id}/coach", headers=headers, json={"message": "Do I own Jinx?"})
    assert response.status_code == 200, response.text
    assert response.json()["reply"] == "The household has four copies."


def test_personal_coach_collection_omits_owner_names(client, alice, monkeypatch):
    from app import ai
    from app.main import db

    invite = client.post("/api/admin/invites", headers=alice[0], json={}).json()["code"]
    personal = client.post("/api/auth/signup", json={
        "username": "personal", "display_name": "Personal name", "password": "password1", "signup_code": invite,
    }).json()
    headers = {"Authorization": "Bearer " + personal["token"]}
    with db() as conn:
        conn.execute("UPDATE workspaces SET ai_coach_enabled = 1 WHERE id = ?", (personal["user"]["workspace"]["id"],))
    assert client.post("/api/copies", headers=headers, json={"card_id": "ogn-002"}).status_code == 201
    deck_id = client.post("/api/decks", headers=headers, json={"name": "Personal deck"}).json()["id"]

    async def coach(user_id, deck, suggestions, holders, history, message, search_collection, search_catalog, lookup_trade_market=None):
        card, = search_collection(ai.CollectionSearch(name="jinx"))["cards"]
        location, = card["locations"]
        assert location == {"qty": 1, "finish": "normal", "deck": None, "deck_status": None, "in_this_deck": 0}
        return ai.CoachResult("Found one copy.")

    monkeypatch.setattr(ai, "coach", coach)
    response = client.post(f"/api/decks/{deck_id}/coach", headers=headers, json={"message": "Do I own Jinx?"})
    assert response.status_code == 200, response.text


def test_coach_offers_reviewable_edits_and_applies_selected_changes(client, alice, monkeypatch):
    from app import ai

    headers = alice[0]
    original = line("ogn-002", qty=2)
    replacement = line("ogn-010")
    addition = line("ogn-003", "rune", 2)
    swap = {"op": "swap", "remove": line("ogn-002"), "add": replacement}
    add = {"op": "add", "add": addition}
    remove = {"op": "remove", "remove": line("ogn-002")}
    wrong = {"op": "add", "add": line("missing-card")}
    malformed = {"op": "swap", "add": replacement}

    class Claude:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            pass

        async def post(self, url, *, json, headers):
            assert url == ai.ANTHROPIC_URL
            assert json["tools"][0]["name"] == "propose_deck_changes"
            assert "[id: ogn-002]" in json["messages"][0]["content"]
            return httpx.Response(200, json={"content": [
                {"type": "text", "text": "Try a **swap**."},
                {"type": "tool_use", "name": "propose_deck_changes",
                 "input": {"changes": [swap, malformed, wrong, add, remove]}},
            ]})

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")
    monkeypatch.setattr(ai.httpx, "AsyncClient", Claude)
    created = client.post("/api/decks", headers=headers, json={
        "name": "Brew", "notes": "Keep my notes", "legend_id": "ogn-001", "cards": [original],
    })
    assert created.status_code == 201, created.text
    path = f"/api/decks/{created.json()['id']}"
    r = client.post(path + "/coach", headers=headers, json={"message": "Improve my deck."})
    assert r.status_code == 200, r.text
    proposal = r.json()
    assert proposal["reply"] == "Try a **swap**."
    assert [change["op"] for change in proposal["changes"]] == ["swap", "add", "remove"]
    assert proposal["changes"][0]["add"] == {**replacement, "name": "Fury Unit 0"}
    assert [entry["qty"] for entry in client.get(path, headers=headers).json()["cards"]] == [2]

    apply_path = path + "/coach/apply"
    applied = client.post(apply_path, headers=headers, json={"revision": proposal["revision"], "changes": [swap]})
    assert applied.status_code == 200, applied.text
    updated = applied.json()
    assert updated["revision"] != proposal["revision"]
    assert {(entry["card"]["id"], entry["qty"]) for entry in updated["deck"]["cards"]} == {
        ("ogn-002", 1), ("ogn-010", 1),
    }
    assert updated["deck"]["notes"] == "Keep my notes" and updated["deck"]["legend"]["id"] == "ogn-001"
    assert client.post(apply_path, headers=headers,
                       json={"revision": proposal["revision"], "changes": [add]}).status_code == 409
    applied = client.post(apply_path, headers=headers, json={"revision": updated["revision"], "changes": [add, remove]})
    assert applied.status_code == 200, applied.text
    assert {(line["card"]["id"], line["zone"], line["qty"]) for line in applied.json()["deck"]["cards"]} == {
        ("ogn-010", "main", 1), ("ogn-003", "rune", 2),
    }


@pytest.mark.parametrize("status", ["built", "idea"])
def test_coach_edits_use_workspace_inventory_and_are_atomic(client, alice, monkeypatch, status):
    from app import ai

    async def coach(*args):
        return ai.CoachResult("Proposals")

    monkeypatch.setattr(ai, "coach", coach)
    headers = alice[0]
    assert client.post("/api/copies", headers=headers, json={"card_id": "ogn-002"}).status_code == 201
    deck = client.post("/api/decks", headers=headers, json={
        "name": "Brew", "status": status, "cards": [line("ogn-002")],
    })
    assert deck.status_code == 201
    path = f"/api/decks/{deck.json()['id']}"
    revision = client.post(path + "/coach", headers=headers, json={"message": "Hi"}).json()["revision"]
    changes = [{"op": "remove", "remove": line("ogn-002")}, {"op": "add", "add": line("ogn-010")}]

    invite = client.post("/api/admin/invites", headers=headers, json={}).json()["code"]
    foreign = client.post("/api/auth/signup", json={
        "username": "friend", "display_name": "Friend", "password": "password1", "signup_code": invite,
    }).json()
    foreign_headers = {"Authorization": "Bearer " + foreign["token"]}
    assert client.post("/api/copies", headers=foreign_headers, json={"card_id": "ogn-010"}).status_code == 201
    payload = {"revision": revision, "changes": changes}
    assert client.post(path + "/coach/apply", headers=foreign_headers, json=payload).status_code == 404
    assert client.post(path + "/coach/apply", headers=headers,
                       json={"revision": revision, "changes": [changes[0], changes[0]]}).status_code == 409
    response = client.post(path + "/coach/apply", headers=headers, json=payload)
    assert response.status_code == (409 if status == "built" else 200), response.text
    card_id = "ogn-002" if status == "built" else "ogn-010"
    assert [line["card"]["id"] for line in client.get(path, headers=headers).json()["cards"]] == [card_id]


def test_coach_searches_full_catalog_including_unowned_cards(client, alice, monkeypatch):
    from app import ai
    from app.main import db

    headers = alice[0]
    deck_id = client.post("/api/decks", headers=headers, json={"name": "Zed Balanced"}).json()["id"]
    with db() as conn:
        conn.execute(
            "INSERT INTO cards (id, game, name, clean_name, type, supertype, rarity, domains, energy, might, power, "
            "text, set_code, set_name, num, tags, variant) VALUES "
            "('ven-050', 'riftbound', 'Kennen, Heart of the Tempest', 'Kennen, Heart of the Tempest', 'Unit', 'Champion', "
            "'Rare', '[\"Calm\",\"Mind\"]', 3, 4, 1, 'When I defend, stun an attacking unit.', 'VEN', 'Vengeance', "
            "50, '[\"Kennen\",\"Ionia\"]', ''),"
            "('ven-050a', 'riftbound', 'Kennen, Heart of the Tempest (Alt)', 'Kennen, Heart of the Tempest', 'Unit', 'Champion', "
            "'Rare', '[\"Calm\",\"Mind\"]', 3, 4, 1, 'When I defend, stun an attacking unit.', 'VEN', 'Vengeance', "
            "50, '[\"Kennen\",\"Ionia\"]', 'alt')"
        )
    # Own one copy of ogn-002 in another deck so we can verify both owned_qty and deck filter
    assert client.post("/api/copies", headers=headers, json={"card_id": "ogn-002"}).status_code == 201
    precon = client.post("/api/decks", headers=headers, json={
        "name": "Shen Precon", "status": "built", "cards": [line("ogn-002")],
    })
    assert precon.status_code == 201, precon.text

    calls = [
        {"type": "tool_use", "name": "search_catalog", "id": "toolu_kennen",
         "input": {"name": "kennen", "tag": "ionia"}},
        {"type": "tool_use", "name": "search_catalog", "id": "toolu_jinx",
         "input": {"name": "jinx", "type": "unit"}},
        {"type": "tool_use", "name": "search_collection", "id": "toolu_precon",
         "input": {"deck": "shen precon"}},
    ]

    async def post(self, url, *, json, headers):
        if json["messages"][-1]["role"] == "user" and isinstance(json["messages"][-1]["content"], str):
            tool_names = [tool["name"] for tool in json["tools"]]
            assert "search_catalog" in tool_names and "search_collection" in tool_names
            return httpx.Response(200, json={"content": calls, "stop_reason": "tool_use"})
        results = {r["tool_use_id"]: decode(r["content"]) for r in json["messages"][-1]["content"]}
        kennen_cards = results["toolu_kennen"]["cards"]
        # Alternate printing is deduplicated and standard printing is preferred
        assert len(kennen_cards) == 1
        kennen = kennen_cards[0]
        assert kennen["card_id"] == "ven-050"
        assert kennen["might"] == 4
        assert kennen["supertype"] == "Champion"
        assert kennen["tags"] == ["Kennen", "Ionia"]
        assert kennen["text"] == "When I defend, stun an attacking unit."
        assert kennen["owned_qty"] == 0
        jinx, = results["toolu_jinx"]["cards"]
        assert jinx["owned_qty"] == 1
        precon_cards = results["toolu_precon"]["cards"]
        assert [c["card_id"] for c in precon_cards] == ["ogn-002"]
        return httpx.Response(200, json={"content": [{"type": "text", "text": "Kennen stuns an attacker on defense."}]})

    decode = json.loads
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")
    monkeypatch.setattr(ai.httpx.AsyncClient, "post", post)
    response = client.post(f"/api/decks/{deck_id}/coach", headers=headers,
                           json={"message": "Their Kennen stunned my buffed attacker."})
    assert response.status_code == 200, response.text
    assert response.json()["reply"] == "Kennen stuns an attacker on defense."


def test_coach_supports_magic_decks_and_full_magic_catalog(client, alice, monkeypatch):
    from app import ai
    from app.main import db

    headers = alice[0]
    with db() as conn:
        conn.execute("INSERT INTO sets (code, name, game) VALUES ('MTG', 'Magic Test', 'magic')")
        conn.execute(
            "INSERT INTO cards (id, game, name, clean_name, type, supertype, domains, energy, text, set_code, tags, extra) VALUES "
            "('mtg-cmd', 'magic', 'Atraxa', 'Atraxa', 'Creature', 'Legendary', '[\"White\",\"Blue\",\"Black\",\"Green\"]', "
            "4, 'Flying, vigilance, deathtouch, lifelink', 'MTG', '[\"Flying\"]', "
            "'{\"mana_cost\":\"{G}{W}{U}{B}\",\"power\":\"4\",\"toughness\":\"4\"}'),"
            "('mtg-ring', 'magic', 'Sol Ring', 'Sol Ring', 'Artifact', NULL, '[]', "
            "1, '{T}: Add {C}{C}.', 'MTG', '[]', '{\"mana_cost\":\"{1}\"}'),"
            "('mtg-bolt', 'magic', 'Arcane Signet', 'Arcane Signet', 'Artifact', NULL, '[]', "
            "2, '{T}: Add one mana of any color in your commander''s color identity.', 'MTG', '[]', '{\"mana_cost\":\"{2}\"}')"
        )
    deck_id = client.post("/api/decks", headers=headers, json={
        "name": "Atraxa", "game": "magic", "format": "commander",
        "cards": [line("mtg-cmd", "commander", 1), line("mtg-ring", "main", 1)],
    }).json()["id"]

    calls = [
        {"type": "tool_use", "name": "search_catalog", "id": "toolu_signet",
         "input": {"name": "signet", "type": "artifact", "max_energy": 2}},
    ]

    async def post(self, url, *, json, headers):
        if json["messages"][-1]["role"] == "user" and isinstance(json["messages"][-1]["content"], str):
            assert "Magic: The Gathering" in json["system"]
            assert "Commander (1):" in json["messages"][0]["content"]
            return httpx.Response(200, json={"content": calls, "stop_reason": "tool_use"})
        signet, = decode(json["messages"][-1]["content"][0]["content"])["cards"]
        assert signet["card_id"] == "mtg-bolt"
        assert signet["mana_cost"] == "{2}"
        assert signet["owned_qty"] == 0
        return httpx.Response(200, json={"content": [
            {"type": "text", "text": "Add **Arcane Signet** for ramp."},
            {"type": "tool_use", "name": "propose_deck_changes",
             "input": {"changes": [{"op": "add", "add": line("mtg-bolt", "main", 1)}]}},
        ]})

    decode = json.loads
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")
    monkeypatch.setattr(ai.httpx.AsyncClient, "post", post)
    r = client.post(f"/api/decks/{deck_id}/coach", headers=headers, json={"message": "What ramp should I add?"})
    assert r.status_code == 200, r.text
    proposal = r.json()
    assert proposal["reply"] == "Add **Arcane Signet** for ramp."
    assert [c["add"]["card_id"] for c in proposal["changes"]] == ["mtg-bolt"]

    applied = client.post(f"/api/decks/{deck_id}/coach/apply", headers=headers, json={
        "revision": proposal["revision"], "changes": [{"op": "add", "add": line("mtg-bolt", "main", 1)}],
    })
    assert applied.status_code == 200, applied.text
    assert {(entry["card"]["id"], entry["zone"]) for entry in applied.json()["deck"]["cards"]} == {
        ("mtg-cmd", "commander"), ("mtg-ring", "main"), ("mtg-bolt", "main"),
    }


def test_coach_rejects_commander_zone_on_constructed_magic_deck(client, alice):
    from app import main

    headers = alice[0]
    with main.db() as conn:
        conn.execute("INSERT INTO sets (code, name, game) VALUES ('MTG', 'Magic Test', 'magic')")
        conn.execute(
            "INSERT INTO cards (id, game, name, clean_name, type, supertype, domains, energy, text, set_code, tags, extra) VALUES "
            "('mtg-c-cmd', 'magic', 'Atraxa', 'Atraxa', 'Creature', 'Legendary', '[\"White\",\"Blue\",\"Black\",\"Green\"]', 4, 'Flying', 'MTG', '[]', '{\"mana_cost\":\"{G}{W}{U}{B}\"}'), "
            "('mtg-c-ring', 'magic', 'Sol Ring', 'Sol Ring', 'Artifact', NULL, '[]', 1, '{T}: Add {C}{C}.', 'MTG', '[]', '{\"mana_cost\":\"{1}\"}')"
        )
    deck_id = client.post("/api/decks", headers=headers, json={
        "game": "magic", "format": "constructed", "name": "Standard Brew", "status": "idea",
        "cards": [{"card_id": "mtg-c-ring", "zone": "main", "qty": 1}],
    }).json()["id"]
    with main.db() as conn:
        ws_id = conn.execute("SELECT workspace_id FROM decks WHERE id = ?", (deck_id,)).fetchone()["workspace_id"]
        deck = main.load_deck(conn, ws_id, deck_id)
        rev = main._coach_revision(deck)
    rejected = client.post(f"/api/decks/{deck_id}/coach/apply", headers=headers, json={
        "revision": rev, "changes": [{"op": "add", "add": line("mtg-c-cmd", "commander", 1)}],
    })
    assert rejected.status_code == 422


def test_coach_collection_deck_search_includes_owned_alternate_printings(client, alice):
    from app import ai, main

    headers = alice[0]
    with main.db() as conn:
        conn.execute("INSERT INTO sets (code, name, game) VALUES ('MTG', 'Magic Test', 'magic')")
        conn.execute(
            "INSERT INTO cards (id, game, name, clean_name, type, domains, energy, text, set_code, tags, extra) VALUES "
            "('mtg-ring-1', 'magic', 'Sol Ring', 'Sol Ring', 'Artifact', '[]', 1, '{T}: Add {C}{C}.', 'MTG', '[]', '{}'), "
            "('mtg-ring-2', 'magic', 'Sol Ring (Alt)', 'Sol Ring', 'Artifact', '[]', 1, '{T}: Add {C}{C}.', 'MTG', '[]', '{}')"
        )
    assert client.post("/api/copies", headers=headers, json={"card_id": "mtg-ring-2", "qty": 1}).status_code == 201
    deck_id = client.post("/api/decks", headers=headers, json={
        "game": "magic", "format": "commander", "name": "Alt Printing Deck", "status": "idea",
        "cards": [{"card_id": "mtg-ring-1", "zone": "main", "qty": 1}],
    }).json()["id"]
    with main.db() as conn:
        ws = conn.execute("SELECT id, kind FROM workspaces LIMIT 1").fetchone()
        caller = main.Caller(user_id=alice[1], username="alice", display_name="Alice", is_admin=True,
                             workspace_id=ws["id"], workspace_kind=ws["kind"], workspace_name="Household",
                             workspace_member_count=1, secondary_household=False, role="owner", ai_coach_enabled=True)
        deck = main.load_deck(conn, ws["id"], deck_id)
        found = main._coach_collection(conn, caller, deck, ai.CollectionSearch(deck="Alt Printing"))
    assert [c["card_id"] for c in found["cards"]] == ["mtg-ring-2"]
    assert found["cards"][0]["binder_qty"] == 1


def test_coach_trade_market_prices_friends_and_shared_binder(client, alice):
    from app import ai, main

    headers = alice[0]
    # Alice owns an unassigned foil copy of ogn-001 ($4.00 foil in conftest PRICES) in the household binder.
    assert client.post("/api/copies", headers=headers, json={"card_id": "ogn-001", "finish": "foil", "qty": 1}).status_code == 201
    # A friend in another workspace has 2 spare binder copies of ogn-002 ($1.50 normal / $5.00 foil).
    inv = client.post("/api/admin/invites", headers=headers, json={}).json()
    friend_r = client.post("/api/auth/signup", json={
        "username": "charlie", "display_name": "Charlie", "password": "password1", "signup_code": inv["code"],
    })
    assert friend_r.status_code == 201, friend_r.text
    friend_headers = {"Authorization": "Bearer " + friend_r.json()["token"]}
    assert client.post("/api/copies", headers=friend_headers, json={"card_id": "ogn-002", "qty": 2}).status_code == 201

    deck_id = client.post("/api/decks", headers=headers, json={
        "game": "riftbound", "name": "Trade Check", "status": "idea",
    }).json()["id"]

    with main.db() as conn:
        ws = conn.execute("SELECT id, kind FROM workspaces ORDER BY rowid LIMIT 1").fetchone()
        caller = main.Caller(user_id=alice[1], username="alice", display_name="Alice", is_admin=True,
                             workspace_id=ws["id"], workspace_kind=ws["kind"], workspace_name="Household",
                             workspace_member_count=1, secondary_household=False, role="owner", ai_coach_enabled=True)
        deck = main.load_deck(conn, ws["id"], deck_id)
        trade = main._coach_trade_market(
            conn, caller, deck, ai.TradeMarketLookup(card_names=["Jinx, Loose Cannon", "Jinx, Rebel"])
        )
        col = main._coach_collection(conn, caller, deck, ai.CollectionSearch(name="Loose Cannon"))
        cat = main._coach_catalog(conn, caller, deck, ai.CatalogSearch(name="Jinx, Rebel"))

    by_query = {r["query"]: r["matches"][0] for r in trade["results"]}
    loose = by_query["Jinx, Loose Cannon"]
    assert loose["printings"][0]["prices_usd"]["foil"]["market"] == 4.0
    assert loose["printings"][0]["owned_copies"][0]["shared_binder_stock"] is True
    assert loose["printings"][0]["owned_copies"][0]["finish"] == "foil"

    rebel = by_query["Jinx, Rebel"]
    assert rebel["printings"][0]["prices_usd"]["normal"]["market"] == 1.5
    assert rebel["printings"][0]["prices_usd"]["foil"]["market"] == 5.0
    assert rebel["friends_have"] == [{"name": "Charlie", "qty": 2}]

    assert col["cards"][0]["prices_usd"]["foil"]["market"] == 4.0
    assert cat["cards"][0]["prices_usd"]["normal"]["market"] == 1.5
    assert cat["cards"][0]["friends_have"] == [{"name": "Charlie", "qty": 2}]


def test_coach_keeps_tools_constant_across_multi_round_thinking_lookups(client, alice, monkeypatch):
    from app import ai

    headers = alice[0]
    deck_id = client.post("/api/decks", headers=headers, json={"name": "Trade Loop"}).json()["id"]
    seen_tools = []

    async def post(self, url, *, json, headers):
        seen_tools.append([t["name"] for t in json["tools"]])
        turn = len(seen_tools)
        if turn < 5:
            return httpx.Response(200, json={
                "content": [
                    {"type": "thinking", "thinking": f"step {turn}", "signature": f"sig_{turn}"},
                    {"type": "tool_use", "name": "lookup_trade_market", "id": f"toolu_{turn}",
                     "input": {"card_names": ["Jinx, Rebel"]}},
                ],
                "stop_reason": "tool_use",
            })
        return httpx.Response(200, json={
            "content": [{"type": "text", "text": "Trade it for a Jinx, Rebel."}],
            "stop_reason": "end_turn",
        })

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")
    monkeypatch.setattr(ai.httpx.AsyncClient, "post", post)
    r = client.post(f"/api/decks/{deck_id}/coach", headers=headers, json={"message": "What should I trade for?"})
    assert r.status_code == 200, r.text
    assert r.json()["reply"] == "Trade it for a Jinx, Rebel."
    assert len(seen_tools) == 5
    assert all(tools == seen_tools[0] for tools in seen_tools)
