"""Tabletop state and the SQLite event store."""
from __future__ import annotations

import copy
import json
import secrets
import sqlite3
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .games import GAMES, Game

SCHEMA = """
CREATE TABLE IF NOT EXISTS tables (
    id TEXT PRIMARY KEY,
    invite_code TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS table_members (
    table_id TEXT NOT NULL REFERENCES tables(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    PRIMARY KEY (table_id, user_id)
);
CREATE INDEX IF NOT EXISTS table_members_user ON table_members(user_id);
CREATE TABLE IF NOT EXISTS table_events (
    table_id TEXT NOT NULL REFERENCES tables(id),
    version INTEGER NOT NULL,
    event TEXT NOT NULL,
    PRIMARY KEY (table_id, version)
);
CREATE TABLE IF NOT EXISTS table_snapshots (
    table_id TEXT NOT NULL REFERENCES tables(id),
    version INTEGER NOT NULL,
    state TEXT NOT NULL,
    PRIMARY KEY (table_id, version)
);
"""
SNAPSHOT_INTERVAL = 25
MAX_CARDS = 500
MAX_STACK = 40
MAX_UNDO = 25
Mode = Literal["owned", "theory", "any"]
RulesMode = Literal["freeform", "guided"]
RNG = secrets.SystemRandom()

UNDO_LOCKING_ACTIONS = frozenset({"draw", "shuffle", "mulligan", "reveal", "pass_turn", "auto_start_turn"})

CARD_FIELDS = {
    "id", "name", "img_url", "orientation", "type", "supertype",
    "domains", "energy", "might", "power", "text", "set_code", "extra",
}
MAGIC_PHASES = ("beginning", "main1", "combat", "main2", "end")
RIFTBOUND_PHASES = ("awaken", "beginning", "channel", "draw", "main", "end")
ALLOWED_PLAYMATS = frozenset({
    "felt", "god-willow", "ahri", "navori", "simic", "selesnya",
})
ALLOWED_SLEEVES = frozenset({
    "obsidian", "crimson", "cobalt", "emerald", "amethyst", "gold", "parchment",
})


def validate_sleeve(sleeve: str | None) -> str | None:
    if sleeve is None or sleeve == "":
        return None
    if sleeve not in ALLOWED_SLEEVES:
        raise HTTPException(422, f"Unknown sleeve '{sleeve}'.")
    return sleeve


def library(game: Game) -> str:
    return "library" if game == "magic" else "deck"


def zones(game: Game) -> tuple[str, ...]:
    extra = ("sideboard",) if game == "magic" else ("board", "banishment", "rune_deck", "legend", "champion", "sideboard")
    return GAMES[game].tabletop_zones + extra


def _shuffled_zone(zone: str, game: Game) -> bool:
    return zone == library(game) or zone == "rune_deck"


def _default_row(card_data: dict) -> str:
    ctype = (card_data.get("type") or "").lower()
    return "back" if "land" in ctype else "front"


def build_zones(deck) -> dict:
    if sum(line.qty for line in deck.cards) + bool(deck.legend) + bool(deck.champion) > MAX_CARDS:
        raise HTTPException(422, f"Tabletop decks may contain at most {MAX_CARDS} cards.")
    piles = {zone: [] for zone in zones(deck.game)}
    placement = {"main": library(deck.game), "commander": "command_zone", "rune": "rune_deck",
                 "battlefield": "battlefields", "side": "sideboard"}

    def add(zone, card, count):
        entry = card.model_dump(include=CARD_FIELDS)
        piles[zone].extend({"instance_id": secrets.token_hex(16), "card": entry, "tapped": False,
                            "counters": {}, "revealed": False} for _ in range(count))

    for line in deck.cards:
        add(placement[line.zone], line.card, line.qty)
    for zone in ("legend", "champion"):
        if card := getattr(deck, zone):
            add(zone, card, 1)
    for zone, pile in piles.items():
        if _shuffled_zone(zone, deck.game):
            RNG.shuffle(pile)
    return piles


def build_battlefields(game: Game, seats: list[dict]) -> list[dict]:
    if game != "riftbound":
        return []
    ordered = sorted(seats, key=lambda s: s["seat"])
    target = 2 if len(ordered) <= 2 else 3
    battlefields: list[dict] = []
    for seat in ordered:
        if len(battlefields) >= target:
            break
        bf_pile = seat["zones"].get("battlefields") or []
        if bf_pile:
            chosen_id = seat.get("battlefield_id")
            picked = next((c for c in bf_pile if c["card"]["id"] == chosen_id), bf_pile[0])
            battlefields.append({
                "id": f"bf-{len(battlefields) + 1}",
                "name": picked["card"]["name"],
                "card": picked["card"],
                "owner_seat": seat["seat"],
                "controller_seat": None,
                "contested": False,
                "cards": [],
            })
            if len(ordered) == 1 and len(battlefields) < target:
                second = next((c for c in bf_pile if c["instance_id"] != picked["instance_id"]), None)
                if second:
                    battlefields.append({
                        "id": f"bf-{len(battlefields) + 1}",
                        "name": second["card"]["name"],
                        "card": second["card"],
                        "owner_seat": seat["seat"],
                        "controller_seat": None,
                        "contested": False,
                        "cards": [],
                    })
    while len(battlefields) < target:
        idx = len(battlefields) + 1
        battlefields.append({
            "id": f"bf-{idx}",
            "name": f"Battlefield {idx}",
            "card": None,
            "owner_seat": None,
            "controller_seat": None,
            "contested": False,
            "cards": [],
        })
    return battlefields


def initial_turn(game: Game, seats: list[dict]) -> dict:
    first = min(seat["seat"] for seat in seats)
    return {
        "active_seat": first,
        "number": 1,
        "phase": "beginning" if game == "magic" else "awaken",
        "priority_seat": first,
        "showdown": False,
        "focus_seat": None,
        "showdown_battlefield_id": None,
        "showdown_passed": [],
        "started": False,
        "channeled": 0,
        "drawn": 0,
    }


def _turn_quotas(state: dict, active_seat: int) -> tuple[int, int]:
    """Return (expected_channels, expected_draws) for the active seat's current turn."""
    game: Game = state["game"]
    if game != "riftbound":
        return (0, 1)
    ordered = sorted(s["seat"] for s in state["seats"])
    n = len(ordered)
    turn_num = (state.get("turn") or {}).get("number", 1)
    is_last_first_turn = n >= 2 and turn_num == n and active_seat == ordered[-1]
    is_first_multiplayer_t1 = n >= 3 and turn_num == 1 and active_seat == ordered[0]
    return (3 if is_last_first_turn else 2, 0 if is_first_multiplayer_t1 else 1)


