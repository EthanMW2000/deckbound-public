"""Deckbound API: one shared card collection for a household, decks with rules checks, and a Claude deck coach."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import time
import uuid
from collections import defaultdict, deque
from collections.abc import Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone

UTC = timezone.utc
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ai, autobuild, catalog, meta, riftbound_kb, rules_riftbound, synergy

DB_PATH = os.environ.get("DECKBOUND_DB", "/data/deckbound.db")
SESSION_DAYS = 180
SYNC_HOURS = int(os.environ.get("CATALOG_SYNC_HOURS", "24"))
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
log = logging.getLogger("deckbound-api")

Game = Literal["riftbound"]
Zone = Literal["main", "rune", "battlefield", "side"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sets (code TEXT PRIMARY KEY, name TEXT NOT NULL, released TEXT NOT NULL DEFAULT '',
    game TEXT NOT NULL DEFAULT 'riftbound');
CREATE TABLE IF NOT EXISTS cards (
    id TEXT PRIMARY KEY,
    game TEXT NOT NULL DEFAULT 'riftbound',
    printing_id TEXT NOT NULL DEFAULT '',
    oracle_id TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    clean_name TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT '',
    supertype TEXT,
    rarity TEXT NOT NULL DEFAULT '',
    domains TEXT NOT NULL DEFAULT '[]',
    energy INTEGER, might INTEGER, power INTEGER,
    text TEXT NOT NULL DEFAULT '',
    set_code TEXT NOT NULL DEFAULT '',
    set_name TEXT NOT NULL DEFAULT '',
    num INTEGER,
    tags TEXT NOT NULL DEFAULT '[]',
    img_url TEXT NOT NULL DEFAULT '',
    variant TEXT NOT NULL DEFAULT '',
    finishes TEXT NOT NULL DEFAULT '[]',
    orientation TEXT NOT NULL DEFAULT 'portrait',
    tcg_id TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS cards_name ON cards(game, clean_name);
CREATE TABLE IF NOT EXISTS prices (
    card_id TEXT NOT NULL, finish TEXT NOT NULL, market REAL, low REAL, url TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '', PRIMARY KEY (card_id, finish)
);
CREATE TABLE IF NOT EXISTS decks (
    id TEXT PRIMARY KEY,
    game TEXT NOT NULL DEFAULT 'riftbound',
    name TEXT NOT NULL,
    owner_id TEXT REFERENCES users(id) ON DELETE SET NULL,
    legend_id TEXT REFERENCES cards(id),
    champion_id TEXT REFERENCES cards(id),
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'built',  -- built: sleeved copies are reserved; idea: a list that reserves nothing
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deck_cards (
    deck_id TEXT NOT NULL REFERENCES decks(id) ON DELETE CASCADE,
    card_id TEXT NOT NULL REFERENCES cards(id),
    zone TEXT NOT NULL,
    qty INTEGER NOT NULL CHECK (qty > 0),
    PRIMARY KEY (deck_id, card_id, zone)
);
-- One row per stack of identical physical copies: same printing, finish, owner and deck.
CREATE TABLE IF NOT EXISTS copies (
    id TEXT PRIMARY KEY,
    card_id TEXT NOT NULL REFERENCES cards(id),
    finish TEXT NOT NULL DEFAULT 'normal',
    owner_id TEXT REFERENCES users(id),  -- NULL: in the binder, not anyone's yet
    deck_id TEXT REFERENCES decks(id) ON DELETE SET NULL,
    qty INTEGER NOT NULL CHECK (qty > 0),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS copies_card ON copies(card_id);
CREATE TABLE IF NOT EXISTS staples (legend TEXT PRIMARY KEY, fetched_at INTEGER NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    user_id TEXT,
    message TEXT NOT NULL
);
"""


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    # Take the write lock up front so read-then-write handlers (moves, removals) can't interleave.
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    # journal_mode can't change inside a transaction, so set it before db() opens one.
    wal = sqlite3.connect(DB_PATH)
    wal.execute("PRAGMA journal_mode=WAL")
    wal.close()
    with db() as conn:
        conn.executescript(SCHEMA)
        if not any(col["name"] == "status" for col in conn.execute("PRAGMA table_info(decks)")):
            conn.execute("ALTER TABLE decks ADD COLUMN status TEXT NOT NULL DEFAULT 'built'")
        if any(col["name"] == "owner_id" and col["notnull"] for col in conn.execute("PRAGMA table_info(copies)")):
            copies = re.search(r"CREATE TABLE IF NOT EXISTS copies \((.*?)\n\);", SCHEMA, re.S).group(1)
            conn.executescript(f"PRAGMA foreign_keys=OFF; BEGIN; CREATE TABLE copies_new ({copies}\n); "
                               "INSERT INTO copies_new SELECT * FROM copies; DROP TABLE copies; "
                               "ALTER TABLE copies_new RENAME TO copies; "
                               "CREATE INDEX IF NOT EXISTS copies_card ON copies(card_id); COMMIT; PRAGMA foreign_keys=ON;")


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


async def sync_catalog() -> int:
    cards, prices = await catalog.fetch()
    with db() as conn:
        n = catalog.store(conn, cards, prices)
    log.info("catalog synced: %d cards", n)
    return n


async def _sync_loop() -> None:
    while True:
        with db() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = 'catalog_synced'").fetchone()
        age = time.time() - datetime.fromisoformat(row["value"]).timestamp() if row else float("inf")
        if age >= SYNC_HOURS * 3600:
            try:
                await sync_catalog()
                age = 0
            except Exception as e:  # noqa: BLE001 - keep serving with the old catalog
                log.warning("catalog sync failed: %s", e)
                age = SYNC_HOURS * 3600 - 1800
        await asyncio.sleep(max(60, SYNC_HOURS * 3600 - age))


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    task = asyncio.create_task(_sync_loop()) if os.environ.get("CATALOG_SYNC", "1") == "1" else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="deckbound-api", version="1.0", docs_url=None, redoc_url=None, lifespan=lifespan)


