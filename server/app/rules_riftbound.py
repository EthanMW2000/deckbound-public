"""Constructed deck rules from the Riftbound Core Rules (section 103) and the Standard ban list."""
from __future__ import annotations

from collections import Counter
from typing import Any

MAIN_MIN = 40
RUNES = 12
BATTLEFIELDS = 3
MAX_COPIES = 3
MAX_SIGNATURES = 3
SIDEBOARD_MAX = 8

# Standard ban list, effective 2026-11-23 (playriftbound.com announcement of 2026-11-13).
BANNED = {
    "Aspirant's Climb", "Emperor's Dais", "Obelisk of Power", "Reaver's Row", "Star Spring",
    "The Arena's Greatest", "The Dreaming Tree", "Baited Hook", "Dazzling Aurora", "Scrapheap",
    "Zhonya's Hourglass", "Called Shot", "Fight or Flight", "Stacked Deck", "Brynhir Thundersong",
    "Draven, Vanquisher", "Ekko, Recurrent", "Nocturne, Horrifying", "Rhasa the Sunderer",
    "Riven, Broken Blade", "Stealthy Pursuer", "Stellacorn Herder",
}


def champion_tags(legend: dict) -> set[str]:
    """The Legend's champion tag (its name, e.g. Ziggs), not shared traits like Yordle."""
    tags = set(legend["tags"])
    name = legend["clean_name"].split(",")[0].strip()
    return {name} if name in tags else tags


def fits_identity(card_domains: list[str], identity: set[str]) -> bool:
    doms = [d for d in card_domains if d != "Colorless"]
    return all(d in identity for d in doms)


def check(legend: dict | None, champion: dict | None, entries: list[tuple[dict, str, int]]) -> list[dict[str, Any]]:
    """entries: (card, zone, qty) with zone main|rune|battlefield|side. Returns problems; empty means legal."""
    problems: list[dict[str, Any]] = []

    def bad(msg: str, card: dict | None = None) -> None:
        problems.append({"message": msg, "card_id": card["id"] if card else None})

    if not legend:
        bad("Pick a Legend.")
        identity: set[str] = set()
        champ_tags: set[str] = set()
    else:
        identity = {d for d in legend["domains"] if d != "Colorless"}
        champ_tags = champion_tags(legend)
        if legend["type"] != "Legend":
            bad(f"{legend['clean_name']} isn't a Legend.", legend)
        if legend["clean_name"] in BANNED:
            bad(f"{legend['clean_name']} is banned.", legend)
    if not champion:
        bad("Pick a Chosen Champion.")
    elif legend:
        if champion["type"] != "Unit" or champion["supertype"] != "Champion":
            bad(f"{champion['clean_name']} isn't a champion unit.", champion)
        elif not champ_tags & set(champion["tags"]):
            bad(f"{champion['clean_name']} doesn't share the Legend's champion tag.", champion)

    zones: dict[str, list[tuple[dict, int]]] = {"main": [], "rune": [], "battlefield": [], "side": []}
    for card, zone, qty in entries:
        zones.setdefault(zone, []).append((card, qty))
    main = list(zones["main"])
    if champion:
        main.append((champion, 1))

    n_main = sum(q for _, q in main)
    if n_main < MAIN_MIN:
        bad(f"Main deck has {n_main} cards (with the champion); it needs at least {MAIN_MIN}.")
    n_runes = sum(q for _, q in zones["rune"])
    if n_runes != RUNES:
        bad(f"Rune deck has {n_runes} runes; it needs exactly {RUNES}.")
    bfs = zones["battlefield"]
    if sum(q for _, q in bfs) != BATTLEFIELDS or len({c["clean_name"] for c, _ in bfs}) != len(bfs) or any(q > 1 for _, q in bfs):
        bad(f"Pick {BATTLEFIELDS} battlefields with different names.")
    if sum(q for _, q in zones["side"]) > SIDEBOARD_MAX:
        bad(f"Sideboard holds at most {SIDEBOARD_MAX} cards.")

    names: Counter[str] = Counter()
    sigs = 0
    for zone in ("main", "side"):
        for card, qty in (main if zone == "main" else zones["side"]):
            names[card["clean_name"]] += qty
            if card["supertype"] == "Signature":
                sigs += qty
                if legend and not champ_tags & set(card["tags"]):
                    bad(f"{card['clean_name']} is a Signature card for another champion.", card)
            if card["type"] in ("Legend", "Rune", "Battlefield") or card["supertype"] == "Token":
                bad(f"{card['clean_name']} ({card['type']}) can't go in the main deck.", card)
    for card, _ in zones["rune"]:
        if card["type"] != "Rune":
            bad(f"{card['clean_name']} isn't a rune.", card)
    for card, _ in bfs:
        if card["type"] != "Battlefield":
            bad(f"{card['clean_name']} isn't a battlefield.", card)
        elif card["supertype"] == "Token":
            bad(f"{card['clean_name']} is a token and can't be a starting battlefield.", card)
    if sigs > MAX_SIGNATURES:
        bad(f"{sigs} Signature cards; the limit is {MAX_SIGNATURES}.")
    seen: set[str] = set()
    for card, _ in main + zones["side"] + zones["rune"] + bfs:
        name = card["clean_name"]
        if name in seen:
            continue
        seen.add(name)
        limit = 1 if "[Unique]" in (card.get("text") or "") else MAX_COPIES
        if card["type"] != "Rune" and names[name] > limit:
            bad(f"{names[name]} copies of {name}; the limit is {limit}.", card)
        if legend and not fits_identity(card["domains"], identity):
            bad(f"{name} is outside the Legend's domains ({', '.join(sorted(identity))}).", card)
        if name in BANNED:
            bad(f"{name} is banned in Standard.", card)
    return problems
