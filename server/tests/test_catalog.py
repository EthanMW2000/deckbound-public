import asyncio

import httpx

from app import card_images, catalog, rules_riftbound

DOTGG_NAMES = [
    "id", "name", "name_normal", "type", "supertype", "rarity", "color",
    "cost", "might", "power", "effect", "set_name", "tags", "image",
    "promo", "marketIds", "price", "foilPrice", "hasNormal", "hasFoil",
]


def _dotgg_row(**fields):
    defaults = {
        "id": "", "name": "", "name_normal": "", "type": ["Unit"], "supertype": "Token",
        "rarity": "Common", "color": ["Colorless"], "cost": "0", "might": None, "power": None,
        "effect": None, "set_name": "Spiritforged", "tags": None, "image": "",
        "promo": "0", "marketIds": None, "price": None, "foilPrice": None, "hasNormal": "1", "hasFoil": "0",
    }
    defaults.update(fields)
    return [defaults[k] for k in DOTGG_NAMES]


def test_merge_dotgg_tokens_adds_missing_and_deduplicates():
    rifthunt_cards = {
        "sets": [
            {"id": "SFD", "name": "Spiritforged", "released": "2026-02-13"},
            {"id": "OGN", "name": "Origins", "released": "2025-10-31"},
            {"id": "UNL", "name": "Unleashed", "released": "2026-05-08"},
            {"id": "RAD", "name": "Radiance", "released": "2026-10-01"},
        ],
        "cards": [
            {"id": "sfd-t03", "riftboundId": "sfd-t03", "name": "Gold", "type": "Gear", "supertype": "Token"},
            {"id": "ogn-271-298", "riftboundId": "ogn-271-298", "name": "Recruit (DE)", "type": "Unit", "supertype": "Token"},
            {"id": "dotgg:RAD-T01b", "riftboundId": "rad-t01b", "name": "Bird // Buff", "type": "Unit", "supertype": "Token"},
        ],
    }
    rifthunt_prices = {"prices": []}
    dotgg = {
        "names": DOTGG_NAMES,
        "data": [
            _dotgg_row(
                id="SFD-T02", name="Sand Soldier // Buff", name_normal="Sand Soldier // Buff",
                type=["Unit"], might="2", tags=["Shurima"], marketIds="678187", price="0.360000",
                image="https://static.dotgg.gg/riftbound/cards/SFD-T02.webp",
            ),
            _dotgg_row(
                id="UNL-T01g", name="Baron Pit // Gold", name_normal="Baron Pit // Gold",
                type=["Battlefield"], set_name="Unleashed",
                effect="(You can't start the game with a token battlefield.)<br />Units can move here.",
                image="https://static.dotgg.gg/riftbound/cards/UNL-T01g.webp",
            ),
            _dotgg_row(
                id="UNL-T04s", name="Buff // Sprite", name_normal="Buff // Sprite",
                type=None, might="1", set_name="Unleashed", effect="[Reaction][&gt;] Buff",
                image="https://static.dotgg.gg/riftbound/cards/UNL-T04s.webp",
            ),
            # Already in RiftHunt via exact id, set-total id, and dotgg: id
            _dotgg_row(id="SFD-T03", name="Gold // Buff", type=["Gear"]),
            _dotgg_row(id="OGN-271", name="Recruit // Buff", set_name="Origins"),
            _dotgg_row(id="RAD-T01b", name="Bird // Buff", set_name="Radiance"),
            # Non-token card must be skipped
            _dotgg_row(id="SFD-999", name="Not A Token", supertype="", type=["Unit"]),
        ],
    }

    merged_cards, merged_prices = catalog.merge_dotgg_tokens(rifthunt_cards, rifthunt_prices, dotgg)
    by_id = {c["id"]: c for c in merged_cards["cards"]}

    assert set(by_id) == {
        "sfd-t03", "ogn-271-298", "dotgg:RAD-T01b",
        "dotgg:SFD-T02", "dotgg:UNL-T01g", "dotgg:UNL-T04s",
    }

    sand = by_id["dotgg:SFD-T02"]
    assert sand["name"] == "Sand Soldier // Buff"
    assert sand["type"] == "Unit"
    assert sand["supertype"] == "Token"
    assert sand["might"] == 2
    assert sand["energy"] is None
    assert sand["set"] == "SFD"
    assert sand["setName"] == "Spiritforged"
    assert sand["num"] == 2
    assert sand["tags"] == ["Shurima"]
    assert sand["finishes"] == ["normal"]
    assert sand["tcgId"] == "678187"
    assert sand["imgUrl"] == "https://static.dotgg.gg/riftbound/cards/SFD-T02.webp"

    baron = by_id["dotgg:UNL-T01g"]
    assert baron["orientation"] == "landscape"
    assert baron["text"] == "(You can't start the game with a token battlefield.)\nUnits can move here."

    buff = by_id["dotgg:UNL-T04s"]
    assert buff["type"] == "Unit"
    assert buff["text"] == "[Reaction][>] Buff"

    assert merged_prices["prices"] == [
        {
            "riftboundId": "dotgg:SFD-T02",
            "finishes": {"normal": {"market": 0.36}},
            "updatedAt": merged_prices["prices"][0]["updatedAt"],
        }
    ]


