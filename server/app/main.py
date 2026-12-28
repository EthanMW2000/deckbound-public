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
import string
import time
import unicodedata
import uuid
from collections import defaultdict, deque
from collections.abc import Iterator
from contextlib import asynccontextmanager, closing, contextmanager, suppress
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from itertools import groupby
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from . import (
    ai,
    autobuild,
    card_images,
    catalog,
    features,
    meta,
    oidc,
    precons,
    riftbound_kb,
    rules_riftbound,
    scryfall,
    synergy,
    table_routes,
    tabletop,
)
from .games import GAMES, Game

UTC = timezone.utc
DB_PATH = os.environ.get("DECKBOUND_DB", "/data/deckbound.db")
SESSION_DAYS = 180
SYNC_HOURS = int(os.environ.get("CATALOG_SYNC_HOURS", "24"))
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
log = logging.getLogger("deckbound-api")
image_origin: ContextVar[str] = ContextVar("image_origin", default="")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS workspaces (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('household', 'personal')),
    ai_coach_enabled INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workspace_members (
    workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL DEFAULT 'member',
    created_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, user_id)
);
CREATE INDEX IF NOT EXISTS workspace_members_user ON workspace_members(user_id);
CREATE TABLE IF NOT EXISTS invites (
    id TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL UNIQUE,
    label TEXT,
    workspace_id TEXT REFERENCES workspaces(id) ON DELETE CASCADE,
    workspace_kind TEXT NOT NULL DEFAULT 'personal' CHECK(workspace_kind IN ('household', 'personal')),
    max_uses INTEGER NOT NULL DEFAULT 1,
    uses INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT,
    created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    revoked_at TEXT,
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
    tcg_id TEXT NOT NULL DEFAULT '',
    extra TEXT NOT NULL DEFAULT '{}',
    search_name TEXT NOT NULL DEFAULT ''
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
    status TEXT NOT NULL DEFAULT 'idea',  -- built (Owned): collection-enforced, sleeved copies reserved; idea (Theory): reserves nothing
    format TEXT NOT NULL DEFAULT 'standard',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    workspace_id TEXT REFERENCES workspaces(id) ON DELETE CASCADE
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
    owner_id TEXT REFERENCES users(id),  -- derived from Owned decks; NULL for unclaimed binder stock
    deck_id TEXT REFERENCES decks(id) ON DELETE SET NULL,
    qty INTEGER NOT NULL CHECK (qty > 0),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    workspace_id TEXT REFERENCES workspaces(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS copies_card ON copies(card_id);
CREATE TABLE IF NOT EXISTS staples (legend TEXT PRIMARY KEY, fetched_at INTEGER NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    user_id TEXT,
    message TEXT NOT NULL,
    workspace_id TEXT REFERENCES workspaces(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS matches (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    game TEXT NOT NULL DEFAULT 'riftbound',
    format TEXT NOT NULL DEFAULT 'standard',
    target_score INTEGER NOT NULL DEFAULT 8,
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    first_player_seat INTEGER,
    winner_seat INTEGER,
    winner_name TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    players TEXT NOT NULL DEFAULT '[]',
    played_at TEXT NOT NULL,
    created_by TEXT REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS matches_workspace ON matches(workspace_id, played_at DESC);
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
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.executescript("BEGIN IMMEDIATE;\n" + SCHEMA + tabletop.SCHEMA)

        def columns(table: str) -> dict:
            return {r["name"]: r for r in conn.execute(f"PRAGMA table_info({table})")}

        if "status" not in columns("decks"):
            conn.execute("ALTER TABLE decks ADD COLUMN status TEXT NOT NULL DEFAULT 'built'")
        if "format" not in columns("decks"):
            conn.execute("ALTER TABLE decks ADD COLUMN format TEXT NOT NULL DEFAULT 'standard'")
        if "extra" not in columns("cards"):
            conn.execute("ALTER TABLE cards ADD COLUMN extra TEXT NOT NULL DEFAULT '{}'")
        fts_ready = conn.execute("SELECT value FROM meta WHERE key = 'cards_fts_v1'").fetchone()
        if not fts_ready:
            conn.executescript("""
                DROP TRIGGER IF EXISTS cards_ai;
                DROP TRIGGER IF EXISTS cards_ad;
                DROP TRIGGER IF EXISTS cards_au;
            """)
        if "search_name" not in columns("cards"):
            conn.execute("ALTER TABLE cards ADD COLUMN search_name TEXT NOT NULL DEFAULT ''")
        backfill = [
            (sn, r["id"])
            for r in conn.execute("SELECT id, clean_name, tags FROM cards WHERE search_name = ''")
            if (sn := catalog.card_search_name(r["clean_name"], json.loads(r["tags"] or "[]")))
        ]
        if backfill:
            conn.executemany("UPDATE cards SET search_name = ? WHERE id = ?", backfill)
        if "is_admin" not in columns("users"):
            conn.execute("ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0")
        for table in ("decks", "copies", "activity"):
            if "workspace_id" not in columns(table):
                conn.execute(f"ALTER TABLE {table} ADD COLUMN workspace_id TEXT REFERENCES workspaces(id) ON DELETE CASCADE")
        if columns("copies")["owner_id"]["notnull"]:
            copies = re.search(r"CREATE TABLE IF NOT EXISTS copies \((.*?)\n\);", SCHEMA, re.S).group(1)
            fields = "id, card_id, finish, owner_id, deck_id, qty, notes, created_at, updated_at, workspace_id"
            conn.execute(f"CREATE TABLE copies_new ({copies}\n)")
            conn.execute(f"INSERT INTO copies_new ({fields}) SELECT {fields} FROM copies")
            conn.execute("DROP TABLE copies")
            conn.execute("ALTER TABLE copies_new RENAME TO copies")
            conn.execute("CREATE INDEX copies_card ON copies(card_id)")
        _migrate_workspaces(conn)
        conn.execute("CREATE INDEX IF NOT EXISTS decks_workspace ON decks(workspace_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS copies_workspace_card ON copies(workspace_id, card_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS activity_workspace ON activity(workspace_id, id DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS cards_game_order ON cards(game, set_code, num, variant)")
        conn.execute("CREATE INDEX IF NOT EXISTS cards_game_clean ON cards(game, clean_name)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS precons_cache (
                key TEXT PRIMARY KEY,
                fetched_at INTEGER NOT NULL,
                data TEXT NOT NULL
            )
        """)
        conn.executescript("""
            CREATE VIRTUAL TABLE IF NOT EXISTS cards_fts USING fts5(
                name, clean_name, search_name, text,
                content='cards', content_rowid='rowid',
                tokenize='unicode61'
            );
        """)
        card_count = conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
        docsize_count = conn.execute("SELECT COUNT(*) FROM cards_fts_docsize").fetchone()[0]
        if not fts_ready or docsize_count != card_count:
            conn.execute("INSERT INTO cards_fts(cards_fts) VALUES('rebuild')")
            conn.execute("INSERT OR REPLACE INTO meta VALUES ('cards_fts_v1', '1')")
        conn.executescript("""
            CREATE TRIGGER IF NOT EXISTS cards_ai AFTER INSERT ON cards BEGIN
                INSERT INTO cards_fts(rowid, name, clean_name, search_name, text)
                VALUES (new.rowid, new.name, new.clean_name, new.search_name, new.text);
            END;
            CREATE TRIGGER IF NOT EXISTS cards_ad AFTER DELETE ON cards BEGIN
                INSERT INTO cards_fts(cards_fts, rowid, name, clean_name, search_name, text)
                VALUES ('delete', old.rowid, old.name, old.clean_name, old.search_name, old.text);
            END;
            CREATE TRIGGER IF NOT EXISTS cards_au AFTER UPDATE ON cards BEGIN
                INSERT INTO cards_fts(cards_fts, rowid, name, clean_name, search_name, text)
                VALUES ('delete', old.rowid, old.name, old.clean_name, old.search_name, old.text);
                INSERT INTO cards_fts(rowid, name, clean_name, search_name, text)
                VALUES (new.rowid, new.name, new.clean_name, new.search_name, new.text);
            END;
        """)
        _reconcile_all_copy_assignments(conn)
        conn.commit()
    finally:
        conn.close()


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _new_workspace(conn: sqlite3.Connection, name: str, kind: str) -> str:
    wid = str(uuid.uuid4())
    conn.execute("INSERT INTO workspaces VALUES (?, ?, ?, ?, ?)", (wid, name, kind, kind == "household", now_iso()))
    return wid


def _household(conn: sqlite3.Connection) -> str:
    saved = conn.execute("SELECT value FROM meta WHERE key = 'primary_household'").fetchone()
    if saved:
        return saved["value"]
    row = conn.execute("SELECT id FROM workspaces WHERE kind = 'household' ORDER BY created_at, id LIMIT 1").fetchone()
    wid = row["id"] if row else _new_workspace(conn, "Household", "household")
    conn.execute("INSERT INTO meta VALUES ('primary_household', ?)", (wid,))
    return wid


def _join_workspace(conn: sqlite3.Connection, uid: str, wid: str) -> None:
    conn.execute("INSERT INTO workspace_members (workspace_id, user_id, created_at) VALUES (?, ?, ?)",
                 (wid, uid, now_iso()))


def _configured_names(key: str) -> set[str] | None:
    value = os.environ.get(key)
    return None if value is None else {name.strip().lower() for name in value.split(",") if name.strip()}


def _has_admin(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM users WHERE is_admin = 1 LIMIT 1").fetchone() is not None


def _migrate_workspaces(conn: sqlite3.Connection) -> None:
    household = _household(conn)
    tables = ("decks", "copies", "activity")
    legacy = conn.execute(
        "SELECT id, username, display_name FROM users u WHERE NOT EXISTS "
        "(SELECT 1 FROM workspace_members m WHERE m.user_id = u.id)"
    ).fetchall()
    if legacy or any(conn.execute(f"SELECT 1 FROM {table} WHERE workspace_id IS NULL LIMIT 1").fetchone()
                     for table in tables):
        names = _configured_names("HOUSEHOLD_USERNAMES")
        for user in legacy:
            wid = household if names is None or user["username"].lower() in names else _new_workspace(
                conn, f"{user['display_name']}'s workspace", "personal")
            _join_workspace(conn, user["id"], wid)
        for table in tables:
            conn.execute(f"UPDATE {table} SET workspace_id = ? WHERE workspace_id IS NULL", (household,))
        for table in ("decks", "copies"):
            conn.execute(f"UPDATE {table} SET owner_id = NULL WHERE workspace_id = ? AND owner_id IN "
                         "(SELECT user_id FROM workspace_members WHERE workspace_id != ?) AND NOT EXISTS "
                         "(SELECT 1 FROM workspace_members WHERE workspace_id = ? AND user_id = owner_id)",
                         (household, household, household))
    admins = _configured_names("ADMIN_USERNAMES")
    if admins:
        conn.executemany(
            "UPDATE users SET is_admin = 1 WHERE username = ? AND EXISTS "
            "(SELECT 1 FROM workspace_members m WHERE m.user_id = users.id AND m.workspace_id = ?)",
            [(name, household) for name in admins],
        )
    elif not _has_admin(conn):
        conn.execute("UPDATE users SET is_admin = 1 WHERE id = (SELECT u.id FROM users u "
                     "JOIN workspace_members m ON m.user_id = u.id "
                     "WHERE m.workspace_id = ? ORDER BY u.created_at, u.rowid LIMIT 1)", (household,))


_catalog_lock = asyncio.Lock()


async def sync_catalog() -> int:
    async with _catalog_lock:
        cards, prices = await catalog.fetch()
        with db() as conn:
            n = catalog.store(conn, cards, prices)
    log.info("catalog synced: %d cards", n)
    return n


async def sync_magic() -> int:
    """Scryfall's bulk file is hundreds of MB: stream-parse and store off the event loop."""
    path = await scryfall.download()
    try:
        def work() -> int:
            with db() as conn:
                return scryfall.store(conn, scryfall.iter_file(path))
        return await asyncio.to_thread(work)
    finally:
        path.unlink(missing_ok=True)


SYNCS = {"riftbound": (sync_catalog, "catalog_synced"), "magic": (sync_magic, "magic_synced")}


def _warm_image_sources() -> list[str]:
    """Riftbound + owned/deck Magic cards first, then Magic catalog based on WARM_MAGIC_IMAGES (all|unique|owned)."""
    magic_scope = os.environ.get("WARM_MAGIC_IMAGES", "owned").strip().lower()
    with db() as conn:
        priority = conn.execute(
            "SELECT DISTINCT img_url FROM cards "
            "WHERE img_url != '' AND ("
            "  game = 'riftbound' "
            "  OR id IN (SELECT card_id FROM copies) "
            "  OR id IN (SELECT card_id FROM deck_cards)"
            ")"
        ).fetchall()
        urls = [r[0] for r in priority]
        if features.game_enabled("magic"):
            if magic_scope == "unique":
                extra = conn.execute(
                    "SELECT img_url FROM cards "
                    "WHERE game = 'magic' AND img_url != '' "
                    "GROUP BY CASE WHEN oracle_id != '' THEN oracle_id ELSE clean_name END"
                ).fetchall()
                urls.extend(r[0] for r in extra)
            elif magic_scope == "all":
                extra = conn.execute(
                    "SELECT DISTINCT img_url FROM cards WHERE game = 'magic' AND img_url != ''"
                ).fetchall()
                urls.extend(r[0] for r in extra)
    return urls


def _schedule_image_warm(app: FastAPI) -> None:
    if os.environ.get("WARM_CARD_IMAGES", os.environ.get("CATALOG_SYNC", "1")) != "1":
        return
    existing: asyncio.Task | None = getattr(app.state, "warm_images_task", None)
    if existing and not existing.done():
        return

    async def run() -> None:
        try:
            sources = await asyncio.to_thread(_warm_image_sources)
            await app.state.card_images.warm(sources)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - best-effort background warming
            log.warning("card image warm failed: %s", e)

    app.state.warm_images_task = asyncio.create_task(run())


async def _sync_loop() -> None:
    while True:
        waits = []
        synced_any = False
        for game, (sync, key) in SYNCS.items():
            if not features.game_enabled(game):
                continue
            with db() as conn:
                row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            age = time.time() - datetime.fromisoformat(row["value"]).timestamp() if row else float("inf")
            if age >= SYNC_HOURS * 3600:
                try:
                    await sync()
                    synced_any = True
                    age = 0
                except Exception as e:  # noqa: BLE001 - keep serving with the old catalog
                    log.warning("%s catalog sync failed: %s", game, e)
                    age = SYNC_HOURS * 3600 - 1800
            waits.append(SYNC_HOURS * 3600 - age)
        if synced_any:
            _schedule_image_warm(app)
        await asyncio.sleep(max(60, min(waits)))


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    app.state.card_images = card_images.CardImageCache(Path(DB_PATH).resolve().parent / "card-images")
    app.state.warm_images_task = None
    task = asyncio.create_task(_sync_loop()) if os.environ.get("CATALOG_SYNC", "1") == "1" else None
    _schedule_image_warm(app)
    yield
    for bg in (task, getattr(app.state, "warm_images_task", None)):
        if bg:
            bg.cancel()
            with suppress(asyncio.CancelledError):
                await bg
    await app.state.card_images.aclose()


app = FastAPI(title="deckbound-api", version="1.0", docs_url=None, redoc_url=None, lifespan=lifespan)


@app.middleware("http")
async def set_image_origin(request: Request, call_next):
    token = image_origin.set(str(request.base_url).rstrip("/"))
    try:
        return await call_next(request)
    finally:
        image_origin.reset(token)


# --- auth ----------------------------------------------------------------------------------------

class Caller(BaseModel):
    user_id: str
    username: str
    display_name: str
    workspace_id: str
    workspace_name: str
    workspace_kind: Literal["household", "personal"]
    workspace_member_count: int
    is_admin: bool
    ai_coach_enabled: bool
    secondary_household: bool
    personal_owner: bool = False


class WorkspaceOut(BaseModel):
    id: str
    name: str
    kind: Literal["household", "personal"]
    member_count: int


class Capabilities(BaseModel):
    ai_coach: bool
    catalog_sync: bool
    manage_invites: bool
    tabletop: bool = True
    games: list[Game] = Field(default_factory=lambda: list(features.enabled_games()))


class MeOut(BaseModel):
    id: str
    user_id: str
    username: str
    display_name: str
    is_admin: bool
    workspace: WorkspaceOut
    capabilities: Capabilities


def _me(c: Caller) -> MeOut:
    return MeOut(id=c.user_id, user_id=c.user_id, username=c.username, display_name=c.display_name, is_admin=c.is_admin,
                 workspace=WorkspaceOut(id=c.workspace_id, name=c.workspace_name, kind=c.workspace_kind,
                                        member_count=c.workspace_member_count),
                 capabilities=Capabilities(
                     ai_coach=c.ai_coach_enabled and features.ai_coach_enabled(),
                     catalog_sync=c.is_admin,
                     manage_invites=features.invites_enabled() and (c.is_admin or c.secondary_household or c.personal_owner),
                     tabletop=features.tabletop_enabled(),
                     games=list(features.enabled_games()),
                 ))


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
        row = conn.execute("SELECT user_id FROM sessions WHERE token_hash = ? AND expires_at > ?",
            (_token_hash(authorization[7:].strip()), int(time.time()))).fetchone()
        if not row:
            raise HTTPException(401, "Your sign-in expired; sign in again.")
        return _caller_row(conn, row["user_id"])


def admin(c: Caller = Depends(caller)) -> Caller:
    if not c.is_admin:
        raise HTTPException(403, "Administrator access required.")
    return c


def partner_inviter(c: Annotated[Caller, Depends(caller)]) -> Caller:
    if not (c.secondary_household or c.personal_owner):
        raise HTTPException(403, "A shared household or your own personal workspace is required.")
    return c


# Failed sign-ins also end up in fail2ban's caddy-auth jail (401s on /auth/login); this is the in-process backstop.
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
    user: MeOut


def _new_session(conn: sqlite3.Connection, user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO sessions VALUES (?, ?, ?, ?)",
                 (_token_hash(token), user_id, now_iso(), int(time.time()) + SESSION_DAYS * 86400))
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (int(time.time()),))
    return token


def _caller_row(conn: sqlite3.Connection, user_id: str) -> Caller:
    r = conn.execute(
        "SELECT u.id AS user_id, u.username, u.display_name, u.is_admin, w.id AS workspace_id, "
        "w.name AS workspace_name, w.kind AS workspace_kind, w.ai_coach_enabled, "
        "(w.kind = 'household' AND w.id != (SELECT value FROM meta WHERE key = 'primary_household')) AS secondary_household, "
        "(w.kind = 'personal' AND u.id = (SELECT o.user_id FROM workspace_members o WHERE o.workspace_id = w.id "
        "ORDER BY o.created_at, o.rowid LIMIT 1)) AS personal_owner, "
        "(SELECT COUNT(*) FROM workspace_members WHERE workspace_id = w.id) AS workspace_member_count "
        "FROM users u JOIN workspace_members m ON m.user_id = u.id JOIN workspaces w ON w.id = m.workspace_id "
        "WHERE u.id = ? ORDER BY m.created_at, m.workspace_id LIMIT 1", (user_id,)
    ).fetchone()
    if not r:
        raise HTTPException(403, "You don't have access to a workspace.")
    return Caller(**dict(r))


@app.post("/api/auth/signup", response_model=SessionOut, status_code=201)
def signup(body: SignupIn, request: Request) -> SessionOut:
    ip = request.client.host if request.client else "?"
    _check_login_rate(ip)
    with db() as conn:
        raw_supplied = body.signup_code.strip()
        supplied = _clean_invite_code(body.signup_code)
        invite = (
            conn.execute(
                "SELECT id, workspace_id, workspace_kind FROM invites WHERE code_hash = ? AND revoked_at IS NULL AND uses < max_uses "
                "AND (expires_at IS NULL OR julianday(expires_at) > julianday('now'))", (_token_hash(supplied),)
            ).fetchone()
            if features.invites_enabled()
            else None
        )
        code = os.environ.get("SIGNUP_CODE", "")
        code_ok = bool(code) and (
            hmac.compare_digest(supplied.encode(), code.encode())
            or hmac.compare_digest(raw_supplied.encode(), code.encode())
        )
        if not invite and not code_ok:
            _login_failures[ip].append(time.monotonic())
            raise HTTPException(403, "That invite code isn't valid.")
        if conn.execute("SELECT 1 FROM users WHERE username = ?", (body.username,)).fetchone():
            raise HTTPException(409, "That username is taken.")
        uid = str(uuid.uuid4())
        name = body.display_name.strip()
        admins = _configured_names("ADMIN_USERNAMES")
        is_admin = not invite and (body.username.lower() in admins if admins else not _has_admin(conn))
        conn.execute("INSERT INTO users (id, username, display_name, password_hash, created_at, is_admin) "
                     "VALUES (?, ?, ?, ?, ?, ?)",
                     (uid, body.username, name, hash_password(body.password), now_iso(), is_admin))
        if invite:
            kind = invite["workspace_kind"]
            workspace = invite["workspace_id"] or _new_workspace(
                conn, f"{name}'s household" if kind == "household" else f"{name}'s workspace", kind)
            conn.execute("UPDATE invites SET uses = uses + 1 WHERE id = ?", (invite["id"],))
            if invite["workspace_id"] and kind == "household":
                # A partner redeeming a solo owner's invite turns the personal workspace into a household.
                conn.execute("UPDATE workspaces SET kind = 'household', ai_coach_enabled = 1 WHERE id = ? AND kind = 'personal'", (workspace,))
        else:
            workspace = _household(conn)
        _join_workspace(conn, uid, workspace)
        return SessionOut(token=_new_session(conn, uid), user=_me(_caller_row(conn, uid)))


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
        return SessionOut(token=_new_session(conn, row["id"]), user=_me(_caller_row(conn, row["id"])))


class OidcExchangeIn(BaseModel):
    code: str = Field(min_length=1, max_length=256)


def _oidc_redirect_uri(cfg: oidc.OidcConfig, request: Request) -> str:
    return cfg.redirect_uri or f"{str(request.base_url).rstrip('/')}/api/auth/oidc/callback"


def _oidc_error_redirect(code: str, clear_cookie: bool = False) -> RedirectResponse:
    resp = RedirectResponse(f"/#oidc_error={quote(code, safe='')}", status_code=302)
    if clear_cookie:
        resp.delete_cookie(oidc.STATE_COOKIE, path="/api/auth/oidc")
    return resp


@app.get("/api/auth/oidc/config")
def oidc_config() -> dict[str, object]:
    cfg = oidc.load_config()
    return {"enabled": cfg is not None, "name": cfg.display_name if cfg else "SSO"}


@app.get("/api/auth/oidc/start")
async def oidc_start(request: Request) -> RedirectResponse:
    cfg = oidc.load_config()
    if not cfg:
        raise HTTPException(404, "SSO is not configured.")
    try:
        doc = await oidc.fetch_discovery(cfg.issuer)
        state, challenge = oidc.start_flow()
    except oidc.OidcError as exc:
        if exc.code == "too_many_requests":
            raise HTTPException(429, exc.message) from exc
        log.warning("OIDC discovery failed: %s", exc.message)
        return _oidc_error_redirect(exc.code)
    url = oidc.build_authorize_url(
        doc["authorization_endpoint"],
        cfg.client_id,
        _oidc_redirect_uri(cfg, request),
        state,
        challenge,
    )
    resp = RedirectResponse(url, status_code=302)
    resp.set_cookie(
        oidc.STATE_COOKIE,
        state,
        max_age=oidc.STATE_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/api/auth/oidc",
    )
    return resp


def _oidc_lookup_user_id(username: str) -> str | None:
    with db() as conn:
        row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
        return row["id"] if row else None


@app.get("/api/auth/oidc/callback")
async def oidc_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    cfg = oidc.load_config()
    if not cfg:
        raise HTTPException(404, "SSO is not configured.")
    if error:
        return _oidc_error_redirect("cancelled", clear_cookie=True)
    if not code:
        return _oidc_error_redirect("missing_code", clear_cookie=True)
    try:
        verifier = oidc.consume_state(state, request.cookies.get(oidc.STATE_COOKIE))
        userinfo = await oidc.exchange_code(cfg, code, verifier, _oidc_redirect_uri(cfg, request))
    except oidc.OidcError as exc:
        log.warning("OIDC callback failed (%s): %s", exc.code, exc.message)
        return _oidc_error_redirect(exc.code, clear_cookie=True)
    username = oidc.resolve_username(cfg, userinfo)
    if not username:
        return _oidc_error_redirect("no_account", clear_cookie=True)
    user_id = await asyncio.to_thread(_oidc_lookup_user_id, username)
    if not user_id:
        return _oidc_error_redirect("no_account", clear_cookie=True)
    try:
        exchange = oidc.create_exchange_code(user_id)
    except oidc.OidcError as exc:
        return _oidc_error_redirect(exc.code, clear_cookie=True)
    resp = RedirectResponse(f"/#oidc={quote(exchange, safe='')}", status_code=302)
    resp.delete_cookie(oidc.STATE_COOKIE, path="/api/auth/oidc")
    resp.set_cookie(
        oidc.EXCHANGE_COOKIE,
        exchange,
        max_age=oidc.EXCHANGE_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/api/auth/oidc",
    )
    return resp


@app.post("/api/auth/oidc/exchange", response_model=SessionOut)
def oidc_exchange(body: OidcExchangeIn, request: Request, response: Response) -> SessionOut:
    if not oidc.load_config():
        raise HTTPException(404, "SSO is not configured.")
    response.delete_cookie(oidc.EXCHANGE_COOKIE, path="/api/auth/oidc")
    user_id = oidc.consume_exchange_code(body.code.strip(), request.cookies.get(oidc.EXCHANGE_COOKIE))
    if not user_id:
        raise HTTPException(401, "SSO sign-in expired. Try again.")
    with db() as conn:
        return SessionOut(token=_new_session(conn, user_id), user=_me(_caller_row(conn, user_id)))


@app.post("/api/auth/logout", status_code=204, response_class=Response)
def logout(authorization: str | None = Header(default=None), c: Caller = Depends(caller)) -> Response:
    with db() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash((authorization or "")[7:].strip()),))
    return Response(status_code=204)


@app.get("/api/me", response_model=MeOut)
def me(c: Caller = Depends(caller)) -> MeOut:
    return _me(c)


class InviteOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, max_length=80)
    max_uses: int = Field(default=1, ge=1, le=100)
    expires_days: int = Field(default=7, ge=1, le=90)


class InviteIn(InviteOptions):
    workspace_kind: Literal["household", "personal", "new_household"] = "personal"


class InviteOut(BaseModel):
    id: str
    label: str | None
    workspace_id: str | None
    workspace_kind: Literal["household", "personal"]
    max_uses: int
    uses: int
    expires_at: str | None
    created_by: str | None
    revoked_at: str | None
    created_at: str


class InviteCreated(InviteOut):
    code: str


INVITE_FIELDS = "id, label, workspace_id, workspace_kind, max_uses, uses, expires_at, created_by, revoked_at, created_at"


def _require_invites() -> None:
    if not features.invites_enabled():
        raise HTTPException(404, "Invites are disabled on this server.")


@app.get("/api/admin/invites", response_model=list[InviteOut])
def list_invites(c: Caller = Depends(admin), _: None = Depends(_require_invites)) -> list[InviteOut]:
    with db() as conn:
        return _list_invites(conn, c.workspace_id, include_unbound=True)


def _list_invites(conn: sqlite3.Connection, workspace_id: str, *, include_unbound: bool = False) -> list[InviteOut]:
    return [InviteOut(**dict(r)) for r in conn.execute(
        f"SELECT {INVITE_FIELDS} FROM invites WHERE workspace_id = ? OR (? AND workspace_id IS NULL) "
        "ORDER BY created_at DESC, rowid DESC", (workspace_id, include_unbound))]


@app.post("/api/admin/invites", response_model=InviteCreated, status_code=201)
def create_invite(body: InviteIn, c: Caller = Depends(admin), _: None = Depends(_require_invites)) -> InviteCreated:
    if body.workspace_kind == "new_household" and body.max_uses != 1:
        raise HTTPException(422, "A new household invite is single-use.")
    with db() as conn:
        workspace = _household(conn) if body.workspace_kind == "household" else None
        kind = "personal" if body.workspace_kind == "personal" else "household"
        return _insert_invite(conn, body, workspace, kind, c.user_id)


_INVITE_ALPHABET = string.ascii_letters + string.digits


def _new_invite_code(length: int = 32) -> str:
    return "".join(secrets.choice(_INVITE_ALPHABET) for _ in range(length))


def _clean_invite_code(value: str) -> str:
    return "".join(ch for ch in value if not ch.isspace() and unicodedata.category(ch) not in ("Cf", "Cc"))


def _insert_invite(conn: sqlite3.Connection, body: InviteOptions, workspace: str | None, kind: str,
                   user_id: str) -> InviteCreated:
    code = _new_invite_code()
    iid = str(uuid.uuid4())
    expires = (datetime.now(UTC) + timedelta(days=body.expires_days)).isoformat(timespec="seconds")
    conn.execute("INSERT INTO invites (id, code_hash, label, workspace_id, workspace_kind, max_uses, expires_at, "
                 "created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (iid, _token_hash(code), (body.label or "").strip() or None, workspace, kind,
                  body.max_uses, expires, user_id, now_iso()))
    row = conn.execute(f"SELECT {INVITE_FIELDS} FROM invites WHERE id = ?", (iid,)).fetchone()
    return InviteCreated(code=code, **dict(row))


