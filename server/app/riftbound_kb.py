"""Riftbound game knowledge for the coach: a rules primer, keyword glossary and card-text icon translation.

Sources: Riftbound Core Rules (revision 2026-10-09) and the official keyword glossary."""
from __future__ import annotations

import re

PRIMER = """How Riftbound plays (1v1 Duel):
- Win by reaching 8 points. Points come from battlefields: conquer one (gain control, usually by winning combat there)
  for 1 point, or hold one (still control it at the start of your turn) for 1 point. Each battlefield scores once per
  turn. Final point rule: the winning point from a conquer only counts if you scored every battlefield that turn;
  otherwise you draw a card instead. So games are usually won by holding, or by taking both battlefields in one turn.
- Each player brings 3 battlefields; one of each is picked at random, so two are in play.
- Setup: draw 4 cards; each player may mulligan once by setting aside up to 2, drawing that many, then putting the
  set-aside cards on the bottom. The first player channels 2 runes on turn 1, the second player 3.
- Turn: Awaken (ready everything), Beginning (start-of-turn effects, then score held battlefields), Channel (put the
  top 2 runes of your rune deck into play), Draw 1, Main (play cards, move units, fight), Ending (units heal, unspent
  resources are lost).
- Resources: the 12-card rune deck is separate from the main deck, so you never draw resources. Exhaust a rune for
  1 energy (numeric costs); recycle a rune (back to the rune deck) for 1 power of its domain (domain symbols in costs).
  One rune can be exhausted and then recycled. Runes for two domains mean colour screw is possible but you never miss
  a land drop.
- Units have one stat, Might: the damage they deal and the damage they can take. Units enter exhausted, move from
  your base to a battlefield (or between battlefields with Ganking) and fight whoever is there. Damage heals at end
  of turn.
- The Legend sits in play from the start and has an ability; the Chosen Champion starts in the champion zone and can
  be played from there, so it is effectively always in hand.
- Spells are played on your own turn unless they have Action (also during showdowns) or Reaction (any time).
- Deck building: 1 Legend, a Chosen Champion sharing the Legend's champion tag, 40+ main deck (champion included,
  exactly 40 is standard at events), 12 runes, 3 battlefields with different names, max 3 copies per name, max 3
  Signature cards (only for your champion), only the Legend's domains."""

KEYWORDS = {
    "Accelerate": "Optional extra cost of 1 energy + 1 power of my domain when played: I enter ready instead of exhausted.",
    "Action": "May be played during showdowns, on any player's turn.",
    "Ambush": "May be played to a battlefield where you control units, with Reaction timing while doing so.",
    "Assault": "Assault X: +X Might while attacking.",
    "Backline": "Must be assigned lethal damage after my controller's other units without Backline.",
    "Deathknell": "Triggers when this permanent is killed and goes to the trash.",
    "Deflect": "Deflect X: opponents pay X more power (any domain) to target me with a spell or ability.",
    "Deploy": "Gear played only to a battlefield; works while there and is killed when an opponent holds that battlefield.",
    "Disarm": "Disarm X: when I attack, an enemy unit here gets -X Might this turn.",
    "Empower": "Activated: pay the cost to give this the Empowered status.",
    "Empowered": "While Empowered, gains the ability that follows.",
    "Equip": "Equipment gear: pay the cost to attach it to a unit you control.",
    "Flow": "May be played from your trash for its Flow cost, then banished.",
    "Ganking": "May move from one battlefield to another.",
    "Hidden": "Pay 1 power to hide facedown at a battlefield you control; from next turn it can be played there for free "
              "with Reaction timing.",
    "Hunt": "Hunt X: when I conquer or hold, gain X XP.",
    "Legion": "If you played another main deck card this turn, gains the ability that follows.",
    "Level": "Level N: while you have N+ XP, gains the ability that follows.",
    "Quick-Draw": "Gear with Reaction timing that attaches to a unit you control when played.",
    "Reaction": "May be played any time, including closed states, on any player's turn.",
    "Repeat": "Optional extra cost: pay it to resolve the effect one more time.",
    "Shield": "Shield X: +X Might while defending.",
    "Show Off": "As you play this, reveal a qualifying card in hand or pick one on the board to unlock the extra effect.",
    "Tank": "Must be assigned lethal damage before my controller's other units without Tank.",
    "Temporary": "Killed at the start of its controller's Beginning Phase, before scoring.",
    "Unique": "Only one card with this name per deck.",
    "Vision": "When played, predict (look at the top card of your deck; recycle it or leave it).",
    "Weaponmaster": "When played, may attach an Equipment you control for its Equip cost minus 1 power.",
    "Stun": "A stunned unit deals no combat damage this turn.",
    "Mighty": "A unit is Mighty while its Might is 5 or more.",
    "Buff": "Put a +1 Might buff counter on a unit (a unit holds at most one).",
    "Burn": "Burn X: put the top X cards of that main deck into the trash.",
    "Predict": "Look at the top X cards of your deck, recycle any of them and put the rest back in any order.",
}
# General flavour of each domain; individual cards vary.
DOMAINS = {
    "Fury": "Aggressive: attack early and deal direct damage.",
    "Calm": "Defensive: protect your units and outlast the opponent.",
    "Mind": "Spells: card draw, prediction and clever answers.",
    "Body": "Big units: grow your units and overpower the board.",
    "Chaos": "Tricky: surprise plays, hidden cards and disruption.",
    "Order": "Go wide: many units that work together.",
}
RULES_URL = "https://playriftbound.com"


def primer_points() -> list[str]:
    """PRIMER as one string per bullet."""
    points: list[str] = []
    for line in PRIMER.splitlines()[1:]:
        if line.startswith("- "):
            points.append(line[2:])
        elif points:
            points[-1] += " " + line.strip()
    return points


KEYWORD_RE = re.compile(r"\[(" + "|".join(re.escape(k) for k in sorted(KEYWORDS, key=len, reverse=True)) + r")(?: \d+)?\]")
_ICON_RE = re.compile(r":rb_([a-z]+)(?:_([a-z0-9]+))?:")


def _icon(m: re.Match) -> str:
    kind, arg = m.group(1), m.group(2)
    if kind == "energy":
        return f"{{{arg} energy}}"
    if kind == "rune":
        return "{any-domain power}" if arg == "rainbow" else f"{{{arg.capitalize()} power}}"
    if kind == "might":
        return "Might"
    if kind == "exhaust":
        return "{exhaust}"
    return m.group(0)


def plain(text: str) -> str:
    """Card text with icon codes spelled out."""
    return _ICON_RE.sub(_icon, text or "")


def keywords(text: str) -> set[str]:
    return set(KEYWORD_RE.findall(text or ""))


def glossary(texts: list[str]) -> str:
    used = sorted(set().union(*(keywords(t) for t in texts)) | {k for k in ("Stun", "Mighty", "Buff")
                                                               if any(k.lower() in (t or "").lower() for t in texts)})
    return "Keywords on these cards:\n" + "\n".join(f"- {k}: {KEYWORDS[k]}" for k in used) if used else ""