def test_sand_soldier_token_searchable_and_image_cached(client, alice, monkeypatch):
    from app import main

    rifthunt_cards = {
        "sets": [{"id": "SFD", "name": "Spiritforged", "released": "2026-02-13"}],
        "cards": [],
    }
    dotgg = {
        "names": DOTGG_NAMES,
        "data": [
            _dotgg_row(
                id="SFD-T02", name="Sand Soldier // Buff", name_normal="Sand Soldier // Buff",
                type=["Unit"], might="2", tags=["Shurima"], marketIds="678187", price="0.360000",
                image="https://static.dotgg.gg/riftbound/cards/SFD-T02.webp",
            ),
        ],
    }
    merged_cards, merged_prices = catalog.merge_dotgg_tokens(rifthunt_cards, {"prices": []}, dotgg)
    with main.db() as conn:
        catalog.store(conn, merged_cards, merged_prices)

    headers, _ = alice
    res = client.get("/api/cards?q=sand+soldier", headers=headers)
    assert res.status_code == 200
    items = res.json()
    assert len(items) == 1
    assert items[0]["id"] == "dotgg:SFD-T02"
    assert items[0]["name"] == "Sand Soldier // Buff"
    assert items[0]["supertype"] == "Token"
    assert items[0]["might"] == 2
    assert items[0]["price"] == 0.36

    # Buff search in SFD also finds it
    buff_res = client.get("/api/cards?q=buff&set=SFD", headers=headers)
    assert [c["id"] for c in buff_res.json()] == ["dotgg:SFD-T02"]

    # static.dotgg.gg is allowed by card image cache
    webp = b"RIFF\x00\x00\x00\x00WEBPVP8 "
    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        card_images.httpx,
        "AsyncClient",
        lambda **kw: async_client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, content=webp, headers={"Content-Type": "image/webp"})),
            **kw,
        ),
    )
    img_res = client.get(items[0]["img_url"])
    assert img_res.status_code == 200
    assert img_res.headers["content-type"] == "image/webp"
    assert img_res.content == webp


def test_fetch_survives_dotgg_failure(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/bulk/cards":
            return httpx.Response(200, json={"sets": [], "cards": [{"id": "sfd-t03", "name": "Gold"}]})
        if request.url.path == "/bulk/prices":
            return httpx.Response(200, json={"prices": []})
        return httpx.Response(503)

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        catalog.httpx,
        "AsyncClient",
        lambda **kw: async_client(transport=httpx.MockTransport(handler), **kw),
    )
    cards, prices = asyncio.run(catalog.fetch())
    assert [c["id"] for c in cards["cards"]] == ["sfd-t03"]
    assert prices == {"prices": []}


def test_fetch_skips_unindexed_dotgg_array_response(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/bulk/cards":
            return httpx.Response(200, json={"sets": [], "cards": [{"id": "sfd-t03", "name": "Gold"}]})
        if request.url.path == "/bulk/prices":
            return httpx.Response(200, json={"prices": [{"riftboundId": "sfd-t03", "finishes": {"normal": {"market": 0.1}}}]})
        return httpx.Response(200, json=[{"id": "SFD-T02", "name": "Sand Soldier // Buff"}])

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        catalog.httpx,
        "AsyncClient",
        lambda **kw: async_client(transport=httpx.MockTransport(handler), **kw),
    )
    cards, prices = asyncio.run(catalog.fetch())
    assert [c["id"] for c in cards["cards"]] == ["sfd-t03"]
    assert prices["prices"][0]["riftboundId"] == "sfd-t03"


def test_dotgg_vault_promo_infers_foil_finish_and_records_foil_copy(client, alice):
    from app import main

    rifthunt_cards = {
        "sets": [{"id": "UNL", "name": "Unleashed", "released": "2026-05-08"}],
        "cards": [],
    }
    dotgg = {
        "names": DOTGG_NAMES,
        "data": [
            _dotgg_row(
                id="UNL-T02-P", name="Bird // Brush (Vault Promo)", name_normal="Bird // Brush",
                type=["Unit"], might="1", set_name="Unleashed", promo="1",
                marketIds="702608", price=None, foilPrice="1.770000", hasNormal="0", hasFoil="0",
                image="https://static.dotgg.gg/riftbound/cards/UNL-T02-P.webp",
            ),
        ],
    }
    merged_cards, merged_prices = catalog.merge_dotgg_tokens(rifthunt_cards, {"prices": []}, dotgg)
    with main.db() as conn:
        catalog.store(conn, merged_cards, merged_prices)

    headers, _ = alice
    detail = client.get("/api/cards/dotgg:UNL-T02-P", headers=headers).json()
    assert detail["finishes"] == ["foil"]
    assert detail["price_foil"] == 1.77

    adjusted = client.post("/api/cards/dotgg:UNL-T02-P/adjust", json={"delta": 1}, headers=headers)
    assert adjusted.status_code == 200
    assert adjusted.json()["owned"] == 1

    with main.db() as conn:
        copy = conn.execute("SELECT finish, qty FROM copies WHERE card_id = ?", ("dotgg:UNL-T02-P",)).fetchone()
    assert dict(copy) == {"finish": "foil", "qty": 1}


