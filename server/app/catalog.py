"""Card catalog and prices, copied daily from RiftHunt's free bulk export (https://rifthunt.com/api/)."""
from __future__ import annotations

import html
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
DOTGG_SOURCE = os.environ.get(
    "DOTGG_CATALOG_URL",
    "https://api.dotgg.gg/cgfw/getcards?game=riftbound&mode=indexed&cache=0",
)
USER_AGENT = "deckbound-api/1.0"
_SET_TOTAL_RE = re.compile(r"^([a-z]+-\d+[a-z*]?)(?:-\d+)$")
_TOKEN_NUM_RE = re.compile(r"-[Tt]?(\d+)")
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _norm_card_ids(raw: str | None) -> set[str]:
    if not raw:
        return set()
    s = raw.strip().lower().removeprefix("dotgg:")
    if not s:
        return set()
    out = {s}
    if m := _SET_TOTAL_RE.match(s):
        out.add(m.group(1))
    return out


def _parse_int(value: object) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def _parse_price(value: object) -> float | None:
    if value in (None, ""):
        return None
    try:
        n = float(str(value).strip())
    except ValueError:
        return None
    return n if n > 0 else None


def _clean_dotgg_text(value: str | None) -> str:
    if not value:
        return ""
    text = _BR_RE.sub("\n", value)
    text = _HTML_TAG_RE.sub("", text)
    return html.unescape(text).strip()


def merge_dotgg_tokens(cards: dict, prices: dict | None, dotgg: object) -> tuple[dict, dict | None]:
    """Supplement RiftHunt's export with Riftbound tokens (e.g. SFD-T02 Sand Soldier // Buff) present only on DotGG."""
    if not isinstance(dotgg, dict):
        return cards, prices
    names = dotgg.get("names")
    rows = dotgg.get("data")
    if not isinstance(names, list) or not isinstance(rows, list):
        return cards, prices

    existing_cards = list(cards.get("cards", []))
    existing_sets = list(cards.get("sets", []))
    known_sets = {s["id"]: s["name"] for s in existing_sets if s.get("id") and s.get("name")}
    existing_ids: set[str] = set()
    for c in existing_cards:
        existing_ids |= _norm_card_ids(c.get("id"))
        existing_ids |= _norm_card_ids(c.get("riftboundId"))

    merged_prices = list(prices.get("prices", [])) if isinstance(prices, dict) else None
    now = datetime.now(UTC).isoformat(timespec="seconds")
    added = 0

    for raw_row in rows:
        if not isinstance(raw_row, list):
            continue
        row = dict(zip(names, raw_row))
        if (row.get("supertype") or "").strip().lower() != "token":
            continue
        raw_id = (row.get("id") or "").strip()
        name = (row.get("name") or "").strip()
        if not raw_id or not name or raw_id.lower() in existing_ids:
            continue

        card_id = f"dotgg:{raw_id}"
        existing_ids.add(raw_id.lower())
        set_code = raw_id.split("-", 1)[0].upper()
        set_name = known_sets.get(set_code) or (row.get("set_name") or set_code)
        if set_code and set_code not in known_sets:
            known_sets[set_code] = set_name
            existing_sets.append({"id": set_code, "name": set_name, "released": ""})

        raw_type = row.get("type")
        if isinstance(raw_type, list):
            card_type = next((str(t).strip() for t in raw_type if t), "Unit")
        elif isinstance(raw_type, str) and raw_type.strip():
            card_type = raw_type.strip()
        else:
            card_type = "Unit"

        num_match = _TOKEN_NUM_RE.search(raw_id)
        normal_price = _parse_price(row.get("price"))
        foil_price = _parse_price(row.get("foilPrice"))
        finishes = []
        if str(row.get("hasNormal") or "") == "1":
            finishes.append("normal")
        if str(row.get("hasFoil") or "") == "1":
            finishes.append("foil")
        if not finishes:
            if normal_price is not None:
                finishes.append("normal")
            if foil_price is not None:
                finishes.append("foil")

        existing_cards.append({
            "id": card_id,
            "printing_id": "",
            "oracle_id": "",
            "name": name,
            "cleanName": (row.get("name_normal") or name).strip(),
            "type": card_type,
            "supertype": "Token",
            "rarity": (row.get("rarity") or "Common").strip(),
            "domains": row.get("color") or ["Colorless"],
            "energy": None,
            "might": _parse_int(row.get("might")),
            "power": None,
            "text": _clean_dotgg_text(row.get("effect")),
            "set": set_code,
            "setName": set_name,
            "num": int(num_match.group(1)) if num_match else None,
            "tags": row.get("tags") or [],
            "imgUrl": (row.get("image") or "").strip(),
            "variant": "promo" if str(row.get("promo") or "") == "1" else "base",
            "finishes": finishes,
            "orientation": "landscape" if card_type == "Battlefield" else "portrait",
            "tcgId": str(row["marketIds"]).strip() if row.get("marketIds") else "",
        })
        added += 1

        if merged_prices is not None:
            price_finishes = {}
            if normal_price is not None:
                price_finishes["normal"] = {"market": normal_price}
            if foil_price is not None:
                price_finishes["foil"] = {"market": foil_price}
            if price_finishes:
                merged_prices.append({
                    "riftboundId": card_id,
                    "finishes": price_finishes,
                    "updatedAt": now,
                })

    if not added:
        return cards, prices
    log.info("supplemented %d missing Riftbound tokens from DotGG", added)
    out_cards = {**cards, "cards": existing_cards, "sets": existing_sets}
    out_prices = {**prices, "prices": merged_prices} if isinstance(prices, dict) else prices
    return out_cards, out_prices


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