def deal_opening_hand(game: Game, piles: dict) -> None:
    if game != "riftbound":
        return
    deck = piles.get("deck") or []
    hand = piles.setdefault("hand", [])
    for _ in range(min(4, len(deck))):
        _move_card(deck, hand, deck[0])


def seat_for(state: dict, user_id: str) -> dict:
    for seat in state["seats"]:
        if seat["user_id"] == user_id:
            return seat
    raise HTTPException(404, "No table with that id.")


def spectator_for(state: dict, user_id: str) -> dict | None:
    for spec in state.get("spectators") or []:
        if spec["user_id"] == user_id:
            return spec
    return None


def assert_member(state: dict, user_id: str) -> dict | None:
    """Return the user's seat dict if seated, None if spectating, or raise 404."""
    for seat in state["seats"]:
        if seat["user_id"] == user_id:
            return seat
    if spectator_for(state, user_id) is not None:
        return None
    raise HTTPException(404, "No table with that id.")


def _seat_by_number(state: dict, seat_number: int) -> dict:
    for seat in state["seats"]:
        if seat["seat"] == seat_number:
            return seat
    raise HTTPException(422, "Unknown seat number.")


def _next_seat(state: dict, current: int) -> int:
    ordered = sorted(seat["seat"] for seat in state["seats"])
    if not ordered:
        return current
    try:
        idx = ordered.index(current)
    except ValueError:
        return ordered[0]
    return ordered[(idx + 1) % len(ordered)]


def _project_card(entry: dict, viewer_seat: int, default_owner_seat: int) -> dict:
    if not entry.get("face_down"):
        return entry
    owner = entry.get("controller_seat") or entry.get("owner_seat") or default_owner_seat
    if owner == viewer_seat:
        return entry
    scrubbed = {
        "instance_id": entry["instance_id"],
        "card": {"id": "", "name": "Hidden card", "img_url": None, "orientation": "portrait"},
        "tapped": entry.get("tapped", False),
        "counters": entry.get("counters", {}),
        "revealed": False,
        "face_down": True,
    }
    for key in ("row", "owner_seat", "controller_seat"):
        if key in entry:
            scrubbed[key] = entry[key]
    return scrubbed


def project(state: dict, user_id: str, lobby_decks: dict | None = None, *, include_zones: bool = True) -> dict:
    own = assert_member(state, user_id)
    viewer_seat = own["seat"] if own is not None else 0
    out = {key: state[key] for key in ("id", "version", "name", "game", "format", "mode", "capacity", "status")}
    out.update(
        your_seat=viewer_seat,
        is_spectator=own is None,
        spectators=[{"display_name": s["display_name"]} for s in state.get("spectators") or []],
        host_seat=seat_for(state, state["host_id"])["seat"],
        rules_mode=state.get("rules_mode", "freeform"),
        seats=[],
    )
    if state.get("playmat") is not None:
        out["playmat"] = state["playmat"]
    if state["status"] == "started":
        turn = dict(state.get("turn") or initial_turn(state["game"], state["seats"]))
        turn.setdefault("started", False)
        turn.setdefault("channeled", 0)
        turn.setdefault("drawn", 0)
        turn.setdefault("focus_seat", None)
        turn.setdefault("showdown_battlefield_id", None)
        turn.setdefault("showdown_passed", [])
        exp_ch, exp_dr = _turn_quotas(state, turn["active_seat"])
        turn["expected_channels"] = exp_ch
        turn["expected_draws"] = exp_dr
        out["turn"] = turn
        out["stack"] = state.get("stack", [])
        out["battlefields"] = [
            {
                **bf,
                "cards": [_project_card(c, viewer_seat, bf.get("owner_seat") or 0) for c in bf.get("cards", [])],
            }
            for bf in state.get("battlefields", [])
        ]
        history = state.get("history") or []
        redo_stack = state.get("redo_stack") or []
        can_undo = bool(own is not None and history and history[-1]["seat"] == viewer_seat)
        can_redo = bool(own is not None and redo_stack and redo_stack[-1]["seat"] == viewer_seat)
        out["can_undo"] = can_undo
        out["can_redo"] = can_redo
        if can_undo:
            out["undo_label"] = history[-1]["label"]
        if can_redo:
            out["redo_label"] = redo_stack[-1]["label"]
        if state.get("last_undo"):
            out["last_undo"] = state["last_undo"]
    if user_id == state["host_id"]:
        out["invite_code"] = state["invite_code"]
    for seat in sorted(state["seats"], key=lambda s: s["seat"]):
        mine = own is not None and seat is own
        view = {key: seat[key] for key in ("seat", "display_name")}
        view["deck"] = lobby_decks.get(seat["seat"]) if lobby_decks is not None else seat["deck"]
        if seat.get("playmat") is not None:
            view["playmat"] = seat["playmat"]
        if seat.get("sleeve") is not None:
            view["sleeve"] = seat["sleeve"]
        if mine and state["status"] == "lobby":
            view["deck_id"] = seat["deck_id"]
            if seat.get("battlefield_id") is not None:
                view["battlefield_id"] = seat["battlefield_id"]
        if include_zones and "zones" in seat:
            view.update(life=seat["life"], counters=seat["counters"], zones={})
            if state["game"] == "riftbound":
                view["rune_pool"] = seat.get("rune_pool") or {"energy": 0, "power": {}}
                view["mulligan_done"] = seat.get("mulligan_done", True)
            for zone, pile in seat["zones"].items():
                zone_view: dict = {"count": len(pile)}
                if not _shuffled_zone(zone, state["game"]):
                    if mine or zone not in ("hand", "sideboard"):
                        zone_view["cards"] = [_project_card(c, viewer_seat, seat["seat"]) for c in pile]
                    elif revealed := [card for card in pile if card["revealed"]]:
                        zone_view["cards"] = revealed
                view["zones"][zone] = zone_view
        out["seats"].append(view)
    return out