@app.delete("/api/admin/invites/{invite_id}", status_code=204, response_class=Response)
def revoke_invite(invite_id: str, c: Caller = Depends(admin), _: None = Depends(_require_invites)) -> Response:
    return _revoke_invite(invite_id, c.workspace_id, include_unbound=True)


def _revoke_invite(invite_id: str, workspace_id: str, *, include_unbound: bool = False) -> Response:
    with db() as conn:
        result = conn.execute("UPDATE invites SET revoked_at = COALESCE(revoked_at, ?) "
                              "WHERE id = ? AND (workspace_id = ? OR (? AND workspace_id IS NULL))",
                              (now_iso(), invite_id, workspace_id, include_unbound))
        if not result.rowcount:
            raise HTTPException(404, "No invite with that id.")
    return Response(status_code=204)


class AdminWorkspaceOut(WorkspaceOut):
    ai_coach_enabled: bool
    members: list[str]
    created_at: str


class AdminWorkspaceIn(BaseModel):
    ai_coach_enabled: bool


def _admin_workspaces(conn: sqlite3.Connection, workspace_id: str | None = None) -> list[AdminWorkspaceOut]:
    rows = conn.execute(
        "SELECT w.id, w.name, w.kind, w.ai_coach_enabled, w.created_at, "
        "(SELECT json_group_array(display_name) FROM (SELECT u.display_name FROM workspace_members m "
        " JOIN users u ON u.id = m.user_id WHERE m.workspace_id = w.id ORDER BY m.created_at, m.rowid)) AS members "
        "FROM workspaces w WHERE ? IS NULL OR w.id = ? ORDER BY w.created_at, w.rowid", (workspace_id, workspace_id))
    out = []
    for r in rows:
        members = json.loads(r["members"])
        out.append(AdminWorkspaceOut(id=r["id"], name=r["name"], kind=r["kind"], member_count=len(members),
                                     ai_coach_enabled=bool(r["ai_coach_enabled"]), members=members,
                                     created_at=r["created_at"]))
    return out