# --- auth ----------------------------------------------------------------------------------------

class Caller(BaseModel):
    user_id: str
    username: str
    display_name: str


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
    except ValueError:
        return False
    got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(got.hex(), digest)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def caller(authorization: str | None = Header(default=None)) -> Caller:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Sign in first.")
    with db() as conn:
        row = conn.execute(
            "SELECT u.id, u.username, u.display_name FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ? AND s.expires_at > ?",
            (_token_hash(authorization[7:].strip()), int(time.time()))).fetchone()
    if not row:
        raise HTTPException(401, "Your sign-in expired; sign in again.")
    return Caller(user_id=row["id"], username=row["username"], display_name=row["display_name"])


_login_failures: dict[str, deque[float]] = defaultdict(deque)
LOGIN_FAILURES_PER_15_MIN = 10


def _check_login_rate(ip: str) -> None:
    q = _login_failures[ip]
    while q and q[0] < time.monotonic() - 900:
        q.popleft()
    if len(q) >= LOGIN_FAILURES_PER_15_MIN:
        raise HTTPException(429, "Too many wrong passwords; wait 15 minutes.")


class SignupIn(BaseModel):
    username: str = Field(min_length=2, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    display_name: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=8, max_length=200)
    signup_code: str


class LoginIn(BaseModel):
    username: str
    password: str


class SessionOut(BaseModel):
    token: str
    user: Caller


def _new_session(conn: sqlite3.Connection, user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO sessions VALUES (?, ?, ?, ?)",
                 (_token_hash(token), user_id, now_iso(), int(time.time()) + SESSION_DAYS * 86400))
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (int(time.time()),))
    return token


def _caller_row(conn: sqlite3.Connection, user_id: str) -> Caller:
    r = conn.execute("SELECT id, username, display_name FROM users WHERE id = ?", (user_id,)).fetchone()
    return Caller(user_id=r["id"], username=r["username"], display_name=r["display_name"])


@app.post("/api/auth/signup", response_model=SessionOut, status_code=201)
def signup(body: SignupIn, request: Request) -> SessionOut:
    ip = request.client.host if request.client else "?"
    _check_login_rate(ip)
    code = os.environ.get("SIGNUP_CODE", "")
    if not code or not hmac.compare_digest(body.signup_code.strip().encode(), code.encode()):
        _login_failures[ip].append(time.monotonic())
        raise HTTPException(403, "That sign-up code isn't right.")
    with db() as conn:
        if conn.execute("SELECT 1 FROM users WHERE username = ?", (body.username,)).fetchone():
            raise HTTPException(409, "That username is taken.")
        uid = str(uuid.uuid4())
        conn.execute("INSERT INTO users VALUES (?, ?, ?, ?, ?)",
                     (uid, body.username, body.display_name.strip(), hash_password(body.password), now_iso()))
        return SessionOut(token=_new_session(conn, uid), user=_caller_row(conn, uid))


@app.post("/api/auth/login", response_model=SessionOut)
def login(body: LoginIn, request: Request) -> SessionOut:
    ip = request.client.host if request.client else "?"
    _check_login_rate(ip)
    # Counted as a failure up front so parallel guesses can't all slip past the cap; taken back on success.
    attempt = time.monotonic()
    _login_failures[ip].append(attempt)
    with db() as conn:
        row = conn.execute("SELECT id, password_hash FROM users WHERE username = ?", (body.username.strip(),)).fetchone()
        # Unknown usernames still pay for a hash so timing doesn't reveal which accounts exist.
        if not check_password(body.password, row["password_hash"] if row else _DUMMY_HASH) or not row:
            raise HTTPException(401, "Wrong username or password.")
        try:
            _login_failures[ip].remove(attempt)
        except ValueError:
            pass
        return SessionOut(token=_new_session(conn, row["id"]), user=_caller_row(conn, row["id"]))


@app.post("/api/auth/logout", status_code=204, response_class=Response)
def logout(authorization: str | None = Header(default=None), c: Caller = Depends(caller)) -> Response:
    with db() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash((authorization or "")[7:].strip()),))
    return Response(status_code=204)


@app.get("/api/me", response_model=Caller)
def me(c: Caller = Depends(caller)) -> Caller:
    return c


@app.get("/health")
def health() -> dict:
    with db() as conn:
        conn.execute("SELECT 1")
    return {"ok": True}


class Person(BaseModel):
    id: str
    display_name: str


@app.get("/api/people", response_model=list[Person])
def people(c: Caller = Depends(caller)) -> list[Person]:
    with db() as conn:
        return [Person(id=r["id"], display_name=r["display_name"])
                for r in conn.execute("SELECT id, display_name FROM users ORDER BY created_at")]


def _log(conn: sqlite3.Connection, c: Caller, message: str) -> None:
    conn.execute("INSERT INTO activity (at, user_id, message) VALUES (?, ?, ?)", (now_iso(), c.user_id, message))


class Activity(BaseModel):
    at: str
    who: str
    message: str


@app.get("/api/activity", response_model=list[Activity])
def activity(c: Caller = Depends(caller)) -> list[Activity]:
    with db() as conn:
        rows = conn.execute("SELECT a.at, COALESCE(u.display_name, '') AS who, a.message FROM activity a "
                            "LEFT JOIN users u ON u.id = a.user_id ORDER BY a.id DESC LIMIT 100").fetchall()
    return [Activity(**dict(r)) for r in rows]


# --- catalog -------------------------------------------------------------------------------------

class Card(BaseModel):
    id: str
    game: str
    name: str
    clean_name: str
    type: str
    supertype: str | None
    rarity: str
    domains: list[str]
    energy: int | None
    might: int | None
    power: int | None
    text: str
    set_code: str
    set_name: str
    num: int | None
    tags: list[str]
    img_url: str
    variant: str
    finishes: list[str]
    orientation: str
    price: float | None = None
    price_foil: float | None = None
    owned: int = 0


