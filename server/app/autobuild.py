"""Build a starter deck for a Legend and play style from the cards you can use, topped up with the best cards you lack."""
from __future__ import annotations

from collections import Counter
from typing import Literal

from . import riftbound_kb, rules_riftbound, synergy

Style = Literal["balanced", "aggressive", "defensive", "spells", "big"]
STYLE_LABELS = {"balanced": "Balanced", "aggressive": "Aggressive", "defensive": "Defensive", "spells": "Spells",
                "big": "Big units"}
MAIN = rules_riftbound.MAIN_MIN - 1  # the Chosen Champion is the 40th card
EXPENSIVE = 6
EXPENSIVE_CAP = {"aggressive": 2, "balanced": 5, "defensive": 6, "spells": 5, "big": 8}


def style_score(card: dict, style: Style) -> float:
    text = riftbound_kb.plain(card.get("text") or "")
    energy = card.get("energy") or 0
    might = card.get("might") or 0
    unit = card["type"] == "Unit"
    kws = riftbound_kb.keywords(text)
    removal = bool(synergy.INTERACTION.search(text))
    draw = bool(synergy.DRAW.search(text))
    s = 0.0
    if style == "aggressive":
        s += 2 if energy <= 2 else 1 if energy == 3 else -1.5 if energy >= EXPENSIVE else 0
        s += 0.8 * unit + len(kws & {"Assault", "Accelerate", "Ganking", "Legion"})
    elif style == "defensive":
        s += 2 * removal + 0.5 * draw + len(kws & {"Shield", "Tank", "Deflect", "Reaction"})
        s -= 1 if unit and energy <= 1 and not text else 0
    elif style == "spells":
        s += 2 * (card["type"] == "Spell") + 1.5 * draw + len(kws & {"Vision", "Repeat", "Action", "Reaction"})
    elif style == "big":
        s += 2 * (might >= 5) + 1 * (unit and 4 <= energy <= 7) + 1 * bool(synergy._GIVES_MIGHT.search(text))
        s -= 1 if energy <= 1 else 0
    else:
        s += 1 * removal + 0.5 * draw + 0.5 * (2 <= energy <= 4)
    return s


def build(legend: dict, cards: dict[str, dict], have: dict[str, int], rates: dict[str, float], style: Style,
          all_tags: set[str]) -> tuple[dict | None, list[tuple[dict, str, int]]]:
    """cards: one printing per card name. have: usable copies per name. rates: tournament play rate % per name.
    Returns the Chosen Champion and (card, zone, qty) entries."""
    identity = {d for d in legend["domains"] if d != "Colorless"}
    champ_tags = rules_riftbound.champion_tags(legend)
    banned = rules_riftbound.BANNED

    def fits(c: dict) -> bool:
        return c["clean_name"] not in banned and rules_riftbound.fits_identity(c["domains"], identity)

    def rank(c: dict, model: synergy.DeckModel | None = None) -> float:
        return (model.score(c)[0] if model else 0) + rates.get(c["clean_name"], 0) / 20 + style_score(c, style)

    champs = [c for c in cards.values() if c["type"] == "Unit" and c["supertype"] == "Champion"
              and champ_tags & set(c["tags"]) and fits(c)]
    champion = max(champs, key=lambda c: (have.get(c["clean_name"], 0) > 0, rank(c), c["clean_name"]), default=None)
    model = synergy.DeckModel([(legend, 2)] + ([(champion, 1.5)] if champion else []), all_tags)

    pool = sorted((c for c in cards.values() if c["type"] not in ("Legend", "Rune", "Battlefield", "")
                   and c["supertype"] != "Token" and fits(c)
                   and (c["supertype"] != "Signature" or champ_tags & set(c["tags"]))),
                  key=lambda c: (-rank(c, model), c["clean_name"]))
    count: Counter[str] = Counter({champion["clean_name"]: 1} if champion else {})
    main: Counter[str] = Counter()
    sigs = expensive = 0

    def add(c: dict, want: int) -> None:
        nonlocal sigs, expensive
        limit = 1 if "[Unique]" in (c.get("text") or "") else rules_riftbound.MAX_COPIES
        n = min(want, limit - count[c["clean_name"]], MAIN - sum(main.values()))
        if c["supertype"] == "Signature":
            n = min(n, rules_riftbound.MAX_SIGNATURES - sigs)
        if (c.get("energy") or 0) >= EXPENSIVE:
            n = min(n, EXPENSIVE_CAP[style] - expensive)
        if n <= 0:
            return
        count[c["clean_name"]] += n
        main[c["clean_name"]] += n
        sigs += n * (c["supertype"] == "Signature")
        expensive += n * ((c.get("energy") or 0) >= EXPENSIVE)

    # Cards you have first, then the strongest cards you'd need to get.
    for c in pool:
        add(c, have.get(c["clean_name"], 0) - (1 if champion and c["clean_name"] == champion["clean_name"] else 0))
    for c in pool:
        add(c, rules_riftbound.MAX_COPIES)

    entries = [(cards[n], "main", q) for n, q in main.items()]
    weight: Counter[str] = Counter()
    for c, _, q in entries:
        for d in c["domains"]:
            if d in identity:
                weight[d] += q
    doms = sorted(identity)
    if doms:
        floor = min(3, rules_riftbound.RUNES // len(doms))
        total = sum(weight[d] for d in doms) or 1
        split = {d: max(floor, round(rules_riftbound.RUNES * weight[d] / total)) for d in doms}
        while sum(split.values()) > rules_riftbound.RUNES:
            split[max(split, key=lambda d: (split[d], d))] -= 1
        while sum(split.values()) < rules_riftbound.RUNES:
            split[min(split, key=lambda d: (split[d], d))] += 1
        for d in doms:
            rune = max((c for c in cards.values() if c["type"] == "Rune" and c["domains"] == [d]),
                       key=lambda c: (have.get(c["clean_name"], 0), c["supertype"] == "Basic"), default=None)
            if rune and split[d]:
                entries.append((rune, "rune", split[d]))

    fields = sorted((c for c in cards.values() if c["type"] == "Battlefield" and fits(c)),
                    key=lambda c: (have.get(c["clean_name"], 0) <= 0, -rank(c, model), c["clean_name"]))
    entries += [(c, "battlefield", 1) for c in fields[:rules_riftbound.BATTLEFIELDS]]
    return champion, entries