@app.get("/api/admin/workspaces", response_model=list[AdminWorkspaceOut])
def list_admin_workspaces(c: Caller = Depends(admin)) -> list[AdminWorkspaceOut]:
    with db() as conn:
        return _admin_workspaces(conn)


@app.patch("/api/admin/workspaces/{workspace_id}", response_model=AdminWorkspaceOut)
def update_admin_workspace(workspace_id: str, body: AdminWorkspaceIn,
                           c: Caller = Depends(admin)) -> AdminWorkspaceOut:
    with db() as conn:
        if not conn.execute("UPDATE workspaces SET ai_coach_enabled = ? WHERE id = ?",
                            (int(body.ai_coach_enabled), workspace_id)).rowcount:
            raise HTTPException(404, "No workspace with that id.")
        return _admin_workspaces(conn, workspace_id)[0]


@app.get("/api/workspace/invites", response_model=list[InviteOut])
def list_workspace_invites(c: Annotated[Caller, Depends(partner_inviter)], _: None = Depends(_require_invites)) -> list[InviteOut]:
    with db() as conn:
        return _list_invites(conn, c.workspace_id)


@app.post("/api/workspace/invites", response_model=InviteCreated, status_code=201)
def create_workspace_invite(body: InviteOptions, c: Annotated[Caller, Depends(partner_inviter)], _: None = Depends(_require_invites)) -> InviteCreated:
    with db() as conn:
        return _insert_invite(conn, body, c.workspace_id, "household", c.user_id)


@app.delete("/api/workspace/invites/{invite_id}", status_code=204, response_class=Response)
def revoke_workspace_invite(invite_id: str, c: Annotated[Caller, Depends(partner_inviter)], _: None = Depends(_require_invites)) -> Response:
    return _revoke_invite(invite_id, c.workspace_id)


@app.get("/health")
def health() -> dict:
    with db() as conn:
        conn.execute("SELECT 1")
    return {"ok": True}


@app.get("/api/features")
def server_features() -> dict:
    return {
        "ai_coach": features.ai_coach_enabled(),
        "tabletop": features.tabletop_enabled(),
        "invites": features.invites_enabled(),
        "oidc": oidc.load_config() is not None,
        "games": list(features.enabled_games()),
    }


class Person(BaseModel):
    id: str
    display_name: str


@app.get("/api/people", response_model=list[Person])
def people(c: Caller = Depends(caller)) -> list[Person]:
    with db() as conn:
        return [Person(id=r["id"], display_name=r["display_name"])
                for r in conn.execute("SELECT u.id, u.display_name FROM users u JOIN workspace_members m ON m.user_id = u.id "
                                      "WHERE m.workspace_id = ? ORDER BY u.created_at, u.rowid", (c.workspace_id,))]


def _log(conn: sqlite3.Connection, c: Caller, message: str) -> None:
    conn.execute("INSERT INTO activity (at, user_id, message, workspace_id) VALUES (?, ?, ?, ?)",
                 (now_iso(), c.user_id, message, c.workspace_id))


class Activity(BaseModel):
    at: str
    who: str
    message: str


@app.get("/api/activity", response_model=list[Activity])
def activity(c: Caller = Depends(caller)) -> list[Activity]:
    with db() as conn:
        rows = conn.execute("SELECT a.at, COALESCE(u.display_name, '') AS who, a.message FROM activity a "
                            "LEFT JOIN users u ON u.id = a.user_id WHERE a.workspace_id = ? ORDER BY a.id DESC LIMIT 100",
                            (c.workspace_id,)).fetchall()
    return [Activity(**dict(r)) for r in rows]


# --- catalog -------------------------------------------------------------------------------------

class Card(BaseModel):
    id: str
    game: Game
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
    extra: dict = Field(default_factory=dict)
    price: float | None = None
    price_foil: float | None = None
    price_etched: float | None = None
    owned: int = 0


CARD_SELECT = (
    "SELECT c.*, (SELECT market FROM prices p WHERE p.card_id = c.id AND p.finish = 'normal') AS price, "
    "(SELECT market FROM prices p WHERE p.card_id = c.id AND p.finish = 'foil') AS price_foil, "
    "(SELECT market FROM prices p WHERE p.card_id = c.id AND p.finish = 'etched') AS price_etched, "
    "COALESCE((SELECT SUM(qty) FROM copies k WHERE k.workspace_id = ? AND k.card_id = c.id), 0) AS owned FROM cards c"
)


def card_dict(r: sqlite3.Row) -> dict:
    d = dict(r)
    for k, default in (("domains", "[]"), ("tags", "[]"), ("finishes", "[]"), ("extra", "{}")):
        d[k] = json.loads(d[k] or default)
    if source := d["img_url"]:
        card_id = quote(d["id"], safe="")
        d["img_url"] = f"{image_origin.get()}/api/card-images/{card_id}?v={card_images.source_key(source)[:16]}"
    return d


def _card(r: sqlite3.Row) -> Card:
    return Card(**{k: v for k, v in card_dict(r).items() if k in Card.model_fields})


def get_card(conn: sqlite3.Connection, workspace_id: str, card_id: str) -> dict:
    r = conn.execute(CARD_SELECT + " WHERE c.id = ?", (workspace_id, card_id)).fetchone()
    if not r:
        raise HTTPException(404, "No card with that id.")
    return card_dict(r)


@app.get("/api/cards", response_model=list[Card])
def search_cards(q: str = "", type: str = "", domain: str = "", set: str = "", owned: bool = False,
                 game: Game = "riftbound", limit: int = 60, offset: int = 0,
                 c: Caller = Depends(caller)) -> list[Card]:
    where, args = ["c.game = ?", "c.type != ''"], [c.workspace_id, game]
    fts_terms: list[str] = []
    for word in q.split():
        tokens = re.findall(r"[A-Za-z0-9]+", word)
        if tokens and all(len(t) >= 2 for t in tokens) and re.fullmatch(r"[A-Za-z0-9'\-]+", word):
            fts_terms.extend(f'"{t}"*' for t in tokens)
        elif key := catalog.search_key(word):
            where.append("(c.search_name LIKE ? OR c.text LIKE ?)")
            args += [f"%{key}%", f"%{word}%"]
        else:
            where.append("c.text LIKE ?")
            args.append(f"%{word}%")
    if fts_terms:
        where.append("c.rowid IN (SELECT rowid FROM cards_fts WHERE cards_fts MATCH ?)")
        args.append(" ".join(fts_terms))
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
        where.append("EXISTS (SELECT 1 FROM copies k WHERE k.workspace_id = ? AND k.card_id = c.id)")
        args.append(c.workspace_id)
    sql = (CARD_SELECT + " WHERE " + " AND ".join(where) +
           " ORDER BY c.set_code, c.num, c.variant LIMIT ? OFFSET ?")
    with db() as conn:
        rows = conn.execute(sql, args + [min(max(limit, 1), 200), max(offset, 0)]).fetchall()
    return [_card(r) for r in rows]


@app.get("/api/cards/{card_id}", response_model=Card)
def card_detail(card_id: str, c: Caller = Depends(caller)) -> Card:
    with db() as conn:
        return Card(**{k: v for k, v in get_card(conn, c.workspace_id, card_id).items() if k in Card.model_fields})


class AdjustIn(BaseModel):
    delta: Literal[-1, 1]


@app.post("/api/cards/{card_id}/adjust", response_model=Card)
def adjust_card(card_id: str, body: AdjustIn, c: Caller = Depends(caller)) -> Card:
    """One-tap +/- from the card grid: adds to the binder, removes binder copies before sleeved deck copies."""
    with db() as conn:
        card = get_card(conn, c.workspace_id, card_id)
        finishes = card["finishes"]
        finish = "normal" if not finishes or "normal" in finishes else finishes[0]
        if body.delta > 0:
            keep_id = _add_copies(conn, c.workspace_id, card_id, finish, None, None, 1)
            _log(conn, c, f"added 1× {card['clean_name']}")
        else:
            r = conn.execute(
                "SELECT id, qty FROM copies WHERE workspace_id = ? AND card_id = ? "
                "ORDER BY deck_id IS NOT NULL, notes != '', finish != ?, updated_at DESC, id LIMIT 1",
                (c.workspace_id, card_id, finish)).fetchone()
            if not r:
                raise HTTPException(409, f"No copies of {card['clean_name']} to remove.")
            if r["qty"] > 1:
                conn.execute("UPDATE copies SET qty = qty - 1, updated_at = ? WHERE workspace_id = ? AND id = ?",
                             (now_iso(), c.workspace_id, r["id"]))
                keep_id = r["id"]
            else:
                conn.execute("DELETE FROM copies WHERE workspace_id = ? AND id = ?", (c.workspace_id, r["id"]))
                keep_id = None
            _log(conn, c, f"removed 1× {card['clean_name']}")
        _reconcile_copy_assignments(conn, c.workspace_id, card["game"], keep_id=keep_id)
        return _card(conn.execute(CARD_SELECT + " WHERE c.id = ?", (c.workspace_id, card_id)).fetchone())


def _image_source(card_id: str) -> str:
    with closing(sqlite3.connect(DB_PATH, timeout=10)) as conn:
        row = conn.execute("SELECT img_url FROM cards WHERE id = ?", (card_id,)).fetchone()
    if not row or not row[0]:
        raise HTTPException(404, "No image for that card.")
    return row[0]


@app.get("/api/card-images/{card_id}", response_class=FileResponse)
async def card_image(request: Request, source: str = Depends(_image_source)) -> FileResponse:
    try:
        path, media_type = await request.app.state.card_images.get(source)
    except (card_images.ImageUnavailable, httpx.HTTPError, TimeoutError, OSError) as exc:
        log.warning("card image unavailable: %s", exc)
        raise HTTPException(502, "Card image unavailable.") from exc
    cache_control = ("public, max-age=31536000, immutable"
                     if request.query_params.get("v") == card_images.source_key(source)[:16]
                     else "public, max-age=86400")
    return FileResponse(path, media_type=media_type,
                        headers={"Cache-Control": cache_control, "X-Content-Type-Options": "nosniff"})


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
async def catalog_sync(c: Caller = Depends(admin)) -> dict:
    """Refreshes enabled game catalogs; a failure in one game doesn't hold back the other."""
    out: dict = {"cards": {}, "errors": {}}
    for game, (sync, _) in SYNCS.items():
        if not features.game_enabled(game):
            continue
        try:
            out["cards"][game] = await sync()
        except Exception as e:  # noqa: BLE001 - report per game, don't lose the other game's refresh
            log.warning("%s catalog sync failed: %s", game, e)
            out["errors"][game] = "sync failed"
    if out["cards"]:
        _schedule_image_warm(app)
    return out


@app.get("/api/catalog/status")
def catalog_status(c: Caller = Depends(caller)) -> dict:
    with db() as conn:
        synced = {r[0]: r[1] for r in conn.execute("SELECT key, value FROM meta WHERE key IN ('catalog_synced', 'magic_synced')")}
        counts = {r[0]: r[1] for r in conn.execute("SELECT game, COUNT(*) FROM cards GROUP BY game")}
    return {"games": {game: {"synced_at": synced.get(key), "cards": counts.get(game, 0)}
                      for game, (_, key) in SYNCS.items() if features.game_enabled(game)}}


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
    "(SELECT market FROM prices p WHERE p.card_id = c.id AND p.finish = 'etched') AS price_etched, "
    "COALESCE((SELECT SUM(qty) FROM copies z WHERE z.workspace_id = k.workspace_id AND z.card_id = c.id), 0) AS owned "
    "FROM copies k JOIN cards c ON c.id = k.card_id LEFT JOIN users u ON u.id = k.owner_id "
    "LEFT JOIN decks d ON d.id = k.deck_id AND d.workspace_id = k.workspace_id"
)


def _copy(r: sqlite3.Row) -> CopyOut:
    return CopyOut(id=r["copy_id"], card=_card(r), finish=r["finish"], owner_id=r["owner_id"],
                   owner_name=r["owner_name"], deck_id=r["deck_id"], deck_name=r["deck_name"], qty=r["qty"],
                   notes=r["notes"], updated_at=r["updated_at"])


def _get_copy(conn: sqlite3.Connection, workspace_id: str, copy_id: str) -> sqlite3.Row:
    r = conn.execute(COPY_SELECT + " WHERE k.workspace_id = ? AND k.id = ?", (workspace_id, copy_id)).fetchone()
    if not r:
        raise HTTPException(404, "That card isn't in the collection anymore.")
    return r


def _check_owner(conn: sqlite3.Connection, workspace_id: str, owner_id: str | None) -> None:
    if owner_id is not None and not conn.execute("SELECT 1 FROM workspace_members WHERE workspace_id = ? AND user_id = ?",
                                                (workspace_id, owner_id)).fetchone():
        raise HTTPException(400, "Unknown person.")