CARD_SELECT = (
    "SELECT c.*, (SELECT market FROM prices p WHERE p.card_id = c.id AND p.finish = 'normal') AS price, "
    "(SELECT market FROM prices p WHERE p.card_id = c.id AND p.finish = 'foil') AS price_foil, "
    "COALESCE((SELECT SUM(qty) FROM copies k WHERE k.card_id = c.id), 0) AS owned FROM cards c"
)


def card_dict(r: sqlite3.Row) -> dict:
    d = dict(r)
    for k in ("domains", "tags", "finishes"):
        d[k] = json.loads(d[k] or "[]")
    return d


def _card(r: sqlite3.Row) -> Card:
    return Card(**{k: v for k, v in card_dict(r).items() if k in Card.model_fields})


def get_card(conn: sqlite3.Connection, card_id: str) -> dict:
    r = conn.execute(CARD_SELECT + " WHERE c.id = ?", (card_id,)).fetchone()
    if not r:
        raise HTTPException(404, "No card with that id.")
    return card_dict(r)


@app.get("/api/cards", response_model=list[Card])
def search_cards(q: str = "", type: str = "", domain: str = "", set: str = "", owned: bool = False,
                 game: Game = "riftbound", limit: int = 60, offset: int = 0,
                 c: Caller = Depends(caller)) -> list[Card]:
    where, args = ["c.game = ?", "c.type != ''"], [game]
    for word in q.split():
        where.append("(c.clean_name LIKE ? OR c.text LIKE ? OR c.tags LIKE ?)")
        args += [f"%{word}%"] * 3
    if type:
        where.append("c.type = ?")
        args.append(type)
    if domain:
        where.append("c.domains LIKE ?")
        args.append(f'%"{domain}"%')
    if set:
        where.append("c.set_code = ?")
        args.append(set)
    if owned:
        where.append("EXISTS (SELECT 1 FROM copies k WHERE k.card_id = c.id)")
    sql = (CARD_SELECT + " WHERE " + " AND ".join(where) +
           " ORDER BY c.set_code, c.num, c.variant LIMIT ? OFFSET ?")
    with db() as conn:
        rows = conn.execute(sql, args + [min(max(limit, 1), 200), max(offset, 0)]).fetchall()
    return [_card(r) for r in rows]


@app.get("/api/cards/{card_id}", response_model=Card)
def card_detail(card_id: str, c: Caller = Depends(caller)) -> Card:
    with db() as conn:
        return Card(**{k: v for k, v in get_card(conn, card_id).items() if k in Card.model_fields})


class SetOut(BaseModel):
    code: str
    name: str
    released: str


@app.get("/api/sets", response_model=list[SetOut])
def list_sets(game: Game = "riftbound", c: Caller = Depends(caller)) -> list[SetOut]:
    with db() as conn:
        return [SetOut(**dict(r)) for r in
                conn.execute("SELECT code, name, released FROM sets WHERE game = ? ORDER BY released", (game,))]


@app.post("/api/catalog/sync")
async def catalog_sync(c: Caller = Depends(caller)) -> dict:
    return {"cards": await sync_catalog()}


@app.get("/api/catalog/status")
def catalog_status(c: Caller = Depends(caller)) -> dict:
    with db() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = 'catalog_synced'").fetchone()
        n = conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
    return {"synced_at": row["value"] if row else None, "cards": n}


# --- collection ----------------------------------------------------------------------------------

class CopyIn(BaseModel):
    card_id: str
    finish: str = Field(default="normal", max_length=20)
    owner_id: str | None = None
    deck_id: str | None = None
    qty: int = Field(default=1, ge=1, le=99)
    notes: str = Field(default="", max_length=500)
    unassigned: bool = False


class CopyOut(BaseModel):
    id: str
    card: Card
    finish: str
    owner_id: str | None
    owner_name: str | None
    deck_id: str | None
    deck_name: str | None
    qty: int
    notes: str
    updated_at: str


class MoveIn(BaseModel):
    qty: int = Field(default=1, ge=1, le=100_000)
    owner_id: str | None = None
    deck_id: str | None = None
    to_binder: bool = False
    unowned: bool = False


class CopyPatch(BaseModel):
    qty: int | None = Field(default=None, ge=1, le=99)
    notes: str | None = Field(default=None, max_length=500)
    finish: str | None = Field(default=None, max_length=20)


COPY_SELECT = (
    "SELECT k.id AS copy_id, k.finish, k.owner_id, u.display_name AS owner_name, k.deck_id, d.name AS deck_name, "
    "k.qty, k.notes, k.updated_at, c.*, "
    "(SELECT market FROM prices p WHERE p.card_id = c.id AND p.finish = 'normal') AS price, "
    "(SELECT market FROM prices p WHERE p.card_id = c.id AND p.finish = 'foil') AS price_foil, "
    "COALESCE((SELECT SUM(qty) FROM copies z WHERE z.card_id = c.id), 0) AS owned "
    "FROM copies k JOIN cards c ON c.id = k.card_id LEFT JOIN users u ON u.id = k.owner_id "
    "LEFT JOIN decks d ON d.id = k.deck_id"
)


def _copy(r: sqlite3.Row) -> CopyOut:
    return CopyOut(id=r["copy_id"], card=_card(r), finish=r["finish"], owner_id=r["owner_id"],
                   owner_name=r["owner_name"], deck_id=r["deck_id"], deck_name=r["deck_name"], qty=r["qty"],
                   notes=r["notes"], updated_at=r["updated_at"])


def _get_copy(conn: sqlite3.Connection, copy_id: str) -> sqlite3.Row:
    r = conn.execute(COPY_SELECT + " WHERE k.id = ?", (copy_id,)).fetchone()
    if not r:
        raise HTTPException(404, "That card isn't in the collection anymore.")
    return r


