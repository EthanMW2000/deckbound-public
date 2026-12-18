"""Authenticated tabletop lobby and realtime state transport."""
from __future__ import annotations

import asyncio
import json
import secrets
import string
import unicodedata
import uuid
from collections import defaultdict

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import features
from . import tabletop as tt
from .games import GAMES, Game

MAX_FRAME = 8192
SOCKET_TIMEOUT = 10


class CreateTable(tt.Input):
    name: str = Field(min_length=1, max_length=80, pattern=r"\S")
    game: Game
    format: str | None = Field(default=None, max_length=30)
    mode: tt.Mode = "any"
    rules_mode: tt.RulesMode = "freeform"
    capacity: int = Field(default=2, ge=1, le=4)


class JoinTable(tt.Input):
    invite_code: str = Field(min_length=1, max_length=200)


class SelectSeat(tt.Input):
    seat: int | None = Field(default=None, ge=1, le=4)
    deck_id: str | None = Field(default=None, max_length=64)
    battlefield_id: str | None = Field(default=None, max_length=64)


class SelectPlaymat(tt.Input):
    playmat: str | None = Field(default=None, max_length=40)
    scope: str = Field(default="seat", pattern="^(seat|table)$")


class SelectSleeve(tt.Input):
    sleeve: str | None = Field(default=None, max_length=32)


