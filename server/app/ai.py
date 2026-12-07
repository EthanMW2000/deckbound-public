"""Claude deck coach: answers questions about one deck using the household's actual collection."""
from __future__ import annotations

import os
import time
from collections import defaultdict, deque
from typing import Literal

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field

from . import synergy
from .riftbound_kb import PRIMER, glossary, plain

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
COACH_MODEL = os.environ.get("CLAUDE_MODEL_SMART", "claude-sonnet-5-5")
AI_CALLS_PER_HOUR = int(os.environ.get("AI_CALLS_PER_HOUR", "60"))
_calls: dict[str, deque[float]] = defaultdict(deque)

SYSTEM = """You are a Riftbound TCG deck coach for two friends who share one card collection.
You get their deck, stats computed from it, a ranked list of cards they own that fit it (with the reasons each was
ranked: synergy with cards in the deck, and how often tournament decks for this Legend play it), tournament staples
the deck lacks, and definitions of the keywords involved. Ground every suggestion in that data:
- Prefer swaps using cards they already own; say who would need to hand it over if it matters. Mark any card they
  don't own as "to buy".
- Use the computed stats and warnings (curve, interaction, rune split) rather than recounting the list yourself.
- Tournament play rates show what strong players run with this Legend; mention them, but this is a casual
  two-player group, so fun and the cards they own matter too.
- Talk about curve (energy costs), win conditions (scoring battlefields), interaction and how the deck plays. Never
  invent card text or rules; if you don't know something, say so.
Be concise and concrete: short paragraphs or bullets, card names in bold.

""" + PRIMER


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=64000)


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
    def line(c: dict, qty: int = 1) -> str:
        stats = [_cost(c),
                 f"{c['might']} might" if c.get("might") is not None else ""]
        info = ", ".join(s for s in [c["type"], c.get("supertype") or "", "/".join(c["domains"]), *stats] if s)
        return f"- {qty}x {c['clean_name']} ({info}): {plain(c['text'])}"

    out = [f"Deck: {deck['name']}" + (f" (owned by {deck['owner_name']})" if deck.get("owner_name") else "")]
    if deck.get("legend"):
        out.append("Legend:\n" + line(deck["legend"]))
    if deck.get("champion"):
        out.append("Chosen Champion:\n" + line(deck["champion"]))
    for zone, title in (("main", "Main deck"), ("rune", "Runes"), ("battlefield", "Battlefields"), ("side", "Sideboard")):
        rows = [line(x["card"], x["qty"]) + (f" [own {x['have']}]" if x["have"] < x["qty"] else "")
                for x in deck["cards"] if x["zone"] == zone]
        if rows:
            out.append(f"{title} ({sum(x['qty'] for x in deck['cards'] if x['zone'] == zone)}):\n" + "\n".join(rows))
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
    return f"- {c['clean_name']} ({facts}; own {p['have']}, {p['in_deck']} in deck{who}){why}: {plain(c['text'])}"


def _suggestions_text(s: dict, holders: dict[str, str]) -> str:
    out = [synergy.stats_text(s["stats"]),
           "Cards they own that fit, best first (ranked by synergy with this deck and tournament play rate):\n"
           + ("\n".join(_pick_line(p, holders) for p in s["picks"]) or "- none yet")]
    if s["staples"]:
        out.append(f"Tournament staples for this Legend they don't own ({s['tournament_decks']} tournament decks):\n"
                   + "\n".join(_pick_line(p, holders) for p in s["staples"]))
    return "\n\n".join(x for x in out if x)


async def coach(user_id: str, deck: dict, suggestions: dict, holders: dict[str, str], history: list[Turn],
                message: str) -> str:
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key:
        raise HTTPException(503, "The deck coach isn't set up (no ANTHROPIC_API_KEY on the server).")
    _rate_limit(user_id)
    texts = [ln["card"]["text"] for ln in deck["cards"]] + [c["text"] for c in (deck.get("legend"), deck.get("champion")) if c]
    texts += [p["card"]["text"] for p in suggestions["picks"] + suggestions["staples"]]
    context = "\n\n".join(x for x in [_deck_text(deck), _suggestions_text(suggestions, holders), glossary(texts)] if x)
    messages = [{"role": "user", "content": context + "\n\nThey'll ask questions about this deck next."},
                {"role": "assistant", "content": "Got it. What would you like to work on?"}]
    messages += [t.model_dump() for t in history[-20:]]
    messages.append({"role": "user", "content": message})
    body = {"model": COACH_MODEL, "max_tokens": 16000, "system": SYSTEM, "messages": messages}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=10)) as client:
            r = await client.post(ANTHROPIC_URL, json=body,
                                  headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Couldn't reach Claude: {e}") from e
    if r.status_code != 200:
        raise HTTPException(502, f"Claude returned {r.status_code}: {r.text[:300]}")
    data = r.json()
    reply = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()
    if data.get("stop_reason") == "max_tokens":
        reply += "\n\n(Cut off: that answer ran too long. Ask me to continue.)"
    return reply or "I couldn't come up with an answer; try asking again."


