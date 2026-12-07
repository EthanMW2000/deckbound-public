import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def card(id, name, type="Unit", supertype=None, domains=("Fury",), tags=(), energy=2, text="", **kw):
    return {"id": id, "printing_id": id + "-p", "name": name, "cleanName": name, "type": type, "supertype": supertype,
            "rarity": "Common", "domains": list(domains), "energy": energy, "might": 2, "text": text, "set": "OGN",
            "setName": "Origins", "num": int(id.split("-")[-1]), "tags": list(tags), "imgUrl": f"https://img/{id}.png",
            "variant": "base", "finishes": ["normal", "foil"], **kw}


CARDS = {
    "sets": [{"id": "OGN", "name": "Origins", "released": "2025-10-31"}],
    "cards": [
        card("ogn-001", "Jinx, Loose Cannon", type="Legend", supertype="Champion", domains=("Fury", "Chaos"),
             tags=("Jinx",), energy=None, finishes=["foil"]),
        card("ogn-002", "Jinx, Rebel", supertype="Champion", domains=("Fury",), tags=("Jinx",)),
        card("ogn-003", "Fury Rune", type="Rune", supertype="Basic", energy=None),
        card("ogn-004", "Chaos Rune", type="Rune", supertype="Basic", domains=("Chaos",), energy=None),
        *[card(f"ogn-{10 + i:03d}", f"Fury Unit {i}") for i in range(14)],
        card("ogn-030", "Calm Unit", domains=("Calm",)),
        card("ogn-031", "Super Mega Death Rocket", type="Spell", supertype="Signature", tags=("Jinx",)),
        card("ogn-032", "Other Signature", type="Spell", supertype="Signature", tags=("Yasuo",)),
        card("ogn-050", "Mech Lover", text="When you play a Mech, draw 1."),
        card("ogn-051", "Clockwork", tags=("Mech",)),
        card("ogn-040", "Field A", type="Battlefield", domains=(), energy=None),
        card("ogn-041", "Field B", type="Battlefield", domains=(), energy=None),
        card("ogn-042", "Field C", type="Battlefield", domains=(), energy=None),
        card("ogn-043", "Star Spring", type="Battlefield", domains=(), energy=None),
    ],
}
PRICES = {"prices": [
    {"printing_id": "ogn-002-p", "finishes": {"normal": {"market": 1.5, "low": 1.0}, "foil": {"market": 5.0}}},
    {"printing_id": "ogn-001-p", "finishes": {"foil": {"market": 4.0}}},
]}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DECKBOUND_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("SIGNUP_CODE", "code")
    monkeypatch.setenv("CATALOG_SYNC", "0")
    import importlib

    from app import catalog, main, meta

    async def no_meta(legend):
        return None
    monkeypatch.setattr(meta, "fetch", no_meta)
    importlib.reload(main)
    with TestClient(main.app) as c:
        with main.db() as conn:
            catalog.store(conn, CARDS, PRICES)
        yield c


def signup(client, username, name):
    r = client.post("/api/auth/signup", json={"username": username, "display_name": name, "password": "password1",
                                              "signup_code": "code"})
    assert r.status_code == 201, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}, r.json()["user"]["user_id"]


@pytest.fixture()
def alice(client):
    return signup(client, "alice", "Alice")


@pytest.fixture()
def bob(client):
    return signup(client, "bob", "Bob")