def _check_deck(conn: sqlite3.Connection, workspace_id: str, deck_id: str | None, game: Game | None = None) -> str | None:
    if deck_id is None:
        return
    row = conn.execute("SELECT d.game, d.status, m.user_id AS owner_id FROM decks d LEFT JOIN workspace_members m "
                       "ON m.workspace_id = d.workspace_id AND m.user_id = d.owner_id "
                       "WHERE d.workspace_id = ? AND d.id = ?", (workspace_id, deck_id)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown deck.")
    if game is not None and row["game"] != game:
        raise HTTPException(400, "The card and deck must be for the same game.")
    return row["owner_id"] if row["status"] == "built" else None


def _check_deck_placement(conn: sqlite3.Connection, workspace_id: str, deck_id: str, owner: str | None,
                          card_name: str, qty: int) -> None:
    if owner is None:
        raise HTTPException(409, "Only an Owned deck with an owner can hold physical copies. Choose the binder instead.")
    listed, sleeved = conn.execute(
        "WITH target AS (SELECT id, legend_id, champion_id FROM decks WHERE workspace_id = ? AND id = ?), "
        "slots AS (SELECT dc.card_id, dc.qty FROM deck_cards dc JOIN target t ON t.id = dc.deck_id "
        "UNION ALL SELECT legend_id, 1 FROM target UNION ALL SELECT champion_id, 1 FROM target) "
        "SELECT (SELECT COALESCE(SUM(s.qty), 0) FROM slots s JOIN cards c ON c.id = s.card_id WHERE c.clean_name = ?), "
        "(SELECT COALESCE(SUM(k.qty), 0) FROM copies k JOIN target t ON t.id = k.deck_id "
        "JOIN cards c ON c.id = k.card_id WHERE k.workspace_id = ? AND c.clean_name = ?)",
        (workspace_id, deck_id, card_name, workspace_id, card_name)).fetchone()
    remaining = max(0, listed - sleeved)
    if qty > remaining:
        slots = "slot" if remaining == 1 else "slots"
        raise HTTPException(409, f"This deck has {remaining} open {slots} for {card_name}. "
                                "Reduce the quantity or choose the binder.")


def _add_copies(conn: sqlite3.Connection, workspace_id: str, card_id: str, finish: str, owner_id: str | None, deck_id: str | None,
                qty: int, notes: str = "") -> str:
    """Merges into an existing stack with the same printing, finish, owner and deck."""
    r = conn.execute("SELECT id FROM copies WHERE workspace_id = ? AND card_id = ? AND finish = ? "
                     "AND owner_id IS ? AND deck_id IS ? AND notes = ?",
                     (workspace_id, card_id, finish, owner_id, deck_id, notes)).fetchone()
    if r:
        conn.execute("UPDATE copies SET qty = qty + ?, updated_at = ? WHERE workspace_id = ? AND id = ?",
                     (qty, now_iso(), workspace_id, r["id"]))
        return r["id"]
    cid = str(uuid.uuid4())
    conn.execute("INSERT INTO copies (id, card_id, finish, owner_id, deck_id, qty, notes, created_at, updated_at, "
                 "workspace_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (cid, card_id, finish, owner_id, deck_id, qty, notes, now_iso(), now_iso(), workspace_id))
    return cid


@app.get("/api/copies", response_model=list[CopyOut])
def list_copies(owner_id: str = "", deck_id: str = "", unassigned: bool = False, q: str = "", owner: str = "",
                game: Game = "riftbound", sort: Literal["catalog", "newest", "price_asc", "price_desc"] = "catalog",
                c: Caller = Depends(caller)) -> list[CopyOut]:
    """owner_id=none (or owner=none) lists copies nobody owns; unassigned=true lists copies in no deck."""
    where, args = ["k.workspace_id = ?", "c.game = ?"], [c.workspace_id, game]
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
    for word in catalog.search_key(q).split():
        where.append("c.search_name LIKE ?")
        args.append(f"%{word}%")
    order = "c.set_code, c.num, u.display_name"
    if sort == "newest":
        order = f"k.updated_at DESC, k.created_at DESC, {order}, k.id"
    elif sort != "catalog":
        direction = "ASC" if sort == "price_asc" else "DESC"
        order = ("(SELECT p.market FROM prices p WHERE p.card_id = k.card_id AND p.finish = k.finish) "
                 f"{direction} NULLS LAST, {order}, k.id")
    with db() as conn:
        if deck_id:
            _check_deck(conn, c.workspace_id, deck_id)
        rows = conn.execute(COPY_SELECT + " WHERE " + " AND ".join(where) + " ORDER BY " + order, args).fetchall()
    return [_copy(r) for r in rows]


@app.post("/api/copies", response_model=CopyOut, status_code=201)
def add_copies(body: CopyIn, c: Caller = Depends(caller)) -> CopyOut:
    with db() as conn:
        card = get_card(conn, c.workspace_id, body.card_id)
        _check_owner(conn, c.workspace_id, body.owner_id)
        deck_owner = _check_deck(conn, c.workspace_id, body.deck_id, card["game"])
        if body.deck_id is not None:
            _check_deck_placement(conn, c.workspace_id, body.deck_id, deck_owner, card["clean_name"], body.qty)
        finish = card["finishes"][0] if len(card["finishes"]) == 1 else body.finish  # e.g. foil- or etched-only printings
        cid = _add_copies(conn, c.workspace_id, body.card_id, finish, deck_owner, body.deck_id,
                          body.qty, body.notes.strip())
        if deck_owner is not None:
            _reconcile_copy_assignments(conn, c.workspace_id, card["game"], keep_id=cid)
        copy = _copy(_get_copy(conn, c.workspace_id, cid))
        _log(conn, c, f"added {body.qty}× {card['clean_name']}")
        return copy


@app.patch("/api/copies/{copy_id}", response_model=CopyOut)
def edit_copy(copy_id: str, body: CopyPatch, c: Caller = Depends(caller)) -> CopyOut:
    with db() as conn:
        r = _get_copy(conn, c.workspace_id, copy_id)
        for field, value in body.model_dump(exclude_none=True).items():
            conn.execute(f"UPDATE copies SET {field} = ?, updated_at = ? WHERE workspace_id = ? AND id = ?",
                         (value, now_iso(), c.workspace_id, copy_id))
        _reconcile_copy_assignments(conn, c.workspace_id, r["game"], keep_id=copy_id)
        return _copy(_get_copy(conn, c.workspace_id, copy_id))


@app.post("/api/copies/{copy_id}/move", response_model=CopyOut)
def move_copies(copy_id: str, body: MoveIn, c: Caller = Depends(caller)) -> CopyOut:
    """Moves physical copies between an Owned deck and the binder, splitting the stack if needed."""
    with db() as conn:
        r = _get_copy(conn, c.workspace_id, copy_id)
        if body.qty > r["qty"]:
            raise HTTPException(400, f"Only {r['qty']} in that stack.")
        deck = None if body.to_binder else (body.deck_id or r["deck_id"])
        _check_owner(conn, c.workspace_id, body.owner_id)
        owner = _check_deck(conn, c.workspace_id, deck, r["game"])
        if body.deck_id is not None and body.deck_id != deck:
            _check_deck(conn, c.workspace_id, body.deck_id, r["game"])
        if deck == r["deck_id"]:
            return _copy(r)
        if deck is not None:
            _check_deck_placement(conn, c.workspace_id, deck, owner, r["clean_name"], body.qty)
        if r["qty"] == body.qty:
            conn.execute("DELETE FROM copies WHERE workspace_id = ? AND id = ?", (c.workspace_id, copy_id))
        else:
            conn.execute("UPDATE copies SET qty = qty - ?, updated_at = ? WHERE workspace_id = ? AND id = ?",
                         (body.qty, now_iso(), c.workspace_id, copy_id))
        new_id = _add_copies(conn, c.workspace_id, r["id"], r["finish"], owner, deck, body.qty, r["notes"])
        _reconcile_copy_assignments(conn, c.workspace_id, r["game"], keep_id=new_id)
        copy = _copy(_get_copy(conn, c.workspace_id, new_id))
        _log(conn, c, f"moved {body.qty}× {r['clean_name']} to {copy.deck_name or 'the binder'}")
        return copy


@app.delete("/api/copies/{copy_id}", status_code=204, response_class=Response)
def delete_copies(copy_id: str, qty: int | None = None, c: Caller = Depends(caller)) -> Response:
    with db() as conn:
        r = _get_copy(conn, c.workspace_id, copy_id)
        if qty is not None and qty > r["qty"]:
            raise HTTPException(400, f"Only {r['qty']} in that stack.")
        if qty is not None and 0 < qty < r["qty"]:
            conn.execute("UPDATE copies SET qty = qty - ?, updated_at = ? WHERE workspace_id = ? AND id = ?",
                         (qty, now_iso(), c.workspace_id, copy_id))
            keep_id = copy_id
        else:
            conn.execute("DELETE FROM copies WHERE workspace_id = ? AND id = ?", (c.workspace_id, copy_id))
            keep_id = None
        _reconcile_copy_assignments(conn, c.workspace_id, r["game"], keep_id=keep_id)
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
            "WITH workspace_copies AS ("
            "SELECT k.owner_id, k.card_id, k.finish, k.qty, c.clean_name "
            "FROM copies k JOIN cards c ON c.id = k.card_id "
            "WHERE k.workspace_id = ? AND c.game = ? AND k.owner_id IS NOT NULL) "
            "SELECT u.id AS owner_id, u.display_name AS owner_name, COALESCE(SUM(k.qty), 0) AS cards, "
            "COUNT(DISTINCT k.clean_name) AS unique_names, "
            "COALESCE(SUM(k.qty * COALESCE(p.market, 0)), 0) AS value FROM workspace_members m "
            "JOIN users u ON u.id = m.user_id LEFT JOIN workspace_copies k ON k.owner_id = u.id "
            "LEFT JOIN prices p ON p.card_id = k.card_id AND p.finish = k.finish "
            "WHERE m.workspace_id = ? GROUP BY u.id ORDER BY u.created_at, u.rowid",
            (c.workspace_id, game, c.workspace_id)).fetchall()
        free = conn.execute(
            "SELECT NULL AS owner_id, 'Unassigned' AS owner_name, COALESCE(SUM(k.qty), 0) AS cards, "
            "COUNT(DISTINCT c.clean_name) AS unique_names, COALESCE(SUM(k.qty * COALESCE(p.market, 0)), 0) AS value "
            "FROM copies k JOIN cards c ON c.id = k.card_id AND c.game = ? "
            "LEFT JOIN prices p ON p.card_id = k.card_id AND p.finish = k.finish "
            "WHERE k.workspace_id = ? AND k.owner_id IS NULL",
            (game, c.workspace_id)).fetchone()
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
    if game != "riftbound":
        raise HTTPException(400, "The guide is only available for Riftbound.")
    points = riftbound_kb.primer_points()
    deck_rules = [p for p in points if p.startswith("Deck building:")]
    domains = []
    with db() as conn:
        for name, style in riftbound_kb.DOMAINS.items():
            rows = conn.execute(
                CARD_SELECT + " WHERE c.game = ? AND c.domains = ? AND c.type IN ('Unit', 'Spell', 'Gear') "
                "AND c.id IN (SELECT card_id FROM copies WHERE workspace_id = ?) "
                "ORDER BY owned DESC, c.clean_name LIMIT 12",
                (c.workspace_id, game, json.dumps([name]), c.workspace_id)).fetchall()
            seen: dict[str, Card] = {}
            for r in rows:
                seen.setdefault(r["clean_name"], _card(r))
            domains.append(GuideDomain(name=name, style=style, examples=list(seen.values())[:4]))
    return Guide(basics=[p for p in points if p not in deck_rules],
                 deck_rules=[r.split(":", 1)[1].strip() for r in deck_rules], domains=domains,
                 keywords=riftbound_kb.KEYWORDS, rules_url=riftbound_kb.RULES_URL)


# --- decks ---------------------------------------------------------------------------------------

DeckStatus = Literal["built", "idea"]
MAX_DECK_LINES = 200


class DeckEntry(BaseModel):
    card_id: str
    zone: str
    qty: int = Field(ge=1)


class DeckIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    game: Game | None = None
    format: str | None = None
    owner_id: str | None = None
    status: DeckStatus | None = None  # None keeps the current status
    legend_id: str | None = None
    champion_id: str | None = None
    notes: str = Field(default="", max_length=4000)
    cards: list[DeckEntry] = Field(default_factory=list, max_length=MAX_DECK_LINES)


class FriendHave(BaseModel):
    name: str
    qty: int


class DeckLine(BaseModel):
    card: Card
    zone: str
    qty: int
    have: int  # copies this deck can use: not sleeved in another Owned deck
    sleeved: int
    reserved: int  # copies sleeved in other Owned decks
    friends: list[FriendHave] = []  # only for cards this deck is short on


def _friends_have(conn: sqlite3.Connection, workspace_id: str, game: str, names: set[str]) -> dict[str, list[FriendHave]]:
    """Spare copies other workspaces on this server hold: binder stock not sleeved in or claimed by a deck."""
    if not names:
        return {}
    rows = conn.execute(
        "SELECT c.clean_name, k.workspace_id, SUM(k.qty) AS qty FROM copies k JOIN cards c ON c.id = k.card_id "
        "WHERE k.workspace_id != ? AND k.deck_id IS NULL AND k.owner_id IS NULL AND c.game = ? "
        f"AND c.clean_name IN ({','.join('?' * len(names))}) GROUP BY c.clean_name, k.workspace_id",
        (workspace_id, game, *sorted(names))).fetchall()
    members: dict[str, list[str]] = defaultdict(list)
    for r in conn.execute("SELECT m.workspace_id, u.display_name FROM workspace_members m JOIN users u ON u.id = m.user_id "
                          "WHERE m.workspace_id != ? ORDER BY m.created_at, u.display_name", (workspace_id,)):
        members[r[0]].append(r[1])
    out: dict[str, list[FriendHave]] = defaultdict(list)
    for r in rows:
        if members[r["workspace_id"]]:
            out[r["clean_name"]].append(FriendHave(name=" & ".join(members[r["workspace_id"]]), qty=r["qty"]))
    for have in out.values():
        have.sort(key=lambda f: (-f.qty, f.name.lower()))
    return out


@app.get("/api/cards/{card_id}/friends", response_model=list[FriendHave])
def card_friends(card_id: str, c: Caller = Depends(caller)) -> list[FriendHave]:
    with db() as conn:
        card = get_card(conn, c.workspace_id, card_id)
        return _friends_have(conn, c.workspace_id, card["game"], {card["clean_name"]}).get(card["clean_name"], [])


class Problem(BaseModel):
    message: str
    card_id: str | None = None


class DeckOut(BaseModel):
    id: str
    game: Game
    format: str
    name: str
    owner_id: str | None
    owner_name: str | None
    status: DeckStatus
    collection_verified: bool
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
    game: Game
    format: str
    name: str
    owner_id: str | None
    owner_name: str | None
    status: DeckStatus
    collection_verified: bool
    legend: Card | None
    legal: bool | None
    count: int
    missing: int
    updated_at: str


def _owned_by_name(conn: sqlite3.Connection, workspace_id: str, game: str, deck_id: str | None = None,
                   reserved: bool = False) -> dict[str, int]:
    """Copies per card name a deck can use: everything except copies sleeved in other Owned decks.
    reserved=True counts those held-back copies instead."""
    held = "k.deck_id IS NOT NULL AND k.deck_id IS NOT ? AND d.status = 'built'"
    return {r[0]: r[1] for r in conn.execute(
        "SELECT c.clean_name, SUM(k.qty) FROM copies k JOIN cards c ON c.id = k.card_id "
        "LEFT JOIN decks d ON d.id = k.deck_id AND d.workspace_id = k.workspace_id "
        f"WHERE k.workspace_id = ? AND c.game = ? AND {'' if reserved else 'NOT '}({held}) "
        "GROUP BY c.clean_name", (workspace_id, game, deck_id))}


def _unit_price(card: dict, finish: str) -> float:
    """Market price for a finish, falling back to the others when that one isn't priced (e.g. foil-only cards)."""
    prices = {"normal": card.get("price"), "foil": card.get("price_foil"), "etched": card.get("price_etched")}
    if prices.get(finish) is not None:
        return prices[finish]
    return next((p for p in prices.values() if p is not None), 0.0)


def _set_copy_assignment(conn: sqlite3.Connection, row: sqlite3.Row, qty: int,
                         owner: str | None, deck: str | None) -> None:
    conn.execute("UPDATE copies SET qty = ?, owner_id = ?, deck_id = ?, updated_at = ? WHERE id = ? AND workspace_id = ?",
                 (qty, owner, deck, now_iso(), row["id"], row["workspace_id"]))


def _split_copy_assignment(conn: sqlite3.Connection, row: sqlite3.Row, qty: int,
                           owner: str | None, deck: str | None) -> None:
    conn.execute("INSERT INTO copies (id, card_id, finish, owner_id, deck_id, qty, notes, created_at, updated_at, workspace_id) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (str(uuid.uuid4()), row["card_id"], row["finish"], owner, deck, qty, row["notes"],
                  row["created_at"], now_iso(), row["workspace_id"]))


def _merge_duplicate_copies(conn: sqlite3.Connection, workspace_id: str, game: Game,
                            keep_id: str | None = None) -> None:
    rows = conn.execute(
        "SELECT k.id, k.card_id, k.finish, k.owner_id, k.deck_id, k.notes, k.qty, k.created_at, k.updated_at "
        "FROM copies k JOIN cards c ON c.id = k.card_id "
        "WHERE k.workspace_id = ? AND c.game = ? "
        "ORDER BY k.created_at, k.id", (workspace_id, game),
    ).fetchall()
    groups: dict[tuple, list[sqlite3.Row]] = defaultdict(list)
    for row in rows:
        groups[(row["card_id"], row["finish"], row["owner_id"], row["deck_id"], row["notes"])].append(row)
    for stack in groups.values():
        if len(stack) < 2:
            continue
        keeper = next((r for r in stack if r["id"] == keep_id), stack[0])
        conn.execute(
            "UPDATE copies SET qty = ?, created_at = ?, updated_at = ? WHERE workspace_id = ? AND id = ?",
            (sum(r["qty"] for r in stack), min(r["created_at"] for r in stack),
             max(r["updated_at"] for r in stack), workspace_id, keeper["id"]),
        )
        drop = [r["id"] for r in stack if r["id"] != keeper["id"]]
        marks = ",".join("?" * len(drop))
        conn.execute(f"DELETE FROM copies WHERE workspace_id = ? AND id IN ({marks})", (workspace_id, *drop))