async def _receive_frame(socket: WebSocket):
    frame = await socket.receive()
    if frame["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(frame["code"])
    raw = frame.get("text")
    if raw is None or len(raw) > MAX_FRAME:
        raise ValueError("Expected a short JSON text frame.")
    return json.loads(raw)


def _new_seat(c, seat: int) -> dict:
    return {"seat": seat, "user_id": c.user_id, "workspace_id": c.workspace_id, "display_name": c.display_name,
            "deck_id": None, "deck": None}


def _lobby(state: dict) -> None:
    if state["status"] != "lobby":
        raise HTTPException(409, "This table has already started.")


def _deck_summary(state: dict, deck) -> dict:
    badge = "theory" if deck.status == "idea" else "owned"
    eligible = state["mode"] == "any" or (state["mode"] == badge and (badge == "theory" or deck.collection_verified))
    fits = sum(line.qty for line in deck.cards) + bool(deck.legend) + bool(deck.champion) <= tt.MAX_CARDS
    summary = {"name": deck.name, "badge": badge, "collection_verified": deck.collection_verified,
               "eligible": eligible and fits and deck.game == state["game"] and deck.format == state["format"]}
    if deck.game == "riftbound":
        seen: set[str] = set()
        bfs = []
        for line in deck.cards:
            if line.zone == "battlefield" and line.card.id not in seen:
                seen.add(line.card.id)
                bfs.append({"id": line.card.id, "name": line.card.name, "img_url": line.card.img_url})
        if bfs:
            summary["battlefields"] = bfs
    return summary


class TableHub:
    def __init__(self, db, load_deck):
        self.db = db
        self.load_deck = load_deck
        self.lock = asyncio.Lock()
        self.peers: dict[str, dict[asyncio.Queue, str]] = defaultdict(dict)

    def lobby_decks(self, conn, state: dict) -> dict | None:
        if state["status"] != "lobby":
            return None
        summaries = {}
        for seat in state["seats"]:
            if seat["deck_id"] is not None:
                try:
                    deck = self.load_deck(conn, seat["workspace_id"], seat["deck_id"])
                except HTTPException as exc:
                    if exc.status_code != 404:
                        raise
                else:
                    summaries[seat["seat"]] = _deck_summary(state, deck)
        return summaries

    def read(self, table_id: str, user_id: str) -> dict:
        with self.db() as conn:
            state = tt.load(conn, table_id)
            tt.assert_member(state, user_id)
            return tt.project(state, user_id, self.lobby_decks(conn, state))

    async def change(self, user_id: str, operation) -> dict:
        def transact():
            with self.db() as conn:
                state = operation(conn)
                return state, self.lobby_decks(conn, state)

        async with self.lock:
            state, lobby_decks = await run_in_threadpool(transact)
            views = {user_id: tt.project(state, user_id, lobby_decks)}
            for queue, peer in self.peers.get(state["id"], {}).items():
                if peer not in views:
                    views[peer] = tt.project(state, peer, lobby_decks)
                self.offer(queue, views[peer])
            return views[user_id]

    @staticmethod
    def offer(queue: asyncio.Queue, view: dict) -> None:
        if queue.full():
            queue.get_nowait()
        queue.put_nowait(view)


def _require_tabletop() -> None:
    if not features.tabletop_enabled():
        raise HTTPException(404, "Tabletop mode is disabled on this server.")


def router(db, authenticate, load_deck) -> APIRouter:
    root = APIRouter()
    api = APIRouter(dependencies=[Depends(_require_tabletop)])
    hub = TableHub(db, load_deck)
    session = Depends(authenticate)

    @api.post("/api/tables", status_code=201)
    async def create_table(body: CreateTable, c=session):
        if not features.game_enabled(body.game):
            raise HTTPException(404, f"{body.game} is disabled on this server.")
        config = GAMES[body.game]
        game_format = config.default_format if body.format is None else body.format
        if game_format not in config.formats:
            raise HTTPException(422, f"Invalid format for {body.game}; choose from {', '.join(config.formats)}.")
        table_id = str(uuid.uuid4())
        code = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(24))

        def create(conn):
            conn.execute("INSERT INTO tables VALUES (?, ?)", (table_id, code))
            conn.execute("INSERT INTO table_members VALUES (?, ?)", (table_id, c.user_id))
            state = {"id": table_id, "invite_code": code, "host_id": c.user_id, "status": "lobby",
                     "name": body.name.strip(), "game": body.game, "format": game_format, "mode": body.mode,
                     "rules_mode": body.rules_mode, "capacity": body.capacity, "seats": [_new_seat(c, 1)]}
            return tt.append(conn, table_id, None, {"type": "created", "state": state})

        return await hub.change(c.user_id, create)

    @api.get("/api/tables")
    def list_tables(c=session, limit: int = Query(default=50, ge=1, le=100),
                    offset: int = Query(default=0, ge=0, le=2**31 - 1)):
        with db() as conn:
            rows = conn.execute("SELECT table_id FROM table_members WHERE user_id = ? ORDER BY rowid DESC LIMIT ? OFFSET ?",
                                (c.user_id, limit, offset))
            states = (tt.load(conn, row["table_id"]) for row in rows)
            return [tt.project(state, c.user_id, hub.lobby_decks(conn, state), include_zones=False) for state in states]

    @api.post("/api/tables/join")
    async def join_table(body: JoinTable, c=session):
        cleaned = "".join(ch for ch in body.invite_code if not ch.isspace() and unicodedata.category(ch) not in ("Cf", "Cc"))

        def join(conn):
            row = conn.execute("SELECT id FROM tables WHERE invite_code = ?", (cleaned,)).fetchone()
            if not row:
                raise HTTPException(404, "No table with that invite code.")
            state = tt.load(conn, row["id"])
            if any(seat["user_id"] == c.user_id for seat in state["seats"]):
                return state
            _lobby(state)
            occupied = {seat["seat"] for seat in state["seats"]}
            free = next((n for n in range(1, state["capacity"] + 1) if n not in occupied), None)
            if free is None:
                raise HTTPException(409, "This table is full.")
            conn.execute("INSERT INTO table_members VALUES (?, ?)", (state["id"], c.user_id))
            return tt.append(conn, state["id"], state, {"type": "joined", "seat": _new_seat(c, free)})

        return await hub.change(c.user_id, join)

    @api.get("/api/tables/{table_id}")
    def get_table(table_id: str, c=session):
        return hub.read(table_id, c.user_id)

    @api.put("/api/tables/{table_id}/seat")
    async def select_seat(table_id: str, body: SelectSeat, c=session):
        def select(conn):
            state = tt.load(conn, table_id)
            seat = tt.seat_for(state, c.user_id)
            _lobby(state)
            number = body.seat if body.seat is not None else seat["seat"]
            if number > state["capacity"]:
                raise HTTPException(422, "No seat with that number at this table.")
            if number != seat["seat"] and any(s["seat"] == number for s in state["seats"]):
                raise HTTPException(409, "That seat is occupied.")
            deck_id = seat["deck_id"]
            battlefield_id = seat.get("battlefield_id")
            if "deck_id" in body.model_fields_set:
                deck_id = body.deck_id
                battlefield_id = None
                if deck_id is not None:
                    deck = load_deck(conn, seat["workspace_id"], deck_id)
                    if not _deck_summary(state, deck)["eligible"]:
                        raise HTTPException(422, "This deck does not meet the table's game, format, mode or size requirements.")
            if "battlefield_id" in body.model_fields_set:
                battlefield_id = body.battlefield_id
            if (seat["seat"], seat["deck_id"], seat.get("battlefield_id")) == (number, deck_id, battlefield_id):
                return state
            return tt.append(conn, table_id, state, {"type": "selected", "user_id": c.user_id,
                                                     "seat": number, "deck_id": deck_id,
                                                     "battlefield_id": battlefield_id})

        return await hub.change(c.user_id, select)

    @api.put("/api/tables/{table_id}/playmat")
    async def select_playmat(table_id: str, body: SelectPlaymat, c=session):
        def update_mat(conn):
            state = tt.load(conn, table_id)
            return tt.play(conn, state, c.user_id, {
                "type": "set_playmat", "playmat": body.playmat, "scope": body.scope,
            })

        return await hub.change(c.user_id, update_mat)

    @api.post("/api/tables/{table_id}/start")
    async def start_table(table_id: str, c=session):
        def start(conn):
            state = tt.load(conn, table_id)
            tt.seat_for(state, c.user_id)
            if state["host_id"] != c.user_id:
                raise HTTPException(403, "Only the host can start the table.")
            _lobby(state)
            min_players = 1 if state["capacity"] == 1 else 2
            if len(state["seats"]) < min_players:
                raise HTTPException(409, "At least two players are required to start.")
            seats = []
            for seat in state["seats"]:
                error = f"Seat {seat['seat']} needs an eligible deck before starting."
                if not seat["deck_id"]:
                    raise HTTPException(409, error)
                try:
                    deck = load_deck(conn, seat["workspace_id"], seat["deck_id"])
                except HTTPException as exc:
                    if exc.status_code != 404:
                        raise
                    raise HTTPException(409, error) from exc
                summary = _deck_summary(state, deck)
                if not summary["eligible"]:
                    raise HTTPException(409, error)
                life = 40 if state["format"] == "commander" else 20 if state["game"] == "magic" else 0
                seat_zones = tt.build_zones(deck)
                tt.deal_opening_hand(state["game"], seat_zones)
                seat_data = {k: seat[k] for k in ("seat", "user_id", "display_name")} | {
                    "deck": summary, "zones": seat_zones, "life": life, "counters": {},
                    "playmat": seat.get("playmat"), "sleeve": seat.get("sleeve"),
                    "battlefield_id": seat.get("battlefield_id"),
                }
                if state["game"] == "riftbound":
                    seat_data["rune_pool"] = {"energy": 0, "power": {}}
                    seat_data["mulligan_done"] = False
                seats.append(seat_data)
            battlefields = tt.build_battlefields(state["game"], seats)
            turn = tt.initial_turn(state["game"], seats)
            return tt.append(conn, table_id, state, {
                "type": "started", "seats": seats, "battlefields": battlefields, "turn": turn, "stack": [],
            })

        return await hub.change(c.user_id, start)

    @api.post("/api/tables/spectate")
    async def spectate_table(body: JoinTable, c=session):
        code = "".join(ch for ch in unicodedata.normalize("NFKC", body.invite_code) if ch.isalnum())

        def join_as_spectator(conn):
            row = conn.execute("SELECT id FROM tables WHERE invite_code = ?", (code,)).fetchone()
            if not row:
                raise HTTPException(404, "No table with that invite code.")
            state = tt.load(conn, row["id"])
            if any(seat["user_id"] == c.user_id for seat in state["seats"]):
                return state
            if tt.spectator_for(state, c.user_id) is not None:
                return state
            conn.execute("INSERT OR IGNORE INTO table_members VALUES (?, ?)", (state["id"], c.user_id))
            return tt.append(conn, state["id"], state, {
                "type": "spectated",
                "spectator": {"user_id": c.user_id, "display_name": c.display_name},
            })

        return await hub.change(c.user_id, join_as_spectator)

    @api.put("/api/tables/{table_id}/sleeve")
    async def update_sleeve(table_id: str, body: SelectSleeve, c=session):
        def apply(conn):
            state = tt.load(conn, table_id)
            tt.seat_for(state, c.user_id)
            sleeve = tt.validate_sleeve(body.sleeve)
            return tt.append(conn, table_id, state, {
                "type": "sleeve", "user_id": c.user_id, "sleeve": sleeve,
            })

        return await hub.change(c.user_id, apply)

    @api.get("/api/tables/{table_id}/tokens")
    def list_tokens(table_id: str, c=session):
        with db() as conn:
            state = tt.load(conn, table_id)
            tt.seat_for(state, c.user_id)
            rows = conn.execute(
                "SELECT id, name, img_url, type, might, text, domains FROM cards "
                "WHERE game = ? AND supertype = 'Token' ORDER BY name",
                (state["game"],),
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "img_url": r["img_url"],
                    "type": r["type"] or "Token",
                    "might": r["might"],
                    "text": r["text"] or "",
                    "domains": json.loads(r["domains"]) if isinstance(r["domains"], str) and r["domains"] else [],
                }
                for r in rows
            ]

    @api.delete("/api/tables/{table_id}", status_code=204)
    async def close_table(table_id: str, c=session):
        def remove():
            with db() as conn:
                state = tt.load(conn, table_id)
                tt.seat_for(state, c.user_id)
                if state["host_id"] != c.user_id:
                    raise HTTPException(403, "Only the host can close the table.")
                tt.delete_table(conn, table_id)

        async with hub.lock:
            await run_in_threadpool(remove)
            for queue in list(hub.peers.get(table_id, {})):
                hub.offer(queue, None)

    @root.websocket("/ws/tables/{table_id}")
    async def table_socket(socket: WebSocket, table_id: str):
        await socket.accept()
        if not features.tabletop_enabled():
            await socket.close(4404)
            return
        authorization = socket.headers.get("Authorization")
        queue: asyncio.Queue = asyncio.Queue(maxsize=1)
        try:
            if not authorization:
                message = await asyncio.wait_for(_receive_frame(socket), SOCKET_TIMEOUT)
                if (not isinstance(message, dict) or message.get("type") != "auth"
                        or not isinstance(message.get("token"), str) or len(message["token"]) > 256):
                    await socket.close(4401)
                    return
                authorization = "Bearer " + message["token"]
            c = await run_in_threadpool(authenticate, authorization)
            async with hub.lock:
                hub.offer(queue, await run_in_threadpool(hub.read, table_id, c.user_id))
                hub.peers[table_id][queue] = c.user_id
        except (ValueError, RecursionError, asyncio.TimeoutError):  # noqa: UP041 - wait_for on Python 3.10
            await socket.close(4401)
            return
        except HTTPException as exc:
            await socket.close(4401 if exc.status_code == 401 else 4404)
            return
        except WebSocketDisconnect:
            return

        write_lock = asyncio.Lock()

        async def send(payload):
            async with write_lock:
                await asyncio.wait_for(socket.send_json(payload), SOCKET_TIMEOUT)

        async def outbound():
            while True:
                view = await queue.get()
                if view is None:
                    await send({"type": "closed"})
                    await socket.close(4404)
                    return
                await run_in_threadpool(authenticate, authorization)
                await send({"type": "state", "table": view})

        async def inbound():
            while True:
                try:
                    message = await _receive_frame(socket)
                    await run_in_threadpool(authenticate, authorization)
                    if message == {"type": "refresh"}:
                        async with hub.lock:
                            hub.offer(queue, await run_in_threadpool(hub.read, table_id, c.user_id))
                        continue
                    action = tt.ACTION.validate_python(message).model_dump()
                except (ValueError, RecursionError):
                    await send({"type": "error", "status": 422, "detail": "Invalid tabletop action."})
                    continue
                try:
                    await hub.change(
                        c.user_id, lambda conn, action=action: tt.play(conn, tt.load(conn, table_id), c.user_id, action),
                    )
                except HTTPException as exc:
                    await send({"type": "error", "status": exc.status_code, "detail": exc.detail})

        tasks = {asyncio.create_task(inbound()), asyncio.create_task(outbound())}
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except WebSocketDisconnect:
            pass
        except HTTPException:
            await socket.close(4401)
        except asyncio.TimeoutError:  # noqa: UP041 - wait_for on Python 3.10
            await socket.close(1011)
        finally:
            hub.peers[table_id].pop(queue)
            if not hub.peers[table_id]:
                del hub.peers[table_id]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    root.include_router(api)
    return root