def test_rifthunt_token_replaces_dotgg_row_without_splitting_copies(client, alice):
    from app import main

    headers, _ = alice
    dotgg = {"names": DOTGG_NAMES, "data": [
        _dotgg_row(id="SFD-T02", name="Sand Soldier // Buff", price="0.36"),
        _dotgg_row(id="RAD-T01b", name="Bird // Buff", set_name="Radiance"),
    ]}
    old, new, kept = "dotgg:SFD-T02", "sfd-t02", "dotgg:RAD-T01b"

    def sync(rifthunt):
        with main.db() as conn:
            catalog.store(conn, *catalog.merge_dotgg_tokens({"sets": [], "cards": rifthunt}, {"prices": []}, dotgg))

    def add(card_id):
        assert client.post(f"/api/cards/{card_id}/adjust", json={"delta": 1}, headers=headers).status_code == 200

    sync([])
    add(old)
    add(old)
    add(kept)
    deck = client.post("/api/decks", json={"name": "Sand"}, headers=headers).json()["id"]
    with main.db() as conn:
        conn.execute("INSERT INTO deck_cards VALUES (?, ?, 'side', 2)", (deck, old))
        # Older servers could hold both rows, with copies and deck entries on each.
        catalog.store(conn, {"cards": [{"id": "sfd-t02", "name": "Sand Soldier", "supertype": "Token",
                                        "finishes": ["normal"]}, {"id": old, "name": "Sand Soldier // Buff",
                                        "supertype": "Token", "finishes": ["normal"]}]}, None)
        conn.execute("INSERT INTO deck_cards VALUES (?, ?, 'side', 1)", (deck, new))
    add(new)

    sync([{"id": new, "riftboundId": new, "name": "Sand Soldier", "supertype": "Token", "finishes": ["normal"]}])

    with main.db() as conn:
        assert not conn.execute("SELECT 1 FROM cards WHERE id = ?", (old,)).fetchone()
        # RiftHunt has no quote yet, so DotGG's carries over.
        assert [tuple(r) for r in conn.execute("SELECT card_id, market FROM prices WHERE card_id IN (?, ?)",
                                               (old, new))] == [(new, 0.36)]
        assert [tuple(r) for r in conn.execute("SELECT card_id, qty FROM copies ORDER BY card_id")] == [(kept, 1), (new, 3)]
        assert [tuple(r) for r in conn.execute("SELECT card_id, qty FROM deck_cards")] == [(new, 3)]


def test_token_battlefield_rejected_in_riftbound_deck_check():
    legend = {"id": "ogn-001", "clean_name": "Jinx, Loose Cannon", "type": "Legend", "supertype": "Champion",
              "domains": ["Fury", "Chaos"], "tags": ["Jinx"]}
    champion = {"id": "ogn-002", "clean_name": "Jinx, Rebel", "type": "Unit", "supertype": "Champion",
                "domains": ["Fury"], "tags": ["Jinx"]}
    unit = lambda i: {"id": f"ogn-{i:03d}", "clean_name": f"Unit {i}", "type": "Unit", "supertype": None,
                      "domains": ["Fury"], "tags": []}
    rune = {"id": "ogn-003", "clean_name": "Fury Rune", "type": "Rune", "supertype": "Basic",
            "domains": ["Fury"], "tags": []}
    bf = lambda id_, name, supertype=None: {
        "id": id_, "clean_name": name, "type": "Battlefield", "supertype": supertype,
        "domains": ["Colorless"], "tags": [],
    }

    base_rows = (
        [(unit(i), "main", 3) for i in range(10, 23)]
        + [(rune, "rune", 12)]
    )
    legal = rules_riftbound.check(
        legend, champion,
        base_rows + [
            (bf("ogn-040", "Field A"), "battlefield", 1),
            (bf("ogn-041", "Field B"), "battlefield", 1),
            (bf("ogn-042", "Field C"), "battlefield", 1),
        ],
    )
    assert legal == []

    problems = rules_riftbound.check(
        legend, champion,
        base_rows + [
            (bf("ogn-040", "Field A"), "battlefield", 1),
            (bf("ogn-041", "Field B"), "battlefield", 1),
            (bf("dotgg:UNL-T01g", "Baron Pit // Gold", supertype="Token"), "battlefield", 1),
        ],
    )
    assert any(p["card_id"] == "dotgg:UNL-T01g" and "token" in p["message"].lower() for p in problems)