def _reconcile_copy_assignments(conn: sqlite3.Connection, workspace_id: str, game: Game,
                                keep_id: str | None = None) -> None:
    decks = dict(conn.execute(
        "SELECT d.id, d.owner_id FROM decks d JOIN workspace_members m "
        "ON m.workspace_id = d.workspace_id AND m.user_id = d.owner_id "
        "WHERE d.workspace_id = ? AND d.game = ? AND d.status = 'built' ORDER BY d.created_at, d.id",
        (workspace_id, game)).fetchall())
    by_printing: dict[tuple[str, str], int] = defaultdict(int)
    by_name: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for did, printing, name, qty in conn.execute(
        "WITH built AS (SELECT d.* FROM decks d JOIN workspace_members m "
        "ON m.workspace_id = d.workspace_id AND m.user_id = d.owner_id "
        "WHERE d.workspace_id = ? AND d.game = ? AND d.status = 'built'), "
        "slots AS (SELECT b.id, dc.card_id, dc.qty FROM built b JOIN deck_cards dc ON dc.deck_id = b.id "
        "UNION ALL SELECT id, legend_id, 1 FROM built UNION ALL SELECT id, champion_id, 1 FROM built) "
        "SELECT s.id, c.id, c.clean_name, SUM(s.qty) FROM slots s JOIN cards c ON c.id = s.card_id "
        "GROUP BY s.id, c.id", (workspace_id, game)):
        by_printing[did, printing] = qty
        by_name[did][name] += qty
    sleeved = conn.execute(
        "SELECT k.*, c.clean_name FROM copies k JOIN cards c ON c.id = k.card_id "
        "WHERE k.workspace_id = ? AND c.game = ? AND k.deck_id IS NOT NULL "
        "ORDER BY k.card_id, k.finish, k.created_at, k.id", (workspace_id, game)).fetchall()
    kept: dict[str, int] = defaultdict(int)
    # Match exact printings first, in the same finish order as deck valuation.
    for exact in (True, False):
        for row in sleeved:
            did, name, printing = row["deck_id"], row["clean_name"], row["card_id"]
            if did not in decks:
                continue
            demand = by_printing[did, printing] if exact else by_name[did][name]
            take = min(demand, row["qty"] - kept[row["id"]])
            if exact:
                by_printing[did, printing] -= take
            by_name[did][name] -= take
            kept[row["id"]] += take
    for row in sleeved:
        qty, did = kept[row["id"]], row["deck_id"]
        if not qty:
            _set_copy_assignment(conn, row, row["qty"], None, None)
        elif qty != row["qty"]:
            _set_copy_assignment(conn, row, qty, decks[did], did)
            _split_copy_assignment(conn, row, row["qty"] - qty, None, None)
        elif row["owner_id"] != decks[did]:
            _set_copy_assignment(conn, row, qty, decks[did], did)

    groups: list[tuple[list[sqlite3.Row], dict[str | None, int]]] = []
    pools: dict[str, deque[dict[str | None, int]]] = defaultdict(deque)
    binder = conn.execute(
        "SELECT k.*, c.clean_name FROM copies k JOIN cards c ON c.id = k.card_id "
        "WHERE k.workspace_id = ? AND c.game = ? AND k.deck_id IS NULL "
        "ORDER BY k.created_at, k.card_id, k.finish, k.notes, k.id", (workspace_id, game))
    for _, group in groupby(binder, key=lambda r: (r["created_at"], r["card_id"], r["finish"], r["notes"])):
        rows = list(group)
        desired: dict[str | None, int] = {None: sum(r["qty"] for r in rows)}
        groups.append((rows, desired))
        pools[rows[0]["clean_name"]].append(desired)
    for did, owner in decks.items():
        for name, qty in by_name[did].items():
            pool = pools[name]
            while qty and pool:
                desired = pool[0]
                take = min(qty, desired[None])
                desired[owner] = desired.get(owner, 0) + take
                desired[None] -= take
                qty -= take
                if not desired[None]:
                    pool.popleft()
    for rows, desired in groups:
        _apply_binder_assignments(conn, rows, desired)
    _merge_duplicate_copies(conn, workspace_id, game, keep_id=keep_id)


def _apply_binder_assignments(conn: sqlite3.Connection, rows: list[sqlite3.Row], desired: dict[str | None, int]) -> None:
    # Keep matches before moving anything, so an unchanged inventory retains its existing stack IDs.
    unmatched = []
    for row in rows:
        owner = row["owner_id"]
        keep = min(row["qty"], desired.get(owner, 0))
        if keep:
            desired[owner] -= keep
            if keep < row["qty"]:
                _set_copy_assignment(conn, row, keep, owner, None)
        if keep < row["qty"]:
            unmatched.append((row, keep, row["qty"] - keep))
    for row, keep, qty in unmatched:
        for owner, needed in desired.items():
            take = min(qty, needed)
            if not take:
                continue
            if keep:
                _split_copy_assignment(conn, row, take, owner, None)
            else:
                _set_copy_assignment(conn, row, take, owner, None)
            keep += take
            qty -= take
            desired[owner] -= take
            if not qty:
                break


def _reconcile_all_copy_assignments(conn: sqlite3.Connection) -> None:
    for workspace_id, game in conn.execute(
        "SELECT DISTINCT k.workspace_id, c.game FROM copies k JOIN cards c ON c.id = k.card_id"
    ).fetchall():
        _reconcile_copy_assignments(conn, workspace_id, game)


def _deck_value(conn: sqlite3.Connection, workspace_id: str, deck_id: str, need: list[tuple[dict, int]]) -> float:
    """Sleeved copies count at their own printing and finish; cards not sleeved yet at the listed printing."""
    stacks: list[list] = []  # [card_id, clean_name, unit price, qty left]
    for r in conn.execute("SELECT card_id, finish, SUM(qty) AS qty FROM copies WHERE workspace_id = ? AND deck_id = ? "
                          "GROUP BY card_id, finish ORDER BY card_id, finish",
                          (workspace_id, deck_id)):
        card = get_card(conn, workspace_id, r["card_id"])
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


def load_deck(conn: sqlite3.Connection, workspace_id: str, deck_id: str) -> DeckOut:
    d = conn.execute("SELECT d.*, u.display_name AS owner_name FROM decks d LEFT JOIN users u ON u.id = d.owner_id "
                     "WHERE d.workspace_id = ? AND d.id = ?", (workspace_id, deck_id)).fetchone()
    if not d:
        raise HTTPException(404, "No deck with that id.")
    legend = get_card(conn, workspace_id, d["legend_id"]) if d["legend_id"] else None
    champion = get_card(conn, workspace_id, d["champion_id"]) if d["champion_id"] else None
    rows = conn.execute("SELECT card_id, zone, qty FROM deck_cards WHERE deck_id = ?", (deck_id,)).fetchall()
    entries = [(get_card(conn, workspace_id, r["card_id"]), r["zone"], r["qty"]) for r in rows]
    owned = _owned_by_name(conn, workspace_id, d["game"], deck_id)
    reserved = _owned_by_name(conn, workspace_id, d["game"], deck_id, reserved=True)
    sleeved_rows = conn.execute(
        "SELECT c.clean_name, SUM(k.qty) "
        "FROM copies k JOIN cards c ON c.id = k.card_id WHERE k.workspace_id = ? AND k.deck_id = ? GROUP BY c.clean_name",
        (workspace_id, deck_id)).fetchall()
    sleeved = {r[0]: r[1] for r in sleeved_rows}
    need: dict[str, int] = defaultdict(int)
    for card, _, qty in entries:
        need[card["clean_name"]] += qty
    for card in (legend, champion):
        if card:
            need[card["clean_name"]] += 1
    missing = sum(max(0, n - owned.get(name, 0)) for name, n in need.items())
    friends = _friends_have(conn, workspace_id, d["game"], {name for name, n in need.items() if n > owned.get(name, 0)})
    config = GAMES[d["game"]]
    order = {zone: i for i, zone in enumerate(config.deck_zones)}
    entries.sort(key=lambda e: (order[e[1]], e[0]["energy"] if e[0]["energy"] is not None else 99, e[0]["clean_name"]))
    lines = [DeckLine(card=Card(**{k: v for k, v in card.items() if k in Card.model_fields}), zone=zone, qty=qty,
                      have=owned.get(card["clean_name"], 0), sleeved=sleeved.get(card["clean_name"], 0),
                      reserved=reserved.get(card["clean_name"], 0), friends=friends.get(card["clean_name"], []))
             for card, zone, qty in entries]
    problems = config.validate_deck(legend, champion, entries) if config.validate_deck else []

    def as_card(x: dict | None) -> Card | None:
        return Card(**{k: v for k, v in x.items() if k in Card.model_fields}) if x else None

    return DeckOut(id=d["id"], game=d["game"], format=d["format"], name=d["name"],
                   owner_id=d["owner_id"], owner_name=d["owner_name"],
                   status=d["status"], collection_verified=d["status"] == "built" and missing == 0,
                   legend=as_card(legend), champion=as_card(champion), notes=d["notes"], cards=lines,
                   problems=[Problem(**p) for p in problems], missing=missing,
                   value=_deck_value(conn, workspace_id, deck_id,
                                     [(c, q) for c, _, q in entries] + [(x, 1) for x in (legend, champion) if x]),
                   updated_at=d["updated_at"])


def _save_deck(conn: sqlite3.Connection, workspace_id: str, deck_id: str, body: DeckIn) -> None:
    deck = conn.execute("SELECT game, format, status, legend_id, champion_id FROM decks WHERE workspace_id = ? AND id = ?",
                        (workspace_id, deck_id)).fetchone()
    if not deck:
        raise HTTPException(404, "Unknown deck.")
    game = deck["game"]
    if body.game is not None and body.game != game:
        raise HTTPException(400, "A deck's game cannot be changed.")
    config = GAMES[game]
    deck_format = body.format if body.format is not None else deck["format"]
    if deck_format not in config.formats:
        raise HTTPException(422, f"Invalid deck format for {game}; choose from {', '.join(config.formats)}.")
    if game != "riftbound" and (body.legend_id is not None or body.champion_id is not None):
        raise HTTPException(422, "Legend and Champion are only available for Riftbound decks.")
    for entry in body.cards:
        if entry.zone not in config.deck_zones:
            raise HTTPException(422, f"Invalid deck zone for {game}; choose from {', '.join(config.deck_zones)}.")
        if entry.qty > config.entry_qty_limit:
            raise HTTPException(422, f"Deck entry quantity cannot exceed {config.entry_qty_limit} for {game}.")
    cards_by_id: dict[str, dict] = {}
    for cid in [body.legend_id, body.champion_id] + [e.card_id for e in body.cards]:
        if cid is not None:
            if cid not in cards_by_id:
                cards_by_id[cid] = get_card(conn, workspace_id, cid)
            if cards_by_id[cid]["game"] != game:
                raise HTTPException(400, "The card and deck must be for the same game.")
    effective_status = body.status or deck["status"]
    check_names: set[str] = set()
    if effective_status == "built":
        need: dict[str, int] = defaultdict(int)
        for entry in body.cards:
            need[cards_by_id[entry.card_id]["clean_name"]] += entry.qty
        for cid in (body.legend_id, body.champion_id):
            if cid is not None:
                need[cards_by_id[cid]["clean_name"]] += 1
        if deck["status"] == "built":
            old_need: dict[str, int] = defaultdict(int)
            for row in conn.execute("SELECT card_id, qty FROM deck_cards WHERE deck_id = ?", (deck_id,)).fetchall():
                old_need[get_card(conn, workspace_id, row["card_id"])["clean_name"]] += row["qty"]
            for cid in (deck["legend_id"], deck["champion_id"]):
                if cid is not None:
                    old_need[get_card(conn, workspace_id, cid)["clean_name"]] += 1
            check_names = {name for name, qty in need.items() if qty > old_need.get(name, 0)}
        else:
            check_names = set(need)
        owned = _owned_by_name(conn, workspace_id, game, deck_id)
        short = [(name, qty - owned.get(name, 0)) for name, qty in need.items()
                 if name in check_names and qty > owned.get(name, 0)]
        if short:
            detail = ", ".join(f"{qty}× {name}" for name, qty in sorted(short))
            raise HTTPException(409, "Owned decks can only use copies available in the workspace collection. "
                                f"Short: {detail}.")
    _check_owner(conn, workspace_id, body.owner_id)
    if body.status:
        conn.execute("UPDATE decks SET status = ? WHERE workspace_id = ? AND id = ?", (body.status, workspace_id, deck_id))
    conn.execute("UPDATE decks SET name = ?, owner_id = ?, legend_id = ?, champion_id = ?, notes = ?, format = ?, "
                 "updated_at = ? WHERE workspace_id = ? AND id = ?", (body.name.strip(), body.owner_id, body.legend_id,
                    body.champion_id, body.notes, deck_format, now_iso(), workspace_id, deck_id))
    conn.execute("DELETE FROM deck_cards WHERE deck_id = ?", (deck_id,))
    merged: dict[tuple[str, str], int] = defaultdict(int)
    for e in body.cards:
        merged[(e.card_id, e.zone)] += e.qty
    conn.executemany("INSERT INTO deck_cards VALUES (?, ?, ?, ?)",
                     [(deck_id, cid, zone, qty) for (cid, zone), qty in merged.items()])
    _reconcile_copy_assignments(conn, workspace_id, game)


@app.get("/api/decks", response_model=list[DeckSummary])
def list_decks(game: Game = "riftbound", c: Caller = Depends(caller)) -> list[DeckSummary]:
    with db() as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM decks WHERE workspace_id = ? AND game = ? "
                                         "ORDER BY updated_at DESC", (c.workspace_id, game))]
        decks = [load_deck(conn, c.workspace_id, i) for i in ids]
    return [DeckSummary(id=d.id, game=d.game, format=d.format, name=d.name, owner_id=d.owner_id, owner_name=d.owner_name,
                        status=d.status, collection_verified=d.collection_verified, legend=d.legend,
                        legal=not d.problems if GAMES[d.game].validate_deck else None,
                        count=sum(x.qty for x in d.cards if x.zone in GAMES[d.game].counted_deck_zones)
                        + (1 if d.champion else 0),
                        missing=d.missing, updated_at=d.updated_at) for d in decks]


@app.post("/api/decks", response_model=DeckOut, status_code=201)
def create_deck(body: DeckIn, c: Caller = Depends(caller)) -> DeckOut:
    with db() as conn:
        did = str(uuid.uuid4())
        game = body.game or "riftbound"
        if "owner_id" not in body.model_fields_set:
            body.owner_id = c.user_id
        _check_owner(conn, c.workspace_id, body.owner_id)
        conn.execute("INSERT INTO decks (id, game, format, name, owner_id, status, created_at, updated_at, workspace_id) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (did, game, GAMES[game].default_format, body.name.strip(), body.owner_id,
                      body.status or "idea", now_iso(), now_iso(), c.workspace_id))
        _save_deck(conn, c.workspace_id, did, body)
        _log(conn, c, f"made the deck {body.name.strip()}")
        return load_deck(conn, c.workspace_id, did)


