"""Claude deck coach: answers questions about one deck using the household's actual collection."""
from __future__ import annotations

import json
import os
import time
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import synergy
from .riftbound_kb import PRIMER, glossary, plain

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
COACH_MODEL = os.environ.get("CLAUDE_MODEL_SMART", "claude-sonnet-5-5")
AI_CALLS_PER_HOUR = int(os.environ.get("AI_CALLS_PER_HOUR", "60"))
_calls: dict[str, deque[float]] = defaultdict(deque)

SYSTEM = """You are a Riftbound TCG deck coach for {audience}.
You get their deck, stats computed from it, a ranked list of cards in their collection that fit it (with the reasons each was
ranked: synergy with cards in the deck, and how often tournament decks for this Legend play it), tournament staples
the deck lacks, and definitions of the keywords involved. Ground every suggestion in that data:
- Prefer swaps using cards in their collection. {holder_guidance} Mark cards not in the collection as "to buy".
- The ranked picks are not the whole collection. Use search_collection for ownership questions and to find
  alternatives outside the picks (including cards currently in another deck in the workspace). Check the results
  before saying a card is not owned. Binder copies (deck: null) are free to use; in a shared household collection,
  unassigned binder copies (owner: null) are shared household stock that the user can freely use, trade, or sell —
  only copies actively sleeved in another person's Owned deck belong to that deck's owner.
- Use search_catalog to search the full Riftbound card catalog (owned or unowned) by name, rules text, workspace
  deck name, type, domain, tag, or cost. Use it whenever you need to see what cards exist in Riftbound, find
  answers or synergies outside the ranked picks, or check the exact text and stats of any card or opponent matchup
  before answering rather than guessing or saying you can't see it.
- You can see live market prices (normal, foil, etched, and alt-art variants) and friends' spare binder copies.
  Whenever the user asks about buying, selling, or trading cards — or comparing card values — call
  lookup_trade_market with the card names involved (or check prices/friends_have in search results) to compare exact
  prices by finish/variant, flag if any friends have spare copies available to trade instead of buying online, and
  give concrete buy/sell/trade advice. Never say you can't see prices without checking lookup_trade_market first.
- Use the computed stats and warnings (curve, interaction, rune split) rather than recounting the list yourself.
- Tournament play rates show what strong players run with this Legend; mention them, but fun and the cards they own
  matter too.
- Talk about curve (energy costs), win conditions (scoring battlefields), interaction and how the deck plays. Never
  invent card text or rules; if you don't know something, say so.
Be concise and concrete: short paragraphs or bullets, card names in bold.
When the user asks for edits or you recommend concrete list changes, explain them in your normal text
and call propose_deck_changes with exact catalog IDs from the deck, suggestions, collection, or catalog results.
Include only edits you recommend together, using one swap for each replacement.
Target deck lines (main, rune, battlefield, side), not the Legend or chosen Champion slots.

"""

SYSTEM_MAGIC = """You are a Magic: The Gathering deck coach for {audience}.
You get their {format} deck list and can search both their collection and the full Magic card catalog:
- Prefer upgrades and swaps using cards in their collection when possible. {holder_guidance} Mark cards not in the
  collection as "to buy".
- Use search_collection for ownership questions and to find owned Magic cards in their workspace (including cards in
  other decks). Check the results before saying a card is not owned. Binder copies (deck: null) are free to use; in a
  shared household collection, unassigned binder copies (owner: null) are shared household stock that the user can
  freely use, trade, or sell — only copies actively sleeved in another person's Owned deck belong to that deck's owner.
- Use search_catalog to search the full Magic card catalog (owned or unowned) by name, oracle text, workspace deck
  name, type, color identity (domain: White, Blue, Black, Red, Green), keyword (tag), or mana value (max_energy).
  Use it to look up any card's exact oracle text and stats, find synergies, ramp, removal, or answers across all of
  Magic, or understand opponent cards and matchups before answering instead of guessing.
- You can see live market prices (normal, foil, etched, and printings) and friends' spare binder copies. Whenever the
  user asks about buying, selling, or trading cards — or comparing card values — call lookup_trade_market with the
  card names involved to compare exact prices by finish/printing, check whether any friends have spare copies to
  trade before buying online, and give concrete buy/sell/trade advice. Never say you can't see prices without
  checking lookup_trade_market first.
- Talk about mana curve, color identity (for Commander), ramp, card draw, removal/interaction, and win conditions.
  Never invent card text or rules; if you don't know something, look it up or say so.
Be concise and concrete: short paragraphs or bullets, card names in bold.
When the user asks for edits or you recommend concrete list changes, explain them in your normal text
and call propose_deck_changes with exact catalog IDs from the deck, collection, or catalog results.
Include only edits you recommend together, using one swap for each replacement.
Target valid deck zones ({zones}).
"""


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=64000)


class ChangeLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    card_id: str = Field(min_length=1, max_length=100)
    zone: Literal["main", "rune", "battlefield", "side", "commander"]
    qty: int = Field(ge=1, le=99)


class DeckChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["add", "remove", "swap"]
    add: ChangeLine | None = None
    remove: ChangeLine | None = None

    @model_validator(mode="after")
    def operands(self) -> DeckChange:
        if (self.add is not None) != (self.op != "remove") or (self.remove is not None) != (self.op != "add"):
            raise ValueError("Add needs add, remove needs remove, and swap needs both.")
        return self


class ProposedChanges(BaseModel):
    changes: list[DeckChange] = Field(min_length=1, max_length=20)


@dataclass
class CoachResult:
    reply: str
    changes: tuple[DeckChange, ...] = ()


PROPOSAL_TOOL = {
    "name": "propose_deck_changes",
    "description": "Offer deck line edits for the user to review. This does not update the deck.",
    "input_schema": ProposedChanges.model_json_schema(),
}


class CollectionSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="", max_length=100)
    text: str = Field(default="", max_length=120)
    type: str = Field(default="", max_length=40)
    domain: str = Field(default="", max_length=40)
    deck: str = Field(default="", max_length=100)
    max_energy: int | None = Field(default=None, ge=0)
    max_power: int | None = Field(default=None, ge=0)
    offset: int = Field(default=0, ge=0)


COLLECTION_TOOL = {
    "name": "search_collection",
    "description": "Search owned printings for this game by partial name, rules text, or deck name, type/domain (color identity in Magic), and maximum energy (mana value in Magic) or power cost. Results include stats, finishes, and where copies are kept; use next_offset to continue.",
    "input_schema": CollectionSearch.model_json_schema(),
}


class CatalogSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="", max_length=100)
    text: str = Field(default="", max_length=120)
    type: str = Field(default="", max_length=40)
    domain: str = Field(default="", max_length=40)
    tag: str = Field(default="", max_length=60)
    deck: str = Field(default="", max_length=100)
    max_energy: int | None = Field(default=None, ge=0)
    max_power: int | None = Field(default=None, ge=0)
    offset: int = Field(default=0, ge=0)


CATALOG_TOOL = {
    "name": "search_catalog",
    "description": "Search the full card catalog for this game (owned or unowned) by partial name, rules text, or workspace deck name, type, domain (color identity in Magic), tag (keyword in Magic), and maximum energy (mana value in Magic) or power cost. Returns stats, rules text, prices, friends_have, and owned_qty; use next_offset to continue.",
    "input_schema": CatalogSearch.model_json_schema(),
}


class TradeMarketLookup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    card_names: list[str] = Field(min_length=1, max_length=10)


TRADE_MARKET_TOOL = {
    "name": "lookup_trade_market",
    "description": "Look up live market prices (normal, foil, etched, and alt-art variants), your workspace's owned binder/deck copies, and friends' spare binder copies available to trade for up to 10 card names. Use this for any buy, sell, trade, or price comparison question.",
    "input_schema": TradeMarketLookup.model_json_schema(),
}


def _proposals(blocks: list[dict]) -> tuple[DeckChange, ...]:
    changes = []
    for block in blocks:
        if block.get("type") != "tool_use" or block.get("name") != PROPOSAL_TOOL["name"]:
            continue
        args = block.get("input")
        edits = args.get("changes") if isinstance(args, dict) else None
        if not isinstance(edits, list):
            continue
        for item in edits[:20]:
            try:
                changes.append(DeckChange.model_validate(item))
            except ValidationError:
                continue
        break
    return tuple(changes)


def _rate_limit(user_id: str) -> None:
    q = _calls[user_id]
    while q and q[0] < time.monotonic() - 3600:
        q.popleft()
    if len(q) >= AI_CALLS_PER_HOUR:
        raise HTTPException(429, "That's a lot of coaching for one hour; try again later.")
    q.append(time.monotonic())


