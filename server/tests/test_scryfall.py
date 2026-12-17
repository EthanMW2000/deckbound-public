import json

import httpx

from app import scryfall


def mock_upstream(monkeypatch, handler):
    from app import card_images
    async_client = httpx.AsyncClient
    monkeypatch.setattr(card_images.httpx, "AsyncClient",
                        lambda **kwargs: async_client(transport=httpx.MockTransport(handler), **kwargs))


def mtg(id, name, type_line, **kw):
    card = {"id": id, "oracle_id": id + "-oracle", "name": name, "type_line": type_line, "rarity": "common",
            "games": ["paper"], "set": "lci", "set_name": "The Lost Caverns of Ixalan", "released_at": "2023-11-17",
            "collector_number": "123", "cmc": 2.0, "mana_cost": "{1}{G}", "colors": ["G"], "color_identity": ["G"],
            "keywords": [], "finishes": ["nonfoil", "foil"], "layout": "normal", "tcgplayer_id": 555,
            "image_uris": {"normal": f"https://cards.scryfall.io/normal/front/a/b/{id}.jpg?1699"},
            "prices": {"usd": "0.25", "usd_foil": "1.50", "usd_etched": None},
            "purchase_uris": {"tcgplayer": "https://tcgplayer.example/x"},
            "scryfall_uri": f"https://scryfall.com/card/lci/123/{id}"}
    card.update(kw)
    return card


CARDS = [
    mtg("cavorting", "Cavorting Tavern-Keeper", "Creature — Human Citizen", power="2", toughness="2",
        oracle_text="When this creature enters, create a Food token."),
    mtg("commander-legend", "Atraxa, Praetors' Voice", "Legendary Creature — Phyrexian Angel Horror",
        rarity="mythic", color_identity=["G", "W", "U", "B"], colors=["G", "W", "U", "B"],
        cmc=4.0, power="4", toughness="4", keywords=["Flying", "Vigilance", "Deathtouch", "Lifelink"],
        oracle_text="Flying, vigilance, deathtouch, lifelink"),
    {**mtg("dfc", "Bridgeworks Battle // Tanglespan Bridgeworks", "Sorcery // Land"),
     "mana_cost": "", "oracle_text": "",
     "card_faces": [
         {"name": "Bridgeworks Battle", "mana_cost": "{3}{G}{G}", "type_line": "Sorcery",
          "oracle_text": "Target creature you control gets +2/+2 until end of turn.",
          "image_uris": {"normal": "https://cards.scryfall.io/normal/front/c/d/dfc.jpg?1"}},
         {"name": "Tanglespan Bridgeworks", "type_line": "Land", "oracle_text": "{T}: Add {G}."},
     ]},
    mtg("digital-only", "Digital Only Card", "Creature — Illusion", games=["arena"], digital=True),
    mtg("oversized-card", "Oversized Commander", "Legendary Creature — Giant", oversized=True),
    mtg("art-series", "Art Series Card", "Card // Card", layout="art_series", set_type="memorabilia"),
    mtg("odd-collector", "Odd Number Card", "Instant", collector_number="123a", cmc=1.5,
        prices={"usd": None, "usd_foil": None, "usd_etched": None}, finishes=["nonfoil"]),
]


def store(client):
    from app.main import db
    with db() as conn:
        return scryfall.store(conn, CARDS)


def test_store_filters_scope_and_maps_fields(client, alice):
    headers, _ = alice
    assert store(client) == 4  # digital-only, oversized and art-series are skipped
    cards = {c["id"]: c for c in client.get("/api/cards?game=magic&limit=200", headers=headers).json()}
    assert set(cards) == {"cavorting", "commander-legend", "dfc", "odd-collector"}

    keeper = cards["cavorting"]
    assert keeper["game"] == "magic"
    assert keeper["type"] == "Creature" and keeper["supertype"] is None
    assert keeper["rarity"] == "Common" and keeper["domains"] == ["Green"]
    assert keeper["energy"] == 2 and keeper["num"] == 123
    assert keeper["finishes"] == ["normal", "foil"]
    assert keeper["img_url"].startswith("http://testserver/api/card-images/cavorting?v=")
    assert keeper["price"] == 0.25 and keeper["price_foil"] == 1.5
    assert keeper["extra"]["mana_cost"] == "{1}{G}" and keeper["extra"]["power"] == "2"
    assert keeper["extra"]["collector_number"] == "123" and keeper["extra"]["color_identity"] == ["G"]

    atraxa = cards["commander-legend"]
    assert atraxa["supertype"] == "Legendary" and atraxa["rarity"] == "Mythic"
    assert atraxa["domains"] == ["Green", "White", "Blue", "Black"]
    assert atraxa["tags"] == ["Flying", "Vigilance", "Deathtouch", "Lifelink"]

    dfc = cards["dfc"]
    assert dfc["type"] == "Sorcery"
    assert dfc["text"] == "Target creature you control gets +2/+2 until end of turn.\n//\n{T}: Add {G}."
    assert dfc["extra"]["mana_cost"] == "{3}{G}{G}"

    odd = cards["odd-collector"]
    assert odd["num"] == 123 and odd["energy"] is None and odd["price"] is None

    sets = client.get("/api/sets?game=magic", headers=headers).json()
    assert sets == [{"code": "lci", "name": "The Lost Caverns of Ixalan", "released": "2023-11-17"}]
    assert client.get("/api/sets", headers=headers).json()[0]["code"] == "OGN"