def load(conn: sqlite3.Connection, table_id: str) -> dict:
    row = conn.execute("SELECT version, state FROM table_snapshots WHERE table_id = ? ORDER BY version DESC LIMIT 1",
                       (table_id,)).fetchone()
    if not row:
        raise HTTPException(404, "No table with that id.")
    state = json.loads(row["state"])
    for event in conn.execute("SELECT version, event FROM table_events WHERE table_id = ? AND version > ? ORDER BY version",
                              (table_id, row["version"])):
        apply_event(state, json.loads(event["event"]))
        state["version"] = event["version"]
    return state


def delete_table(conn: sqlite3.Connection, table_id: str) -> None:
    conn.execute("DELETE FROM table_events WHERE table_id = ?", (table_id,))
    conn.execute("DELETE FROM table_snapshots WHERE table_id = ?", (table_id,))
    conn.execute("DELETE FROM table_members WHERE table_id = ?", (table_id,))
    conn.execute("DELETE FROM tables WHERE id = ?", (table_id,))


def append(conn: sqlite3.Connection, table_id: str, state: dict | None, event: dict) -> dict:
    version = state["version"] + 1 if state else 1
    state = apply_event(state, event)
    state["version"] = version
    conn.execute("INSERT INTO table_events VALUES (?, ?, ?)", (table_id, version, json.dumps(event)))
    if version == 1 or version % SNAPSHOT_INTERVAL == 0:
        conn.execute("INSERT INTO table_snapshots VALUES (?, ?, ?)", (table_id, version, json.dumps(state)))
        conn.execute("DELETE FROM table_events WHERE table_id = ? AND version <= ?", (table_id, version))
        conn.execute("DELETE FROM table_snapshots WHERE table_id = ? AND version < ?", (table_id, version))
    return state


def apply_event(state: dict | None, event: dict) -> dict:
    kind = event["type"]
    if kind == "created":
        return event["state"]
    assert state is not None
    if kind == "joined":
        state["seats"].append(event["seat"])
    elif kind == "spectated":
        specs = state.setdefault("spectators", [])
        if not any(s["user_id"] == event["spectator"]["user_id"] for s in specs):
            specs.append(event["spectator"])
    elif kind == "selected":
        updates = {"seat": event["seat"], "deck_id": event["deck_id"]}
        if "battlefield_id" in event:
            updates["battlefield_id"] = event["battlefield_id"]
        seat_for(state, event["user_id"]).update(updates)
    elif kind == "rules_mode":
        state["rules_mode"] = event["rules_mode"]
    elif kind == "playmat":
        if event["scope"] == "table":
            state["playmat"] = event["playmat"]
        else:
            seat_for(state, event["user_id"])["playmat"] = event["playmat"]
    elif kind == "sleeve":
        seat_for(state, event["user_id"])["sleeve"] = event["sleeve"]
    elif kind == "started":
        seats = event["seats"]
        state.update(
            status="started",
            seats=seats,
            turn=event.get("turn") or initial_turn(state["game"], seats),
            stack=event.get("stack", []),
            battlefields=event.get("battlefields") if "battlefields" in event else build_battlefields(state["game"], seats),
        )
    elif kind == "played":
        _play(state, seat_for(state, event["user_id"]), event["action"], event["order"])
    else:
        raise ValueError("Unknown tabletop event.")
    return state


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Draw(Input):
    type: Literal["draw"]
    count: int = Field(default=1, ge=1, le=MAX_CARDS)
    effect: bool = False


class Move(Input):
    type: Literal["move"]
    from_zone: str = Field(max_length=40)
    to_zone: str = Field(max_length=40)
    card_id: str | None = Field(default=None, max_length=32)
    position: Literal["top", "bottom"] = "bottom"
    row: Literal["front", "back"] | None = None
    face_down: bool | None = None
    effect: bool = False


class Flip(Input):
    type: Literal["flip"]
    zone: str = Field(max_length=40)
    card_id: str = Field(max_length=32)
    face_down: bool


class Tap(Input):
    type: Literal["tap"]
    zone: str = Field(max_length=40)
    card_id: str = Field(max_length=32)
    tapped: bool


class Counter(Input):
    type: Literal["counter"]
    name: str = Field(min_length=1, max_length=32)
    value: int = Field(ge=-99999, le=99999)
    zone: str | None = Field(default=None, max_length=40)
    card_id: str | None = Field(default=None, max_length=32)


class Life(Input):
    type: Literal["life"]
    value: int = Field(ge=-99999, le=99999)


class Shuffle(Input):
    type: Literal["shuffle"]
    zone: str = Field(max_length=30)


class Reveal(Input):
    type: Literal["reveal"]
    zone: Literal["hand", "sideboard"] = "hand"
    card_id: str = Field(max_length=32)
    revealed: bool = True


class Mulligan(Input):
    type: Literal["mulligan"]
    count: int | None = Field(default=None, ge=0, le=MAX_CARDS)
    card_ids: list[str] | None = Field(default=None, max_length=MAX_CARDS)


class SetPlaymat(Input):
    type: Literal["set_playmat"]
    playmat: str | None = Field(default=None, max_length=40)
    scope: Literal["seat", "table"] = "seat"


class PassTurn(Input):
    type: Literal["pass_turn"]


class SetPhase(Input):
    type: Literal["set_phase"]
    phase: str = Field(max_length=24)


class SetShowdown(Input):
    type: Literal["set_showdown"]
    active: bool
    battlefield_id: str | None = Field(default=None, max_length=32)


class PassFocus(Input):
    type: Literal["pass_focus"]


class SetSleeve(Input):
    type: Literal["set_sleeve"]
    sleeve: str | None = Field(default=None, max_length=32)


class ClaimBattlefield(Input):
    type: Literal["claim_battlefield"]
    battlefield_id: str = Field(max_length=32)
    controller_seat: int | None = None
    contested: bool | None = None


class RunePool(Input):
    type: Literal["rune_pool"]
    energy: int | None = Field(default=None, ge=0, le=99)
    domain: str | None = Field(default=None, max_length=24)
    value: int | None = Field(default=None, ge=0, le=99)


class PushStack(Input):
    type: Literal["push_stack"]
    from_zone: str | None = Field(default=None, max_length=40)
    card_id: str | None = Field(default=None, max_length=32)
    label: str | None = Field(default=None, min_length=1, max_length=80)
    target_ref: str | None = Field(default=None, max_length=80)


class PassPriority(Input):
    type: Literal["pass_priority"]


class CounterStack(Input):
    type: Literal["counter_stack"]
    stack_id: str = Field(max_length=32)
    countered: bool = True


