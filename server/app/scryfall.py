"""Magic: The Gathering catalog and prices, from Scryfall's free bulk data (https://scryfall.com/docs/api/bulk-data).

The bulk file is gzip-compressed newline-delimited JSON (~80 MB compressed), so it is streamed to a temp
file and parsed line by line: memory stays flat and the event loop is never blocked by the parse.
Scope follows the product call: all paper printings (default_cards), skipping digital-only, oversized
and art-series cards.
"""
from __future__ import annotations

import gzip
import json
import logging
import os
import re
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator

import httpx

from .catalog import card_search_name

UTC = timezone.utc

log = logging.getLogger("deckbound-api.scryfall")
BULK_INDEX_URL = os.environ.get("SCRYFALL_BULK_INDEX_URL", "https://api.scryfall.com/bulk-data")
USER_AGENT = "deckbound-api/1.0"
DOWNLOAD_TIMEOUT = httpx.Timeout(300.0, connect=30.0)

COLOR_NAMES = {"W": "White", "U": "Blue", "B": "Black", "R": "Red", "G": "Green"}
SUPERTYPES = {"Legendary", "Basic", "Snow", "World", "Ongoing"}
FINISHES = {"nonfoil": "normal", "foil": "foil", "etched": "etched"}
SKIP_LAYOUTS = {"art_series"}


def keep(card: dict) -> bool:
    """Paper printings only: no digital-only, oversized or art-series cards."""
    if "paper" not in (card.get("games") or []):
        return False
    if card.get("oversized") or card.get("layout") in SKIP_LAYOUTS:
        return False
    return bool(card.get("id") and card.get("name"))


def _faces(card: dict) -> list[dict]:
    return card.get("card_faces") or []


def _image_url(card: dict, faces: list[dict]) -> str:
    uris = card.get("image_uris") or (faces[0].get("image_uris") if faces else None) or {}
    for size in ("normal", "large", "png", "small"):
        if uris.get(size):
            return uris[size]
    return ""


def _parse_type(type_line: str) -> tuple[str, str | None]:
    # Double-faced cards carry both faces ("Creature — Human // Creature — Werewolf"): the front face leads.
    kinds = type_line.split(" // ")[0].split("—")[0].split()
    supers = [k for k in kinds if k in SUPERTYPES]
    types = [k for k in kinds if k not in SUPERTYPES]
    return " ".join(types), " ".join(supers) or None


def _collector_num(value: str) -> int | None:
    m = re.match(r"\d+", value or "")
    return int(m.group()) if m else None


def map_card(card: dict) -> tuple | None:
    if not keep(card):
        return None
    faces = _faces(card)
    front = faces[0] if faces else {}
    type_line = card.get("type_line") or front.get("type_line") or ""
    type_, supertype = _parse_type(type_line)
    text = card.get("oracle_text") or ""
    if not text and faces:
        text = "\n//\n".join(f.get("oracle_text") or "" for f in faces)
    cmc = card.get("cmc")
    energy = int(cmc) if cmc is not None and float(cmc) == int(cmc) else None
    extra = {
        "mana_cost": card.get("mana_cost") or front.get("mana_cost") or "",
        "colors": card.get("colors") or [],
        "color_identity": card.get("color_identity") or [],
        "cmc": cmc,
        "power": card.get("power") or front.get("power"),
        "toughness": card.get("toughness") or front.get("toughness"),
        "loyalty": card.get("loyalty") or front.get("loyalty"),
        "collector_number": card.get("collector_number") or "",
        "layout": card.get("layout") or "normal",
    }
    return (
        card["id"], "magic", card["id"], card.get("oracle_id") or "",
        card["name"], card["name"], type_, supertype, (card.get("rarity") or "").capitalize(),
        json.dumps([COLOR_NAMES[x] for x in card.get("color_identity") or [] if x in COLOR_NAMES]),
        energy, None, None, text,
        card.get("set") or "", card.get("set_name") or "", _collector_num(card.get("collector_number") or ""),
        json.dumps(card.get("keywords") or []), _image_url(card, faces), "",
        json.dumps([FINISHES[f] for f in card.get("finishes") or [] if f in FINISHES]),
        "portrait", str(card.get("tcgplayer_id") or ""), json.dumps(extra),
        card_search_name(card["name"], card.get("keywords") or []),
    )


