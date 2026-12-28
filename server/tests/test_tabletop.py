import importlib
import json

import pytest
from conftest import signup
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


def result(response, code=200):
    assert response.status_code == code, response.text
    return response.json()


def create(client, headers, **fields):
    return result(client.post("/api/tables", headers=headers, json={"name": "Game night", "game": "riftbound", **fields}),
                  201)


def join(client, headers, table):
    return client.post("/api/tables/join", headers=headers, json={"invite_code": table["invite_code"]})


def deck(client, headers, **fields):
    return result(client.post("/api/decks", headers=headers,
                              json={"name": "My brew", "notes": "Private notes", **fields}), 201)


def select(client, headers, table, **fields):
    return client.put(f"/api/tables/{table['id']}/seat", headers=headers, json=fields)


def by_seat(table, seat):
    return next(p for p in table["seats"] if p["seat"] == seat)


def recv(socket):
    frame = socket.receive_json()
    assert frame["type"] == "state", frame
    return frame["table"]


@pytest.fixture
def friend(client, alice):
    invite = result(client.post("/api/admin/invites", headers=alice[0], json={}), 201)
    session = result(client.post("/api/auth/signup", json={"username": "friend", "display_name": "Friend",
                     "password": "password1", "signup_code": invite["code"]}), 201)
    assert session["user"]["workspace"]["kind"] == "personal"
    return {"Authorization": "Bearer " + session["token"]}, session["user"]


@pytest.fixture
def magic_cards(client):
    from app.main import db

    with db() as conn:
        conn.execute("INSERT INTO sets (code, name, game) VALUES ('MTG', 'Magic Test', 'magic')")
        conn.executemany(
            "INSERT INTO cards (id, game, name, clean_name, type, set_code, img_url) "
            "VALUES (?, 'magic', ?, ?, 'Land', 'MTG', 'https://img/card.png')",
            [("magic-island", "Island", "Island"), ("magic-forest", "Forest", "Forest")],
        )
        conn.execute("INSERT INTO prices (card_id, finish, market) VALUES ('magic-island', 'normal', 2.5)")


def test_lobby_is_invite_only_and_decks_stay_workspace_scoped(client, alice, bob, friend):
    host, host_id = alice
    guest, guest_user = friend
    guest_id = guest_user["user_id"]
    table = create(client, host, capacity=3)
    assert table["invite_code"].isascii() and table["invite_code"].isalnum()
    path = f"/api/tables/{table['id']}"
    assert client.get("/api/tables").status_code == 401
    assert result(client.get("/api/tables", headers=guest)) == []
    assert client.get(path, headers=guest).status_code == 404
    assert client.get(path, headers=bob[0]).status_code == 404
    assert client.post(path + "/start", headers=host).status_code == 409
    assert client.post("/api/tables/join", headers=guest, json={"invite_code": "wrong"}).status_code == 404
    for headers, code in (({}, 4401), (guest, 4404)):
        with pytest.raises(WebSocketDisconnect) as closed, client.websocket_connect(
            f"/ws/tables/{table['id']}", headers=headers,
        ) as socket:
            if not headers:
                socket.send_json({"type": "auth", "token": "wrong"})
            socket.receive_json()
        assert closed.value.code == code

    pasted_code = f"\ufeff {table['invite_code'][:8]}\n{table['invite_code'][8:]}\u200b"
    guest_view = result(client.post("/api/tables/join", headers=guest, json={"invite_code": pasted_code}))
    assert guest_view["your_seat"] == 2
    assert result(join(client, guest, table)) == guest_view
    assert "invite_code" not in guest_view
    assert client.post(path + "/start", headers=guest).status_code == 403
    assert select(client, guest, table, seat=1).status_code == 409
    assert select(client, guest, table, seat=4).status_code == 422
    assert result(select(client, guest, table, seat=3))["your_seat"] == 3
    assert result(join(client, bob[0], table))["your_seat"] == 2
    fourth, _ = signup(client, "fourth", "Fourth")
    assert join(client, fourth, table).status_code == 409

    private_deck = deck(client, guest, cards=[{"card_id": "ogn-002", "qty": 1, "zone": "main"}])
    assert select(client, host, table, deck_id=private_deck["id"]).status_code == 404
    assert result(select(client, guest, table, deck_id=private_deck["id"]))["seats"][2]["deck_id"] == private_deck["id"]
    host_view = result(client.get(path, headers=host))
    assert by_seat(host_view, 3) == {"seat": 3, "display_name": "Friend",
                                     "deck": {"name": "My brew", "badge": "theory",
                                              "collection_verified": False, "eligible": True}}
    raw = json.dumps(host_view)
    for private in (host_id, guest_id, guest_user["workspace"]["id"], private_deck["id"], "Private notes", "ogn-002"):
        assert private not in raw
    assert result(client.get("/api/tables", headers=guest)) == [result(client.get(path, headers=guest))]
    assert result(select(client, guest, table, deck_id=None))["seats"][2]["deck"] is None


def test_modes_revalidate_owned_decks_at_start(client, alice, bob):
    host = alice[0]
    line = {"card_id": "ogn-002", "qty": 1, "zone": "main"}
    copy_id = result(client.post("/api/copies", headers=host, json={"card_id": "ogn-002", "qty": 1}), 201)["id"]
    owned = deck(client, host, status="built", cards=[line])
    theory = deck(client, host, cards=[line])
    t = create(client, host, mode="theory")
    assert select(client, host, t, deck_id=owned["id"]).status_code == 422
    assert result(select(client, host, t, deck_id=theory["id"]))["seats"][0]["deck"]["badge"] == "theory"

    t = create(client, host, mode="owned", capacity=4)
    path = f"/api/tables/{t['id']}"
    assert select(client, host, t, deck_id=theory["id"]).status_code == 422
    assert result(select(client, host, t, deck_id=owned["id"]))["seats"][0]["deck"]["collection_verified"]
    result(join(client, bob[0], t))
    result(select(client, bob[0], t, deck_id=owned["id"]))
    assert client.delete(f"/api/copies/{copy_id}", headers=host).status_code == 204
    live = by_seat(result(client.get(path, headers=host)), 1)["deck"]
    assert live == {"name": "My brew", "badge": "owned", "collection_verified": False, "eligible": False}
    assert select(client, host, t, deck_id=owned["id"]).status_code == 422
    assert client.post(path + "/start", headers=host).status_code == 409
    result(client.post("/api/copies", headers=host, json={"card_id": "ogn-002", "qty": 1}), 201)
    assert result(client.post(path + "/start", headers=host))["status"] == "started"
    assert select(client, host, t, deck_id=None).status_code == 409
    fourth, _ = signup(client, "fourth", "Fourth")
    assert join(client, fourth, t).status_code == 409