class ResolveStack(Input):
    type: Literal["resolve_stack"]
    stack_id: str | None = Field(default=None, max_length=32)
    to_zone: str | None = Field(default=None, max_length=40)


class Undo(Input):
    type: Literal["undo"]


class Redo(Input):
    type: Literal["redo"]


class SetRulesMode(Input):
    type: Literal["set_rules_mode"]
    rules_mode: RulesMode


class SpawnToken(Input):
    type: Literal["spawn_token"]
    to_zone: str = Field(max_length=40)
    card_id: str | None = Field(default=None, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=60)
    might: int | None = Field(default=None, ge=0, le=99)
    text: str | None = Field(default=None, max_length=200)
    count: int = Field(default=1, ge=1, le=10)


class RemoveToken(Input):
    type: Literal["remove_token"]
    zone: str = Field(max_length=40)
    card_id: str = Field(max_length=32)


class AutoPayRunes(Input):
    type: Literal["auto_pay_runes"]
    energy: int = Field(default=0, ge=0, le=20)
    power: int = Field(default=0, ge=0, le=10)
    domain: str | None = Field(default=None, max_length=24)
    domains: list[Annotated[str, Field(max_length=24)]] = Field(default_factory=list, max_length=8)
    label: str | None = Field(default=None, max_length=80)


class AutoStartTurn(Input):
    type: Literal["auto_start_turn"]


class ConquerBattlefield(Input):
    type: Literal["conquer_battlefield"]
    battlefield_id: str = Field(max_length=32)
    score: bool = True


ACTION = TypeAdapter(Annotated[
    Draw | Move | Flip | Tap | Counter | Life | Shuffle | Reveal | Mulligan
    | SetPlaymat | SetSleeve | PassTurn | SetPhase | SetShowdown | PassFocus | ClaimBattlefield
    | RunePool | PushStack | PassPriority | CounterStack | ResolveStack
    | Undo | Redo | SetRulesMode | SpawnToken | RemoveToken
    | AutoPayRunes | AutoStartTurn | ConquerBattlefield,
    Field(discriminator="type"),
])


def _board_snapshot(state: dict) -> dict:
    return copy.deepcopy({
        "seats": state["seats"],
        "battlefields": state.get("battlefields", []),
        "turn": state.get("turn"),
        "stack": state.get("stack", []),
    })


def _restore_snapshot(state: dict, snap: dict) -> None:
    restored = copy.deepcopy(snap)
    state["seats"] = restored["seats"]
    state["battlefields"] = restored["battlefields"]
    state["turn"] = restored["turn"]
    state["stack"] = restored["stack"]


def _action_label(action: dict) -> str:
    kind = action["type"]
    if kind == "tap":
        return "tap/exhaust"
    if kind == "move":
        return "move"
    if kind == "push_stack":
        return "play to stack/chain"
    if kind == "resolve_stack":
        return "resolve"
    if kind == "counter_stack":
        return "counter"
    if kind == "claim_battlefield":
        return "battlefield control"
    if kind == "rune_pool":
        return "rune pool"
    return kind.replace("_", " ")


def _locks_undo(game: Game, action: dict) -> bool:
    kind = action["type"]
    if kind in UNDO_LOCKING_ACTIONS:
        return True
    if kind == "flip" and not action["face_down"]:
        return True
    if kind == "move" and not _is_bf_zone(action["from_zone"]) and _shuffled_zone(action["from_zone"], game):
        return True
    return False


def validate_playmat(playmat: str | None) -> str | None:
    if playmat is None or playmat == "":
        return None
    if playmat not in ALLOWED_PLAYMATS:
        raise HTTPException(422, "Unknown playmat.")
    return playmat


def _card_in(pile: list[dict], instance_id: str) -> dict:
    for card in pile:
        if card["instance_id"] == instance_id:
            return card
    raise HTTPException(422, "No such card in that zone.")


def _battlefield_by_id(state: dict, bf_id: str) -> dict:
    for bf in state.get("battlefields", []):
        if bf["id"] == bf_id:
            return bf
    raise HTTPException(422, "Unknown battlefield.")


def _is_bf_zone(zone: str) -> bool:
    return zone.startswith("bf:")


def _move_card(source: list[dict], dest: list[dict], card: dict, position: str = "bottom",
               *, preserve_state: bool = False) -> None:
    source.remove(card)
    if source is not dest and not preserve_state:
        card.update(tapped=False, counters={}, revealed=False)
        card.pop("row", None)
        card.pop("face_down", None)
    dest.insert(0 if position == "top" else len(dest), card)


def _play(state: dict, seat: dict, action: dict, order: list[str] | None) -> None:
    """Validate and apply the same operation during play and replay."""
    kind = action["type"]
    history = state.setdefault("history", [])
    redo_stack = state.setdefault("redo_stack", [])

    if kind == "undo":
        if not history or history[-1]["seat"] != seat["seat"]:
            raise HTTPException(409, "Nothing to undo (cannot undo past a draw, reveal, or another player's action).")
        frame = history.pop()
        redo_stack.append({"seat": seat["seat"], "label": frame["label"], "snapshot": _board_snapshot(state)})
        if len(redo_stack) > MAX_UNDO:
            del redo_stack[:-MAX_UNDO]
        _restore_snapshot(state, frame["snapshot"])
        state["last_undo"] = f"{seat['display_name']} undid {frame['label']}."
        return

    if kind == "redo":
        if not redo_stack or redo_stack[-1]["seat"] != seat["seat"]:
            raise HTTPException(409, "Nothing to redo.")
        frame = redo_stack.pop()
        history.append({"seat": seat["seat"], "label": frame["label"], "snapshot": _board_snapshot(state)})
        if len(history) > MAX_UNDO:
            del history[:-MAX_UNDO]
        _restore_snapshot(state, frame["snapshot"])
        state["last_undo"] = f"{seat['display_name']} redid {frame['label']}."
        return

    locks = _locks_undo(state["game"], action)
    pre_snapshot = None if (locks or kind == "set_playmat") else _board_snapshot(state)
    _apply_play(state, seat, action, order)
    state.pop("last_undo", None)
    if locks:
        history.clear()
        redo_stack.clear()
    elif pre_snapshot is not None:
        if history and history[-1]["seat"] != seat["seat"]:
            history.clear()
        history.append({"seat": seat["seat"], "label": _action_label(action), "snapshot": pre_snapshot})
        if len(history) > MAX_UNDO:
            del history[:-MAX_UNDO]
        redo_stack.clear()