def _cost(c: dict) -> str:
    if c.get("energy") is None:
        return ""
    doms = [d for d in c.get("domains") or [] if d != "Colorless"]
    power = f" + {c['power']} {'/'.join(doms) or 'any'} power" if c.get("power") else ""
    return f"{c['energy']} energy{power}"


def _deck_text(deck: dict) -> str:
    magic = deck.get("game") == "magic"

    def line(c: dict, qty: int = 1) -> str:
        if magic:
            extra = c.get("extra") or {}
            pt = f"{extra['power']}/{extra['toughness']}" if extra.get("power") is not None and extra.get("toughness") is not None else ""
            loyalty = f"loyalty {extra['loyalty']}" if extra.get("loyalty") is not None else ""
            cost = extra.get("mana_cost") or (f"MV {c['energy']}" if c.get("energy") is not None else "")
            type_line = " ".join(x for x in (c.get("supertype") or "", c["type"]) if x)
            info = ", ".join(s for s in [type_line, "/".join(c["domains"]), cost, pt, loyalty] if s)
            return f"- {qty}x {c['clean_name']} [id: {c['id']}] ({info}): {(c['text'] or '').replace(chr(10), ' ')}"
        stats = [_cost(c),
                 f"{c['might']} might" if c.get("might") is not None else ""]
        info = ", ".join(s for s in [c["type"], c.get("supertype") or "", "/".join(c["domains"]), *stats] if s)
        return f"- {qty}x {c['clean_name']} [id: {c['id']}] ({info}): {plain(c['text'])}"

    header = f"Deck: {deck['name']}"
    if magic and deck.get("format"):
        header += f" ({deck['format'].capitalize()})"
    if deck.get("owner_name"):
        header += f" (owned by {deck['owner_name']})"
    out = [header]
    if not magic:
        if deck.get("legend"):
            out.append("Legend:\n" + line(deck["legend"]))
        if deck.get("champion"):
            out.append("Chosen Champion:\n" + line(deck["champion"]))
    zones = (("commander", "Commander"), ("main", "Main deck"), ("side", "Sideboard")) if magic else (
        ("main", "Main deck"), ("rune", "Runes"), ("battlefield", "Battlefields"), ("side", "Sideboard"))
    for zone, title in zones:
        rows = [line(x["card"], x["qty"]) + (f" [own {x['have']}]" if x["have"] < x["qty"] else "")
                for x in deck["cards"] if x["zone"] == zone]
        if rows:
            out.append(f"{title} ({sum(x['qty'] for x in deck['cards'] if x['zone'] == zone)}):\n" + "\n".join(rows))
    if not magic:
        probs = [p["message"] for p in deck["problems"]]
        out.append("Rule problems:\n" + ("\n".join(f"- {p}" for p in probs) if probs else "- none, the deck is legal"))
    if deck.get("notes"):
        out.append("Their notes: " + deck["notes"])
    return "\n\n".join(out)


def _pick_line(p: dict, holders: dict[str, str]) -> str:
    c = p["card"]
    facts = ", ".join(x for x in [c["type"], "/".join(c["domains"]),
                                  _cost(c),
                                  f"{c['might']} might" if c.get("might") is not None else ""] if x)
    who = f"; held by {holders[c['clean_name']]}" if holders.get(c["clean_name"]) else ("; to buy" if not p["have"] else "")
    why = f" [why: {'; '.join(p['reasons'])}]" if p["reasons"] else ""
    return f"- {c['clean_name']} [id: {c['id']}] ({facts}; own {p['have']}, {p['in_deck']} in deck{who}){why}: {plain(c['text'])}"


def _suggestions_text(s: dict, holders: dict[str, str]) -> str:
    out = [synergy.stats_text(s["stats"]),
           "Cards they own that fit, best first (ranked by synergy with this deck and tournament play rate):\n"
           + ("\n".join(_pick_line(p, holders) for p in s["picks"]) or "- none yet")]
    if s["staples"]:
        out.append(f"Tournament staples for this Legend they don't own ({s['tournament_decks']} tournament decks):\n"
                   + "\n".join(_pick_line(p, holders) for p in s["staples"]))
    return "\n\n".join(x for x in out if x)


