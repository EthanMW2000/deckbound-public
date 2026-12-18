"""Tournament data from BoundRift's public API (https://boundrift.com/llms.txt): which cards a Legend's tournament
decks play. Cached in SQLite for a day; failures just mean no tournament data."""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import time

import httpx

log = logging.getLogger("deckbound-api.meta")
SOURCE = os.environ.get("META_URL", "https://boundrift.com/api")
TTL = 24 * 3600


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def cached(conn: sqlite3.Connection, legend: str) -> tuple[dict | None, bool]:
    r = conn.execute("SELECT fetched_at, data FROM staples WHERE legend = ?", (legend,)).fetchone()
    if not r:
        return None, True
    return json.loads(r["data"]), r["fetched_at"] < time.time() - TTL


async def fetch(legend: str) -> dict | None:
    if not SOURCE:
        return None
    try:
        async with httpx.AsyncClient(timeout=8, headers={"User-Agent": "deckbound-api/1.0 (personal use)"}) as client:
            r = await client.get(f"{SOURCE}/stats/legends/{slug(legend)}/staples")
            r.raise_for_status()
            d = r.json()
        return {"total": d.get("totalDecks") or 0,
                "cards": {c["cardId"]: [c.get("playRatePct") or 0, c.get("avgCopies") or 0] for c in d.get("cards", [])}}
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        log.warning("staples for %s: %s", legend, e)
        return None


def store(conn: sqlite3.Connection, legend: str, data: dict) -> None:
    conn.execute("INSERT INTO staples VALUES (?,?,?) ON CONFLICT(legend) DO UPDATE SET fetched_at=excluded.fetched_at, "
                 "data=excluded.data", (legend, int(time.time()), json.dumps(data)))


def by_name(conn: sqlite3.Connection, data: dict | None) -> dict[str, tuple[float, float]]:
    """Play rate % and average copies per card name (BoundRift merges printings, so any printing's id maps)."""
    if not data or not data["cards"]:
        return {}
    ids = list(data["cards"])
    out: dict[str, tuple[float, float]] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for r in conn.execute(f"SELECT id, clean_name FROM cards WHERE id IN ({','.join('?' * len(chunk))})", chunk):
            rate, copies = data["cards"][r["id"]]
            if rate > out.get(r["clean_name"], (0, 0))[0]:
                out[r["clean_name"]] = (rate, copies)
    return out


async def fetch_meta_legends() -> list[dict] | None:
    """Fetch top regional Top-8 tournament legends from BoundRift's public deck-set API."""
    if not SOURCE:
        return None
    try:
        async with httpx.AsyncClient(timeout=15, headers={"User-Agent": "deckbound-api/1.0 (personal use)"}) as client:
            r = await client.get(f"{SOURCE}/stats/deck-set", params={"event_category": "regional", "cohort": "top8"})
            r.raise_for_status()
            d = r.json()
        return d.get("legends") or []
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        log.warning("meta legends fetch failed: %s", e)
        return None


async def fetch_meta_consensus(legend_name: str) -> dict | None:
    """Fetch regional Top-8 consensus decklist (main/runes/sideboard) for one Riftbound Legend."""
    if not SOURCE:
        return None
    try:
        async with httpx.AsyncClient(timeout=15, headers={"User-Agent": "deckbound-api/1.0 (personal use)"}) as client:
            r = await client.get(
                f"{SOURCE}/stats/deck-set",
                params={"event_category": "regional", "cohort": "top8", "legend": legend_name},
            )
            r.raise_for_status()
            d = r.json()
        return {
            "legend": legend_name,
            "total_lists": d.get("totalLists") or 0,
            "consensus": d.get("consensus") or {},
            "lists": (d.get("lists") or [])[:5],
        }
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        log.warning("meta consensus for %s failed: %s", legend_name, e)
        return None