def _power_domains(action: dict) -> set[str]:
    return {d.strip().lower() for d in [*action.get("domains", []), action.get("domain") or ""]} - {"", "colorless"}


def _pays_power(rune: dict, wanted: set[str]) -> bool:
    return not wanted or any(d.lower() in wanted for d in rune["card"].get("domains") or [])


def _check_guided(state: dict, seat: dict, action: dict) -> None:
    """Guided rules checked only when an action is played, so tables whose saved events predate a rule still load."""
    if state.get("rules_mode") != "guided":
        return
    kind = action["type"]
    turn, stack = state.get("turn") or {}, state.get("stack") or []
    if kind in ("move", "flip") and state["game"] == "riftbound":
        zone = action["to_zone"] if kind == "move" else action["zone"]
        hides = action.get("face_down")
        if kind == "move" and hides is None and zone != action["from_zone"] and (zone == "board" or _is_bf_zone(zone)):
            # Moves between Base and battlefields keep a hidden card hidden.
            source = action["from_zone"]
            cards = _battlefield_by_id(state, source[3:])["cards"] if _is_bf_zone(source) else seat["zones"].get(source, [])
            hides = any(c["instance_id"] == action["card_id"] and c.get("face_down") for c in cards)
        if not hides:
            return
        if not _is_bf_zone(zone) or _battlefield_by_id(state, zone[3:]).get("controller_seat") != seat["seat"]:
            raise HTTPException(409, "Guided mode: cards can only be hidden at a battlefield you control.")
    elif kind == "pass_focus" and turn.get("showdown") and turn.get("focus_seat") != seat["seat"]:
        raise HTTPException(409, "Guided mode: only the player with focus can pass it.")
    elif kind == "resolve_stack" and action.get("stack_id"):
        # A countered item leaves the stack right away, wherever it sits.
        if any(i["id"] == action["stack_id"] and not i.get("countered") for i in stack[:-1]):
            raise HTTPException(409, "Guided mode: resolve the top item first.")
    elif kind == "auto_pay_runes" and action["power"]:
        wanted = _power_domains(action)
        if sum(_pays_power(r, wanted) for r in seat["zones"].get("runes", [])) < action["power"]:
            names = " or ".join(sorted(d.title() for d in wanted))
            raise HTTPException(409, f"Guided mode: not enough {names or 'recyclable'} runes in play to recycle {action['power']} Power.")