@pytest.mark.parametrize(("game", "deck_format", "expected_life"),
                         [("riftbound", "standard", 0), ("magic", "commander", 40), ("magic", "constructed", 20)])
def test_start_sets_up_supported_game_zones(client, alice, friend, magic_cards, game, deck_format, expected_life):
    host, guest = alice[0], friend[0]
    t = create(client, host, game=game, format=deck_format)
    result(join(client, guest, t))
    if game == "riftbound":
        cards = [{"card_id": "ogn-002", "qty": 6, "zone": "main"},
                 {"card_id": "ogn-003", "qty": 2, "zone": "rune"},
                 {"card_id": "ogn-040", "qty": 1, "zone": "battlefield"}]
        extras = {"legend_id": "ogn-001"}
        library, playable = "deck", "legend"
    else:
        cards = [{"card_id": "magic-island", "qty": 60, "zone": "main"},
                 {"card_id": "magic-forest", "qty": 1, "zone": "side"}]
        extras = {}
        library, playable = "library", "sideboard"
        if deck_format == "commander":
            cards[0]["qty"] = 99
            cards.append({"card_id": "magic-forest", "qty": 1, "zone": "commander"})
            playable = "command_zone"
    other = deck(client, host, game=game, format="constructed" if deck_format == "commander" else "commander") if (
        game == "magic") else deck(client, host, game="magic")
    assert select(client, host, t, deck_id=other["id"]).status_code == 422
    for headers in (host, guest):
        d = deck(client, headers, game=game, format=deck_format, cards=cards, **extras)
        result(select(client, headers, t, deck_id=d["id"]))
    started = result(client.post(f"/api/tables/{t['id']}/start", headers=host))
    player = by_seat(started, 1)
    assert player["life"] == expected_life
    if game == "riftbound":
        assert player["zones"][library] == {"count": cards[0]["qty"] - 4}
        assert player["zones"]["hand"]["count"] == 4
        assert player["mulligan_done"] is False
    else:
        assert player["zones"][library] == {"count": cards[0]["qty"]}
        assert player["zones"]["hand"] == {"count": 0, "cards": []}
    assert len(player["zones"][playable]["cards"]) == 1
    if game == "riftbound":
        assert player["zones"]["rune_deck"] == {"count": 2}
        assert player["zones"]["battlefields"]["count"] == 1
        with client.websocket_connect(f"/ws/tables/{t['id']}", headers=host) as socket:
            recv(socket)
            socket.send_json({"type": "move", "from_zone": "rune_deck", "to_zone": "runes"})
            runes = by_seat(recv(socket), 1)["zones"]
            assert runes["rune_deck"] == {"count": 1}
            assert runes["runes"]["cards"][0]["card"]["id"] == "ogn-003"


