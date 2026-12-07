"""Deterministic Riftbound deck analysis: which cards feed each other, deck stats, and ranked picks for a deck.

A card *provides* its tags, keywords and type (plus derived traits like Mighty or XP). It *wants* what its text asks
for: tags it names ("other Yordles"), Equipment, spells, gear, XP, Mighty units, buffs. Two cards pair when one wants
what the other provides."""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from .riftbound_kb import KEYWORDS, keywords, plain

LABELS = {"type:spell": "spells", "type:gear": "gear", "tag:equipment": "Equipment", "xp": "XP",
          "mighty": "Mighty units", "buff": "buffs"}
_WANT_RULES = [
    ("type:spell", re.compile(r"\b(play|cast)(s|ed)? (a|an|another|your|two|\d+)( \w+)? spells?\b|\bspells? you play\b", re.I)),
    ("type:gear", re.compile(r"\b(play|control|attach)\w* (a|an|another|your)? ?gear\b|\bgear you control\b", re.I)),
    ("tag:equipment", re.compile(r"\bequip(ment|ped)\b", re.I)),
    ("xp", re.compile(r"\bXP\b")),
    ("mighty", re.compile(r"\bMighty\b")),
    ("buff", re.compile(r"\bbuffed\b|\bhas a buff\b|\bbuffs give\b", re.I)),
]
_GIVES_XP = re.compile(r"\bgains? \d+ XP\b", re.I)
_GIVES_BUFF = re.compile(r"\bbuff (a|an|another|it|me|each|all|up to|target|that|your)\b", re.I)
_WANTS_BUFF = re.compile(r"\bbuffed\b|\bhas a buff\b|\bbuffs give\b", re.I)
_GIVES_MIGHT = re.compile(r"\+\d+ Might\b")
INTERACTION = re.compile(r"\b(kill|stun|deals? \d+|recall|banish|counter|return \w+ (enemy )?(unit|gear) to)\b|-\d+ Might", re.I)
DRAW = re.compile(r"\bdraws? (\d+|a card|one)\b", re.I)


def _strip_brackets(text: str) -> str:
    """Drop keyword brackets (a card's own keywords aren't wants) but keep game terms like [Mighty] and [Stun]."""
    return re.sub(r"\[[^\]]*\]", " ", re.sub(r"\[(Mighty|Stun|Buff)\]", r"\1", text))


def _body(text: str) -> str:
    """Card text without reminder text and keyword brackets."""
    return _strip_brackets(re.sub(r"\([^)]*\)", " ", text or ""))


def profile(card: dict, all_tags: set[str]) -> tuple[set[str], set[str]]:
    text = plain(card.get("text") or "")
    no_reminder = re.sub(r"\([^)]*\)", " ", text)
    own = keywords(no_reminder)
    provides = {f"tag:{t.lower()}" for t in card.get("tags") or []}
    provides |= {f"kw:{k.lower()}" for k in own}
    provides.add(f"type:{(card.get('type') or '').lower()}")
    if (card.get("might") or 0) >= 5 or _GIVES_MIGHT.search(text):
        provides.add("mighty")
    if "Hunt" in own or _GIVES_XP.search(text):
        provides.add("xp")
    if _GIVES_BUFF.search(text):
        provides.add("buff")
    if "Equip" in own:
        provides.add("tag:equipment")
    wants: set[str] = set()
    first = (card.get("clean_name") or "").split(",")[0]
    for sentence in re.split(r"(?<=[.!?])\s+|\n", no_reminder):
        makes = "token" in sentence.lower()
        body = _strip_brackets(sentence)
        found = {f"tag:{t.lower()}" for t in all_tags
                 if t != first and t.lower() != "equipment" and re.search(rf"\b{re.escape(t)}s?\b", body)}
        if makes:
            provides |= found
            continue
        wants |= found
        wants |= {term for term, rx in _WANT_RULES if rx.search(body)}
        wants |= {f"kw:{k.lower()}" for k in re.findall(r"with \[(\w[\w-]*)", sentence) if k in KEYWORDS}
    if "Level" in own:
        wants.add("xp")
    elif "xp" in provides:
        wants.discard("xp")
    if own & {"Weaponmaster", "Quick-Draw"} or ("tag:equipment" in wants and "Equip" in own):
        wants.add("tag:equipment") if "Equip" not in own else wants.discard("tag:equipment")
    return provides, wants - {"buff"} if "buff" in provides and not _WANTS_BUFF.search(text) else wants