def _check_owner(conn: sqlite3.Connection, owner_id: str | None) -> None:
    if owner_id and not conn.execute("SELECT 1 FROM users WHERE id = ?", (owner_id,)).fetchone():
        raise HTTPException(400, "Unknown person.")


def _check_deck(conn: sqlite3.Connection, deck_id: str | None) -> None:
    if deck_id and not conn.execute("SELECT 1 FROM decks WHERE id = ?", (deck_id,)).fetchone():
        raise HTTPException(400, "Unknown deck.")


def _add_copies(conn: sqlite3.Connection, card_id: str, finish: str, owner_id: str | None, deck_id: str | None,
                qty: int, notes: str = "") -> str:
    """Merges into an existing stack with the same printing, finish, owner and deck."""
    r = conn.execute("SELECT id FROM copies WHERE card_id = ? AND finish = ? AND owner_id IS ? AND deck_id IS ? "
                     "AND notes = ?", (card_id, finish, owner_id, deck_id, notes)).fetchone()
    if r:
        conn.execute("UPDATE copies SET qty = qty + ?, updated_at = ? WHERE id = ?", (qty, now_iso(), r["id"]))
        return r["id"]
    cid = str(uuid.uuid4())
    conn.execute("INSERT INTO copies VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (cid, card_id, finish, owner_id, deck_id, qty, notes, now_iso(), now_iso()))
    return cid


@app.get("/api/copies", response_model=list[CopyOut])
def list_copies(owner_id: str = "", deck_id: str = "", unassigned: bool = False, q: str = "", owner: str = "",
                game: Game = "riftbound", c: Caller = Depends(caller)) -> list[CopyOut]:
    """owner_id=none (or owner=none) lists copies nobody owns; unassigned=true lists copies in no deck."""
    where, args = ["c.game = ?"], [game]
    if "none" in (owner_id, owner):
        where.append("k.owner_id IS NULL")
    elif owner_id:
        where.append("k.owner_id = ?")
        args.append(owner_id)
    if deck_id:
        where.append("k.deck_id = ?")
        args.append(deck_id)
    if unassigned:
        where.append("k.deck_id IS NULL")
    for word in q.split():
        where.append("c.clean_name LIKE ?")
        args.append(f"%{word}%")
    with db() as conn:
        rows = conn.execute(COPY_SELECT + " WHERE " + " AND ".join(where) +
                            " ORDER BY c.set_code, c.num, u.display_name", args).fetchall()
    return [_copy(r) for r in rows]


@app.post("/api/copies", response_model=CopyOut, status_code=201)
def add_copies(body: CopyIn, c: Caller = Depends(caller)) -> CopyOut:
    owner = None if body.unassigned else (body.owner_id or c.user_id)
    with db() as conn:
        card = get_card(conn, body.card_id)
        _check_owner(conn, owner)
        _check_deck(conn, body.deck_id)
        finish = "foil" if card["finishes"] == ["foil"] else body.finish
        cid = _add_copies(conn, body.card_id, finish, owner, body.deck_id, body.qty, body.notes.strip())
        _log(conn, c, f"added {body.qty}× {card['clean_name']}")
        return _copy(_get_copy(conn, cid))


@app.patch("/api/copies/{copy_id}", response_model=CopyOut)
def edit_copy(copy_id: str, body: CopyPatch, c: Caller = Depends(caller)) -> CopyOut:
    with db() as conn:
        _get_copy(conn, copy_id)
        for field, value in body.model_dump(exclude_none=True).items():
            conn.execute(f"UPDATE copies SET {field} = ?, updated_at = ? WHERE id = ?", (value, now_iso(), copy_id))
        return _copy(_get_copy(conn, copy_id))


@app.post("/api/copies/{copy_id}/move", response_model=CopyOut)
def move_copies(copy_id: str, body: MoveIn, c: Caller = Depends(caller)) -> CopyOut:
    """Hands cards to the other person and/or sleeves them into (or out of) a deck, splitting the stack if needed."""
    with db() as conn:
        r = _get_copy(conn, copy_id)
        if body.qty > r["qty"]:
            raise HTTPException(400, f"Only {r['qty']} in that stack.")
        owner = None if body.unowned else (body.owner_id or r["owner_id"])
        deck = None if body.to_binder else (body.deck_id or r["deck_id"])
        _check_owner(conn, owner)
        _check_deck(conn, deck)
        if r["qty"] == body.qty:
            conn.execute("DELETE FROM copies WHERE id = ?", (copy_id,))
        else:
            conn.execute("UPDATE copies SET qty = qty - ?, updated_at = ? WHERE id = ?", (body.qty, now_iso(), copy_id))
        new_id = _add_copies(conn, r["id"], r["finish"], owner, deck, body.qty, r["notes"])
        parts = []
        if owner != r["owner_id"]:
            if owner:
                to = conn.execute("SELECT display_name FROM users WHERE id = ?", (owner,)).fetchone()[0]
                parts.append(f"gave {body.qty}× {r['clean_name']} to {to}")
            else:
                parts.append(f"unassigned {body.qty}× {r['clean_name']}")
        if deck != r["deck_id"]:
            name = conn.execute("SELECT name FROM decks WHERE id = ?", (deck,)).fetchone()[0] if deck else "the binder"
            parts.append(f"moved {body.qty}× {r['clean_name']} to {name}")
        if parts:
            _log(conn, c, "; ".join(parts))
        return _copy(_get_copy(conn, new_id))


@app.delete("/api/copies/{copy_id}", status_code=204, response_class=Response)
def delete_copies(copy_id: str, qty: int | None = None, c: Caller = Depends(caller)) -> Response:
    with db() as conn:
        r = _get_copy(conn, copy_id)
        if qty is not None and qty > r["qty"]:
            raise HTTPException(400, f"Only {r['qty']} in that stack.")
        if qty is not None and 0 < qty < r["qty"]:
            conn.execute("UPDATE copies SET qty = qty - ?, updated_at = ? WHERE id = ?", (qty, now_iso(), copy_id))
        else:
            conn.execute("DELETE FROM copies WHERE id = ?", (copy_id,))
        _log(conn, c, f"removed {qty or r['qty']}× {r['clean_name']}")
    return Response(status_code=204)


class Summary(BaseModel):
    owner_id: str | None
    owner_name: str
    cards: int
    unique: int
    value: float


@app.get("/api/collection/summary", response_model=list[Summary])
def collection_summary(game: Game = "riftbound", c: Caller = Depends(caller)) -> list[Summary]:
    with db() as conn:
        rows = conn.execute(
            "SELECT u.id AS owner_id, u.display_name AS owner_name, COALESCE(SUM(k.qty), 0) AS cards, "
            "COUNT(DISTINCT c.clean_name) AS unique_names, "
            "COALESCE(SUM(k.qty * COALESCE(p.market, 0)), 0) AS value FROM users u "
            "LEFT JOIN copies k ON k.owner_id = u.id LEFT JOIN cards c ON c.id = k.card_id AND c.game = ? "
            "LEFT JOIN prices p ON p.card_id = k.card_id AND p.finish = k.finish "
            "GROUP BY u.id ORDER BY u.created_at", (game,)).fetchall()
        free = conn.execute(
            "SELECT NULL AS owner_id, 'Unassigned' AS owner_name, COALESCE(SUM(k.qty), 0) AS cards, "
            "COUNT(DISTINCT c.clean_name) AS unique_names, COALESCE(SUM(k.qty * COALESCE(p.market, 0)), 0) AS value "
            "FROM copies k JOIN cards c ON c.id = k.card_id AND c.game = ? "
            "LEFT JOIN prices p ON p.card_id = k.card_id AND p.finish = k.finish WHERE k.owner_id IS NULL",
            (game,)).fetchone()
    return [Summary(owner_id=r["owner_id"], owner_name=r["owner_name"], cards=r["cards"], unique=r["unique_names"],
                    value=round(r["value"], 2)) for r in [*rows, *([free] if free["cards"] else [])]]


# --- guide ---------------------------------------------------------------------------------------

class GuideDomain(BaseModel):
    name: str
    style: str
    examples: list[Card]


class Guide(BaseModel):
    basics: list[str]
    deck_rules: list[str]
    domains: list[GuideDomain]
    keywords: dict[str, str]
    rules_url: str


@app.get("/api/guide", response_model=Guide)
def guide(game: Game = "riftbound", c: Caller = Depends(caller)) -> Guide:
    """How to play: the coach's primer and glossary, plus the collection's most-owned card in each domain."""
    points = riftbound_kb.primer_points()
    deck_rules = [p for p in points if p.startswith("Deck building:")]
    domains = []
    with db() as conn:
        for name, style in riftbound_kb.DOMAINS.items():
            rows = conn.execute(
                CARD_SELECT + " WHERE c.game = ? AND c.domains = ? AND c.type IN ('Unit', 'Spell', 'Gear') "
                "AND c.id IN (SELECT card_id FROM copies) ORDER BY owned DESC, c.clean_name LIMIT 12",
                (game, json.dumps([name]))).fetchall()
            seen: dict[str, Card] = {}
            for r in rows:
                seen.setdefault(r["clean_name"], _card(r))
            domains.append(GuideDomain(name=name, style=style, examples=list(seen.values())[:4]))
    return Guide(basics=[p for p in points if p not in deck_rules],
                 deck_rules=[r.split(":", 1)[1].strip() for r in deck_rules], domains=domains,
                 keywords=riftbound_kb.KEYWORDS, rules_url=riftbound_kb.RULES_URL)


# --- decks ---------------------------------------------------------------------------------------

DeckStatus = Literal["built", "idea"]


class DeckEntry(BaseModel):
    card_id: str
    zone: Zone
    qty: int = Field(ge=1, le=12)


class DeckIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    game: Game = "riftbound"
    owner_id: str | None = None
    take_cards: bool = False  # owner picked in this edit: hand the deck's sleeved cards to the new owner
    status: DeckStatus | None = None  # None keeps the current status
    legend_id: str | None = None
    champion_id: str | None = None
    notes: str = Field(default="", max_length=4000)
    cards: list[DeckEntry] = Field(default_factory=list, max_length=200)


class DeckLine(BaseModel):
    card: Card
    zone: Zone
    qty: int
    have: int  # copies this deck can use: not sleeved in another built deck
    sleeved: int
    reserved: int  # copies sleeved in other built decks


class Problem(BaseModel):
    message: str
    card_id: str | None = None


class DeckOut(BaseModel):
    id: str
    game: str
    name: str
    owner_id: str | None
    owner_name: str | None
    status: DeckStatus
    legend: Card | None
    champion: Card | None
    notes: str
    cards: list[DeckLine]
    problems: list[Problem]
    missing: int
    value: float
    updated_at: str


class DeckSummary(BaseModel):
    id: str
    game: str
    name: str
    owner_id: str | None
    owner_name: str | None
    status: DeckStatus
    legend: Card | None
    legal: bool
    count: int
    missing: int
    updated_at: str


def _owned_by_name(conn: sqlite3.Connection, game: str, deck_id: str | None = None,
                   reserved: bool = False) -> dict[str, int]:
    """Copies per card name a deck can use: everything except copies sleeved in other built decks.
    reserved=True counts those held-back copies instead."""
    held = "k.deck_id IS NOT NULL AND k.deck_id IS NOT ? AND d.status = 'built'"
    return {r[0]: r[1] for r in conn.execute(
        "SELECT c.clean_name, SUM(k.qty) FROM copies k JOIN cards c ON c.id = k.card_id "
        f"LEFT JOIN decks d ON d.id = k.deck_id WHERE c.game = ? AND {'' if reserved else 'NOT '}({held}) "
        "GROUP BY c.clean_name", (game, deck_id))}


def _unit_price(card: dict, finish: str) -> float:
    """Market price for a finish, falling back to the other finish when that one isn't priced (e.g. foil-only cards)."""
    first, other = (card["price_foil"], card["price"]) if finish == "foil" else (card["price"], card["price_foil"])
    return first if first is not None else (other or 0.0)


def _deck_value(conn: sqlite3.Connection, deck_id: str, need: list[tuple[dict, int]]) -> float:
    """Sleeved copies count at their own printing and finish; cards not sleeved yet at the listed printing."""
    stacks: list[list] = []  # [card_id, clean_name, unit price, qty left]
    for r in conn.execute("SELECT card_id, finish, qty FROM copies WHERE deck_id = ?", (deck_id,)):
        card = get_card(conn, r["card_id"])
        stacks.append([card["id"], card["clean_name"], _unit_price(card, r["finish"]), r["qty"]])
    left = [[card, qty] for card, qty in need]
    total = 0.0
    # Same printing first, so another printing of the card doesn't take its sleeved copies.
    for same in (lambda c, s: s[0] == c["id"], lambda c, s: s[1] == c["clean_name"]):
        for line in left:
            for stack in stacks:
                if same(line[0], stack):
                    take = min(line[1], stack[3])
                    total += take * stack[2]
                    stack[3] -= take
                    line[1] -= take
    total += sum(qty * _unit_price(card, "normal") for card, qty in left)
    return round(total, 2)


def load_deck(conn: sqlite3.Connection, deck_id: str) -> DeckOut:
    d = conn.execute("SELECT d.*, u.display_name AS owner_name FROM decks d LEFT JOIN users u ON u.id = d.owner_id "
                     "WHERE d.id = ?", (deck_id,)).fetchone()
    if not d:
        raise HTTPException(404, "No deck with that id.")
    legend = get_card(conn, d["legend_id"]) if d["legend_id"] else None
    champion = get_card(conn, d["champion_id"]) if d["champion_id"] else None
    rows = conn.execute("SELECT card_id, zone, qty FROM deck_cards WHERE deck_id = ?", (deck_id,)).fetchall()
    entries = [(get_card(conn, r["card_id"]), r["zone"], r["qty"]) for r in rows]
    owned = _owned_by_name(conn, d["game"], deck_id)
    reserved = _owned_by_name(conn, d["game"], deck_id, reserved=True)
    sleeved = {r[0]: r[1] for r in conn.execute(
        "SELECT c.clean_name, SUM(k.qty) FROM copies k JOIN cards c ON c.id = k.card_id WHERE k.deck_id = ? "
        "GROUP BY c.clean_name", (deck_id,))}
    need: dict[str, int] = defaultdict(int)
    for card, _, qty in entries:
        need[card["clean_name"]] += qty
    for card in (legend, champion):
        if card:
            need[card["clean_name"]] += 1
    missing = sum(max(0, n - owned.get(name, 0)) for name, n in need.items())
    order = {"main": 0, "side": 1, "rune": 2, "battlefield": 3}
    entries.sort(key=lambda e: (order[e[1]], e[0]["energy"] if e[0]["energy"] is not None else 99, e[0]["clean_name"]))
    lines = [DeckLine(card=Card(**{k: v for k, v in card.items() if k in Card.model_fields}), zone=zone, qty=qty,
                      have=owned.get(card["clean_name"], 0), sleeved=sleeved.get(card["clean_name"], 0),
                      reserved=reserved.get(card["clean_name"], 0))
             for card, zone, qty in entries]
    problems = rules_riftbound.check(legend, champion, entries)

    def as_card(x: dict | None) -> Card | None:
        return Card(**{k: v for k, v in x.items() if k in Card.model_fields}) if x else None

    return DeckOut(id=d["id"], game=d["game"], name=d["name"], owner_id=d["owner_id"], owner_name=d["owner_name"],
                   status=d["status"], legend=as_card(legend), champion=as_card(champion), notes=d["notes"], cards=lines,
                   problems=[Problem(**p) for p in problems], missing=missing,
                   value=_deck_value(conn, deck_id, [(c, q) for c, _, q in entries] + [(x, 1) for x in (legend, champion) if x]),
                   updated_at=d["updated_at"])


def _save_deck(conn: sqlite3.Connection, deck_id: str, body: DeckIn) -> None:
    for cid in [body.legend_id, body.champion_id] + [e.card_id for e in body.cards]:
        if cid:
            get_card(conn, cid)
    if body.owner_id:
        _check_owner(conn, body.owner_id)
    old_owner = conn.execute("SELECT owner_id FROM decks WHERE id = ?", (deck_id,)).fetchone()[0]
    if body.take_cards and body.owner_id and body.owner_id != old_owner:
        # The deck's new owner takes the sleeved copies the old owner (or nobody) held; lent cards stay put.
        for r in conn.execute("SELECT * FROM copies WHERE deck_id = ? AND (owner_id IS ? OR owner_id IS NULL)",
                              (deck_id, old_owner)).fetchall():
            conn.execute("DELETE FROM copies WHERE id = ?", (r["id"],))
            _add_copies(conn, r["card_id"], r["finish"], body.owner_id, deck_id, r["qty"], r["notes"])
    if body.status:
        conn.execute("UPDATE decks SET status = ? WHERE id = ?", (body.status, deck_id))
    conn.execute("UPDATE decks SET name = ?, owner_id = ?, legend_id = ?, champion_id = ?, notes = ?, updated_at = ? "
                 "WHERE id = ?", (body.name.strip(), body.owner_id, body.legend_id, body.champion_id, body.notes,
                                  now_iso(), deck_id))
    conn.execute("DELETE FROM deck_cards WHERE deck_id = ?", (deck_id,))
    merged: dict[tuple[str, str], int] = defaultdict(int)
    for e in body.cards:
        merged[(e.card_id, e.zone)] += e.qty
    conn.executemany("INSERT INTO deck_cards VALUES (?, ?, ?, ?)",
                     [(deck_id, cid, zone, qty) for (cid, zone), qty in merged.items()])


@app.get("/api/decks", response_model=list[DeckSummary])
def list_decks(game: Game = "riftbound", c: Caller = Depends(caller)) -> list[DeckSummary]:
    with db() as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM decks WHERE game = ? ORDER BY updated_at DESC", (game,))]
        decks = [load_deck(conn, i) for i in ids]
    return [DeckSummary(id=d.id, game=d.game, name=d.name, owner_id=d.owner_id, owner_name=d.owner_name,
                        status=d.status, legend=d.legend, legal=not d.problems,
                        count=sum(x.qty for x in d.cards if x.zone == "main") + (1 if d.champion else 0),
                        missing=d.missing, updated_at=d.updated_at) for d in decks]


@app.post("/api/decks", response_model=DeckOut, status_code=201)
def create_deck(body: DeckIn, c: Caller = Depends(caller)) -> DeckOut:
    with db() as conn:
        did = str(uuid.uuid4())
        conn.execute("INSERT INTO decks (id, game, name, owner_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                     (did, body.game, body.name.strip(), body.owner_id or c.user_id, now_iso(), now_iso()))
        body.owner_id = body.owner_id or c.user_id
        _save_deck(conn, did, body)
        _log(conn, c, f"made the deck {body.name.strip()}")
        return load_deck(conn, did)


class AutoBuildIn(BaseModel):
    legend_id: str
    style: autobuild.Style = "balanced"
    owner_id: str | None = None


def _base_printings(conn: sqlite3.Connection, game: str) -> dict[str, dict]:
    cards: dict[str, dict] = {}
    for r in conn.execute("SELECT * FROM cards WHERE game = ? AND type != '' ORDER BY variant != 'base', id", (game,)):
        cards.setdefault(r["clean_name"], card_dict(r))
    return cards


@app.post("/api/decks/autobuild", response_model=DeckOut, status_code=201)
async def autobuild_deck(body: AutoBuildIn, c: Caller = Depends(caller)) -> DeckOut:
    """An Idea deck for the Legend in the chosen style, filled from usable copies first."""
    with db() as conn:
        legend = get_card(conn, body.legend_id)
    if legend["type"] != "Legend":
        raise HTTPException(400, f"{legend['clean_name']} isn't a Legend.")
    staples = await _staples_for(legend["clean_name"])
    with db() as conn:
        if body.owner_id:
            _check_owner(conn, body.owner_id)
        cards = _base_printings(conn, legend["game"])
        all_tags = {t for x in cards.values() for t in x["tags"]}
        rates = {n: r for n, (r, _) in meta.by_name(conn, staples).items()}
        champion, entries = autobuild.build(legend, cards, _owned_by_name(conn, legend["game"]), rates, body.style,
                                            all_tags)
        name = f"{legend['clean_name'].split(',')[0]} {autobuild.STYLE_LABELS[body.style]}"
        did = str(uuid.uuid4())
        owner = body.owner_id or c.user_id
        conn.execute("INSERT INTO decks (id, game, name, owner_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                     (did, legend["game"], name, owner, now_iso(), now_iso()))
        _save_deck(conn, did, DeckIn(name=name, game=legend["game"], owner_id=owner, status="idea",
                                     legend_id=legend["id"], champion_id=champion["id"] if champion else None,
                                     cards=[DeckEntry(card_id=x["id"], zone=z, qty=q) for x, z, q in entries]))
        _log(conn, c, f"auto-built the deck {name}")
        return load_deck(conn, did)


@app.get("/api/decks/{deck_id}", response_model=DeckOut)
def get_deck(deck_id: str, c: Caller = Depends(caller)) -> DeckOut:
    with db() as conn:
        return load_deck(conn, deck_id)


@app.put("/api/decks/{deck_id}", response_model=DeckOut)
def update_deck(deck_id: str, body: DeckIn, c: Caller = Depends(caller)) -> DeckOut:
    with db() as conn:
        load_deck(conn, deck_id)
        _save_deck(conn, deck_id, body)
        return load_deck(conn, deck_id)


@app.delete("/api/decks/{deck_id}", status_code=204, response_class=Response)
def delete_deck(deck_id: str, c: Caller = Depends(caller)) -> Response:
    """Sleeved copies go back to their owner's binder (copies.deck_id is ON DELETE SET NULL)."""
    with db() as conn:
        d = load_deck(conn, deck_id)
        conn.execute("DELETE FROM decks WHERE id = ?", (deck_id,))
        _log(conn, c, f"deleted the deck {d.name}")
    return Response(status_code=204)


class CoachIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    history: list[ai.Turn] = Field(default_factory=list, max_length=30)


class CoachOut(BaseModel):
    reply: str


class Pick(BaseModel):
    card: Card
    score: float
    reasons: list[str]
    have: int
    in_deck: int
    play_rate: float | None


class DeckStats(BaseModel):
    types: dict[str, int]
    curve: list[int]
    avg_energy: float | None
    interaction: int
    draw: int
    fast: int
    power_need: dict[str, int]
    runes: dict[str, int]
    warnings: list[str]


class Suggestions(BaseModel):
    stats: DeckStats
    picks: list[Pick]
    staples: list[Pick]
    tournament_decks: int | None


async def _staples(deck: DeckOut) -> dict | None:
    return await _staples_for(deck.legend.clean_name) if deck.legend else None


async def _staples_for(name: str) -> dict | None:
    with db() as conn:
        data, stale = meta.cached(conn, name)
    if stale:
        fresh = await meta.fetch(name)
        if fresh is not None:
            with db() as conn:
                meta.store(conn, name, fresh)
            data = fresh
    return data


def _suggest(conn: sqlite3.Connection, deck: DeckOut, staples: dict | None) -> tuple[Suggestions, dict[str, str]]:
    """Owned cards ranked by how well they fit the deck, plus tournament staples it lacks. Also returns who holds
    each picked card, for the coach."""
    legend = deck.legend.model_dump() if deck.legend else None
    champion = deck.champion.model_dump() if deck.champion else None
    lines = [(ln.card.model_dump(), ln.zone, ln.qty) for ln in deck.cards]
    stats = synergy.deck_stats(legend, champion, lines)
    all_tags = {t for (t,) in conn.execute("SELECT DISTINCT j.value FROM cards, json_each(cards.tags) j WHERE game = ?",
                                           (deck.game,))}
    weighted = [(c, q) for c, z, q in lines if z in ("main", "battlefield")]
    weighted += [(c, 2) for c in (legend,) if c] + [(c, 1.5) for c in (champion,) if c]
    model = synergy.DeckModel(weighted, all_tags)
    rates = meta.by_name(conn, staples)
    identity = {d for d in (legend or {}).get("domains", []) if d != "Colorless"}
    champ_tags = rules_riftbound.champion_tags(legend) if legend else set()
    in_deck: dict[str, int] = defaultdict(int)
    for c, z, q in lines:
        in_deck[c["clean_name"]] += q
    for c in (legend, champion):
        if c:
            in_deck[c["clean_name"]] += 1
    battlefields = sum(q for c, z, q in lines if z == "battlefield")
    signatures = sum(q for c, z, q in lines if z in ("main", "side") and c["supertype"] == "Signature")
    owned = _owned_by_name(conn, deck.game, deck.id)
    reserved = _owned_by_name(conn, deck.game, deck.id, reserved=True)
    names = set(owned) | {n for n, (r, _) in rates.items() if r >= 30}
    cards: dict[str, dict] = {}
    for r in conn.execute(CARD_SELECT + " WHERE c.game = ? AND c.clean_name IN (SELECT value FROM json_each(?)) "
                          "ORDER BY c.variant != 'base', c.id", (deck.game, json.dumps(sorted(names)))):
        cards.setdefault(r["clean_name"], card_dict(r))

    def eligible(c: dict) -> bool:
        if c["type"] in ("Legend", "Rune", "") or c["supertype"] == "Token" or c["clean_name"] in rules_riftbound.BANNED:
            return False
        if identity and not rules_riftbound.fits_identity(c["domains"], identity):
            return False
        if c["supertype"] == "Signature" and (signatures >= rules_riftbound.MAX_SIGNATURES or not champ_tags & set(c["tags"])):
            return False
        if c["type"] == "Battlefield" and battlefields >= rules_riftbound.BATTLEFIELDS:
            return False
        limit = 1 if c["type"] == "Battlefield" or "[Unique]" in (c["text"] or "") else rules_riftbound.MAX_COPIES
        return in_deck[c["clean_name"]] < limit

    first = (legend or {}).get("clean_name", "").split(",")[0]
    picks: list[Pick] = []
    for name, c in cards.items():
        if not eligible(c):
            continue
        score, reasons = model.score(c)
        rate = rates.get(name, (None, None))[0]
        if rate:
            score += rate / 20
            reasons.insert(0, f"in {rate:.0f}% of tournament {first} decks")
        picks.append(Pick(card=Card(**{k: v for k, v in c.items() if k in Card.model_fields}), score=round(score, 2),
                          reasons=reasons[:3], have=owned.get(name, 0), in_deck=in_deck[name], play_rate=rate))
    picks.sort(key=lambda p: (-p.score, -(p.play_rate or 0), p.card.clean_name))
    mine = [p for p in picks if p.have > 0][:30]
    staple_picks = sorted((p for p in picks if p.play_rate and p.play_rate >= 30 and not p.have
                           and not reserved.get(p.card.clean_name)),
                          key=lambda p: -(p.play_rate or 0))[:15]
    holders: dict[str, list[str]] = defaultdict(list)
    for h in conn.execute(
            "SELECT c.clean_name, COALESCE(u.display_name, 'unassigned binder') AS display_name, SUM(k.qty) AS qty "
            "FROM copies k JOIN cards c ON c.id = k.card_id LEFT JOIN users u ON u.id = k.owner_id "
            "WHERE c.game = ? GROUP BY c.clean_name, u.id", (deck.game,)):
        holders[h["clean_name"]].append(f"{h['display_name']} {h['qty']}")
    return (Suggestions(stats=DeckStats(**stats), picks=mine, staples=staple_picks,
                        tournament_decks=staples["total"] if staples else None),
            {n: ", ".join(v) for n, v in holders.items()})


@app.get("/api/decks/{deck_id}/suggestions", response_model=Suggestions)
async def deck_suggestions(deck_id: str, c: Caller = Depends(caller)) -> Suggestions:
    with db() as conn:
        deck = load_deck(conn, deck_id)
    staples = await _staples(deck)
    with db() as conn:
        return _suggest(conn, deck, staples)[0]


@app.post("/api/decks/{deck_id}/coach", response_model=CoachOut)
async def coach(deck_id: str, body: CoachIn, c: Caller = Depends(caller)) -> CoachOut:
    with db() as conn:
        deck = load_deck(conn, deck_id)
    staples = await _staples(deck)
    with db() as conn:
        sugg, holders = _suggest(conn, deck, staples)
    reply = await ai.coach(c.user_id, deck.model_dump(), sugg.model_dump(), holders, body.history, body.message)
    return CoachOut(reply=reply)


# --- web app -------------------------------------------------------------------------------------

if os.path.isdir(os.path.join(STATIC_DIR, "assets")):
    app.mount("/assets", StaticFiles(directory=os.path.join(STATIC_DIR, "assets")), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def web_app(path: str) -> FileResponse:
    if path.startswith("api/"):
        raise HTTPException(404)
    target = os.path.normpath(os.path.join(STATIC_DIR, path))
    if path and target.startswith(STATIC_DIR + os.sep) and os.path.isfile(target):
        return FileResponse(target)
    index = os.path.join(STATIC_DIR, "index.html")
    if not os.path.isfile(index):
        raise HTTPException(404, "Web app not built.")
    return FileResponse(index, headers={"Cache-Control": "no-cache"})