def _price_rows(card: dict, synced_at: str) -> list[tuple]:
    prices = card.get("prices") or {}
    url = (card.get("purchase_uris") or {}).get("tcgplayer") or card.get("scryfall_uri") or ""
    out = []
    for key, finish in (("usd", "normal"), ("usd_foil", "foil"), ("usd_etched", "etched")):
        if prices.get(key) is not None:
            try:
                out.append((card["id"], finish, float(prices[key]), None, url, synced_at))
            except (TypeError, ValueError):
                pass
    return out


CARD_COLUMNS = (
    "id, game, printing_id, oracle_id, name, clean_name, type, supertype, rarity, domains, energy, might, power, "
    "text, set_code, set_name, num, tags, img_url, variant, finishes, orientation, tcg_id, extra, search_name"
)
CARD_UPDATE = (
    "printing_id=excluded.printing_id, oracle_id=excluded.oracle_id, name=excluded.name, "
    "clean_name=excluded.clean_name, type=excluded.type, supertype=excluded.supertype, rarity=excluded.rarity, "
    "domains=excluded.domains, energy=excluded.energy, might=excluded.might, power=excluded.power, "
    "text=excluded.text, set_code=excluded.set_code, set_name=excluded.set_name, num=excluded.num, "
    "tags=excluded.tags, img_url=excluded.img_url, variant=excluded.variant, finishes=excluded.finishes, "
    "orientation=excluded.orientation, tcg_id=excluded.tcg_id, extra=excluded.extra, "
    "search_name=excluded.search_name"
)


def _batches(rows: Iterable[tuple], size: int = 2000) -> Iterator[list[tuple]]:
    batch: list[tuple] = []
    for row in rows:
        batch.append(row)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def store(conn: sqlite3.Connection, cards: Iterable[dict]) -> int:
    """Streams Scryfall card objects into the catalog: cards, sets, USD prices. Returns rows stored."""
    synced_at = datetime.now(UTC).isoformat(timespec="seconds")
    count = 0
    sets: dict[str, tuple] = {}
    price_rows: list[tuple] = []

    def mapped() -> Iterator[tuple]:
        nonlocal count
        for card in cards:
            row = map_card(card)
            if row is None:
                continue
            count += 1
            if card.get("set"):
                sets.setdefault(card["set"], (card["set"], card.get("set_name") or "", card.get("released_at") or ""))
            price_rows.extend(_price_rows(card, synced_at))
            yield row

    insert = (f"INSERT INTO cards ({CARD_COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
              f"ON CONFLICT(id) DO UPDATE SET {CARD_UPDATE}")
    for batch in _batches(mapped()):
        conn.executemany(insert, batch)
        # Release the write lock between batches: deckbound's db() takes it even for reads, so one
        # transaction for the whole import would stall every request for its duration. Batches are
        # upserts of self-contained rows, so a partially refreshed catalog is already consistent.
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
    conn.executemany(
        "INSERT INTO sets (code, name, released, game) VALUES (?,?,?,'magic') ON CONFLICT(code) DO UPDATE SET "
        "name=excluded.name, released=excluded.released", sorted(sets.values()))
    conn.execute("DELETE FROM prices WHERE card_id IN (SELECT id FROM cards WHERE game = 'magic')")
    conn.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?) ON CONFLICT(card_id, finish) DO UPDATE SET "
                     "market=excluded.market, low=excluded.low, url=excluded.url, updated_at=excluded.updated_at",
                     price_rows)
    conn.execute("INSERT INTO meta VALUES ('magic_synced', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (synced_at,))
    return count


def iter_file(path: Path) -> Iterator[dict]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


async def download(directory: Path | None = None) -> Path:
    """Downloads the default_cards bulk file to a temp file and returns its path (caller deletes it)."""
    async with httpx.AsyncClient(timeout=60, headers={"User-Agent": USER_AGENT}) as client:
        index = (await client.get(BULK_INDEX_URL)).raise_for_status().json()
    uri = next(item["jsonl_download_uri"] for item in index["data"] if item["type"] == "default_cards")
    fd, name = tempfile.mkstemp(prefix="scryfall-", suffix=".jsonl.gz", dir=directory)
    path = Path(name)
    try:
        async with httpx.AsyncClient(timeout=DOWNLOAD_TIMEOUT, headers={"User-Agent": USER_AGENT}) as client:
            async with client.stream("GET", uri, follow_redirects=True) as response:
                response.raise_for_status()
                with os.fdopen(fd, "wb") as f:
                    async for chunk in response.aiter_bytes(1024 * 1024):
                        f.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path