class AutoBuildIn(BaseModel):
    legend_id: str
    game: Game = "riftbound"
    style: autobuild.Style = "balanced"
    owner_id: str | None = None


def _base_printings(conn: sqlite3.Connection, game: str) -> dict[str, dict]:
    cards: dict[str, dict] = {}
    for r in conn.execute("SELECT * FROM cards WHERE game = ? AND type != '' ORDER BY variant != 'base', id", (game,)):
        cards.setdefault(r["clean_name"], card_dict(r))
    return cards


@app.post("/api/decks/autobuild", response_model=DeckOut, status_code=201)
async def autobuild_deck(body: AutoBuildIn, c: Caller = Depends(caller)) -> DeckOut:
    """A Theory deck for the Legend in the chosen style, filled from usable copies first."""
    if body.game != "riftbound":
        raise HTTPException(400, "Autobuild is only available for Riftbound.")
    with db() as conn:
        legend = get_card(conn, c.workspace_id, body.legend_id)
        if legend["game"] != "riftbound":
            raise HTTPException(400, "Autobuild is only available for Riftbound.")
        _check_owner(conn, c.workspace_id, body.owner_id)
    if legend["type"] != "Legend":
        raise HTTPException(400, f"{legend['clean_name']} isn't a Legend.")
    staples = await _staples_for(legend["clean_name"])
    with db() as conn:
        _check_owner(conn, c.workspace_id, body.owner_id)
        cards = _base_printings(conn, legend["game"])
        all_tags = {t for x in cards.values() for t in x["tags"]}
        rates = {n: r for n, (r, _) in meta.by_name(conn, staples).items()}
        champion, entries = autobuild.build(legend, cards, _owned_by_name(conn, c.workspace_id, legend["game"]),
                                            rates, body.style, all_tags)
        name = f"{legend['clean_name'].split(',')[0]} {autobuild.STYLE_LABELS[body.style]}"
        did = str(uuid.uuid4())
        owner = body.owner_id or c.user_id
        conn.execute("INSERT INTO decks (id, game, name, owner_id, created_at, updated_at, workspace_id) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)", (did, legend["game"], name, owner, now_iso(), now_iso(), c.workspace_id))
        _save_deck(conn, c.workspace_id, did, DeckIn(name=name, game=legend["game"], owner_id=owner, status="idea",
                                     legend_id=legend["id"], champion_id=champion["id"] if champion else None,
                                     cards=[DeckEntry(card_id=x["id"], zone=z, qty=q) for x, z, q in entries]))
        _log(conn, c, f"auto-built the deck {name}")
        return load_deck(conn, c.workspace_id, did)


@app.get("/api/decks/{deck_id}", response_model=DeckOut)
def get_deck(deck_id: str, c: Caller = Depends(caller)) -> DeckOut:
    with db() as conn:
        return load_deck(conn, c.workspace_id, deck_id)


@app.put("/api/decks/{deck_id}", response_model=DeckOut)
def update_deck(deck_id: str, body: DeckIn, c: Caller = Depends(caller)) -> DeckOut:
    with db() as conn:
        _save_deck(conn, c.workspace_id, deck_id, body)
        return load_deck(conn, c.workspace_id, deck_id)


@app.delete("/api/decks/{deck_id}", status_code=204, response_class=Response)
def delete_deck(deck_id: str, c: Caller = Depends(caller)) -> Response:
    """Return the deck's cards to the shared binder."""
    with db() as conn:
        d = load_deck(conn, c.workspace_id, deck_id)
        if conn.execute("SELECT 1 FROM copies WHERE deck_id = ? AND workspace_id IS NOT ? LIMIT 1",
                        (deck_id, c.workspace_id)).fetchone():
            raise HTTPException(409, "This deck has an inconsistent inventory link.")
        conn.execute("UPDATE copies SET deck_id = NULL WHERE workspace_id = ? AND deck_id = ?", (c.workspace_id, deck_id))
        conn.execute("DELETE FROM decks WHERE workspace_id = ? AND id = ?", (c.workspace_id, deck_id))
        _reconcile_copy_assignments(conn, c.workspace_id, d.game)
        _log(conn, c, f"deleted the deck {d.name}")
    return Response(status_code=204)


class CoachIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    history: list[ai.Turn] = Field(default_factory=list, max_length=30)


class CoachLineOut(ai.ChangeLine):
    name: str


class CoachChangeOut(BaseModel):
    op: Literal["add", "remove", "swap"]
    add: CoachLineOut | None
    remove: CoachLineOut | None


class CoachOut(BaseModel):
    reply: str
    revision: str
    changes: list[CoachChangeOut]


class CoachApplyIn(ai.ProposedChanges):
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")


class CoachApplyOut(BaseModel):
    deck: DeckOut
    revision: str


def _coach_lines(deck: DeckOut) -> dict[tuple[str, str], int]:
    return {(line.card.id, line.zone): line.qty for line in deck.cards}


def _coach_revision(deck: DeckOut) -> str:
    shape = [deck.id, deck.status, deck.format, deck.legend.id if deck.legend else None,
             deck.champion.id if deck.champion else None, sorted(_coach_lines(deck).items())]
    return hashlib.sha256(json.dumps(shape).encode()).hexdigest()


def _stage_coach_change(conn: sqlite3.Connection, deck: DeckOut, lines: dict[tuple[str, str], int],
                        change: ai.DeckChange) -> CoachChangeOut:
    allowed_zones = tuple(
        z for z in GAMES[deck.game].deck_zones
        if not (deck.game == "magic" and deck.format != "commander" and z == "commander")
    )

    def named(line: ai.ChangeLine | None) -> CoachLineOut | None:
        if line is None:
            return None
        row = conn.execute("SELECT name FROM cards WHERE id = ? AND game = ?", (line.card_id, deck.game)).fetchone()
        if not row or line.zone not in allowed_zones:
            raise HTTPException(422, "A proposed card or zone is not available for this deck.")
        return CoachLineOut(**line.model_dump(), name=row["name"])

    remove, add = named(change.remove), named(change.add)
    revised = lines.copy()
    if remove:
        key = (remove.card_id, remove.zone)
        remaining = revised.get(key, 0) - remove.qty
        if remaining < 0:
            raise HTTPException(409, f"Not enough {remove.name} in the specified zone.")
        if remaining:
            revised[key] = remaining
        else:
            del revised[key]
    if add:
        key = (add.card_id, add.zone)
        qty = revised.get(key, 0) + add.qty
        if qty > GAMES[deck.game].entry_qty_limit:
            raise HTTPException(422, f"Too many copies of {add.name} in the specified zone.")
        revised[key] = qty
    if revised == lines:
        raise HTTPException(422, "The proposed change would not affect the deck.")
    if len(revised) > MAX_DECK_LINES:
        raise HTTPException(422, f"A deck can have at most {MAX_DECK_LINES} distinct lines.")
    lines.clear()
    lines.update(revised)
    return CoachChangeOut(op=change.op, add=add, remove=remove)


class Pick(BaseModel):
    card: Card
    score: float
    reasons: list[str]
    have: int
    in_deck: int
    can_add: bool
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


def _suggest(conn: sqlite3.Connection, workspace_id: str, deck: DeckOut,
             staples: dict | None) -> tuple[Suggestions, dict[str, str]]:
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
    owned = _owned_by_name(conn, workspace_id, deck.game, deck.id)
    reserved = _owned_by_name(conn, workspace_id, deck.game, deck.id, reserved=True)
    names = set(owned) | {n for n, (r, _) in rates.items() if r >= 30}
    cards: dict[str, dict] = {}
    for r in conn.execute(CARD_SELECT + " WHERE c.game = ? AND c.clean_name IN (SELECT value FROM json_each(?)) "
                          "ORDER BY c.variant != 'base', c.id", (workspace_id, deck.game, json.dumps(sorted(names)))):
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
                          reasons=reasons[:3], have=owned.get(name, 0), in_deck=in_deck[name],
                          can_add=deck.status != "built" or owned.get(name, 0) > in_deck[name], play_rate=rate))
    picks.sort(key=lambda p: (-p.score, -(p.play_rate or 0), p.card.clean_name))
    mine = [p for p in picks if p.have > 0][:30]
    staple_picks = sorted((p for p in picks if p.play_rate and p.play_rate >= 30 and not p.have
                           and not reserved.get(p.card.clean_name)),
                          key=lambda p: -(p.play_rate or 0))[:15]
    holders: dict[str, list[str]] = defaultdict(list)
    for h in conn.execute(
            "SELECT c.clean_name, COALESCE(u.display_name, 'unassigned binder') AS display_name, SUM(k.qty) AS qty "
            "FROM copies k JOIN cards c ON c.id = k.card_id LEFT JOIN users u ON u.id = k.owner_id "
            "WHERE k.workspace_id = ? AND c.game = ? GROUP BY c.clean_name, u.id", (workspace_id, deck.game)):
        holders[h["clean_name"]].append(f"{h['display_name']} {h['qty']}")
    return (Suggestions(stats=DeckStats(**stats), picks=mine, staples=staple_picks,
                        tournament_decks=staples["total"] if staples else None),
            {n: ", ".join(v) for n, v in holders.items()})


@app.get("/api/decks/{deck_id}/suggestions", response_model=Suggestions)
async def deck_suggestions(deck_id: str, c: Caller = Depends(caller)) -> Suggestions:
    with db() as conn:
        deck = load_deck(conn, c.workspace_id, deck_id)
    if deck.game != "riftbound":
        raise HTTPException(400, "Deck suggestions are only available for Riftbound.")
    staples = await _staples(deck)
    with db() as conn:
        return _suggest(conn, c.workspace_id, deck, staples)[0]


def _coach_collection(conn: sqlite3.Connection, caller: Caller, deck: DeckOut, query: ai.CollectionSearch) -> dict:
    where = ["c.game = ?", "EXISTS (SELECT 1 FROM copies k WHERE k.workspace_id = ? AND k.card_id = c.id)"]
    args = [deck.game, caller.workspace_id]
    for column, value in (("clean_name", query.name), ("text", query.text)):
        if value.strip():
            where.append(f"instr(lower(c.{column}), lower(?)) > 0")
            args.append(value.strip())
    if query.type.strip():
        where.append("instr(lower(c.type), lower(?)) > 0" if deck.game == "magic" else "lower(c.type) = lower(?)")
        args.append(query.type.strip())
    if query.domain.strip():
        where.append("EXISTS (SELECT 1 FROM json_each(c.domains) WHERE lower(value) = lower(?))")
        args.append(query.domain.strip())
    if query.deck.strip():
        where.append(
            "EXISTS (SELECT 1 FROM decks d WHERE d.workspace_id = ? AND d.game = ? "
            "AND instr(lower(d.name), lower(?)) > 0 AND ("
            "  EXISTS (SELECT 1 FROM cards x WHERE x.id IN (d.legend_id, d.champion_id) AND x.clean_name = c.clean_name) "
            "  OR EXISTS (SELECT 1 FROM deck_cards dc JOIN cards x ON x.id = dc.card_id WHERE dc.deck_id = d.id AND x.clean_name = c.clean_name) "
            "  OR EXISTS (SELECT 1 FROM copies k WHERE k.workspace_id = d.workspace_id AND k.deck_id = d.id AND k.card_id = c.id)"
            "))"
        )
        args.extend((caller.workspace_id, deck.game, query.deck.strip()))
    for cost, maximum in (("c.energy", query.max_energy), ("COALESCE(c.power, 0)", query.max_power)):
        if maximum is not None:
            where.append(f"{cost} <= ?")
            args.append(maximum)
    rows = conn.execute(
        "SELECT c.id AS card_id, c.name, c.clean_name, c.type, c.supertype, c.domains, c.energy, c.power, c.might, c.tags, c.text, c.extra "
        "FROM cards c WHERE " + " AND ".join(where) + " ORDER BY c.clean_name, c.id LIMIT 21 OFFSET ?",
        (*args, query.offset),
    ).fetchall()
    household = caller.workspace_kind == "household"
    owner_column = ", u.display_name AS owner" if household else ""
    owner_join = ("LEFT JOIN workspace_members m ON m.workspace_id = k.workspace_id AND m.user_id = k.owner_id "
                  "LEFT JOIN users u ON u.id = m.user_id " if household else "")
    owner_group = ", u.id" if household else ""
    page = rows[:20]
    price_map = _coach_prices(conn, [r["card_id"] for r in page])
    friends_map = _friends_have(conn, caller.workspace_id, deck.game, {r["clean_name"] for r in page})
    cards = []
    for row in page:
        card = dict(row)
        clean_name = card.pop("clean_name")
        extra = json.loads(card.pop("extra") or "{}")
        card["domains"] = json.loads(row["domains"])
        card["tags"] = json.loads(row["tags"])
        card["text"] = (row["text"] if deck.game == "magic" else ai.plain(row["text"]))[:1200]
        if deck.game == "magic":
            if extra.get("mana_cost"):
                card["mana_cost"] = extra["mana_cost"]
            if extra.get("power") is not None and extra.get("toughness") is not None:
                card["power_toughness"] = f"{extra['power']}/{extra['toughness']}"
            if extra.get("loyalty") is not None:
                card["loyalty"] = extra["loyalty"]
        card["locations"] = [dict(stack) for stack in conn.execute(
            "SELECT k.finish, SUM(k.qty) AS qty, d.name AS deck, d.status AS deck_status, "
            f"COALESCE(d.id = ?, 0) AS in_this_deck{owner_column} FROM copies k "
            "LEFT JOIN decks d ON d.id = k.deck_id AND d.workspace_id = k.workspace_id "
            f"{owner_join}WHERE k.workspace_id = ? AND k.card_id = ? "
            f"GROUP BY k.finish, d.id{owner_group} ORDER BY k.finish, d.name, d.id{owner_group}",
            (deck.id, caller.workspace_id, row["card_id"]),
        )]
        card["owned_qty"] = sum(stack["qty"] for stack in card["locations"])
        card["binder_qty"] = sum(stack["qty"] for stack in card["locations"] if stack["deck"] is None)
        card["prices_usd"] = price_map.get(row["card_id"], {})
        card["friends_have"] = [f.model_dump() for f in friends_map.get(clean_name, [])]
        cards.append(card)
    return {"cards": cards, "next_offset": query.offset + 20 if len(rows) > 20 else None}


def _coach_prices(conn: sqlite3.Connection, card_ids: list[str]) -> dict[str, dict[str, dict[str, float]]]:
    if not card_ids:
        return {}
    marks = ",".join("?" * len(card_ids))
    out: dict[str, dict[str, dict[str, float]]] = defaultdict(dict)
    for r in conn.execute(
        f"SELECT card_id, finish, market, low FROM prices WHERE card_id IN ({marks})",
        card_ids,
    ):
        entry: dict[str, float] = {}
        if r["market"] is not None:
            entry["market"] = round(float(r["market"]), 2)
        if r["low"] is not None:
            entry["low"] = round(float(r["low"]), 2)
        if entry:
            out[r["card_id"]][r["finish"]] = entry
    return out