def test_websocket_privacy_actions_and_restart(client, alice, friend, magic_cards, monkeypatch):
    from app import main, tabletop

    host, guest = alice[0], friend[0]
    t = create(client, host, game="magic")
    table_id = t["id"]
    ws_path = f"/ws/tables/{table_id}"
    path = f"/api/tables/{table_id}"
    other_table = create(client, host)
    result(join(client, guest, other_table))

    def zones(view):
        return by_seat(view, 1)["zones"]

    def assert_storage(target_id, snapshot, latest):
        with main.db() as conn:
            snapshots = [r[0] for r in conn.execute(
                "SELECT version FROM table_snapshots WHERE table_id = ? ORDER BY version", (target_id,))]
            events = [r[0] for r in conn.execute(
                "SELECT version FROM table_events WHERE table_id = ? ORDER BY version", (target_id,))]
        assert snapshots == [snapshot]
        assert events == list(range(snapshot + 1, latest + 1))
        assert len(events) < tabletop.SNAPSHOT_INTERVAL

    assert_storage(table_id, 1, 1)

    with client.websocket_connect(ws_path) as owner:
        owner.send_json({"type": "auth", "token": host["Authorization"].split()[1]})
        assert recv(owner) == t
        owner.send_json({"type": "draw"})
        assert owner.receive_json()["status"] == 409
        owner.send_bytes(b"{}")
        assert owner.receive_json()["status"] == 422
        result(join(client, guest, t))
        assert len(recv(owner)["seats"]) == 2
        for headers, card_id in ((host, "magic-island"), (guest, "magic-forest")):
            d = deck(client, headers, game="magic", cards=[{"card_id": card_id, "zone": "main", "qty": 5}])
            result(select(client, headers, t, deck_id=d["id"]))
            recv(owner)

        with client.websocket_connect(ws_path, headers=guest) as opponent:
            assert recv(opponent)["status"] == "lobby"
            started = result(client.post(path + "/start", headers=host))
            assert recv(owner) == started
            assert zones(recv(opponent))["library"] == {"count": 5}

            def act(kind, **fields):
                owner.send_json({"type": kind, **fields})
                ours, theirs = recv(owner), recv(opponent)
                assert ours["version"] == theirs["version"]
                return ours, theirs

            with main.db() as conn:
                library = tabletop.load(conn, table_id)["seats"][0]["zones"]["library"]
                before = [card["instance_id"] for card in library]
            rotated, private = act("move", from_zone="library", to_zone="library", position="bottom")
            assert zones(rotated)["library"] == zones(private)["library"] == {"count": 5}
            with main.db() as conn:
                after = tabletop.load(conn, table_id)["seats"][0]["zones"]["library"]
                assert [card["instance_id"] for card in after] == before[1:] + before[:1]

            mine, other = act("draw", count=2)
            first, second = zones(mine)["hand"]["cards"]
            card_id = first["instance_id"]
            assert zones(other)["hand"] == {"count": 2}
            assert zones(other)["library"] == {"count": 3}
            assert result(client.get(path, headers=guest)) == other
            for hidden in (card_id, second["instance_id"], "magic-island", "Private notes", '"price"', '"owned"'):
                assert hidden not in json.dumps(other)
            opponent.send_json({"type": "move", "from_zone": "hand", "to_zone": "battlefield", "card_id": card_id})
            assert opponent.receive_json()["status"] == 422

            _, revealed = act("reveal", card_id=card_id)
            assert zones(revealed)["hand"]["cards"][0]["instance_id"] == card_id
            assert second["instance_id"] not in json.dumps(revealed)
            _, hidden_again = act("reveal", card_id=card_id, revealed=False)
            assert zones(hidden_again)["hand"] == {"count": 2}
            _, shown = act("move", card_id=card_id, from_zone="hand", to_zone="battlefield")
            assert zones(shown)["battlefield"]["cards"][0]["card"]["img_url"].startswith("/api/card-images/")
            _, tapped = act("tap", zone="battlefield", card_id=card_id, tapped=True)
            assert zones(tapped)["battlefield"]["cards"][0]["tapped"]
            act("tap", zone="battlefield", card_id=card_id, tapped=False)
            _, counted = act("counter", zone="battlefield", card_id=card_id, name="+1/+1", value=2)
            assert zones(counted)["battlefield"]["cards"][0]["counters"] == {"+1/+1": 2}
            _, counted = act("counter", name="poison", value=1)
            assert by_seat(counted, 1)["counters"] == {"poison": 1}
            for life in range(2 * tabletop.SNAPSHOT_INTERVAL + 16):
                current, _ = act("life", value=life)
                version = current["version"]
                snapshot = max(1, version // tabletop.SNAPSHOT_INTERVAL * tabletop.SNAPSHOT_INTERVAL)
                assert_storage(table_id, snapshot, version)
            act("shuffle", zone="library")
            last_owner, last_opponent = act("mulligan", count=2)
            assert zones(last_opponent)["hand"] == {"count": 2}
            assert zones(last_owner)["hand"]["count"] == 2
            assert by_seat(last_owner, 1)["life"] == 2 * tabletop.SNAPSHOT_INTERVAL + 15

    assert last_owner["version"] - 2 >= snapshot
    assert_storage(table_id, snapshot, last_owner["version"])
    assert_storage(other_table["id"], 1, 2)

    def no_reshuffle(_):
        pytest.fail("Replay must use the persisted server order")

    monkeypatch.setattr(tabletop.RNG, "shuffle", no_reshuffle)
    fresh_app = importlib.reload(main).app
    with TestClient(fresh_app) as restarted:
        assert result(restarted.get(path, headers=guest)) == last_opponent
        with restarted.websocket_connect(ws_path, headers=host) as owner:
            assert recv(owner) == last_owner
            owner.send_json({"type": "refresh"})
            assert recv(owner) == last_owner
            assert restarted.post("/api/auth/logout", headers=host).status_code == 204
            owner.send_json({"type": "life", "value": 99})
            with pytest.raises(WebSocketDisconnect) as closed:
                owner.receive_json()
            assert closed.value.code == 4401
        assert result(restarted.get(path, headers=guest)) == last_opponent


def test_riftbound_shared_battlefields_playmat_turns_and_chain(client, alice, friend):
    host, guest = alice[0], friend[0]
    t = create(client, host, game="riftbound", format="standard")
    result(join(client, guest, t))

    assert client.put(f"/api/tables/{t['id']}/playmat", headers=guest,
                      json={"playmat": "ahri", "scope": "table"}).status_code == 403
    assert result(client.put(f"/api/tables/{t['id']}/playmat", headers=host,
                             json={"playmat": "god-willow", "scope": "table"}))["playmat"] == "god-willow"
    guest_mat = result(client.put(f"/api/tables/{t['id']}/playmat", headers=guest,
                                  json={"playmat": "navori", "scope": "seat"}))
    assert by_seat(guest_mat, 2)["playmat"] == "navori"

    cards = [
        {"card_id": "ogn-002", "qty": 8, "zone": "main"},
        {"card_id": "ogn-003", "qty": 2, "zone": "rune"},
        {"card_id": "ogn-040", "qty": 1, "zone": "battlefield"},
    ]
    for headers in (host, guest):
        d = deck(client, headers, game="riftbound", format="standard", cards=cards, legend_id="ogn-001")
        result(select(client, headers, t, deck_id=d["id"]))
    started = result(client.post(f"/api/tables/{t['id']}/start", headers=host))
    assert len(started["battlefields"]) == 2
    assert started["turn"]["active_seat"] == 1
    assert started["stack"] == []
    legend_card = by_seat(started, 1)["zones"]["legend"]["cards"][0]["card"]
    assert "text" in legend_card and "type" in legend_card

    ws_path = f"/ws/tables/{t['id']}"
    with client.websocket_connect(ws_path, headers=host) as owner:
        with client.websocket_connect(ws_path, headers=guest) as opponent:
            recv(owner)
            recv(opponent)

            def act(sock, kind, **fields):
                sock.send_json({"type": kind, **fields})
                return recv(owner), recv(opponent)

            ours, _ = act(owner, "draw", count=1)
            unit_id = by_seat(ours, 1)["zones"]["hand"]["cards"][0]["instance_id"]
            act(owner, "move", from_zone="hand", to_zone="board", card_id=unit_id)
            act(owner, "tap", zone="board", card_id=unit_id, tapped=True)
            act(owner, "counter", zone="board", card_id=unit_id, name="might", value=2)

            ours, theirs = act(owner, "move", from_zone="board", to_zone="bf:bf-1", card_id=unit_id)
            bf1 = ours["battlefields"][0]
            assert len(bf1["cards"]) == 1
            assert bf1["cards"][0]["tapped"] is True
            assert bf1["cards"][0]["counters"] == {"might": 2}
            assert bf1["cards"][0]["controller_seat"] == 1
            assert len(theirs["battlefields"][0]["cards"]) == 1

            opponent.send_json({"type": "tap", "zone": "bf:bf-1", "card_id": unit_id, "tapped": False})
            assert opponent.receive_json()["status"] == 403

            ours, _ = act(owner, "claim_battlefield", battlefield_id="bf-1", controller_seat=1, contested=True)
            assert ours["battlefields"][0]["controller_seat"] == 1
            assert ours["battlefields"][0]["contested"] is True

            ours, _ = act(owner, "rune_pool", energy=3, domain="Calm", value=1)
            assert by_seat(ours, 1)["rune_pool"] == {"energy": 3, "power": {"Calm": 1}}
            ours, _ = act(owner, "set_showdown", active=True)
            assert ours["turn"]["showdown"] is True
            ours, _ = act(owner, "set_phase", phase="channel")
            assert ours["turn"]["phase"] == "channel"
            ours, _ = act(owner, "pass_turn")
            assert ours["turn"]["active_seat"] == 2
            assert ours["turn"]["number"] == 2
            assert ours["turn"]["showdown"] is False

            ours, _ = act(owner, "draw", count=1)
            spell_id = by_seat(ours, 1)["zones"]["hand"]["cards"][0]["instance_id"]
            ours, theirs = act(owner, "push_stack", from_zone="hand", card_id=spell_id)
            assert len(ours["stack"]) == 1
            assert ours["turn"]["priority_seat"] == 2
            stack_id = ours["stack"][0]["id"]
            ours, _ = act(opponent, "counter_stack", stack_id=stack_id, countered=True)
            assert ours["stack"][0]["countered"] is True
            ours, _ = act(owner, "resolve_stack", stack_id=stack_id)
            assert ours["stack"] == []
            assert by_seat(ours, 1)["zones"]["trash"]["count"] == 1


def test_magic_battlefield_rows_and_stack(client, alice, friend, magic_cards):
    host, guest = alice[0], friend[0]
    t = create(client, host, game="magic", format="constructed")
    result(join(client, guest, t))
    cards = [{"card_id": "magic-island", "qty": 4, "zone": "main"}]
    for headers in (host, guest):
        d = deck(client, headers, game="magic", format="constructed", cards=cards)
        result(select(client, headers, t, deck_id=d["id"]))
    result(client.post(f"/api/tables/{t['id']}/start", headers=host))

    ws_path = f"/ws/tables/{t['id']}"
    with client.websocket_connect(ws_path, headers=host) as owner:
        with client.websocket_connect(ws_path, headers=guest) as opponent:
            recv(owner)
            recv(opponent)

            def act(sock, kind, **fields):
                sock.send_json({"type": kind, **fields})
                return recv(owner), recv(opponent)

            ours, _ = act(owner, "draw", count=1)
            land_id = by_seat(ours, 1)["zones"]["hand"]["cards"][0]["instance_id"]
            ours, _ = act(owner, "move", from_zone="hand", to_zone="battlefield", card_id=land_id)
            assert by_seat(ours, 1)["zones"]["battlefield"]["cards"][0]["row"] == "back"
            act(owner, "tap", zone="battlefield", card_id=land_id, tapped=True)
            ours, _ = act(owner, "move", from_zone="battlefield", to_zone="battlefield", card_id=land_id, row="front")
            bf_card = by_seat(ours, 1)["zones"]["battlefield"]["cards"][0]
            assert bf_card["row"] == "front" and bf_card["tapped"] is True

            ours, _ = act(owner, "push_stack", label="Activated ability")
            assert len(ours["stack"]) == 1
            ours, _ = act(opponent, "pass_priority")
            assert 2 in ours["stack"][0]["passed_seats"]
            ours, _ = act(owner, "resolve_stack")
            assert ours["stack"] == []


def test_undo_redo_and_hidden_info_guardrails(client, alice, friend):
    host, guest = alice[0], friend[0]
    t = create(client, host, game="riftbound", format="standard")
    result(join(client, guest, t))
    cards = [
        {"card_id": "ogn-002", "qty": 6, "zone": "main"},
        {"card_id": "ogn-003", "qty": 2, "zone": "rune"},
        {"card_id": "ogn-040", "qty": 1, "zone": "battlefield"},
    ]
    for headers in (host, guest):
        d = deck(client, headers, game="riftbound", format="standard", cards=cards, legend_id="ogn-001")
        result(select(client, headers, t, deck_id=d["id"]))
    result(client.post(f"/api/tables/{t['id']}/start", headers=host))

    ws_path = f"/ws/tables/{t['id']}"
    with client.websocket_connect(ws_path, headers=host) as owner:
        with client.websocket_connect(ws_path, headers=guest) as opponent:
            recv(owner)
            recv(opponent)

            def act(sock, kind, **fields):
                sock.send_json({"type": kind, **fields})
                return recv(owner), recv(opponent)

            # Drawing locks undo so you cannot peek and take back a draw
            ours, _ = act(owner, "draw", count=1)
            assert ours["can_undo"] is False
            unit_id = by_seat(ours, 1)["zones"]["hand"]["cards"][0]["instance_id"]

            # Public actions (move -> tap -> move to battlefield) can be undone & redone
            ours, _ = act(owner, "move", from_zone="hand", to_zone="board", card_id=unit_id)
            assert ours["can_undo"] is True
            ours, _ = act(owner, "tap", zone="board", card_id=unit_id, tapped=True)
            ours, _ = act(owner, "move", from_zone="board", to_zone="bf:bf-1", card_id=unit_id)
            assert len(ours["battlefields"][0]["cards"]) == 1

            ours, theirs = act(owner, "undo")
            assert len(ours["battlefields"][0]["cards"]) == 0
            assert len(by_seat(ours, 1)["zones"]["board"]["cards"]) == 1
            assert ours["can_redo"] is True
            assert "undid" in theirs["last_undo"]

            ours, _ = act(owner, "redo")
            assert len(ours["battlefields"][0]["cards"]) == 1

            # Opponent responds (e.g. plays/reveals a hidden unit or claims battlefield) -> locks owner's undo!
            ours, theirs = act(opponent, "claim_battlefield", battlefield_id="bf-1", controller_seat=2, contested=True)
            assert ours["can_undo"] is False
            assert theirs["can_undo"] is True
            owner.send_json({"type": "undo"})
            assert owner.receive_json()["status"] == 409


def test_close_table_host_only_and_notifies_peers(client, alice, friend):
    host, guest = alice[0], friend[0]
    t = create(client, host, game="riftbound")
    result(join(client, guest, t))

    # Non-host cannot close the table
    assert client.delete(f"/api/tables/{t['id']}", headers=guest).status_code == 403

    # Host closes the table -> connected guest receives closed event and table is deleted
    with client.websocket_connect(f"/ws/tables/{t['id']}", headers=guest) as peer:
        assert recv(peer)["id"] == t["id"]
        res = client.delete(f"/api/tables/{t['id']}", headers=host)
        assert res.status_code == 204
        assert peer.receive_json() == {"type": "closed"}

    assert client.get(f"/api/tables/{t['id']}", headers=host).status_code == 404
    assert all(row["id"] != t["id"] for row in result(client.get("/api/tables", headers=host)))


def test_face_down_hidden_cards_privacy_and_undo_lock(client, alice, friend):
    host, guest = alice[0], friend[0]
    t = create(client, host, game="riftbound", format="standard")
    result(join(client, guest, t))
    cards = [
        {"card_id": "ogn-002", "qty": 6, "zone": "main"},
        {"card_id": "ogn-003", "qty": 2, "zone": "rune"},
        {"card_id": "ogn-040", "qty": 1, "zone": "battlefield"},
    ]
    for headers in (host, guest):
        d = deck(client, headers, game="riftbound", format="standard", cards=cards, legend_id="ogn-001")
        result(select(client, headers, t, deck_id=d["id"]))
    result(client.post(f"/api/tables/{t['id']}/start", headers=host))

    ws_path = f"/ws/tables/{t['id']}"
    with client.websocket_connect(ws_path, headers=host) as owner:
        with client.websocket_connect(ws_path, headers=guest) as opponent:
            recv(owner)
            recv(opponent)

            owner.send_json({"type": "draw", "count": 1})
            ours, _ = recv(owner), recv(opponent)
            card_id = by_seat(ours, 1)["zones"]["hand"]["cards"][0]["instance_id"]

            # Play hidden onto a shared battlefield -> owner sees card, opponent only sees scrubbed hidden card
            owner.send_json({"type": "move", "from_zone": "hand", "to_zone": "bf:bf-1", "card_id": card_id, "face_down": True})
            ours, theirs = recv(owner), recv(opponent)
            owner_card = ours["battlefields"][0]["cards"][0]
            opp_card = theirs["battlefields"][0]["cards"][0]
            assert owner_card["face_down"] is True
            assert owner_card["card"]["id"] == "ogn-002"
            assert opp_card["face_down"] is True
            assert opp_card["card"]["id"] == ""
            assert opp_card["card"]["name"] == "Hidden card"
            assert opp_card["card"]["img_url"] is None

            # Flip face-up -> reveals card to opponent and locks Undo
            owner.send_json({"type": "flip", "zone": "bf:bf-1", "card_id": card_id, "face_down": False})
            ours, theirs = recv(owner), recv(opponent)
            assert theirs["battlefields"][0]["cards"][0]["card"]["id"] == "ogn-002"
            assert ours["can_undo"] is False


def test_solo_tokens_autopay_conquer_and_start_turn(client, alice):
    host = alice[0]
    res = client.post("/api/tables", headers=host, json={
        "name": "Solo Goldfish", "game": "riftbound", "format": "standard",
        "mode": "any", "rules_mode": "guided", "capacity": 1,
    })
    t = result(res, 201)
    assert t["capacity"] == 1
    assert t["rules_mode"] == "guided"
    cards = [
        {"card_id": "ogn-002", "qty": 8, "zone": "main"},
        {"card_id": "ogn-003", "qty": 4, "zone": "rune"},
        {"card_id": "ogn-040", "qty": 1, "zone": "battlefield"},
    ]
    d = deck(client, host, game="riftbound", format="standard", cards=cards, legend_id="ogn-001")
    lobby = result(client.put(f"/api/tables/{t['id']}/seat", headers=host, json={
        "deck_id": d["id"], "battlefield_id": "ogn-040",
    }))
    assert lobby["seats"][0]["battlefield_id"] == "ogn-040"
    assert lobby["seats"][0]["deck"]["battlefields"][0]["id"] == "ogn-040"

    started = result(client.post(f"/api/tables/{t['id']}/start", headers=host))
    assert started["status"] == "started"
    assert len(started["battlefields"]) == 2
    assert started["battlefields"][0]["card"]["id"] == "ogn-040"
    assert by_seat(started, 1)["zones"]["hand"]["count"] == 4
    assert by_seat(started, 1)["mulligan_done"] is False
    assert started["turn"]["phase"] == "awaken"

    # Tokens endpoint returns a list (even when test DB has no Token supertype seeded)
    assert isinstance(result(client.get(f"/api/tables/{t['id']}/tokens", headers=host)), list)

    with client.websocket_connect(f"/ws/tables/{t['id']}", headers=host) as ws:
        recv(ws)
        # Keep opening hand first in Guided mode
        ws.send_json({"type": "mulligan", "card_ids": []})
        state = recv(ws)
        assert by_seat(state, 1)["mulligan_done"] is True

        # Auto start turn -> channels 2 runes, draws 1 card (4 -> 5), advances to main
        ws.send_json({"type": "auto_start_turn"})
        state = recv(ws)
        seat1 = by_seat(state, 1)
        assert state["turn"]["phase"] == "main"
        assert state["turn"]["started"] is True
        assert seat1["zones"]["runes"]["count"] == 2
        assert seat1["zones"]["hand"]["count"] == 5

        # Auto-pay 1 Energy + 1 Power -> exhausts 1 rune and recycles 1 rune back to rune_deck
        ws.send_json({"type": "auto_pay_runes", "energy": 1, "power": 1, "label": "Test spell"})
        state = recv(ws)
        seat1 = by_seat(state, 1)
        assert seat1["zones"]["runes"]["count"] == 1
        assert seat1["zones"]["rune_deck"]["count"] == 3

        # Spawn 2 custom Recruit tokens onto bf-1, conquer bf-1 (+1 point), then remove one token
        ws.send_json({"type": "spawn_token", "to_zone": "bf:bf-1", "name": "Recruit", "might": 1, "count": 2})
        state = recv(ws)
        bf_cards = state["battlefields"][0]["cards"]
        assert len(bf_cards) == 2
        assert bf_cards[0]["is_token"] is True
        assert bf_cards[0]["card"]["name"] == "Recruit"

        ws.send_json({"type": "conquer_battlefield", "battlefield_id": "bf-1", "score": True})
        state = recv(ws)
        assert state["battlefields"][0]["controller_seat"] == 1
        assert by_seat(state, 1)["life"] == 1

        ws.send_json({"type": "remove_token", "zone": "bf:bf-1", "card_id": bf_cards[0]["instance_id"]})
        state = recv(ws)
        assert len(state["battlefields"][0]["cards"]) == 1


def test_guided_mode_enforcement_and_host_toggle(client, alice, friend):
    host, guest = alice[0], friend[0]
    t = result(client.post("/api/tables", headers=host, json={
        "name": "Guided Match", "game": "riftbound", "format": "standard",
        "mode": "any", "rules_mode": "guided", "capacity": 2,
    }), 201)
    result(join(client, guest, t))
    cards = [
        {"card_id": "ogn-002", "qty": 10, "zone": "main"},
        {"card_id": "ogn-003", "qty": 6, "zone": "rune"},
        {"card_id": "ogn-040", "qty": 1, "zone": "battlefield"},
    ]
    for headers in (host, guest):
        d = deck(client, headers, game="riftbound", format="standard", cards=cards, legend_id="ogn-001")
        result(select(client, headers, t, deck_id=d["id"]))
    started = result(client.post(f"/api/tables/{t['id']}/start", headers=host))
    assert started["turn"]["phase"] == "awaken"
    assert by_seat(started, 1)["zones"]["hand"]["count"] == 4
    assert by_seat(started, 1)["zones"]["deck"]["count"] == 6

    ws_path = f"/ws/tables/{t['id']}"
    with client.websocket_connect(ws_path, headers=host) as owner:
        with client.websocket_connect(ws_path, headers=guest) as opponent:
            ours = recv(owner)
            theirs = recv(opponent)

            # Before opening mulligan completes, Guided mode blocks draw and auto_start_turn
            owner.send_json({"type": "draw", "count": 1})
            assert owner.receive_json()["status"] == 409
            owner.send_json({"type": "auto_start_turn"})
            assert owner.receive_json()["status"] == 409

            # Riftbound mulligan: cannot recycle >2 cards
            p1_hand = [c["instance_id"] for c in by_seat(ours, 1)["zones"]["hand"]["cards"]]
            owner.send_json({"type": "mulligan", "card_ids": p1_hand[:3]})
            assert owner.receive_json()["status"] == 422

            # Recycle 2 cards -> draws 2 fresh cards first (never redrawing recycled ones), hand stays 4
            recycled = p1_hand[:2]
            owner.send_json({"type": "mulligan", "card_ids": recycled})
            ours, theirs = recv(owner), recv(opponent)
            p1_after = [c["instance_id"] for c in by_seat(ours, 1)["zones"]["hand"]["cards"]]
            assert len(p1_after) == 4
            assert not (set(recycled) & set(p1_after))
            assert by_seat(ours, 1)["mulligan_done"] is True
            assert ours["can_undo"] is False

            # Cannot mulligan a second time in Guided mode
            owner.send_json({"type": "mulligan", "card_ids": []})
            assert owner.receive_json()["status"] == 409

            # Opponent keeps opening hand
            opponent.send_json({"type": "mulligan", "card_ids": []})
            ours, theirs = recv(owner), recv(opponent)
            assert by_seat(theirs, 2)["mulligan_done"] is True

            # Seat 1 Turn 1: Start turn channels 2 runes and draws 1 card (hand 4 -> 5)
            owner.send_json({"type": "auto_start_turn"})
            ours, theirs = recv(owner), recv(opponent)
            assert ours["turn"]["phase"] == "main"
            assert ours["turn"]["started"] is True
            assert by_seat(ours, 1)["zones"]["runes"]["count"] == 2
            assert by_seat(ours, 1)["zones"]["hand"]["count"] == 5

            # Guided mode blocks double Start turn, extra normal Draw, and extra normal Channel
            owner.send_json({"type": "auto_start_turn"})
            assert owner.receive_json()["status"] == 409
            owner.send_json({"type": "draw", "count": 1})
            assert owner.receive_json()["status"] == 409
            owner.send_json({"type": "move", "from_zone": "rune_deck", "to_zone": "runes"})
            assert owner.receive_json()["status"] == 409

            # Explicit effect draw & effect channel are allowed for card abilities
            owner.send_json({"type": "draw", "count": 1, "effect": True})
            ours, _ = recv(owner), recv(opponent)
            assert by_seat(ours, 1)["zones"]["hand"]["count"] == 6
            owner.send_json({"type": "move", "from_zone": "rune_deck", "to_zone": "runes", "effect": True})
            ours, _ = recv(owner), recv(opponent)
            assert by_seat(ours, 1)["zones"]["runes"]["count"] == 3

            # Guided mode blocks non-active seat from drawing, passing turn, or playing to Base out-of-turn
            opp_card_id = by_seat(theirs, 2)["zones"]["hand"]["cards"][0]["instance_id"]
            opponent.send_json({"type": "draw", "count": 1})
            assert opponent.receive_json()["status"] == 409
            opponent.send_json({"type": "pass_turn"})
            assert opponent.receive_json()["status"] == 409
            opponent.send_json({"type": "move", "from_zone": "hand", "to_zone": "board", "card_id": opp_card_id})
            assert opponent.receive_json()["status"] == 409

            # Seat 1 adds energy then passes turn -> rune pool clears, Seat 2 Turn 2 expects 3 runes + 1 draw
            owner.send_json({"type": "rune_pool", "energy": 2})
            recv(owner)
            recv(opponent)
            owner.send_json({"type": "pass_turn"})
            ours, theirs = recv(owner), recv(opponent)
            assert by_seat(ours, 1)["rune_pool"] == {"energy": 0, "power": {}}
            assert theirs["turn"]["active_seat"] == 2
            assert theirs["turn"]["number"] == 2
            assert theirs["turn"]["phase"] == "awaken"
            assert theirs["turn"]["expected_channels"] == 3
            assert theirs["turn"]["expected_draws"] == 1

            # Seat 2 channels 1 manually then hits Start turn -> channels only remaining 2 (total 3, no double-channel!)
            opponent.send_json({"type": "move", "from_zone": "rune_deck", "to_zone": "runes"})
            recv(owner)
            recv(opponent)
            opponent.send_json({"type": "auto_start_turn"})
            _, theirs = recv(owner), recv(opponent)
            assert by_seat(theirs, 2)["zones"]["runes"]["count"] == 3
            assert by_seat(theirs, 2)["zones"]["hand"]["count"] == 5

            # Host switches to freeform -> seat 1 can now move out-of-turn freely
            owner.send_json({"type": "set_rules_mode", "rules_mode": "freeform"})
            ours, theirs = recv(owner), recv(opponent)
            assert ours["rules_mode"] == "freeform"

            p1_card = by_seat(ours, 1)["zones"]["hand"]["cards"][0]["instance_id"]
            owner.send_json({"type": "move", "from_zone": "hand", "to_zone": "board", "card_id": p1_card})
            ours, _ = recv(owner), recv(opponent)
            assert by_seat(ours, 1)["zones"]["board"]["count"] == 1


def test_riftbound_three_player_first_turn_rules(client, alice, bob, friend):
    host, p2, p3 = alice[0], bob[0], friend[0]
    t = result(client.post("/api/tables", headers=host, json={
        "name": "Skirmish 3P", "game": "riftbound", "format": "standard",
        "mode": "any", "rules_mode": "guided", "capacity": 3,
    }), 201)
    result(join(client, p2, t))
    result(join(client, p3, t))
    cards = [
        {"card_id": "ogn-002", "qty": 10, "zone": "main"},
        {"card_id": "ogn-003", "qty": 6, "zone": "rune"},
        {"card_id": "ogn-040", "qty": 1, "zone": "battlefield"},
    ]
    for headers in (host, p2, p3):
        d = deck(client, headers, game="riftbound", format="standard", cards=cards, legend_id="ogn-001")
        result(select(client, headers, t, deck_id=d["id"]))
    started = result(client.post(f"/api/tables/{t['id']}/start", headers=host))
    assert started["turn"]["expected_channels"] == 2
    assert started["turn"]["expected_draws"] == 0

    ws_path = f"/ws/tables/{t['id']}"
    with client.websocket_connect(ws_path, headers=host) as ws1, \
         client.websocket_connect(ws_path, headers=p2) as ws2, \
         client.websocket_connect(ws_path, headers=p3) as ws3:
        recv(ws1)
        recv(ws2)
        recv(ws3)

        def step(sock, payload):
            sock.send_json(payload)
            return recv(ws1), recv(ws2), recv(ws3)

        for ws in (ws1, ws2, ws3):
            step(ws, {"type": "mulligan", "card_ids": []})

        # P1 skips Turn 1 draw in 3-player Skirmish
        ws1.send_json({"type": "draw", "count": 1})
        assert ws1.receive_json()["status"] == 409
        s1, _, _ = step(ws1, {"type": "auto_start_turn"})
        assert by_seat(s1, 1)["zones"]["runes"]["count"] == 2
        assert by_seat(s1, 1)["zones"]["hand"]["count"] == 4

        # P2 gets normal 2 runes + 1 draw on Turn 2
        step(ws1, {"type": "pass_turn"})
        _, s2, _ = step(ws2, {"type": "auto_start_turn"})
        assert by_seat(s2, 2)["zones"]["runes"]["count"] == 2
        assert by_seat(s2, 2)["zones"]["hand"]["count"] == 5

        # P3 (last player) gets 3 runes + 1 draw on Turn 3
        step(ws2, {"type": "pass_turn"})
        _, _, s3 = step(ws3, {"type": "auto_start_turn"})
        assert by_seat(s3, 3)["zones"]["runes"]["count"] == 3
        assert by_seat(s3, 3)["zones"]["hand"]["count"] == 5


def test_showdown_focus_sleeves_and_spectator_privacy(client, alice, friend, bob):
    host, p2, spec = alice[0], friend[0], bob[0]
    t = create(client, host, game="riftbound", format="standard", capacity=2)
    result(join(client, p2, t))
    # Custom sleeve in lobby
    sleeved = result(client.put(f"/api/tables/{t['id']}/sleeve", json={"sleeve": "crimson"}, headers=host))
    assert by_seat(sleeved, 1)["sleeve"] == "crimson"
    assert client.put(f"/api/tables/{t['id']}/sleeve", json={"sleeve": "invalid-color"}, headers=host).status_code == 422

    cards = [
        {"card_id": "ogn-002", "qty": 10, "zone": "main"},
        {"card_id": "ogn-003", "qty": 4, "zone": "rune"},
        {"card_id": "ogn-040", "qty": 1, "zone": "battlefield"},
    ]
    for headers in (host, p2):
        d = deck(client, headers, game="riftbound", format="standard", cards=cards, legend_id="ogn-001")
        result(select(client, headers, t, deck_id=d["id"]))
    started = result(client.post(f"/api/tables/{t['id']}/start", headers=host))
    assert by_seat(started, 1)["sleeve"] == "crimson"

    # Third user joins as spectator AFTER table started and is full
    spec_view = result(client.post("/api/tables/spectate", json={"invite_code": t["invite_code"]}, headers=spec))
    assert spec_view["is_spectator"] is True
    assert spec_view["your_seat"] == 0
    assert spec_view["spectators"] == [{"display_name": "Bob"}]
    # Spectator cannot see either player's private hand
    assert "cards" not in by_seat(spec_view, 1)["zones"]["hand"]
    assert "cards" not in by_seat(spec_view, 2)["zones"]["hand"]

    ws_path = f"/ws/tables/{t['id']}"
    with client.websocket_connect(ws_path, headers=host) as ws1, \
         client.websocket_connect(ws_path, headers=p2) as ws2, \
         client.websocket_connect(ws_path, headers=spec) as ws_spec:
        recv(ws1)
        recv(ws2)
        recv(ws_spec)

        # Spectator cannot mutate state
        ws_spec.send_json({"type": "pass_turn"})
        err = ws_spec.receive_json()
        assert err["type"] == "error" and err["status"] == 403

        # Live sleeve update via WS
        ws2.send_json({"type": "set_sleeve", "sleeve": "cobalt"})
        s1, s2, ss = recv(ws1), recv(ws2), recv(ws_spec)
        assert by_seat(s1, 2)["sleeve"] == "cobalt"
        assert by_seat(ss, 2)["sleeve"] == "cobalt"

        # Showdown Focus + Pass Focus
        bf_id = s1["battlefields"][0]["id"]
        ws1.send_json({"type": "set_showdown", "active": True, "battlefield_id": bf_id})
        s1, s2, ss = recv(ws1), recv(ws2), recv(ws_spec)
        assert s1["turn"]["showdown"] is True
        assert s1["turn"]["showdown_battlefield_id"] == bf_id
        assert s1["turn"]["focus_seat"] == 1

        ws1.send_json({"type": "pass_focus"})
        s1, s2, ss = recv(ws1), recv(ws2), recv(ws_spec)
        assert s1["turn"]["showdown"] is True
        assert s1["turn"]["focus_seat"] == 2

        # Both seats pass with empty stack -> Showdown concludes automatically
        ws2.send_json({"type": "pass_focus"})
        s1, s2, ss = recv(ws1), recv(ws2), recv(ws_spec)
        assert s1["turn"]["showdown"] is False
        assert s1["turn"]["focus_seat"] is None


def test_sealed_pack_opener(client, alice):
    h, _ = alice
    sets = client.get("/api/sealed/sets", params={"game": "riftbound"}, headers=h)
    assert sets.status_code == 200
    assert isinstance(sets.json(), list)

    opened = client.post("/api/sealed/open", json={"game": "riftbound", "packs": 3}, headers=h)
    assert opened.status_code == 200
    body = opened.json()
    assert len(body["packs"]) == 3
    assert all(len(p["cards"]) == 14 for p in body["packs"])
    assert sum(item["qty"] for item in body["pool"]) == 42


def test_sealed_riftbound_packs_ignore_promos_and_tokens(client, alice):
    from app.main import db

    with db() as conn:
        rows = [(f"{rarity}-{i}", rarity, "Unit", "base", None)
                for rarity, n in (("Common", 10), ("Uncommon", 5), ("Rare", 5), ("Epic", 2)) for i in range(n)]
        rows += [(f"alt-{i}", "Common", "Unit", "alternate", None) for i in range(2)]
        rows += [(f"rune-{i}", "Common", "Rune", "", None) for i in range(6)]
        rows += [(f"promo-{i}", "Promo", "Rune", "", None) for i in range(6)]
        rows += [(f"promoalt-{i}", "Promo", "Unit", "alternate", None) for i in range(20)]
        rows += [(f"token-{i}", "Common", "Unit", "", "Token") for i in range(6)]
        conn.execute("INSERT INTO sets (code, name, game) VALUES ('TST', 'Test', 'riftbound')")
        conn.executemany("INSERT INTO cards (id, game, name, clean_name, rarity, type, variant, supertype, set_code) "
                         "VALUES (?1, 'riftbound', ?1, ?1, ?2, ?3, ?4, ?5, 'TST')", rows)

    packs = result(client.post("/api/sealed/open", json={"game": "riftbound", "set_code": "TST", "packs": 4},
                               headers=alice[0]))["packs"]
    for pack in packs:
        ids = [c["id"].rsplit("-", 1)[0] for c in pack["cards"]]
        assert ids.count("Common") == 7 and ids.count("Uncommon") == 3
        assert ids.count("Rare") + ids.count("Epic") == 2
        assert ids.count("alt") == 1 and ids.count("rune") == 1


def guided_state(game, **fields):
    zones = {z: [] for z in ("hand", "deck", "board", "runes", "rune_deck", "trash", "library", "battlefield", "graveyard")}
    return {
        "id": "t", "version": 1, "status": "started", "game": game, "rules_mode": "guided", "host_id": "u1", "stack": [],
        "battlefields": [{"id": "bf-1", "cards": [], "controller_seat": 1}, {"id": "bf-2", "cards": [], "controller_seat": 2}],
        "turn": {"active_seat": 1, "number": 1, "phase": "main"},
        "seats": [{"seat": n, "user_id": f"u{n}", "display_name": f"P{n}", "life": 0, "counters": {},
                   "zones": json.loads(json.dumps(zones))} for n in (1, 2)],
        **fields,
    }


def entry(iid, **card):
    return {"instance_id": iid, "tapped": False, "counters": {}, "revealed": False, "owner_seat": 1,
            "card": {"id": iid, "name": iid, "type": "Unit", **card}}


@pytest.fixture
def play(client, monkeypatch):
    from app import tabletop as tt

    monkeypatch.setattr(tt, "append", lambda conn, table_id, state, event: tt.apply_event(state, event))
    return lambda state, user, **action: tt.play(None, state, user, action)


def rejected(play, state, user, **action):
    from fastapi import HTTPException

    before = json.dumps(state)
    with pytest.raises(HTTPException) as err:
        play(state, user, **action)
    assert err.value.status_code == 409 and json.dumps(state) == before
    return err.value.detail


def test_guided_hides_cards_only_at_a_controlled_battlefield(play):
    state = guided_state("riftbound")
    state["seats"][0]["zones"]["hand"] = [entry("a")]
    move = {"type": "move", "from_zone": "hand", "card_id": "a", "position": "bottom", "face_down": True}
    for zone in ("board", "bf:bf-2"):
        rejected(play, state, "u1", to_zone=zone, **move)
    play(state, "u1", to_zone="bf:bf-1", **move)
    assert state["battlefields"][0]["cards"][0]["face_down"] is True

    drag = {"type": "move", "from_zone": "bf:bf-1", "card_id": "a", "position": "bottom", "face_down": None}
    for zone in ("board", "bf:bf-2"):
        rejected(play, state, "u1", to_zone=zone, **drag)
    play(state, "u1", to_zone="board", **{**drag, "face_down": False})
    assert "face_down" not in state["seats"][0]["zones"]["board"][0]

    state = guided_state("riftbound", rules_mode="freeform")
    state["seats"][0]["zones"]["hand"] = [entry("a")]
    play(state, "u1", to_zone="board", **move)
    assert state["seats"][0]["zones"]["board"][0]["face_down"] is True


def test_guided_focus_passes_in_order(play):
    state = guided_state("riftbound")
    play(state, "u1", type="set_showdown", active=True, battlefield_id="bf-1")
    rejected(play, state, "u2", type="pass_focus")
    play(state, "u1", type="pass_focus")
    assert state["turn"]["showdown"] is True and state["turn"]["focus_seat"] == 2
    play(state, "u2", type="pass_focus")
    assert state["turn"]["showdown"] is False


def test_guided_stack_resolves_from_the_top(play):
    state = guided_state("magic")
    state["seats"][0]["zones"]["hand"] = [entry("a"), entry("b")]
    for card in ("a", "b"):
        play(state, "u1", type="push_stack", from_zone="hand", card_id=card, label=None, target_ref=None)
    low, top = (i["id"] for i in state["stack"])
    rejected(play, state, "u1", type="resolve_stack", stack_id=low, to_zone=None)
    play(state, "u1", type="counter_stack", stack_id=low, countered=True)
    play(state, "u1", type="resolve_stack", stack_id=low, to_zone=None)
    assert [i["id"] for i in state["stack"]] == [top]
    play(state, "u1", type="resolve_stack", stack_id=top, to_zone=None)
    zones = state["seats"][0]["zones"]
    assert [len(zones[z]) for z in ("graveyard", "battlefield")] == [1, 1]


def test_guided_auto_pay_only_recycles_matching_runes(play):
    state = guided_state("riftbound")
    zones = state["seats"][0]["zones"]
    zones["runes"] = [entry("m1", domains=["Mind"]), entry("m2", domains=["Mind"])]
    pay = {"type": "auto_pay_runes", "energy": 2, "power": 1}
    assert "Order" in rejected(play, state, "u1", domains=["Order"], **pay)
    play(state, "u1", domains=["Order", "Mind"], **pay)
    assert [r["card"]["domains"] for r in zones["rune_deck"]] == [["Mind"]]
    assert [r["tapped"] for r in zones["runes"]] == [True]


def test_saved_events_that_break_newer_guided_rules_still_load(client):
    from app import tabletop as tt

    state = guided_state("riftbound")
    state["seats"][0]["zones"]["hand"] = [entry("a")]
    action = {"type": "move", "from_zone": "hand", "to_zone": "board", "card_id": "a", "position": "bottom", "face_down": True}
    tt.apply_event(state, {"type": "played", "user_id": "u1", "action": action, "order": None})
    assert state["seats"][0]["zones"]["board"][0]["face_down"] is True
