"""Manufacturer precon decks (MTGJSON for Magic + official Riftbound Champion/Starter decks).

Magic precon index is fetched once per day from MTGJSON's 67 KB DeckList.json.gz and cached in SQLite;
individual Magic precon decklists are fetched on demand and cached in SQLite so we never bulk-scrape.
"""
from __future__ import annotations

import gzip
import json
import logging
import os
import re
import sqlite3
import time
from typing import Any

import httpx
from fastapi import HTTPException

log = logging.getLogger("deckbound-api.precons")
MTGJSON_BASE = os.environ.get("MTGJSON_URL", "https://mtgjson.com/api/v5").rstrip("/")
INDEX_TTL = 24 * 3600
DECK_TTL = 7 * 24 * 3600
USER_AGENT = "deckbound-api/1.0 (personal collection app)"

# Official Riftbound starter / Champion precons (resolved against the local Riftbound catalog by card name).
RIFTBOUND_PRECONS: list[dict[str, Any]] = [
    {
        "id": "rb:origins-jinx",
        "game": "riftbound",
        "format": "standard",
        "name": "Jinx — Origins Champion Deck",
        "code": "OGN",
        "type": "Champion Deck",
        "release_date": "2025-10-31",
        "source": "Riot Games / UVS (Official Precon)",
        "legend_name": "Jinx",
        "legend_card": "Loose Cannon",
        "champion_card": "Jinx, Demolitionist",
        "domains": ["Fury", "Chaos"],
        "description": "Fast Fury/Chaos aggro starter built around Jinx's discard-and-burn pressure.",
        "runes": [("Fury Rune", 6), ("Chaos Rune", 6)],
        "battlefields": ["Reaver's Row", "Targon's Peak", "Zaun Warrens"],
        "main": [
            ("Rhasa the Sunderer", 1),
            ("Traveling Merchant", 3),
            ("Scrapheap", 3),
            ("Fading Memories", 2),
            ("Undercover Agent", 2),
            ("Gust", 3),
            ("Fight or Flight", 3),
            ("Blazing Scorcher", 2),
            ("Cemetery Attendant", 2),
            ("Vi, Destructive", 1),
            ("Void Seeker", 2),
            ("Raging Soul", 3),
            ("Magma Wurm", 1),
            ("Get Excited!", 2),
            ("Flame Chompers", 3),
            ("Chemtech Enforcer", 3),
            ("Brazen Buccaneer", 3),
        ],
    },
    {
        "id": "rb:origins-viktor",
        "game": "riftbound",
        "format": "standard",
        "name": "Viktor — Origins Champion Deck",
        "code": "OGN",
        "type": "Champion Deck",
        "release_date": "2025-10-31",
        "source": "Riot Games / UVS (Official Precon)",
        "legend_name": "Viktor",
        "legend_card": "Herald of the Arcane",
        "champion_card": "Viktor, Innovator",
        "domains": ["Mind", "Order"],
        "description": "Mind/Order token-and-gear midrange starter flooding battlefields with Recruit units.",
        "runes": [("Mind Rune", 6), ("Order Rune", 6)],
        "battlefields": ["Altar to Unity", "The Grand Plaza", "Trifarian War Camp"],
        "main": [
            ("Wraith of Echoes", 1),
            ("Grand Strategem", 1),
            ("Noxian Drummer", 3),
            ("Soaring Scout", 3),
            ("Hidden Blade", 2),
            ("Cull the Weak", 3),
            ("Cruel Patron", 3),
            ("Back to Back", 2),
            ("Consult the Past", 2),
            ("Heimerdinger, Inventor", 1),
            ("Ravenbloom Student", 3),
            ("Mushroom Pouch", 2),
            ("Stupefy", 2),
            ("Sprite Call", 2),
            ("Smoke Screen", 2),
            ("Orb of Regret", 2),
            ("Eager Apprentice", 3),
            ("Watchful Sentry", 2),
        ],
    },
    {
        "id": "rb:origins-lee-sin",
        "game": "riftbound",
        "format": "standard",
        "name": "Lee Sin — Origins Champion Deck",
        "code": "OGN",
        "type": "Champion Deck",
        "release_date": "2025-10-31",
        "source": "Riot Games / UVS (Official Precon)",
        "legend_name": "Lee Sin",
        "legend_card": "Blind Monk",
        "champion_card": "Lee Sin, Centered",
        "domains": ["Body", "Calm"],
        "description": "Body/Calm combat-trick starter focused on buffing units and winning Showdowns.",
        "runes": [("Body Rune", 6), ("Calm Rune", 6)],
        "battlefields": ["Grove of the God-Willow", "Monastery of Hirana", "Targon's Peak"],
        "main": [
            ("Pit Rookie", 3),
            ("Stalwart Poro", 3),
            ("First Mate", 3),
            ("Pakaa Cub", 2),
            ("Wielder of Water", 3),
            ("Wildclaw Shaman", 3),
            ("Wizened Elder", 3),
            ("Bilgewater Bully", 2),
            ("Udyr, Wildman", 1),
            ("Stormclaw Ursine", 2),
            ("Mountain Drake", 2),
            ("Charm", 2),
            ("Challenge", 3),
            ("Discipline", 3),
            ("Stand United", 2),
            ("Mask of Foresight", 1),
            ("Mistfall", 1),
        ],
    },
    {
        "id": "rb:proving-grounds-lux",
        "game": "riftbound",
        "format": "standard",
        "name": "Lux — Proving Grounds Starter",
        "code": "OGS",
        "type": "Starter Deck",
        "release_date": "2025-10-31",
        "source": "Riot Games / UVS (Official Precon)",
        "legend_name": "Lux",
        "legend_card": "Lady of Luminosity",
        "champion_card": "Lux, Illuminated",
        "domains": ["Mind", "Order"],
        "description": "Spell-focused Mind/Order starter rewarding high-cost spells and board control.",
        "runes": [("Mind Rune", 6), ("Order Rune", 6)],
        "battlefields": ["Startipped Peak"],
        "main": [
            ("Stupefy", 3),
            ("Daring Poro", 3),
            ("Ravenbloom Student", 3),
            ("Back to Back", 3),
            ("Eager Apprentice", 2),
            ("Lecturing Yordle", 3),
            ("Lux, Crownguard", 2),
            ("Vanguard Sergeant", 3),
            ("Falling Comet", 3),
            ("Blast of Power", 3),
            ("Lux, Illuminated", 1),
            ("Singularity", 3),
            ("Vanguard Attendant", 3),
            ("Mega-Mech", 2),
            ("Final Spark", 2),
        ],
    },
    {
        "id": "rb:proving-grounds-garen",
        "game": "riftbound",
        "format": "standard",
        "name": "Garen — Proving Grounds Starter",
        "code": "OGS",
        "type": "Starter Deck",
        "release_date": "2025-10-31",
        "source": "Riot Games / UVS (Official Precon)",
        "legend_name": "Garen",
        "legend_card": "Might of Demacia",
        "champion_card": "Garen, Commander",
        "domains": ["Body", "Order"],
        "description": "Straightforward Body/Order battlefield-holding starter ideal for learning Riftbound.",
        "runes": [("Body Rune", 6), ("Order Rune", 6)],
        "battlefields": ["Trifarian War Camp"],
        "main": [
            ("Confront", 3),
            ("Daring Poro", 3),
            ("Back to Back", 3),
            ("Crackshot Corsair", 3),
            ("Faithful Manufactor", 3),
            ("First Mate", 3),
            ("Noxian Drummer", 3),
            ("Vanguard Sergeant", 3),
            ("Decisive Strike", 2),
            ("Dune Drake", 2),
            ("Petty Officer", 2),
            ("Garen, Commander", 1),
            ("Garen, Rugged", 2),
            ("Recruit the Vanguard", 3),
            ("Vanguard Attendant", 3),
        ],
    },
    {
        "id": "rb:proving-grounds-annie",
        "game": "riftbound",
        "format": "standard",
        "name": "Annie — Proving Grounds Starter",
        "code": "OGS",
        "type": "Starter Deck",
        "release_date": "2025-10-31",
        "source": "Riot Games / UVS (Official Precon)",
        "legend_name": "Annie",
        "legend_card": "Dark Child",
        "champion_card": "Annie, Fiery",
        "domains": ["Fury", "Chaos"],
        "description": "Direct-damage Fury/Chaos starter with reactive spells and aggressive units.",
        "runes": [("Fury Rune", 6), ("Chaos Rune", 6)],
        "battlefields": ["Void Gate"],
        "main": [
            ("Gust", 3),
            ("Flash", 2),
            ("Incinerate", 3),
            ("Morbid Return", 3),
            ("Mystic Poro", 3),
            ("Pouty Poro", 2),
            ("Traveling Merchant", 3),
            ("Sneaky Deckhand", 3),
            ("Annie, Stubborn", 2),
            ("Disintegrate", 3),
            ("Annie, Fiery", 1),
            ("Maddened Marauder", 3),
            ("Firestorm", 3),
            ("Sai Scout", 3),
            ("Tibbers", 2),
        ],
    },
    {
        "id": "rb:proving-grounds-master-yi",
        "game": "riftbound",
        "format": "standard",
        "name": "Master Yi — Proving Grounds Starter",
        "code": "OGS",
        "type": "Starter Deck",
        "release_date": "2025-10-31",
        "source": "Riot Games / UVS (Official Precon)",
        "legend_name": "Master Yi",
        "legend_card": "Wuju Bladesman",
        "champion_card": "Master Yi, Honed",
        "domains": ["Body", "Calm"],
        "description": "Duelist Body/Calm starter built around solo-unit Showdown bonuses.",
        "runes": [("Calm Rune", 6), ("Body Rune", 6)],
        "battlefields": ["Fortified Position"],
        "main": [
            ("En Garde", 3),
            ("Cannon Barrage", 3),
            ("Confront", 2),
            ("Meditation", 3),
            ("Mobilize", 3),
            ("Stalwart Poro", 3),
            ("Wielder of Water", 3),
            ("Highlander", 2),
            ("Master Yi, Meditative", 2),
            ("Playful Phantom", 3),
            ("Gentlemen's Duel", 3),
            ("Zephyr Sage", 3),
            ("Master Yi, Honed", 1),
            ("Stormclaw Ursine", 3),
            ("Mountain Drake", 2),
        ],
    },
]