def _coach_trade_market(conn: sqlite3.Connection, caller: Caller, deck: DeckOut, query: ai.TradeMarketLookup) -> dict:
    results = []
    for raw_name in query.card_names[:10]:
        q = raw_name.strip()
        if not q:
            continue
        key = catalog.search_key(q)
        rows = conn.execute(
            "SELECT c.id, c.clean_name, c.name, c.set_code, c.variant, c.finishes, c.type, c.domains "
            "FROM cards c WHERE c.game = ? AND c.type != '' "
            "AND (instr(lower(c.clean_name), lower(?)) > 0 OR (? != '' AND instr(c.search_name, ?) > 0)) "
            "ORDER BY (lower(c.clean_name) != lower(?)), (c.variant != ''), c.set_code, c.num, c.id LIMIT 12",
            (deck.game, q, key, key, q),
        ).fetchall()
        if not rows:
            results.append({"query": q, "matches": []})
            continue
        card_ids = [r["id"] for r in rows]
        clean_names = {r["clean_name"] for r in rows}
        price_map = _coach_prices(conn, card_ids)
        friends_map = _friends_have(conn, caller.workspace_id, deck.game, clean_names)
        marks = ",".join("?" * len(card_ids))
        copies_by_card: dict[str, list[dict]] = defaultdict(list)
        for k in conn.execute(
            f"SELECT k.card_id, k.finish, SUM(k.qty) AS qty, d.name AS deck, d.status AS deck_status, "
            "u.display_name AS owner FROM copies k "
            "LEFT JOIN decks d ON d.id = k.deck_id AND d.workspace_id = k.workspace_id "
            "LEFT JOIN users u ON u.id = k.owner_id "
            f"WHERE k.workspace_id = ? AND k.card_id IN ({marks}) "
            "GROUP BY k.card_id, k.finish, d.id, u.id ORDER BY k.finish, d.name",
            (caller.workspace_id, *card_ids),
        ):
            copies_by_card[k["card_id"]].append({
                "finish": k["finish"],
                "qty": k["qty"],
                "deck": k["deck"],
                "deck_status": k["deck_status"],
                "owner": k["owner"],
                "shared_binder_stock": k["deck"] is None,
            })
        grouped: dict[str, dict] = {}
        for r in rows:
            cname = r["clean_name"]
            entry = grouped.setdefault(cname, {
                "name": cname,
                "type": r["type"],
                "domains": json.loads(r["domains"] or "[]"),
                "friends_have": [f.model_dump() for f in friends_map.get(cname, [])],
                "printings": [],
            })
            entry["printings"].append({
                "card_id": r["id"],
                "set_code": r["set_code"],
                "variant": r["variant"] or "base",
                "finishes": json.loads(r["finishes"] or "[]"),
                "prices_usd": price_map.get(r["id"], {}),
                "owned_copies": copies_by_card.get(r["id"], []),
            })
        results.append({"query": q, "matches": list(grouped.values())})
    return {"results": results}


def _coach_catalog(conn: sqlite3.Connection, caller: Caller, deck: DeckOut, query: ai.CatalogSearch) -> dict:
    where = ["c.game = ?", "c.type != ''"]
    args: list = [deck.game]
    for column, value in (("clean_name", query.name), ("text", query.text)):
        if value.strip():
            where.append(f"instr(lower(c.{column}), lower(?)) > 0")
            args.append(value.strip())
    if query.type.strip():
        where.append("instr(lower(c.type), lower(?)) > 0" if deck.game == "magic" else "lower(c.type) = lower(?)")
        args.append(query.type.strip())
    if query.domain.strip():
        where.append("EXISTS (SELECT 1 FROM json_each(c.domains) WHERE lower(value) = lower(?))")
        args.append(query.domain.strip())
    if query.tag.strip():
        where.append("EXISTS (SELECT 1 FROM json_each(c.tags) WHERE lower(value) = lower(?))")
        args.append(query.tag.strip())
    if query.deck.strip():
        where.append(
            "EXISTS (SELECT 1 FROM decks d WHERE d.workspace_id = ? AND d.game = ? "
            "AND instr(lower(d.name), lower(?)) > 0 AND ("
            "  d.legend_id = c.id OR d.champion_id = c.id "
            "  OR EXISTS (SELECT 1 FROM deck_cards dc WHERE dc.deck_id = d.id AND dc.card_id = c.id)"
            "))"
        )
        args.extend((caller.workspace_id, deck.game, query.deck.strip()))
    for cost, maximum in (("c.energy", query.max_energy), ("COALESCE(c.power, 0)", query.max_power)):
        if maximum is not None:
            where.append(f"{cost} <= ?")
            args.append(maximum)
    rows = conn.execute(
        "WITH ranked AS ("
        "  SELECT c.id AS card_id, c.clean_name AS name, c.type, c.supertype, c.domains, "
        "         c.energy, c.power, c.might, c.tags, c.text, c.extra, "
        "         ROW_NUMBER() OVER (PARTITION BY c.clean_name ORDER BY (c.variant != ''), c.id) AS rn "
        "  FROM cards c WHERE " + " AND ".join(where) +
        ") SELECT card_id, name, type, supertype, domains, energy, power, might, tags, text, extra "
        "FROM ranked WHERE rn = 1 ORDER BY name, card_id LIMIT 21 OFFSET ?",
        (*args, query.offset),
    ).fetchall()
    names = [row["name"] for row in rows[:20]]
    owned: dict[str, int] = {}
    if names:
        marks = ",".join("?" * len(names))
        for r in conn.execute(
            f"SELECT c.clean_name, COALESCE(SUM(k.qty), 0) AS qty FROM copies k "
            f"JOIN cards c ON c.id = k.card_id "
            f"WHERE k.workspace_id = ? AND c.game = ? AND c.clean_name IN ({marks}) "
            f"GROUP BY c.clean_name",
            (caller.workspace_id, deck.game, *names),
        ):
            owned[r["clean_name"]] = r["qty"]
    page = rows[:20]
    price_map = _coach_prices(conn, [r["card_id"] for r in page])
    friends_map = _friends_have(conn, caller.workspace_id, deck.game, set(names))
    cards = []
    for row in page:
        extra = json.loads(row["extra"] or "{}")
        card = {
            "card_id": row["card_id"],
            "name": row["name"],
            "type": row["type"],
            "supertype": row["supertype"],
            "domains": json.loads(row["domains"]),
            "energy": row["energy"],
            "power": row["power"],
            "might": row["might"],
            "tags": json.loads(row["tags"]),
            "text": (row["text"] if deck.game == "magic" else ai.plain(row["text"]))[:1200],
            "owned_qty": owned.get(row["name"], 0),
            "prices_usd": price_map.get(row["card_id"], {}),
            "friends_have": [f.model_dump() for f in friends_map.get(row["name"], [])],
        }
        if deck.game == "magic":
            if extra.get("mana_cost"):
                card["mana_cost"] = extra["mana_cost"]
            if extra.get("power") is not None and extra.get("toughness") is not None:
                card["power_toughness"] = f"{extra['power']}/{extra['toughness']}"
            if extra.get("loyalty") is not None:
                card["loyalty"] = extra["loyalty"]
        cards.append(card)
    return {"cards": cards, "next_offset": query.offset + 20 if len(rows) > 20 else None}


@app.post("/api/decks/{deck_id}/coach", response_model=CoachOut)
async def coach(deck_id: str, body: CoachIn, c: Caller = Depends(caller)) -> CoachOut:
    if not features.ai_coach_enabled():
        raise HTTPException(403, "The deck coach is disabled on this server.")
    with db() as conn:
        deck = load_deck(conn, c.workspace_id, deck_id)
    if not c.ai_coach_enabled:
        raise HTTPException(403, "The deck coach is not available in this workspace.")
    if deck.game == "riftbound":
        staples = await _staples(deck)
        with db() as conn:
            sugg, holders = _suggest(conn, c.workspace_id, deck, staples)
        suggestions_payload = sugg.model_dump()
    else:
        suggestions_payload, holders = None, {}
    def search_collection(query: ai.CollectionSearch) -> dict:
        with db() as conn:
            return _coach_collection(conn, c, deck, query)

    def search_catalog(query: ai.CatalogSearch) -> dict:
        with db() as conn:
            return _coach_catalog(conn, c, deck, query)

    def lookup_trade_market(query: ai.TradeMarketLookup) -> dict:
        with db() as conn:
            return _coach_trade_market(conn, c, deck, query)

    response = await ai.coach(c.user_id, {**deck.model_dump(), "workspace_kind": c.workspace_kind},
                              suggestions_payload, holders, body.history, body.message,
                              search_collection, search_catalog, lookup_trade_market)
    proposals = []
    if response.changes:
        lines = _coach_lines(deck)
        with db() as conn:
            for change in response.changes:
                try:
                    proposals.append(_stage_coach_change(conn, deck, lines, change))
                except HTTPException:
                    continue
    return CoachOut(reply=response.reply, revision=_coach_revision(deck), changes=proposals)


@app.post("/api/decks/{deck_id}/coach/apply", response_model=CoachApplyOut)
def apply_coach_changes(deck_id: str, body: CoachApplyIn, c: Annotated[Caller, Depends(caller)]) -> CoachApplyOut:
    if not features.ai_coach_enabled():
        raise HTTPException(403, "The deck coach is disabled on this server.")
    with db() as conn:
        deck = load_deck(conn, c.workspace_id, deck_id)
        if not c.ai_coach_enabled:
            raise HTTPException(403, "The deck coach is not available in this workspace.")
        if body.revision != _coach_revision(deck):
            raise HTTPException(409, "The deck changed since these edits were suggested. Ask the coach again.")
        lines = _coach_lines(deck)
        for change in body.changes:
            _stage_coach_change(conn, deck, lines, change)
        _save_deck(conn, c.workspace_id, deck_id, DeckIn(
            name=deck.name, owner_id=deck.owner_id, notes=deck.notes,
            legend_id=deck.legend.id if deck.legend else None, champion_id=deck.champion.id if deck.champion else None,
            cards=[DeckEntry(card_id=cid, zone=zone, qty=qty) for (cid, zone), qty in lines.items()],
        ))
        updated = load_deck(conn, c.workspace_id, deck_id)
    return CoachApplyOut(deck=updated, revision=_coach_revision(updated))


# --- tabletop ------------------------------------------------------------------------------------

def _load_table_deck(conn: sqlite3.Connection, workspace_id: str, deck_id: str) -> DeckOut:
    token = image_origin.set("")
    try:
        return load_deck(conn, workspace_id, deck_id)
    finally:
        image_origin.reset(token)


class SealedOpenIn(BaseModel):
    game: Game = "riftbound"
    set_code: str = Field(default="", max_length=24)
    packs: int = Field(default=6, ge=1, le=12)


@app.get("/api/sealed/sets")
def sealed_sets(game: Game = "riftbound", c: Caller = Depends(caller)) -> list[dict]:
    with db() as conn:
        rows = conn.execute(
            "SELECT set_code, MAX(set_name) AS set_name, COUNT(*) AS card_count "
            "FROM cards WHERE game = ? AND COALESCE(supertype, '') != 'Token' "
            "AND set_code != '' GROUP BY set_code HAVING COUNT(*) >= 10 ORDER BY card_count DESC, set_code",
            (game,),
        ).fetchall()
    return [{"code": r["set_code"], "name": r["set_name"] or r["set_code"], "count": r["card_count"]} for r in rows]


@app.post("/api/sealed/open")
def open_sealed_packs(body: SealedOpenIn, c: Caller = Depends(caller)) -> dict:
    rng = secrets.SystemRandom()
    with db() as conn:
        where = "game = ? AND COALESCE(supertype, '') != 'Token'"
        params: list[Any] = [body.game]
        set_code = body.set_code.strip()
        if set_code:
            where += " AND lower(set_code) = lower(?)"
            params.append(set_code)
        rows = conn.execute(
            f"SELECT id, rarity, type, variant, set_code, set_name FROM cards WHERE {where}",
            params,
        ).fetchall()
        if not rows:
            raise HTTPException(404, "No cards found for that game/set to generate sealed packs.")

        base = [r for r in rows if r["variant"] in (None, "", "base") and r["rarity"] != "Promo"] or rows
        set_name = base[0]["set_name"] or base[0]["set_code"]

        def _pick(pool: list[sqlite3.Row], n: int, fallback: list[sqlite3.Row], *, unique: bool = True) -> list[sqlite3.Row]:
            src = pool or fallback
            if not src:
                return []
            if unique and len(src) >= n:
                return rng.sample(src, n)
            return [rng.choice(src) for _ in range(n)]

        packs_out: list[dict] = []
        pool_counts: dict[str, int] = {}
        card_cache: dict[str, dict] = {}

        def _card_out(cid: str) -> dict:
            if cid not in card_cache:
                card_cache[cid] = get_card(conn, c.workspace_id, cid)
            return card_cache[cid]

        if body.game == "riftbound":
            non_special = [r for r in base if r["type"] not in ("Rune", "Battlefield")]
            commons = [r for r in non_special if (r["rarity"] or "").lower() == "common"]
            uncommons = [r for r in non_special if (r["rarity"] or "").lower() == "uncommon"]
            rares = [r for r in non_special if (r["rarity"] or "").lower() == "rare"]
            epics = [r for r in non_special if (r["rarity"] or "").lower() in ("epic", "showcase", "overnumbered")]
            alts = [r for r in rows if r["variant"] not in (None, "", "base") and r["rarity"] != "Promo"] or rares or non_special
            runes_bf = [r for r in base if r["type"] in ("Rune", "Battlefield")]

            for i in range(body.packs):
                chosen: list[sqlite3.Row] = []
                chosen.extend(_pick(commons, 7, non_special or base))
                chosen.extend(_pick(uncommons, 3, non_special or base))
                for _ in range(2):
                    if epics and rng.random() < 0.2:
                        chosen.extend(_pick(epics, 1, rares or non_special or base, unique=False))
                    else:
                        chosen.extend(_pick(rares, 1, non_special or base, unique=False))
                chosen.extend(_pick(alts, 1, non_special or base, unique=False))
                chosen.extend(_pick(runes_bf, 1, base, unique=False))
                pack_cards = [_card_out(r["id"]) for r in chosen]
                for card in pack_cards:
                    pool_counts[card["id"]] = pool_counts.get(card["id"], 0) + 1
                packs_out.append({"pack_number": i + 1, "cards": pack_cards})
        else:
            non_basic = [r for r in base if "basic land" not in (r["type"] or "").lower()]
            basics = [r for r in base if "basic land" in (r["type"] or "").lower()]
            commons = [r for r in non_basic if (r["rarity"] or "").lower() == "common"]
            uncommons = [r for r in non_basic if (r["rarity"] or "").lower() == "uncommon"]
            rares = [r for r in non_basic if (r["rarity"] or "").lower() == "rare"]
            mythics = [r for r in non_basic if (r["rarity"] or "").lower() == "mythic"]

            for i in range(body.packs):
                chosen = []
                chosen.extend(_pick(commons, 10, non_basic or base))
                chosen.extend(_pick(uncommons, 3, non_basic or base))
                if mythics and rng.random() < 0.125:
                    chosen.extend(_pick(mythics, 1, rares or non_basic or base, unique=False))
                else:
                    chosen.extend(_pick(rares, 1, non_basic or base, unique=False))
                chosen.extend(_pick(basics, 1, base, unique=False))
                pack_cards = [_card_out(r["id"]) for r in chosen]
                for card in pack_cards:
                    pool_counts[card["id"]] = pool_counts.get(card["id"], 0) + 1
                packs_out.append({"pack_number": i + 1, "cards": pack_cards})

        pool = [
            {"card": card_cache[cid], "qty": qty}
            for cid, qty in sorted(
                pool_counts.items(),
                key=lambda kv: (
                    {"mythic": 0, "epic": 0, "showcase": 0, "rare": 1, "uncommon": 2, "common": 3}.get(
                        (card_cache[kv[0]].get("rarity") or "").lower(), 4
                    ),
                    card_cache[kv[0]].get("name", ""),
                ),
            )
        ]
        return {
            "game": body.game,
            "set_code": set_code or "all",
            "set_name": set_name if set_code else f"All {body.game.title()} Sets",
            "packs": packs_out,
            "pool": pool,
        }


# --- discover & official precons -----------------------------------------------------------------