def label(term: str) -> str:
    return LABELS.get(term) or term.split(":", 1)[1].title()


class DeckModel:
    """What a deck wants and provides, weighted by copies (Legend counts double: its ability is always in play)."""

    def __init__(self, cards: list[tuple[dict, int]], all_tags: set[str]):
        self.all_tags = all_tags
        self.wants: dict[str, float] = defaultdict(float)
        self.provides: dict[str, float] = defaultdict(float)
        self.wanters: dict[str, list[str]] = defaultdict(list)
        for card, weight in cards:
            p, w = profile(card, all_tags)
            for t in w:
                self.wants[t] += weight
                self.wanters[t].append(card["clean_name"])
            for t in p:
                self.provides[t] += weight

    def score(self, card: dict) -> tuple[float, list[str]]:
        p, w = profile(card, self.all_tags)
        score, reasons = 0.0, []
        for t in sorted(p & self.wants.keys(), key=lambda t: -self.wants[t]):
            score += min(self.wants[t], 8)
            who = sorted(set(self.wanters[t]))
            reasons.append(f"{label(t)} for {', '.join(who[:2])}{f' and {len(who) - 2} more' if len(who) > 2 else ''}")
        for t in sorted(w & self.provides.keys(), key=lambda t: -self.provides[t]):
            if t.startswith("type:unit"):
                continue
            score += min(self.provides[t], 10) / 2
            reasons.append(f"uses your {label(t)} ({self.provides[t]:g} in deck)")
        return score, reasons[:3]


def deck_stats(legend: dict | None, champion: dict | None, lines: list[tuple[dict, str, int]]) -> dict:
    main = [(c, q) for c, z, q in lines if z == "main"] + ([(champion, 1)] if champion else [])
    n = sum(q for _, q in main) or 1
    types = Counter()
    curve = [0] * 8
    power_need: Counter[str] = Counter()
    interaction = draw = fast = 0
    for c, q in main:
        types[c["type"]] += q
        if c.get("energy") is not None:
            curve[min(c["energy"], 7)] += q
        doms = [d for d in c["domains"] if d != "Colorless"]
        if c.get("power") and len(doms) == 1:
            power_need[doms[0]] += q
        text = plain(c.get("text") or "")
        interaction += q * bool(INTERACTION.search(_body(text)))
        draw += q * bool(DRAW.search(text))
        fast += q * bool(keywords(text) & {"Action", "Reaction"})
    runes: Counter[str] = Counter()
    for c, z, q in lines:
        if z == "rune":
            for d in c["domains"]:
                runes[d] += q
    costed = [c["energy"] for c, q in main for _ in range(q) if c.get("energy") is not None]
    warnings = []
    need_total, rune_total = sum(power_need.values()), sum(runes.values())
    if need_total and rune_total:
        for d in sorted(set(power_need) | set(runes)):
            need, have = power_need[d] / need_total, runes[d] / rune_total
            if need - have > 0.25:
                warnings.append(f"{power_need[d]} cards need {d} power but only {runes[d]} of {rune_total} runes are {d}.")
    if n >= 30 and interaction < 6:
        warnings.append(f"Only {interaction} interaction cards (removal, stuns, damage); most decks want 8 or more.")
    return {"types": dict(types), "curve": curve, "avg_energy": round(sum(costed) / len(costed), 2) if costed else None,
            "interaction": interaction, "draw": draw, "fast": fast, "power_need": dict(power_need),
            "runes": dict(runes), "warnings": warnings}


def stats_text(s: dict) -> str:
    out = ["Deck stats (computed):",
           f"- Card types: {', '.join(f'{v} {k}' for k, v in sorted(s['types'].items())) or 'none'}",
           f"- Energy curve 0-7+: {s['curve']} (average {s['avg_energy']})",
           f"- Interaction (removal/stun/damage): {s['interaction']}; card draw: {s['draw']}; Action/Reaction: {s['fast']}",
           f"- Cards needing domain power: {s['power_need'] or 'none'}; runes: {s['runes'] or 'none'}"]
    out += [f"- Warning: {w}" for w in s["warnings"]]
    return "\n".join(out)