def _apply_play(state: dict, seat: dict, action: dict, order: list[str] | None) -> None:
    game: Game = state["game"]
    piles = seat["zones"]
    deck_zone = library(game)
    turn = state.setdefault("turn", initial_turn(game, state["seats"]))
    stack = state.setdefault("stack", [])

    def pile(zone: str) -> list[dict]:
        if _is_bf_zone(zone):
            if game != "riftbound":
                raise HTTPException(422, "Shared battlefields are only available in Riftbound.")
            return _battlefield_by_id(state, zone[3:])["cards"]
        if zone not in piles:
            raise HTTPException(422, "Unknown tabletop zone.")
        return piles[zone]

    def visible_card(zone: str, instance_id: str) -> dict:
        if not _is_bf_zone(zone) and _shuffled_zone(zone, game):
            raise HTTPException(422, "A shuffled pile can only be accessed from the top.")
        card = _card_in(pile(zone), instance_id)
        if _is_bf_zone(zone) and card.get("controller_seat", card.get("owner_seat")) != seat["seat"]:
            raise HTTPException(403, "You can only act on cards you control.")
        return card

    kind = action["type"]
    guided = state.get("rules_mode") == "guided"
    mulligan_pending = game == "riftbound" and any(not s.get("mulligan_done", True) for s in state["seats"])
    if guided and mulligan_pending:
        if kind in ("draw", "auto_start_turn", "pass_turn", "set_phase", "push_stack"):
            raise HTTPException(409, "Guided mode: finish opening mulligan (Keep or Mulligan up to 2) before starting Turn 1.")
        if kind == "move" and action["from_zone"] in ("hand", "rune_deck", "deck"):
            raise HTTPException(409, "Guided mode: finish opening mulligan (Keep or Mulligan up to 2) before starting Turn 1.")

    if guided and turn.get("active_seat") != seat["seat"]:
        if kind in ("pass_turn", "set_phase", "auto_start_turn"):
            raise HTTPException(409, "Guided mode: only the active player can advance the turn.")
        if kind == "draw" and not action.get("effect"):
            raise HTTPException(409, "Guided mode: draw on your own turn (use Effect draw for card abilities).")
        if kind == "move" and action["from_zone"] == "rune_deck" and action["to_zone"] == "runes" and not action.get("effect"):
            raise HTTPException(409, "Guided mode: channel runes on your own turn (use Effect channel for card abilities).")
        if kind == "move" and action["from_zone"] == "hand" and (
            action["to_zone"] in ("board", "battlefield") or _is_bf_zone(action["to_zone"])
        ) and not turn.get("showdown") and not stack:
            raise HTTPException(409, "Guided mode: play cards on your own turn (or use Stack/Chain to respond).")

    if kind == "set_playmat":
        pm = validate_playmat(action["playmat"])
        if action["scope"] == "table":
            if state["host_id"] != seat["user_id"]:
                raise HTTPException(403, "Only the host can change the table default playmat.")
            state["playmat"] = pm
        else:
            seat["playmat"] = pm
    elif kind == "life":
        seat["life"] = action["value"]
    elif kind == "draw":
        if action["count"] > len(piles[deck_zone]):
            raise HTTPException(422, "Not enough cards to draw.")
        if not action.get("effect"):
            _, expected_draws = _turn_quotas(state, turn["active_seat"])
            drawn_so_far = turn.get("drawn", 0)
            if guided:
                remaining = max(0, expected_draws - drawn_so_far)
                if action["count"] > remaining:
                    if expected_draws == 0:
                        raise HTTPException(409, "Guided mode: first player skips drawing on Turn 1 in 3–4 player games (use Effect draw for card abilities).")
                    raise HTTPException(409, "Guided mode: you already drew for this turn (use Effect draw for card abilities).")
            if turn.get("active_seat") == seat["seat"]:
                turn["drawn"] = drawn_so_far + action["count"]
        for _ in range(action["count"]):
            _move_card(piles[deck_zone], piles["hand"], piles[deck_zone][0])
    elif kind == "move":
        zone = action["from_zone"]
        to_zone = action["to_zone"]
        is_normal_channel = (
            game == "riftbound" and zone == "rune_deck" and to_zone == "runes" and not action.get("effect")
        )
        if is_normal_channel:
            expected_channels, _ = _turn_quotas(state, turn["active_seat"])
            channeled_so_far = turn.get("channeled", 0)
            if guided and channeled_so_far >= expected_channels:
                raise HTTPException(409, f"Guided mode: you already channeled {expected_channels} runes this turn (use Effect channel for card abilities).")
            if turn.get("active_seat") == seat["seat"]:
                turn["channeled"] = channeled_so_far + 1
        source, dest = pile(zone), pile(to_zone)
        if action["card_id"] is None:
            if _is_bf_zone(zone) or not _shuffled_zone(zone, game) or not source:
                raise HTTPException(422, "A card id is required unless moving from a nonempty shuffled pile.")
            card = source[0]
        else:
            card = visible_card(zone, action["card_id"])
        preserve = (
            (_is_bf_zone(zone) and (_is_bf_zone(to_zone) or to_zone == "board"))
            or (zone == "board" and _is_bf_zone(to_zone))
            or (zone == to_zone)
        )
        _move_card(source, dest, card, action["position"], preserve_state=preserve)
        if action.get("face_down") is True:
            card["face_down"] = True
        elif action.get("face_down") is False:
            card.pop("face_down", None)
        if _is_bf_zone(to_zone):
            card.setdefault("owner_seat", seat["seat"])
            card["controller_seat"] = seat["seat"]
        elif game == "magic" and to_zone == "battlefield":
            card["row"] = action.get("row") or card.get("row") or _default_row(card["card"])
    elif kind == "flip":
        card = visible_card(action["zone"], action["card_id"])
        if action["face_down"]:
            card["face_down"] = True
        else:
            card.pop("face_down", None)
    elif kind == "tap":
        visible_card(action["zone"], action["card_id"])["tapped"] = action["tapped"]
    elif kind == "reveal":
        visible_card(action["zone"], action["card_id"])["revealed"] = action["revealed"]
    elif kind == "counter":
        zone, instance_id = action["zone"], action["card_id"]
        if (zone is None) != (instance_id is None):
            raise HTTPException(422, "Supply both zone and card id for a card counter.")
        counters = seat["counters"] if zone is None else visible_card(zone, instance_id)["counters"]
        name, value = action["name"], action["value"]
        if value == 0:
            counters.pop(name, None)
        elif name in counters or len(counters) < 32:
            counters[name] = value
        else:
            raise HTTPException(422, "At most 32 counters are supported.")
    elif kind == "pass_turn":
        if game == "riftbound":
            prev_seat = _seat_by_number(state, turn["active_seat"])
            prev_seat["rune_pool"] = {"energy": 0, "power": {}}
        nxt = _next_seat(state, turn["active_seat"])
        turn["active_seat"] = nxt
        turn["number"] = turn.get("number", 1) + 1
        turn["phase"] = "beginning" if game == "magic" else "awaken"
        turn["priority_seat"] = nxt
        turn["showdown"] = False
        turn["started"] = False
        turn["channeled"] = 0
        turn["drawn"] = 0
    elif kind == "set_phase":
        valid = MAGIC_PHASES if game == "magic" else RIFTBOUND_PHASES
        if action["phase"] not in valid:
            raise HTTPException(422, "Unknown turn phase.")
        turn["phase"] = action["phase"]
    elif kind == "set_showdown":
        if game != "riftbound":
            raise HTTPException(422, "Showdown is only available in Riftbound.")
        turn["showdown"] = action["active"]
        if action["active"]:
            bf_id = action.get("battlefield_id")
            if bf_id is not None:
                _battlefield_by_id(state, bf_id)
            turn["showdown_battlefield_id"] = bf_id
            turn["focus_seat"] = seat["seat"]
            turn["showdown_passed"] = []
        else:
            turn["showdown_battlefield_id"] = None
            turn["focus_seat"] = None
            turn["showdown_passed"] = []
    elif kind == "pass_focus":
        if game != "riftbound":
            raise HTTPException(422, "Showdown focus is only available in Riftbound.")
        if not turn.get("showdown"):
            raise HTTPException(409, "No active Showdown.")
        passed = turn.setdefault("showdown_passed", [])
        if seat["seat"] not in passed:
            passed.append(seat["seat"])
        all_seats = {s["seat"] for s in state["seats"]}
        if all_seats.issubset(set(passed)) and not stack:
            turn["showdown"] = False
            turn["focus_seat"] = None
            turn["showdown_battlefield_id"] = None
            turn["showdown_passed"] = []
        else:
            turn["focus_seat"] = _next_seat(state, seat["seat"])
    elif kind == "claim_battlefield":
        if game != "riftbound":
            raise HTTPException(422, "Shared battlefields are only available in Riftbound.")
        bf = _battlefield_by_id(state, action["battlefield_id"])
        if action["controller_seat"] is not None:
            _seat_by_number(state, action["controller_seat"])
        if "controller_seat" in action:
            bf["controller_seat"] = action["controller_seat"]
        if action["contested"] is not None:
            bf["contested"] = action["contested"]
    elif kind == "rune_pool":
        if game != "riftbound":
            raise HTTPException(422, "Rune pool is only available in Riftbound.")
        pool = seat.setdefault("rune_pool", {"energy": 0, "power": {}})
        if action["energy"] is not None:
            pool["energy"] = action["energy"]
        if action["domain"] is not None:
            val = action["value"] if action["value"] is not None else 0
            if val == 0:
                pool["power"].pop(action["domain"], None)
            else:
                pool["power"][action["domain"]] = val
    elif kind == "push_stack":
        if len(stack) >= MAX_STACK:
            raise HTTPException(422, "Too many items on the stack.")
        from_zone, card_id = action["from_zone"], action["card_id"]
        card_obj = None
        if from_zone is not None or card_id is not None:
            if not from_zone or not card_id:
                raise HTTPException(422, "Supply both from_zone and card_id to put a card on the stack.")
            card_obj = visible_card(from_zone, card_id)
            pile(from_zone).remove(card_obj)
            card_obj.update(tapped=False, revealed=True)
        elif not action["label"]:
            raise HTTPException(422, "Provide a card or label to add to the stack.")
        stack.append({
            "id": action["stack_id"],
            "controller_seat": seat["seat"],
            "owner_seat": card_obj.get("owner_seat", seat["seat"]) if card_obj else seat["seat"],
            "source_zone": from_zone,
            "card": card_obj,
            "label": action["label"] or (card_obj["card"]["name"] if card_obj else "Ability"),
            "target_ref": action["target_ref"],
            "countered": False,
            "passed_seats": [seat["seat"]],
        })
        turn["priority_seat"] = _next_seat(state, seat["seat"])
        if turn.get("showdown"):
            turn["showdown_passed"] = []
            turn["focus_seat"] = _next_seat(state, seat["seat"])
    elif kind == "pass_priority":
        if stack:
            top = stack[-1]
            passed = top.setdefault("passed_seats", [])
            if seat["seat"] not in passed:
                passed.append(seat["seat"])
        turn["priority_seat"] = _next_seat(state, seat["seat"])
    elif kind == "counter_stack":
        target = next((item for item in stack if item["id"] == action["stack_id"]), None)
        if not target:
            raise HTTPException(422, "No such item on the stack.")
        target["countered"] = action["countered"]
    elif kind == "resolve_stack":
        if not stack:
            raise HTTPException(422, "The stack is empty.")
        if action["stack_id"]:
            idx = next((i for i, item in enumerate(stack) if item["id"] == action["stack_id"]), None)
            if idx is None:
                raise HTTPException(422, "No such item on the stack.")
            item = stack.pop(idx)
        else:
            item = stack.pop()
        if item.get("card"):
            owner = _seat_by_number(state, item.get("owner_seat", item["controller_seat"]))
            card = item["card"]
            card.update(tapped=False, counters={}, revealed=False)
            to_zone = action["to_zone"]
            if not to_zone:
                if item.get("countered"):
                    to_zone = "graveyard" if game == "magic" else "trash"
                elif game == "magic":
                    ctype = (card["card"].get("type") or "").lower()
                    to_zone = "graveyard" if ("instant" in ctype or "sorcery" in ctype) else "battlefield"
                else:
                    ctype = (card["card"].get("type") or "").lower()
                    to_zone = "trash" if "spell" in ctype else "board"
            if _is_bf_zone(to_zone):
                if game != "riftbound":
                    raise HTTPException(422, "Shared battlefields are only available in Riftbound.")
                card["owner_seat"] = owner["seat"]
                card["controller_seat"] = item["controller_seat"]
                _battlefield_by_id(state, to_zone[3:])["cards"].append(card)
            else:
                if to_zone not in owner["zones"]:
                    raise HTTPException(422, "Unknown destination zone.")
                if game == "magic" and to_zone == "battlefield":
                    card["row"] = _default_row(card["card"])
                owner["zones"][to_zone].append(card)
        turn["priority_seat"] = turn["active_seat"]
    elif kind == "spawn_token":
        to_zone = action["to_zone"]
        dest = pile(to_zone)
        token_info = action.get("token_card") or {
            "id": "token",
            "name": action.get("name") or "Token",
            "img_url": None,
            "orientation": "portrait",
            "type": "Token",
            "supertype": "Token",
            "might": action.get("might"),
            "text": action.get("text") or "",
        }
        ids = action.get("instance_ids") or [secrets.token_hex(16) for _ in range(action["count"])]
        for iid in ids:
            entry: dict = {
                "instance_id": iid,
                "card": copy.deepcopy(token_info),
                "tapped": False,
                "counters": {},
                "revealed": False,
                "is_token": True,
            }
            if _is_bf_zone(to_zone):
                entry["owner_seat"] = seat["seat"]
                entry["controller_seat"] = seat["seat"]
            elif game == "magic" and to_zone == "battlefield":
                entry["row"] = "front"
            dest.append(entry)
    elif kind == "remove_token":
        card = visible_card(action["zone"], action["card_id"])
        if not card.get("is_token"):
            raise HTTPException(422, "Only spawned tokens can be removed from the table.")
        pile(action["zone"]).remove(card)
    elif kind == "auto_pay_runes":
        if game != "riftbound":
            raise HTTPException(422, "Auto-pay runes is only available in Riftbound.")
        pool = seat.setdefault("rune_pool", {"energy": 0, "power": {}})
        energy_need = action["energy"]
        power_need = action["power"]
        wanted = _power_domains(action)
        from_pool = min(pool.get("energy", 0), energy_need)
        energy_from_runes = energy_need - from_pool
        runes_pile = piles["runes"]
        ready_runes = [r for r in runes_pile if not r.get("tapped")]
        if len(ready_runes) < energy_from_runes:
            raise HTTPException(409, f"Not enough ready runes to pay {energy_need} Energy.")
        if len(runes_pile) < power_need:
            raise HTTPException(409, f"Not enough runes in play to recycle {power_need} Power.")
        if from_pool:
            pool["energy"] = pool.get("energy", 0) - from_pool
        for r in ready_runes[:energy_from_runes]:
            r["tapped"] = True
        if power_need:
            to_recycle = sorted(runes_pile, key=lambda r: (not _pays_power(r, wanted), not r.get("tapped")))[:power_need]
            for r in to_recycle:
                _move_card(runes_pile, piles["rune_deck"], r, "bottom")
    elif kind == "auto_start_turn":
        if guided and turn.get("started"):
            raise HTTPException(409, "Guided mode: you already started this turn.")
        if game == "riftbound":
            for z in ("board", "runes", "legend", "champion"):
                for c in piles.get(z, []):
                    c["tapped"] = False
            held = 0
            for bf in state.get("battlefields", []):
                if bf.get("controller_seat") == seat["seat"]:
                    held += 1
                for c in bf.get("cards", []):
                    if c.get("controller_seat", c.get("owner_seat")) == seat["seat"]:
                        c["tapped"] = False
            if held:
                seat["life"] = seat.get("life", 0) + held
            expected_channels, expected_draws = _turn_quotas(state, seat["seat"])
            to_channel = max(0, expected_channels - turn.get("channeled", 0))
            actual_channel = min(to_channel, len(piles.get("rune_deck", [])))
            for _ in range(actual_channel):
                _move_card(piles["rune_deck"], piles["runes"], piles["rune_deck"][0])
            turn["channeled"] = max(turn.get("channeled", 0) + actual_channel, expected_channels)
            to_draw = max(0, expected_draws - turn.get("drawn", 0))
            actual_draw = min(to_draw, len(piles.get("deck", [])))
            for _ in range(actual_draw):
                _move_card(piles["deck"], piles["hand"], piles["deck"][0])
            turn["drawn"] = max(turn.get("drawn", 0) + actual_draw, expected_draws)
            turn["started"] = True
            turn["phase"] = "main"
        else:
            for c in piles.get("battlefield", []):
                c["tapped"] = False
            to_draw = max(0, 1 - turn.get("drawn", 0))
            actual_draw = min(to_draw, len(piles.get("library", [])))
            for _ in range(actual_draw):
                _move_card(piles["library"], piles["hand"], piles["library"][0])
            turn["drawn"] = max(turn.get("drawn", 0) + actual_draw, 1)
            turn["started"] = True
            turn["phase"] = "main1"
    elif kind == "conquer_battlefield":
        if game != "riftbound":
            raise HTTPException(422, "Battlefields are only available in Riftbound.")
        bf = _battlefield_by_id(state, action["battlefield_id"])
        bf["controller_seat"] = seat["seat"]
        bf["contested"] = False
        if action.get("score", True):
            seat["life"] = seat.get("life", 0) + 1
    else:
        zone = action["zone"] if kind == "shuffle" else deck_zone
        if not _shuffled_zone(zone, game):
            raise HTTPException(422, "Only a deck or rune deck can be shuffled.")
        shuffled = pile(zone)
        if kind == "mulligan":
            if guided and game == "riftbound" and seat.get("mulligan_done"):
                raise HTTPException(409, "Guided mode: you already kept or mulliganed your opening hand.")
            card_ids = action.get("card_ids")
            if card_ids is not None:
                unique_ids = list(dict.fromkeys(card_ids))
                if game == "riftbound" and len(unique_ids) > 2:
                    raise HTTPException(422, "Riftbound mulligan allows recycling at most 2 cards.")
                chosen = [_card_in(piles["hand"], cid) for cid in unique_ids]
                for card in chosen:
                    piles["hand"].remove(card)
                for _ in range(min(len(chosen), len(shuffled))):
                    _move_card(shuffled, piles["hand"], shuffled[0])
                ordered_chosen = chosen
                if order is not None and len(chosen) > 1:
                    by_id = {card["instance_id"]: card for card in chosen}
                    ordered_chosen = [by_id[cid] for cid in order if cid in by_id]
                for card in ordered_chosen:
                    card.update(tapped=False, counters={}, revealed=False)
                    card.pop("row", None)
                    card.pop("face_down", None)
                    shuffled.append(card)
                seat["mulligan_done"] = True
                return
            count = action.get("count")
            if count is None:
                raise HTTPException(422, "Supply card_ids or count for mulligan.")
            if count > len(shuffled) + len(piles["hand"]):
                raise HTTPException(422, "Not enough cards for that mulligan.")
            for card in list(piles["hand"]):
                _move_card(piles["hand"], shuffled, card)
            assert order is not None
            by_id = {card["instance_id"]: card for card in shuffled}
            shuffled[:] = [by_id[instance_id] for instance_id in order]
            for _ in range(count):
                _move_card(shuffled, piles["hand"], shuffled[0])
            seat["mulligan_done"] = True
            return
        assert order is not None
        by_id = {card["instance_id"]: card for card in shuffled}
        shuffled[:] = [by_id[instance_id] for instance_id in order]