def _replace_dotgg_tokens(conn: sqlite3.Connection, cards: list[dict]) -> None:
    """Move copies and deck entries from DotGG token rows to the RiftHunt row that now covers the same card."""
    incoming = {c["id"] for c in cards if c.get("id") and c.get("name")}
    by_norm: dict[str, str] = {}
    for c in cards:
        if c.get("id") in incoming and not c["id"].startswith("dotgg:"):
            for key in _norm_card_ids(c["id"]) | _norm_card_ids(c.get("riftboundId")):
                by_norm.setdefault(key, c["id"])
    stale = [r[0] for r in conn.execute(
        "SELECT id FROM cards WHERE game = 'riftbound' AND supertype = 'Token' AND id LIKE 'dotgg:%'")]
    for old in stale:
        new = by_norm.get(old.lower().removeprefix("dotgg:"))
        if old in incoming or not new:
            continue
        for copy_id, qty in conn.execute("SELECT id, qty FROM copies WHERE card_id = ?", (old,)).fetchall():
            twin = conn.execute(
                "SELECT k.id FROM copies k JOIN copies o ON o.id = ? WHERE k.card_id = ? AND k.finish = o.finish "
                "AND k.notes = o.notes AND k.owner_id IS o.owner_id AND k.deck_id IS o.deck_id "
                "AND k.workspace_id IS o.workspace_id", (copy_id, new)).fetchone()
            if twin:
                conn.execute("UPDATE copies SET qty = qty + ? WHERE id = ?", (qty, twin[0]))
                conn.execute("DELETE FROM copies WHERE id = ?", (copy_id,))
            else:
                conn.execute("UPDATE copies SET card_id = ? WHERE id = ?", (new, copy_id))
        conn.execute("INSERT INTO deck_cards (deck_id, card_id, zone, qty) "
                     "SELECT deck_id, ?, zone, qty FROM deck_cards WHERE card_id = ? "
                     "ON CONFLICT(deck_id, card_id, zone) DO UPDATE SET qty = qty + excluded.qty", (new, old))
        conn.execute("DELETE FROM deck_cards WHERE card_id = ?", (old,))
        for column in ("legend_id", "champion_id"):
            conn.execute(f"UPDATE decks SET {column} = ? WHERE {column} = ?", (new, old))
        conn.execute("UPDATE OR IGNORE prices SET card_id = ? WHERE card_id = ?", (new, old))
        conn.execute("DELETE FROM prices WHERE card_id = ?", (old,))
        conn.execute("DELETE FROM cards WHERE id = ?", (old,))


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
    _replace_dotgg_tokens(conn, cards["cards"])
    conn.executemany("INSERT INTO sets (code, name, released) VALUES (?,?,?) ON CONFLICT(code) DO UPDATE SET "
                     "name=excluded.name, released=excluded.released",
                     [(s["id"], s["name"], s.get("released") or "") for s in cards.get("sets", [])])
    if prices:
        by_printing = {r[1]: r[0] for r in conn.execute("SELECT id, printing_id FROM cards") if r[1]}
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
        if DOTGG_SOURCE:
            try:
                dotgg = (await client.get(DOTGG_SOURCE)).raise_for_status().json()
                cards, prices = merge_dotgg_tokens(cards, prices, dotgg)
            except (httpx.HTTPError, ValueError) as e:
                log.warning("dotgg token supplement failed: %s", e)
    return cards, prices