def _cache_get(conn: sqlite3.Connection, key: str, ttl: int) -> Any | None:
    row = conn.execute("SELECT fetched_at, data FROM precons_cache WHERE key = ?", (key,)).fetchone()
    if not row:
        return None
    if row["fetched_at"] < time.time() - ttl:
        return None
    return json.loads(row["data"])


def _cache_get_stale(conn: sqlite3.Connection, key: str) -> Any | None:
    row = conn.execute("SELECT data FROM precons_cache WHERE key = ?", (key,)).fetchone()
    return json.loads(row["data"]) if row else None


def _cache_set(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO precons_cache VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET fetched_at = excluded.fetched_at, data = excluded.data",
        (key, int(time.time()), json.dumps(value)),
    )


def _mtg_format(deck_type: str) -> str:
    return "commander" if "commander" in (deck_type or "").lower() else "constructed"


async def fetch_magic_index(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    cached = _cache_get(conn, "magic:decklist", INDEX_TTL)
    if cached is not None:
        return cached
    if not MTGJSON_BASE:
        return _cache_get_stale(conn, "magic:decklist") or []
    try:
        async with httpx.AsyncClient(timeout=20, headers={"User-Agent": USER_AGENT}) as client:
            r = await client.get(f"{MTGJSON_BASE}/DeckList.json.gz")
            r.raise_for_status()
            payload = json.loads(gzip.decompress(r.content).decode("utf-8"))
        raw = payload.get("data") or []
        items = [
            {
                "id": f"mtg:{d['fileName']}",
                "game": "magic",
                "format": _mtg_format(d.get("type") or ""),
                "name": d["name"],
                "code": d.get("code") or "",
                "type": d.get("type") or "Precon",
                "release_date": d.get("releaseDate") or "",
                "source": "Wizards of the Coast (MTGJSON)",
            }
            for d in raw
            if d.get("fileName") and d.get("name")
        ]
        items.sort(key=lambda x: (x["release_date"], x["name"]), reverse=True)
        _cache_set(conn, "magic:decklist", items)
        conn.commit()
        return items
    except (httpx.HTTPError, ValueError, OSError) as exc:
        log.warning("MTGJSON DeckList fetch failed: %s", exc)
        return _cache_get_stale(conn, "magic:decklist") or []


async def fetch_magic_deck(conn: sqlite3.Connection, file_name: str) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", file_name):
        raise HTTPException(422, "Invalid precon identifier.")
    cache_key = f"magic:deck:{file_name}"
    cached = _cache_get(conn, cache_key, DECK_TTL)
    if cached is not None:
        return cached
    if not MTGJSON_BASE:
        stale = _cache_get_stale(conn, cache_key)
        if stale is not None:
            return stale
        raise HTTPException(503, "MTGJSON precon source is disabled.")
    try:
        async with httpx.AsyncClient(timeout=25, headers={"User-Agent": USER_AGENT}) as client:
            r = await client.get(f"{MTGJSON_BASE}/decks/{file_name}.json")
            if r.status_code == 404:
                raise HTTPException(404, "Precon deck not found.")
            r.raise_for_status()
            data = r.json().get("data") or {}
    except HTTPException:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        stale = _cache_get_stale(conn, cache_key)
        if stale is not None:
            return stale
        log.warning("MTGJSON deck %s fetch failed: %s", file_name, exc)
        raise HTTPException(502, "Could not download precon deck from MTGJSON.") from exc

    def _compact(cards: list[dict] | None) -> list[dict]:
        merged: dict[tuple[str, str], int] = {}
        for c in cards or []:
            name = (c.get("name") or "").strip()
            if not name:
                continue
            sid = ((c.get("identifiers") or {}).get("scryfallId") or "").strip()
            key = (sid, name)
            merged[key] = merged.get(key, 0) + int(c.get("count") or 1)
        return [{"scryfall_id": sid, "name": name, "qty": qty} for (sid, name), qty in merged.items()]

    compact = {
        "id": f"mtg:{file_name}",
        "game": "magic",
        "format": _mtg_format(data.get("type") or ""),
        "name": data.get("name") or file_name,
        "code": data.get("code") or "",
        "type": data.get("type") or "Precon",
        "release_date": data.get("releaseDate") or "",
        "source": "Wizards of the Coast (MTGJSON)",
        "commander": _compact(data.get("commander")),
        "main": _compact(data.get("mainBoard")),
        "side": _compact(data.get("sideBoard")),
    }
    _cache_set(conn, cache_key, compact)
    conn.commit()
    return compact


def resolve_magic_precon(conn: sqlite3.Connection, raw: dict[str, Any]) -> dict[str, Any]:
    """Match MTGJSON entries to local SQLite Scryfall cards."""
    by_sid: dict[str, str] = {}
    by_name: dict[str, str] = {}

    all_entries = raw["commander"] + raw["main"] + raw["side"]
    sids = [e["scryfall_id"] for e in all_entries if e.get("scryfall_id")]
    for i in range(0, len(sids), 400):
        chunk = sids[i:i + 400]
        for r in conn.execute(
            f"SELECT id FROM cards WHERE game = 'magic' AND id IN ({','.join('?' * len(chunk))})",
            chunk,
        ):
            by_sid[r["id"]] = r["id"]

    names = list({e["name"] for e in all_entries if not by_sid.get(e.get("scryfall_id", ""))})
    for i in range(0, len(names), 400):
        chunk = names[i:i + 400]
        for r in conn.execute(
            f"SELECT id, clean_name, name FROM cards WHERE game = 'magic' AND (clean_name IN ({','.join('?' * len(chunk))}) OR name IN ({','.join('?' * len(chunk))}))",
            chunk + chunk,
        ):
            by_name.setdefault(r["clean_name"], r["id"])
            by_name.setdefault(r["name"], r["id"])

    lines: list[dict[str, Any]] = []
    unmatched: list[str] = []
    for zone, bucket in (("commander", raw["commander"]), ("main", raw["main"]), ("side", raw["side"])):
        for entry in bucket:
            cid = by_sid.get(entry.get("scryfall_id", "")) or by_name.get(entry["name"])
            if cid:
                lines.append({"card_id": cid, "qty": entry["qty"], "zone": zone})
            else:
                unmatched.append(entry["name"])

    return {
        "id": raw["id"],
        "game": "magic",
        "format": raw["format"],
        "name": raw["name"],
        "code": raw["code"],
        "type": raw["type"],
        "release_date": raw["release_date"],
        "source": raw["source"],
        "legend_id": None,
        "champion_id": None,
        "lines": lines,
        "unmatched": unmatched,
    }


def list_riftbound_precons(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    out = []
    for p in RIFTBOUND_PRECONS:
        row = conn.execute(
            "SELECT id, img_url FROM cards WHERE game = 'riftbound' AND type = 'Legend' "
            "AND lower(clean_name) LIKE ? ORDER BY num LIMIT 1",
            (f"%{p['legend_name'].lower()}%",),
        ).fetchone()
        out.append({
            "id": p["id"],
            "game": "riftbound",
            "format": p["format"],
            "name": p["name"],
            "code": p["code"],
            "type": p["type"],
            "release_date": p["release_date"],
            "source": p["source"],
            "domains": p["domains"],
            "description": p["description"],
            "legend_id": row["id"] if row else None,
            "img_url": row["img_url"] if row else None,
        })
    return out


def _find_rb_card(conn: sqlite3.Connection, clean_name: str, card_type: str | None = None) -> sqlite3.Row | None:
    sql = "SELECT id, name, clean_name, domains FROM cards WHERE game = 'riftbound' AND lower(clean_name) = ?"
    args: list[Any] = [clean_name.lower()]
    if card_type:
        sql += " AND type = ?"
        args.append(card_type)
    sql += " ORDER BY CASE WHEN variant = '' THEN 0 ELSE 1 END, num LIMIT 1"
    return conn.execute(sql, args).fetchone()


def resolve_riftbound_precon(conn: sqlite3.Connection, precon_id: str) -> dict[str, Any]:
    spec = next((p for p in RIFTBOUND_PRECONS if p["id"] == precon_id), None)
    if not spec:
        raise HTTPException(404, "Riftbound precon not found.")

    legend = (
        (_find_rb_card(conn, spec["legend_card"], "Legend") if spec.get("legend_card") else None)
        or conn.execute(
            "SELECT id, name, clean_name, domains FROM cards WHERE game = 'riftbound' AND type = 'Legend' "
            "AND lower(clean_name) LIKE ? ORDER BY CASE WHEN variant = '' THEN 0 ELSE 1 END, num LIMIT 1",
            (f"%{spec['legend_name'].lower()}%",),
        ).fetchone()
    )
    champion = (
        (_find_rb_card(conn, spec["champion_card"]) if spec.get("champion_card") else None)
        or conn.execute(
            "SELECT id, clean_name FROM cards WHERE game = 'riftbound' AND supertype = 'Champion' "
            "AND lower(clean_name) LIKE ? ORDER BY CASE WHEN variant = '' THEN 0 ELSE 1 END, num LIMIT 1",
            (f"%{spec['legend_name'].lower()}%",),
        ).fetchone()
    )
    domains = json.loads(legend["domains"]) if legend and legend["domains"] else spec["domains"]
    domain_list = [d.lower() for d in domains]
    domain_set = set(domain_list)

    lines: list[dict[str, Any]] = []
    unmatched: list[str] = []

    # 1) Runes: use explicit official rune list when provided and matched, else 1 unique rune per domain
    matched_runes = 0
    if spec.get("runes"):
        for rname, qty in spec["runes"]:
            row = _find_rb_card(conn, rname, "Rune")
            if row:
                lines.append({"card_id": row["id"], "qty": qty, "zone": "rune"})
                matched_runes += qty
    if matched_runes == 0:
        rune_rows = conn.execute(
            "SELECT id, clean_name, domains FROM cards WHERE game = 'riftbound' AND type = 'Rune' "
            "ORDER BY CASE WHEN variant = '' THEN 0 ELSE 1 END, num"
        ).fetchall()
        chosen_runes: list[str] = []
        used_names: set[str] = set()
        for dom in domain_list:
            for r in rune_rows:
                rdoms = [d.lower() for d in json.loads(r["domains"] or "[]")]
                if dom in rdoms and r["clean_name"] not in used_names:
                    chosen_runes.append(r["id"])
                    used_names.add(r["clean_name"])
                    break
        if chosen_runes:
            per_rune = max(1, 12 // len(chosen_runes))
            remaining = 12
            for rid in chosen_runes:
                qty = min(per_rune, remaining)
                lines.append({"card_id": rid, "qty": qty, "zone": "rune"})
                remaining -= qty
            if remaining > 0:
                lines[-1]["qty"] += remaining

    # 2) Battlefields: explicit official battlefields when matched, else 3 distinct clean_name battlefields
    matched_bfs = 0
    if spec.get("battlefields"):
        for bname in spec["battlefields"]:
            row = _find_rb_card(conn, bname, "Battlefield")
            if row:
                lines.append({"card_id": row["id"], "qty": 1, "zone": "battlefield"})
                matched_bfs += 1
    if matched_bfs == 0:
        bf_rows = conn.execute(
            "SELECT id, clean_name FROM cards WHERE game = 'riftbound' AND type = 'Battlefield' "
            "ORDER BY CASE WHEN variant = '' THEN 0 ELSE 1 END, num"
        ).fetchall()
        seen_bf: set[str] = set()
        for r in bf_rows:
            if r["clean_name"] in seen_bf:
                continue
            seen_bf.add(r["clean_name"])
            lines.append({"card_id": r["id"], "qty": 1, "zone": "battlefield"})
            if len(seen_bf) >= 3:
                break

    # 3) Main deck: explicit official card list when provided and matched, else deduplicated catalog starter shell
    matched_main = 0
    if spec.get("main"):
        for cname, qty in spec["main"]:
            row = _find_rb_card(conn, cname)
            if row:
                lines.append({"card_id": row["id"], "qty": qty, "zone": "main"})
                matched_main += qty
            else:
                unmatched.append(cname)
    if matched_main == 0:
        unmatched.clear()
        main_target = 39 if champion else 40
        pool = conn.execute(
            "SELECT id, clean_name, domains, type, energy FROM cards "
            "WHERE game = 'riftbound' AND type NOT IN ('Legend', 'Rune', 'Battlefield', '') "
            "AND COALESCE(supertype, '') != 'Token' "
            "ORDER BY CASE WHEN variant = '' THEN 0 ELSE 1 END, COALESCE(energy, 3), num"
        ).fetchall()
        seen_main: set[str] = {champion["clean_name"]} if champion else set()
        main_count = 0
        for r in pool:
            if main_count >= main_target:
                break
            if r["clean_name"] in seen_main:
                continue
            if not set(d.lower() for d in json.loads(r["domains"] or "[]")).issubset(domain_set):
                continue
            seen_main.add(r["clean_name"])
            qty = min(3, main_target - main_count)
            lines.append({"card_id": r["id"], "qty": qty, "zone": "main"})
            main_count += qty

    return {
        "id": spec["id"],
        "game": "riftbound",
        "format": spec["format"],
        "name": spec["name"],
        "code": spec["code"],
        "type": spec["type"],
        "release_date": spec["release_date"],
        "source": spec["source"],
        "description": spec["description"],
        "legend_id": legend["id"] if legend else None,
        "champion_id": champion["id"] if champion else None,
        "lines": lines,
        "unmatched": unmatched,
    }


def _find_legend_by_meta_name(conn: sqlite3.Connection, legend_name: str) -> sqlite3.Row | None:
    """Resolve a BoundRift legend name like 'Kennen, Heart of the Tempest' to a local Legend row."""
    parts = [p.strip() for p in legend_name.split(",") if p.strip()]
    candidates = [legend_name.strip()]
    if len(parts) > 1:
        candidates.append(parts[1])  # subtitle, e.g. 'Heart of the Tempest'
    if parts:
        candidates.append(parts[0])  # champion name, e.g. 'Kennen'
    for cand in candidates:
        row = conn.execute(
            "SELECT id, clean_name, domains, img_url FROM cards "
            "WHERE game = 'riftbound' AND type = 'Legend' AND lower(clean_name) = lower(?) "
            "ORDER BY CASE WHEN variant = '' THEN 0 ELSE 1 END, id LIMIT 1",
            (cand,),
        ).fetchone()
        if row:
            return row
    for cand in candidates:
        row = conn.execute(
            "SELECT id, clean_name, domains, img_url FROM cards "
            "WHERE game = 'riftbound' AND type = 'Legend' AND lower(clean_name) LIKE ? "
            "ORDER BY CASE WHEN variant = '' THEN 0 ELSE 1 END, id LIMIT 1",
            (f"%{cand.lower()}%",),
        ).fetchone()
        if row:
            return row
    return None


async def fetch_riftbound_meta_index(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return Regional Top-8 Riftbound meta archetypes from BoundRift, cached 24h in SQLite."""
    from . import meta

    cached = _cache_get(conn, "rb_meta_index", INDEX_TTL)
    raw = cached
    if raw is None:
        raw = await meta.fetch_meta_legends()
        if raw:
            _cache_set(conn, "rb_meta_index", raw)
        else:
            raw = _cache_get_stale(conn, "rb_meta_index") or []

    out: list[dict[str, Any]] = []
    for entry in raw:
        lname = str(entry.get("legendName") or "").strip()
        if not lname:
            continue
        legend_row = _find_legend_by_meta_name(conn, lname)
        domains = json.loads(legend_row["domains"] or "[]") if legend_row else []
        slug = meta.slug(lname)
        lists = int(entry.get("lists") or 0)
        share = round(float(entry.get("sharePct") or 0), 1)
        win_rate = round(float(entry.get("winRatePct") or 0), 1) if entry.get("winRatePct") is not None else None
        desc = f"{lists} Regional Top-8 list{'s' if lists != 1 else ''} · {share}% meta share"
        if win_rate is not None and (entry.get("games") or 0) > 0:
            desc += f" · {win_rate}% WR"
        out.append({
            "id": f"meta:{slug}",
            "game": "riftbound",
            "format": "standard",
            "name": f"{lname} — Regional Top-8 Meta",
            "legend_name": lname,
            "code": "META",
            "type": "Tournament Meta",
            "release_date": "",
            "source": "BoundRift Regional Top-8 Consensus",
            "domains": domains,
            "description": desc,
            "meta_share_pct": share,
            "win_rate_pct": win_rate,
            "list_count": lists,
            "img_url": legend_row["img_url"] if legend_row else None,
            "legend_id": legend_row["id"] if legend_row else None,
        })
    return out


async def resolve_riftbound_meta_deck(conn: sqlite3.Connection, slug: str) -> dict[str, Any]:
    """Fetch (cached 24h) and resolve a BoundRift Regional Top-8 consensus decklist into local card IDs."""
    from . import meta

    index = await fetch_riftbound_meta_index(conn)
    item = next((i for i in index if i["id"] == f"meta:{slug}"), None)
    if not item:
        raise HTTPException(404, "Meta deck not found.")
    lname = item["legend_name"]
    cache_key = f"rb_meta_deck:{slug}"
    raw = _cache_get(conn, cache_key, INDEX_TTL)
    if raw is None:
        raw = await meta.fetch_meta_consensus(lname)
        if raw:
            _cache_set(conn, cache_key, raw)
        else:
            raw = _cache_get_stale(conn, cache_key)
    if not raw:
        raise HTTPException(502, "Could not load tournament consensus decklist from BoundRift.")

    consensus = raw.get("consensus") or {}
    legend_row = _find_legend_by_meta_name(conn, lname)
    lines: list[dict[str, Any]] = []
    unmatched: list[str] = []

    def _lookup_card(cid: str) -> sqlite3.Row | None:
        r = conn.execute("SELECT id, clean_name, type FROM cards WHERE id = ? AND game = 'riftbound'", (cid,)).fetchone()
        if r:
            return r
        # BoundRift IDs sometimes match prefix before set total (e.g. ogn-173-298 vs ogn-173)
        parts = cid.split("-")
        if len(parts) >= 2:
            prefix = f"{parts[0]}-{parts[1]}"
            return conn.execute(
                "SELECT id, clean_name, type FROM cards WHERE game = 'riftbound' AND (id = ? OR id LIKE ?) "
                "ORDER BY CASE WHEN variant = '' THEN 0 ELSE 1 END, id LIMIT 1",
                (prefix, f"{prefix}-%"),
            ).fetchone()
        return None

    # Main deck (target 40 cards, plus split out Battlefields into battlefield zone)
    main_budget = 40
    bf_count = 0
    seen_ids: set[str] = set()
    for entry in consensus.get("main") or []:
        cid = str(entry.get("cardId") or "")
        row = _lookup_card(cid)
        if not row:
            unmatched.append(cid)
            continue
        if row["id"] in seen_ids:
            continue
        seen_ids.add(row["id"])
        avg = float(entry.get("avgCopies") or 1)
        qty = max(1, min(3, int(round(avg))))
        if row["type"] == "Battlefield":
            if bf_count < 3:
                lines.append({"card_id": row["id"], "qty": 1, "zone": "battlefield"})
                bf_count += 1
        elif row["type"] == "Legend":
            continue
        else:
            take = min(qty, main_budget)
            if take > 0:
                lines.append({"card_id": row["id"], "qty": take, "zone": "main"})
                main_budget -= take
        if main_budget <= 0 and bf_count >= 3:
            break

    # Runes (target 12)
    rune_budget = 12
    for entry in consensus.get("runes") or []:
        if rune_budget <= 0:
            break
        cid = str(entry.get("cardId") or "")
        row = _lookup_card(cid)
        if not row:
            continue
        qty = max(1, min(12, int(round(float(entry.get("avgCopies") or 6)))))
        take = min(qty, rune_budget)
        if take > 0:
            lines.append({"card_id": row["id"], "qty": take, "zone": "rune"})
            rune_budget -= take

    # Sideboard (up to 8 cards)
    side_budget = 8
    for entry in consensus.get("sideboard") or []:
        if side_budget <= 0:
            break
        cid = str(entry.get("cardId") or "")
        row = _lookup_card(cid)
        if not row:
            continue
        qty = max(1, min(3, int(round(float(entry.get("avgCopies") or 1)))))
        take = min(qty, side_budget)
        if take > 0:
            lines.append({"card_id": row["id"], "qty": take, "zone": "side"})
            side_budget -= take

    return {
        "id": item["id"],
        "game": "riftbound",
        "format": "standard",
        "name": item["name"],
        "code": "META",
        "type": "Tournament Meta",
        "release_date": "",
        "source": item["source"],
        "description": item["description"],
        "legend_id": legend_row["id"] if legend_row else None,
        "champion_id": None,
        "lines": lines,
        "unmatched": unmatched,
    }