def play(conn: sqlite3.Connection, state: dict, user_id: str, action: dict) -> dict:
    if spectator_for(state, user_id) is not None and not any(s["user_id"] == user_id for s in state["seats"]):
        raise HTTPException(403, "Spectators cannot modify table state.")
    seat = seat_for(state, user_id)
    if action["type"] == "set_playmat":
        pm = validate_playmat(action["playmat"])
        if action["scope"] == "table" and state["host_id"] != user_id:
            raise HTTPException(403, "Only the host can change the table default playmat.")
        return append(conn, state["id"], state, {
            "type": "playmat", "user_id": user_id, "scope": action["scope"], "playmat": pm,
        })
    if action["type"] == "set_sleeve":
        sl = validate_sleeve(action["sleeve"])
        return append(conn, state["id"], state, {
            "type": "sleeve", "user_id": user_id, "sleeve": sl,
        })
    if action["type"] == "set_rules_mode":
        if state["host_id"] != user_id:
            raise HTTPException(403, "Only the host can change Guided/Freeform mode.")
        return append(conn, state["id"], state, {
            "type": "rules_mode", "rules_mode": action["rules_mode"],
        })
    if state["status"] != "started":
        raise HTTPException(409, "Start the table before playing.")
    _check_guided(state, seat, action)
    order = None
    if action["type"] == "shuffle":
        zone = action.get("zone", library(state["game"]))
        if zone not in seat["zones"] or not _shuffled_zone(zone, state["game"]):
            raise HTTPException(422, "Only a deck or rune deck can be shuffled.")
        order = [card["instance_id"] for card in seat["zones"][zone]]
        RNG.shuffle(order)
    elif action["type"] == "mulligan":
        card_ids = action.get("card_ids")
        if card_ids is not None:
            order = list(dict.fromkeys(card_ids))
            RNG.shuffle(order)
        else:
            zone = library(state["game"])
            order = [card["instance_id"] for card in seat["zones"][zone]]
            order.extend(card["instance_id"] for card in seat["zones"]["hand"])
            RNG.shuffle(order)
    if action["type"] == "push_stack":
        action = {**action, "stack_id": secrets.token_hex(8)}
    if action["type"] == "spawn_token":
        token_card = None
        if action.get("card_id"):
            row = conn.execute(
                "SELECT id, name, img_url, orientation, type, supertype, might, energy, power, domains, text "
                "FROM cards WHERE id = ? AND game = ?",
                (action["card_id"], state["game"]),
            ).fetchone()
            if not row:
                raise HTTPException(404, "Token card not found in catalog.")
            token_card = {
                "id": row["id"],
                "name": row["name"],
                "img_url": row["img_url"],
                "orientation": row["orientation"] or "portrait",
                "type": row["type"] or "Token",
                "supertype": row["supertype"] or "Token",
                "might": row["might"],
                "energy": row["energy"],
                "power": row["power"],
                "domains": json.loads(row["domains"]) if isinstance(row["domains"], str) and row["domains"] else [],
                "text": row["text"] or "",
            }
        action = {
            **action,
            "token_card": token_card,
            "instance_ids": [secrets.token_hex(16) for _ in range(action["count"])],
        }
    return append(conn, state["id"], state, {"type": "played", "user_id": user_id, "action": action, "order": order})