class PreconImportIn(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    status: Literal["idea", "built"] = "idea"


def _card_img(card_id: str | None, source: str | None) -> str | None:
    if not card_id or not source:
        return source or None
    return f"{image_origin.get()}/api/card-images/{card_id}?v={card_images.source_key(source)[:16]}"


@app.get("/api/discover/precons")
async def discover_precons(
    game: Game = "riftbound",
    q: str = "",
    type: str = "",
    limit: int = 40,
    offset: int = 0,
    c: Caller = Depends(caller),
) -> dict:
    with db() as conn:
        items = await precons.fetch_magic_index(conn) if game == "magic" else precons.list_riftbound_precons(conn)
    types = sorted({str(i.get("type") or "") for i in items if i.get("type")})
    if type:
        t_low = type.strip().lower()
        items = [i for i in items if (i.get("type") or "").lower() == t_low]
    if q.strip():
        terms = q.strip().lower().split()
        items = [
            i for i in items
            if all(
                t in f"{i.get('name', '')} {i.get('code', '')} {i.get('type', '')} {i.get('description', '')}".lower()
                for t in terms
            )
        ]
    total = len(items)
    page = items[max(0, offset):max(0, offset) + min(max(limit, 1), 100)]
    return {
        "items": [
            {**i, "img_url": _card_img(i.get("legend_id"), i.get("img_url"))} if i.get("img_url") else i
            for i in page
        ],
        "total": total,
        "types": types,
    }


@app.get("/api/discover/meta")
async def discover_meta_decks(
    q: str = "",
    limit: int = 40,
    offset: int = 0,
    c: Caller = Depends(caller),
) -> dict:
    with db() as conn:
        items = await precons.fetch_riftbound_meta_index(conn)
    if q.strip():
        terms = q.strip().lower().split()
        items = [
            i for i in items
            if all(
                t in f"{i.get('name', '')} {i.get('legend_name', '')} {' '.join(i.get('domains') or [])} {i.get('description', '')}".lower()
                for t in terms
            )
        ]
    total = len(items)
    page = items[max(0, offset):max(0, offset) + min(max(limit, 1), 100)]
    return {
        "items": [
            {**i, "img_url": _card_img(i.get("legend_id"), i.get("img_url"))} if i.get("img_url") else i
            for i in page
        ],
        "total": total,
    }


async def _resolve_precon(conn: sqlite3.Connection, precon_id: str) -> dict:
    if precon_id.startswith("mtg:"):
        raw = await precons.fetch_magic_deck(conn, precon_id[4:])
        return precons.resolve_magic_precon(conn, raw)
    if precon_id.startswith("rb:"):
        return precons.resolve_riftbound_precon(conn, precon_id)
    if precon_id.startswith("meta:"):
        return await precons.resolve_riftbound_meta_deck(conn, precon_id[5:])
    raise HTTPException(404, "Unknown precon identifier.")


@app.get("/api/discover/precons/{precon_id}")
async def discover_precon_detail(precon_id: str, c: Caller = Depends(caller)) -> dict:
    with db() as conn:
        resolved = await _resolve_precon(conn, precon_id)
        card_ids = {l["card_id"] for l in resolved["lines"]}
        if resolved.get("legend_id"):
            card_ids.add(resolved["legend_id"])
        if resolved.get("champion_id"):
            card_ids.add(resolved["champion_id"])
        cards_map: dict[str, dict] = {}
        owned_map: dict[str, int] = {}
        if card_ids:
            id_list = list(card_ids)
            for cid in id_list:
                card = get_card(conn, c.workspace_id, cid)
                if card:
                    cards_map[cid] = card
            for i in range(0, len(id_list), 400):
                chunk = id_list[i:i + 400]
                ph = ",".join("?" * len(chunk))
                for r in conn.execute(
                    f"SELECT card_id, SUM(qty) AS n FROM copies WHERE workspace_id = ? AND card_id IN ({ph}) GROUP BY card_id",
                    [c.workspace_id, *chunk],
                ):
                    owned_map[r["card_id"]] = int(r["n"] or 0)
        lines = []
        for l in resolved["lines"]:
            card = cards_map.get(l["card_id"])
            if card:
                lines.append({
                    "card": card,
                    "qty": l["qty"],
                    "zone": l["zone"],
                    "owned": owned_map.get(card["id"], 0),
                })
        return {
            "id": resolved["id"],
            "game": resolved["game"],
            "format": resolved["format"],
            "name": resolved["name"],
            "code": resolved.get("code", ""),
            "type": resolved.get("type", ""),
            "release_date": resolved.get("release_date", ""),
            "source": resolved.get("source", ""),
            "description": resolved.get("description", ""),
            "legend": cards_map.get(resolved["legend_id"]) if resolved.get("legend_id") else None,
            "champion": cards_map.get(resolved["champion_id"]) if resolved.get("champion_id") else None,
            "cards": lines,
            "unmatched": resolved.get("unmatched", []),
        }


@app.post("/api/discover/precons/{precon_id}/import", response_model=DeckOut, status_code=201)
async def import_precon_deck(precon_id: str, body: PreconImportIn = PreconImportIn(), c: Caller = Depends(caller)) -> DeckOut:
    with db() as conn:
        resolved = await _resolve_precon(conn, precon_id)
        did = str(uuid.uuid4())
        ts = now_iso()
        deck_name = (body.name or resolved["name"]).strip()[:120] or resolved["name"]
        conn.execute(
            "INSERT INTO decks (id, game, format, name, legend_id, champion_id, owner_id, status, notes, created_at, updated_at, workspace_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                did,
                resolved["game"],
                resolved["format"],
                deck_name,
                resolved.get("legend_id"),
                resolved.get("champion_id"),
                c.user_id,
                body.status,
                f"Imported from {resolved.get('source', 'Official Precon')} ({resolved.get('code', '')}).".strip(),
                ts,
                ts,
                c.workspace_id,
            ),
        )
        merged: dict[tuple[str, str], int] = {}
        for l in resolved["lines"]:
            key = (l["card_id"], l["zone"])
            merged[key] = merged.get(key, 0) + int(l["qty"])
        conn.executemany(
            "INSERT INTO deck_cards (deck_id, card_id, zone, qty) VALUES (?, ?, ?, ?)",
            [(did, cid, zone, qty) for (cid, zone), qty in merged.items() if qty > 0],
        )
        _log(conn, c, f"imported precon {deck_name}")
        conn.commit()
        return load_deck(conn, c.workspace_id, did)


@app.get("/api/discover/community")
def discover_community_decks(
    game: Game = "riftbound",
    q: str = "",
    limit: int = 30,
    c: Caller = Depends(caller),
) -> list[dict]:
    with db() as conn:
        rows = conn.execute(
            """
            SELECT d.id, d.game, d.format, d.name, d.status, d.workspace_id, d.updated_at,
                   u.display_name AS owner_name,
                   l.id AS legend_id, l.name AS legend_name, l.img_url AS legend_img, l.domains AS legend_domains,
                   (SELECT COALESCE(SUM(qty), 0) FROM deck_cards dc WHERE dc.deck_id = d.id) AS card_count,
                   (SELECT c2.id FROM deck_cards dc2 JOIN cards c2 ON c2.id = dc2.card_id
                    WHERE dc2.deck_id = d.id AND dc2.zone = 'commander' LIMIT 1) AS commander_id,
                   (SELECT c2.img_url FROM deck_cards dc2 JOIN cards c2 ON c2.id = dc2.card_id
                    WHERE dc2.deck_id = d.id AND dc2.zone = 'commander' LIMIT 1) AS commander_img,
                   (SELECT c2.name FROM deck_cards dc2 JOIN cards c2 ON c2.id = dc2.card_id
                    WHERE dc2.deck_id = d.id AND dc2.zone = 'commander' LIMIT 1) AS commander_name
            FROM decks d
            LEFT JOIN users u ON u.id = d.owner_id
            LEFT JOIN cards l ON l.id = d.legend_id
            WHERE d.game = ?
              AND (SELECT COALESCE(SUM(qty), 0) FROM deck_cards dc WHERE dc.deck_id = d.id) > 0
            ORDER BY d.updated_at DESC
            LIMIT ?
            """,
            (game, min(max(limit, 1), 100)),
        ).fetchall()
    terms = q.strip().lower().split()
    out = []
    for r in rows:
        lead_name = r["legend_name"] or r["commander_name"] or ""
        hay = f"{r['name']} {lead_name} {r['owner_name'] or ''} {r['format']}".lower()
        if terms and not all(t in hay for t in terms):
            continue
        lead_id = r["legend_id"] or r["commander_id"] or ""
        img = r["legend_img"] or r["commander_img"] or ""
        out.append({
            "id": r["id"],
            "game": r["game"],
            "format": r["format"],
            "name": r["name"],
            "status": r["status"],
            "owner_name": r["owner_name"] or "Deckbound player",
            "lead_name": lead_name or None,
            "img_url": f"{image_origin.get()}/api/card-images/{lead_id}?v={card_images.source_key(img)[:16]}" if (lead_id and img) else None,
            "domains": json.loads(r["legend_domains"] or "[]") if r["legend_domains"] else [],
            "card_count": int(r["card_count"] or 0),
            "is_yours": r["workspace_id"] == c.workspace_id,
            "updated_at": r["updated_at"],
        })
    return out


@app.post("/api/discover/community/{deck_id}/clone", response_model=DeckOut, status_code=201)
def clone_community_deck(deck_id: str, c: Caller = Depends(caller)) -> DeckOut:
    with db() as conn:
        src = conn.execute("SELECT * FROM decks WHERE id = ?", (deck_id,)).fetchone()
        if not src:
            raise HTTPException(404, "Deck not found.")
        did = str(uuid.uuid4())
        ts = now_iso()
        new_name = f"{src['name']} (Copy)"[:120]
        conn.execute(
            "INSERT INTO decks (id, game, format, name, legend_id, champion_id, owner_id, status, notes, created_at, updated_at, workspace_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'idea', ?, ?, ?, ?)",
            (
                did,
                src["game"],
                src["format"],
                new_name,
                src["legend_id"],
                src["champion_id"],
                c.user_id,
                f"Cloned from {src['name']}.",
                ts,
                ts,
                c.workspace_id,
            ),
        )
        lines = conn.execute("SELECT card_id, zone, qty FROM deck_cards WHERE deck_id = ?", (deck_id,)).fetchall()
        conn.executemany(
            "INSERT INTO deck_cards (deck_id, card_id, zone, qty) VALUES (?, ?, ?, ?)",
            [(did, r["card_id"], r["zone"], r["qty"]) for r in lines],
        )
        _log(conn, c, f"cloned deck {new_name}")
        conn.commit()
        return load_deck(conn, c.workspace_id, did)


app.include_router(table_routes.router(db, caller, _load_table_deck))


# --- tabletop match history ----------------------------------------------------------------------


class MatchPlayer(BaseModel):
    seat: int = Field(ge=0, le=7)
    name: str = Field(min_length=1, max_length=60)
    user_id: str | None = None
    deck_id: str | None = None
    deck_name: str | None = None
    legend_card_id: str | None = None
    legend_name: str | None = None
    legend_img_url: str | None = None
    domains: list[str] = Field(default_factory=list)
    score: int = 0
    secondary_score: int = 0
    is_winner: bool = False


class MatchIn(BaseModel):
    game: Game = "riftbound"
    format: str = Field(default="standard", max_length=40)
    target_score: int = Field(default=8, ge=1, le=999)
    duration_seconds: int = Field(default=0, ge=0, le=86400)
    first_player_seat: int | None = Field(default=None, ge=0, le=7)
    winner_seat: int | None = Field(default=None, ge=0, le=7)
    notes: str = Field(default="", max_length=500)
    players: list[MatchPlayer] = Field(min_length=2, max_length=6)


class MatchOut(BaseModel):
    id: str
    game: Game
    format: str
    target_score: int
    duration_seconds: int
    first_player_seat: int | None
    winner_seat: int | None
    winner_name: str
    notes: str
    players: list[MatchPlayer]
    played_at: str


def _match_out(r: sqlite3.Row) -> MatchOut:
    raw_players = json.loads(r["players"] or "[]")
    return MatchOut(
        id=r["id"],
        game=r["game"],
        format=r["format"],
        target_score=r["target_score"],
        duration_seconds=r["duration_seconds"],
        first_player_seat=r["first_player_seat"],
        winner_seat=r["winner_seat"],
        winner_name=r["winner_name"],
        notes=r["notes"],
        players=[MatchPlayer(**p) for p in raw_players],
        played_at=r["played_at"],
    )


def _format_duration(seconds: int) -> str:
    mins, secs = divmod(max(0, seconds), 60)
    hours, mins = divmod(mins, 60)
    return f"{hours}:{mins:02d}:{secs:02d}" if hours else f"{mins:02d}:{secs:02d}"


def _require_matches_enabled() -> None:
    if not features.tabletop_enabled():
        raise HTTPException(404, "Tabletop mode is disabled on this server.")


@app.get("/api/matches", response_model=list[MatchOut])
def list_matches(game: Game | None = None, limit: int = 50, c: Caller = Depends(caller)) -> list[MatchOut]:
    _require_matches_enabled()
    where = ["workspace_id = ?"]
    args: list = [c.workspace_id]
    if game:
        where.append("game = ?")
        args.append(game)
    args.append(min(max(limit, 1), 200))
    with db() as conn:
        rows = conn.execute(
            f"SELECT * FROM matches WHERE {' AND '.join(where)} ORDER BY played_at DESC, rowid DESC LIMIT ?",
            args,
        ).fetchall()
    return [_match_out(r) for r in rows]


@app.post("/api/matches", response_model=MatchOut, status_code=201)
def create_match(body: MatchIn, c: Caller = Depends(caller)) -> MatchOut:
    _require_matches_enabled()
    players = [p.model_copy(update={"name": p.name.strip()}) for p in body.players]
    if any(not p.name for p in players):
        raise HTTPException(422, "Every player needs a name.")
    winner_seat = body.winner_seat
    if winner_seat is None:
        flagged = next((p.seat for p in players if p.is_winner), None)
        winner_seat = flagged
    winner = next((p for p in players if p.seat == winner_seat), None) if winner_seat is not None else None
    if winner is not None:
        players = [p.model_copy(update={"is_winner": p.seat == winner.seat}) for p in players]
    winner_name = winner.name if winner else ""
    match_id = uuid.uuid4().hex
    played_at = now_iso()
    with db() as conn:
        conn.execute(
            "INSERT INTO matches (id, workspace_id, game, format, target_score, duration_seconds, "
            "first_player_seat, winner_seat, winner_name, notes, players, played_at, created_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                match_id, c.workspace_id, body.game, body.format.strip() or "standard",
                body.target_score, body.duration_seconds, body.first_player_seat,
                winner.seat if winner else None, winner_name, body.notes.strip(),
                json.dumps([p.model_dump() for p in players]), played_at, c.user_id,
            ),
        )
        label = "Riftbound" if body.game == "riftbound" else "Magic"
        dur = f" · {_format_duration(body.duration_seconds)}" if body.duration_seconds > 0 else ""
        outcome = f" — {winner_name} won" if winner_name else ""
        _log(conn, c, f"Logged {label} tabletop session ({len(players)}P{dur}){outcome}")
        row = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
    return _match_out(row)


@app.delete("/api/matches/{match_id}", status_code=204, response_class=Response)
def delete_match(match_id: str, c: Caller = Depends(caller)) -> Response:
    _require_matches_enabled()
    with db() as conn:
        cur = conn.execute("DELETE FROM matches WHERE id = ? AND workspace_id = ?", (match_id, c.workspace_id))
        if cur.rowcount == 0:
            raise HTTPException(404, "Match not found.")
    return Response(status_code=204)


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
