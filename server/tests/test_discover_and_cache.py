import json
import time

from app import main


def _seed_magic_cards():
    with main.db() as conn:
        rows = [
            (
                "mtg-sol-1", "magic", "mtg-sol-1", "oracle-sol-ring",
                "Sol Ring", "Sol Ring", "Artifact", None, "Uncommon",
                "[]", 1, None, None, "{T}: Add {C}{C}.", "cmm", "Commander Masters", 1,
                "[]", "https://cards.scryfall.io/normal/front/a/a/sol1.jpg", "", '["nonfoil"]', "portrait", "", "{}", "solring",
            ),
            (
                "mtg-sol-2", "magic", "mtg-sol-2", "oracle-sol-ring",
                "Sol Ring", "Sol Ring", "Artifact", None, "Uncommon",
                "[]", 1, None, None, "{T}: Add {C}{C}.", "cmd", "Commander", 2,
                "[]", "https://cards.scryfall.io/normal/front/b/b/sol2.jpg", "", '["nonfoil"]', "portrait", "", "{}", "solring",
            ),
            (
                "mtg-atraxa", "magic", "mtg-atraxa", "oracle-atraxa",
                "Atraxa, Praetors' Voice", "Atraxa, Praetors' Voice", "Legendary Creature — Phyrexian Angel Horror", "Legendary", "Mythic",
                '["W","U","B","G"]', 4, 4, None, "Flying, vigilance, deathtouch, lifelink. Proliferate at end step.", "c16", "Commander 2016", 28,
                "[]", "https://cards.scryfall.io/normal/front/c/c/atraxa.jpg", "", '["foil"]', "portrait", "", "{}", "atraxapraetorsvoice",
            ),
        ]
        conn.executemany(
            "INSERT OR REPLACE INTO cards VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
        conn.commit()


def test_fts5_magic_search_and_warm_scopes(client, alice, monkeypatch):
    h, _ = alice
    _seed_magic_cards()

    # Multi-word FTS5 prefix search matches name and rules text
    r = client.get("/api/cards", params={"game": "magic", "q": "atraxa prolif"}, headers=h)
    assert r.status_code == 200
    assert [c["id"] for c in r.json()] == ["mtg-atraxa"]

    # Symbol search falls back cleanly to LIKE
    r = client.get("/api/cards", params={"game": "magic", "q": "{C}{C}"}, headers=h)
    assert r.status_code == 200
    assert {c["id"] for c in r.json()} == {"mtg-sol-1", "mtg-sol-2"}

    # Warm image scopes: owned vs unique vs all
    monkeypatch.setenv("WARM_MAGIC_IMAGES", "owned")
    owned_urls = main._warm_image_sources()
    assert not any("cards.scryfall.io" in u for u in owned_urls)

    monkeypatch.setenv("WARM_MAGIC_IMAGES", "unique")
    unique_urls = [u for u in main._warm_image_sources() if "cards.scryfall.io" in u]
    assert len(unique_urls) == 2  # 1 per oracle_id (Sol Ring + Atraxa)

    monkeypatch.setenv("WARM_MAGIC_IMAGES", "all")
    all_urls = [u for u in main._warm_image_sources() if "cards.scryfall.io" in u]
    assert len(all_urls) == 3


def test_riftbound_precon_discover_preview_and_import(client, alice):
    h, _ = alice
    r = client.get("/api/discover/precons", params={"game": "riftbound"}, headers=h)
    assert r.status_code == 200
    data = r.json()
    assert data["total"] >= 1
    jinx = next(i for i in data["items"] if i["id"] == "rb:origins-jinx")

    detail = client.get(f"/api/discover/precons/{jinx['id']}", headers=h)
    assert detail.status_code == 200
    body = detail.json()
    assert body["legend"]["id"] == "ogn-001"
    assert len(body["cards"]) > 0

    imported = client.post(f"/api/discover/precons/{jinx['id']}/import", json={"status": "idea"}, headers=h)
    assert imported.status_code == 201
    deck = imported.json()
    assert deck["game"] == "riftbound"
    assert deck["legend"]["id"] == "ogn-001"
    assert sum(c["qty"] for c in deck["cards"]) > 0


def test_magic_precon_cached_import_and_community_clone(client, alice, bob):
    eh, _ = alice
    mh, _ = bob
    _seed_magic_cards()

    # Seed MTGJSON precon cache entries (zero live network requests)
    with main.db() as conn:
        now = int(time.time())
        conn.execute(
            "INSERT OR REPLACE INTO precons_cache VALUES (?, ?, ?)",
            (
                "magic:decklist",
                now,
                json.dumps([
                    {
                        "id": "mtg:BreedLethality_C16",
                        "game": "magic",
                        "format": "commander",
                        "name": "Breed Lethality",
                        "code": "C16",
                        "type": "Commander Deck",
                        "release_date": "2016-11-11",
                        "source": "Wizards of the Coast (MTGJSON)",
                    }
                ]),
            ),
        )
        conn.execute(
            "INSERT OR REPLACE INTO precons_cache VALUES (?, ?, ?)",
            (
                "magic:deck:BreedLethality_C16",
                now,
                json.dumps({
                    "id": "mtg:BreedLethality_C16",
                    "game": "magic",
                    "format": "commander",
                    "name": "Breed Lethality",
                    "code": "C16",
                    "type": "Commander Deck",
                    "release_date": "2016-11-11",
                    "source": "Wizards of the Coast (MTGJSON)",
                    "commander": [{"scryfall_id": "mtg-atraxa", "name": "Atraxa, Praetors' Voice", "qty": 1}],
                    "main": [{"scryfall_id": "mtg-sol-1", "name": "Sol Ring", "qty": 1}],
                    "side": [],
                }),
            ),
        )
        conn.commit()

    r = client.get("/api/discover/precons", params={"game": "magic", "q": "lethality"}, headers=eh)
    assert r.status_code == 200
    assert r.json()["items"][0]["id"] == "mtg:BreedLethality_C16"

    imported = client.post("/api/discover/precons/mtg:BreedLethality_C16/import", json={}, headers=eh)
    assert imported.status_code == 201
    deck = imported.json()
    assert deck["game"] == "magic"
    assert deck["format"] == "commander"
    assert sum(c["qty"] for c in deck["cards"]) == 2

    # Community discovery lists Alice's imported deck and Bob can clone it
    comm = client.get("/api/discover/community", params={"game": "magic"}, headers=mh)
    assert comm.status_code == 200
    found = next(d for d in comm.json() if d["id"] == deck["id"])
    assert found["card_count"] == 2

    cloned = client.post(f"/api/discover/community/{deck['id']}/clone", headers=mh)
    assert cloned.status_code == 201
    assert sum(c["qty"] for c in cloned.json()["cards"]) == 2
    assert cloned.json()["id"] != deck["id"]


def test_fts5_upgrade_on_preexisting_populated_db_and_restart(tmp_path, monkeypatch):
    import sqlite3
    db_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_file)
    conn.executescript(main.SCHEMA)
    # Pre-PR cards including one with empty search_name and one punctuation-only name
    conn.executemany(
        "INSERT INTO cards VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                "mtg-bolt", "magic", "mtg-bolt", "oracle-bolt",
                "Lightning Bolt", "Lightning Bolt", "Instant", None, "Common",
                '["R"]', 1, None, None, "Lightning Bolt deals 3 damage to any target.", "lea", "Alpha", 161,
                "[]", "", "", '["nonfoil"]', "portrait", "", "{}", "",
            ),
            (
                "mtg-sym", "magic", "mtg-sym", "oracle-sym",
                "_____", "_____", "Creature", None, "Uncommon",
                '["U"]', 2, 1, None, "Shapechanger.", "unh", "Unhinged", 23,
                "[]", "", "", '["nonfoil"]', "portrait", "", "{}", "",
            ),
        ],
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(main, "DB_PATH", str(db_file))
    # First boot migrates and populates FTS5; second boot must also succeed cleanly
    main.init_db()
    main.init_db()

    with main.db() as c:
        c.execute("INSERT INTO cards_fts(cards_fts) VALUES('integrity-check')")
        hits = c.execute(
            "SELECT c.id FROM cards c WHERE c.rowid IN (SELECT rowid FROM cards_fts WHERE cards_fts MATCH ?)",
            ('"lightning"* "bolt"*',),
        ).fetchall()
        assert [r["id"] for r in hits] == ["mtg-bolt"]