async def coach(user_id: str, deck: dict, suggestions: dict | None, holders: dict[str, str], history: list[Turn],
                message: str, search_collection: Callable[[CollectionSearch], dict],
                search_catalog: Callable[[CatalogSearch], dict] | None = None,
                lookup_trade_market: Callable[[TradeMarketLookup], dict] | None = None) -> CoachResult:
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key:
        raise HTTPException(503, "The deck coach isn't set up (no ANTHROPIC_API_KEY on the server).")
    _rate_limit(user_id)
    magic = deck.get("game") == "magic"
    parts = [_deck_text(deck)]
    if not magic and suggestions:
        texts = [ln["card"]["text"] for ln in deck["cards"]] + [c["text"] for c in (deck.get("legend"), deck.get("champion")) if c]
        texts += [p["card"]["text"] for p in suggestions["picks"] + suggestions["staples"]]
        parts += [_suggestions_text(suggestions, holders), glossary(texts)]
    context = "\n\n".join(x for x in parts if x)
    messages = [{"role": "user", "content": context + "\n\nThey'll ask questions about this deck next."},
                {"role": "assistant", "content": "Got it. What would you like to work on?"}]
    messages += [t.model_dump() for t in history[-20:]]
    messages.append({"role": "user", "content": message})
    household = deck["workspace_kind"] == "household"
    audience = "players with a shared household collection" if household else "a player with a personal collection"
    holder_guidance = "Say who would need to hand a card over if it matters." if household else ""
    if magic:
        fmt = (deck.get("format") or "commander").capitalize()
        zones = "commander, main, side" if deck.get("format") == "commander" else "main, side"
        system = SYSTEM_MAGIC.format(audience=audience, holder_guidance=holder_guidance, format=fmt, zones=zones)
    else:
        system = SYSTEM.format(audience=audience, holder_guidance=holder_guidance) + PRIMER
    body = {"model": COACH_MODEL, "max_tokens": 16000, "system": system, "messages": messages}
    lookup_tools = (
        [COLLECTION_TOOL]
        + ([CATALOG_TOOL] if search_catalog is not None else [])
        + ([TRADE_MARKET_TOOL] if lookup_trade_market is not None else [])
    )
    lookup_names = {tool["name"] for tool in lookup_tools}
    tools = [PROPOSAL_TOOL, *lookup_tools]
    max_attempts = 5
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=10)) as client:
            for attempt in range(max_attempts):
                r = await client.post(ANTHROPIC_URL, json={**body, "tools": tools},
                                      headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
                if r.status_code != 200:
                    raise HTTPException(502, f"Claude returned {r.status_code}: {r.text[:300]}")
                data = r.json()
                blocks = data.get("content", [])
                calls = [block for block in blocks if block.get("type") == "tool_use"]
                if not any(block.get("name") in lookup_names for block in calls) or attempt == max_attempts - 1:
                    break
                results = []
                for index, call in enumerate(calls):
                    name = call.get("name")
                    if name not in lookup_names or index >= 6:
                        result = {"error": "Finish card lookups first, then propose final edits."}
                    elif name == COLLECTION_TOOL["name"]:
                        try:
                            result = search_collection(CollectionSearch.model_validate(call.get("input")))
                        except ValidationError:
                            result = {"error": "Invalid collection filters."}
                    elif name == CATALOG_TOOL["name"] and search_catalog is not None:
                        try:
                            result = search_catalog(CatalogSearch.model_validate(call.get("input")))
                        except ValidationError:
                            result = {"error": "Invalid catalog filters."}
                    elif name == TRADE_MARKET_TOOL["name"] and lookup_trade_market is not None:
                        try:
                            result = lookup_trade_market(TradeMarketLookup.model_validate(call.get("input")))
                        except ValidationError:
                            result = {"error": "Provide 1 to 10 card names."}
                    else:
                        result = {"error": "Tool is unavailable."}
                    if attempt == max_attempts - 2 and isinstance(result, dict):
                        result = {**result, "note": "Final lookup round complete; answer the user now without further lookups."}
                    results.append({"type": "tool_result", "tool_use_id": call["id"], "content": json.dumps(result)})
                messages.extend([{"role": "assistant", "content": blocks}, {"role": "user", "content": results}])
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Couldn't reach Claude: {e}") from e
    reply = "".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
    if data.get("stop_reason") == "max_tokens":
        reply += "\n\n(Cut off: that answer ran too long. Ask me to continue.)"
    changes = _proposals(blocks)
    fallback = "Review the proposed edits below." if changes else "I couldn't come up with an answer; try asking again."
    return CoachResult(reply or fallback, changes)