def test_store_updates_on_resync_and_preserves_copies(client, alice):
    headers, _ = alice
    store(client)
    assert client.post("/api/copies", headers=headers, json={"card_id": "cavorting", "qty": 4}).status_code == 201
    updated = [{**c, "prices": {"usd": "0.40", "usd_foil": "2.00", "usd_etched": None}} if c["id"] == "cavorting" else c
               for c in CARDS]
    from app.main import db
    with db() as conn:
        assert scryfall.store(conn, updated) == 4
    card = client.get("/api/cards/cavorting", headers=headers).json()
    assert card["price"] == 0.4 and card["owned"] == 4


def test_catalog_endpoints_cover_both_games(client, alice, monkeypatch):
    from app import main
    headers, _ = alice
    store(client)

    status = client.get("/api/catalog/status", headers=headers).json()
    assert status["games"]["magic"]["cards"] == 4 and status["games"]["magic"]["synced_at"]
    assert status["games"]["riftbound"]["cards"] > 0

    async def magic():
        return 4

    async def failing():
        raise RuntimeError("boom")

    monkeypatch.setitem(main.SYNCS, "magic", (magic, "magic_synced"))
    out = client.post("/api/catalog/sync", headers=headers).json()
    assert out["cards"]["magic"] == 4
    monkeypatch.setitem(main.SYNCS, "riftbound", (failing, "catalog_synced"))
    out = client.post("/api/catalog/sync", headers=headers).json()
    assert out["cards"]["magic"] == 4 and out["errors"]["riftbound"] == "sync failed"


def test_etched_only_printing_finish_and_value(client, alice):
    headers, _ = alice
    etched = mtg("etched-card", "Etched Rare", "Creature — Vampire", rarity="rare",
                 finishes=["etched"], prices={"usd": None, "usd_foil": None, "usd_etched": "12.00"})
    from app.main import db
    with db() as conn:
        scryfall.store(conn, [etched])
    copy = client.post("/api/copies", headers=headers, json={"card_id": "etched-card", "qty": 1}).json()
    assert copy["finish"] == "etched"
    assert copy["card"]["price_etched"] == 12.0
    summary = client.get("/api/collection/summary?game=magic", headers=headers).json()
    assert next(s["value"] for s in summary if s["owner_id"] is None) == 12.0
    deck = client.post("/api/decks", headers=headers, json={
        "name": "Etched deck", "game": "magic",
        "cards": [{"card_id": "etched-card", "zone": "main", "qty": 1}]}).json()
    assert deck["value"] == 12.0


def test_iter_file_streams_gzipped_jsonl(tmp_path):
    import gzip
    path = tmp_path / "bulk.jsonl.gz"
    with gzip.open(path, "wt", encoding="utf-8") as f:
        f.write(json.dumps({"id": "a"}) + "\n\n" + json.dumps({"id": "b"}) + "\n")
    assert [c["id"] for c in scryfall.iter_file(path)] == ["a", "b"]


def test_scryfall_image_host_accepted(client, alice, monkeypatch):
    store(client)
    calls = []

    def upstream(request):
        calls.append(str(request.url))
        return httpx.Response(200, content=b"\xff\xd8\xffmockjpg", headers={"Content-Type": "image/jpeg"})

    mock_upstream(monkeypatch, upstream)
    response = client.get("/api/card-images/cavorting")
    assert response.status_code == 200
    assert response.content == b"\xff\xd8\xffmockjpg"
    assert response.headers["content-type"] == "image/jpeg"
    assert calls == ["https://cards.scryfall.io/normal/front/a/b/cavorting.jpg?1699"]
