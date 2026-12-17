"""Card catalog and prices, copied daily from RiftHunt's free bulk export (https://rifthunt.com/api/)."""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone

UTC = timezone.utc

import httpx

log = logging.getLogger("deckbound-api.catalog")
SOURCE = os.environ.get("CATALOG_URL", "https://api.rifthunt.com")
USER_AGENT = "deckbound-api/1.0"


def search_key(text: str) -> str:
    """Lowercase, accent- and punctuation-free text, so "kaisa" finds "Kai'Sa" and "jotun" finds "Jötun"."""
    text = "".join(ch for ch in unicodedata.normalize("NFKD", text).casefold()
                   if ch.isalnum() or ch.isspace())
    return re.sub(r"\s+", " ", text).strip()


def card_search_name(name: str, tags: list[str] | tuple[str, ...] = ()) -> str:
    return search_key(" ".join([name, *tags]))


def _card_row(c: dict) -> tuple:
    return (
        c["id"], c.get("printing_id") or "", c.get("oracle_id") or c.get("oracleId") or "", c["name"],
        c.get("cleanName") or c["name"], c.get("type") or "", c.get("supertype"), c.get("rarity") or "",
        json.dumps(c.get("domains") or []), c.get("energy"), c.get("might"), c.get("power"), c.get("text") or "",
        c.get("set") or "", c.get("setName") or "", c.get("num"), json.dumps(c.get("tags") or []),
        c.get("imgUrl") or "", c.get("variant") or "", json.dumps(c.get("finishes") or []),
        c.get("orientation") or "portrait", c.get("tcgId") or "",
        card_search_name(c.get("cleanName") or c["name"], c.get("tags") or []),
    )


def store(conn: sqlite3.Connection, cards: dict, prices: dict | None) -> int:
    rows = [_card_row(c) for c in cards["cards"] if c.get("id") and c.get("name")]
    conn.executemany(
        "INSERT INTO cards (id, printing_id, oracle_id, name, clean_name, type, supertype, rarity, domains, energy, "
        "might, power, text, set_code, set_name, num, tags, img_url, variant, finishes, orientation, tcg_id, "
        "search_name) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
        "printing_id=excluded.printing_id, oracle_id=excluded.oracle_id, name=excluded.name, "
        "clean_name=excluded.clean_name, type=excluded.type, supertype=excluded.supertype, rarity=excluded.rarity, "
        "domains=excluded.domains, energy=excluded.energy, might=excluded.might, power=excluded.power, "
        "text=excluded.text, set_code=excluded.set_code, set_name=excluded.set_name, num=excluded.num, "
        "tags=excluded.tags, img_url=excluded.img_url, variant=excluded.variant, finishes=excluded.finishes, "
        "orientation=excluded.orientation, tcg_id=excluded.tcg_id, search_name=excluded.search_name", rows)
    conn.executemany("INSERT INTO sets (code, name, released) VALUES (?,?,?) ON CONFLICT(code) DO UPDATE SET "
                     "name=excluded.name, released=excluded.released",
                     [(s["id"], s["name"], s.get("released") or "") for s in cards.get("sets", [])])
    if prices:
        by_printing = {r[1]: r[0] for r in conn.execute("SELECT id, printing_id FROM cards")}
        out = []
        for p in prices.get("prices", []):
            cid = by_printing.get(p.get("printing_id")) or p.get("riftboundId")
            for finish, v in (p.get("finishes") or {}).items():
                if v and v.get("market") is not None:
                    out.append((cid, finish, v["market"], v.get("low"), p.get("purchaseUri") or "", p.get("updatedAt") or ""))
        conn.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?) ON CONFLICT(card_id, finish) DO UPDATE SET "
                         "market=excluded.market, low=excluded.low, url=excluded.url, updated_at=excluded.updated_at", out)
    conn.execute("INSERT INTO meta VALUES ('catalog_synced', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (datetime.now(UTC).isoformat(timespec="seconds"),))
    return len(rows)


async def fetch() -> tuple[dict, dict | None]:
    async with httpx.AsyncClient(timeout=60, headers={"User-Agent": USER_AGENT}) as client:
        cards = (await client.get(f"{SOURCE}/bulk/cards")).raise_for_status().json()
        try:
            prices = (await client.get(f"{SOURCE}/bulk/prices")).raise_for_status().json()
        except httpx.HTTPError as e:
            log.warning("prices fetch failed: %s", e)
            prices = None
    return cards, prices
