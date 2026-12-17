def test_additional_households_and_partner_invites_are_isolated(client, alice, monkeypatch):
    from app import main

    site, site_id = alice
    primary = client.get("/api/me", headers=site).json()["workspace"]["id"]

    def invite(headers, path="/api/admin/invites", **body):
        res = client.post(path, headers=headers, json=body)
        assert res.status_code == 201, res.text
        return res.json()

    def redeem(code, username):
        return client.post("/api/auth/signup", json={"username": username, "display_name": username.title(),
                           "password": "password1", "signup_code": code})

    def account(code, username):
        res = redeem(code, username)
        assert res.status_code == 201, res.text
        return {"Authorization": "Bearer " + res.json()["token"]}, res.json()["user"]

    assert client.post("/api/admin/invites", headers=site,
                       json={"workspace_kind": "new_household", "max_uses": 2}).status_code == 422
    founder_invite = invite(site, workspace_kind="new_household")
    assert founder_invite["workspace_kind"] == "household" and founder_invite["workspace_id"] is None
    founder, founder_user = account(founder_invite["code"], "founder")
    shared = founder_user["workspace"]["id"]
    assert founder_user["workspace"] == {"id": shared, "name": "Founder's household", "kind": "household", "member_count": 1}
    assert shared != primary and not founder_user["is_admin"] and founder_user["capabilities"]["manage_invites"]
    assert redeem(founder_invite["code"], "used").status_code == 403
    outsider, outsider_user = account(invite(site, workspace_kind="new_household")["code"], "outsider")
    assert outsider_user["workspace"]["id"] not in (shared, primary)

    path = "/api/workspace/invites"
    assert client.post(path, headers=founder, json={"workspace_id": primary}).status_code == 422
    partner_invite = invite(founder, path, label="Partner")
    revoke_path = f"/{partner_invite['id']}"
    assert client.get(path, headers=outsider).json() == []
    assert client.delete(path + revoke_path, headers=outsider).status_code == 404
    assert client.delete("/api/admin/invites" + revoke_path, headers=site).status_code == 404
    assert partner_invite["id"] not in {r["id"] for r in client.get("/api/admin/invites", headers=site).json()}
    partner, partner_user = account(partner_invite["code"], "partner")
    assert partner_user["workspace"]["id"] == shared and partner_user["workspace"]["member_count"] == 2
    assert not partner_user["is_admin"]
    listed, = client.get(path, headers=partner).json()
    assert listed["id"] == partner_invite["id"] and listed["uses"] == 1 and "code" not in listed
    revocable = invite(partner, path)
    assert client.delete(f"{path}/{revocable['id']}", headers=founder).status_code == 204
    assert redeem(revocable["code"], "revoked").status_code == 403

    local_deck = client.post("/api/decks", headers=founder, json={"name": "Private shared deck"}).json()
    stack = client.post("/api/copies", headers=partner, json={
        "card_id": "ogn-002", "qty": 2, "owner_id": founder_user["user_id"],
    })
    assert stack.status_code == 201, stack.text
    assert client.get(f"/api/decks/{local_deck['id']}", headers=partner).status_code == 200
    assert client.get("/api/cards/ogn-002", headers=founder).json()["owned"] == 2
    assert {p["id"] for p in client.get("/api/people", headers=partner).json()} == {
        founder_user["user_id"], partner_user["user_id"],
    }
    for headers in (site, outsider):
        assert client.get(f"/api/decks/{local_deck['id']}", headers=headers).status_code == 404
        assert client.get("/api/cards/ogn-002", headers=headers).json()["owned"] == 0
        assert client.get("/api/activity", headers=headers).json() == []
    assert client.post("/api/copies", headers=partner, json={"card_id": "ogn-002", "owner_id": site_id}).status_code == 400

    monkeypatch.setenv("ADMIN_USERNAMES", "founder,partner")
    main.init_db()
    assert client.get("/api/admin/invites", headers=founder).status_code == 403
    assert client.get("/api/admin/invites", headers=partner).status_code == 403
    _, later = account("code", "primary_member")
    assert later["workspace"]["id"] == primary and not later["is_admin"]


def test_solo_owner_partner_invite_upgrades_personal_workspace(client, alice, bob):
    site, _ = alice
    path = "/api/workspace/invites"

    def account(code, username):
        res = client.post("/api/auth/signup", json={"username": username, "display_name": username.title(),
                          "password": "password1", "signup_code": code})
        assert res.status_code == 201, res.text
        return {"Authorization": "Bearer " + res.json()["token"]}, res.json()["user"]

    def friend(username):
        invite = client.post("/api/admin/invites", headers=site, json={"workspace_kind": "personal"})
        assert invite.status_code == 201, invite.text
        return account(invite.json()["code"], username)

    solo, solo_user = friend("solo")
    other, other_user = friend("other")
    workspace = solo_user["workspace"]["id"]
    assert solo_user["workspace"]["kind"] == "personal" and solo_user["capabilities"]["manage_invites"]

    # Primary household members who aren't admins still can't hand out codes.
    bob_headers, _ = bob
    assert client.get(path, headers=bob_headers).status_code == 403
    assert client.post(path, headers=bob_headers, json={}).status_code == 403
    assert client.get("/api/admin/invites", headers=solo).status_code == 403

    revoked = client.post(path, headers=solo, json={"label": "First try"})
    assert revoked.status_code == 201, revoked.text
    revoked = revoked.json()
    assert revoked["workspace_id"] == workspace and revoked["workspace_kind"] == "household"
    assert client.get("/api/me", headers=solo).json()["workspace"]["kind"] == "personal"
    assert client.get(path, headers=other).json() == []
    assert client.delete(f"{path}/{revoked['id']}", headers=other).status_code == 404
    assert client.delete(f"{path}/{revoked['id']}", headers=solo).status_code == 204
    assert client.post("/api/auth/signup", json={"username": "late", "display_name": "Late", "password": "password1",
                       "signup_code": revoked["code"]}).status_code == 403
    assert client.get("/api/me", headers=solo).json()["workspace"]["kind"] == "personal"

    deck = client.post("/api/decks", headers=solo, json={"name": "Solo deck"}).json()
    invite = client.post(path, headers=solo, json={"label": "Partner"}).json()
    assert [r["id"] for r in client.get(path, headers=solo).json()] == [invite["id"], revoked["id"]]
    partner, partner_user = account(invite["code"], "partner")
    assert partner_user["workspace"] == {"id": workspace, "name": "Solo's workspace", "kind": "household",
                                         "member_count": 2}
    assert not partner_user["is_admin"] and partner_user["capabilities"]["manage_invites"]
    assert partner_user["capabilities"]["ai_coach"]
    owner = client.get("/api/me", headers=solo).json()
    assert owner["workspace"]["kind"] == "household" and owner["workspace"]["member_count"] == 2
    assert owner["capabilities"]["manage_invites"]
    assert {p["id"] for p in client.get("/api/people", headers=solo).json()} == {
        solo_user["user_id"], partner_user["user_id"]}
    assert client.get(f"/api/decks/{deck['id']}", headers=partner).status_code == 200
    assert client.get(f"/api/decks/{deck['id']}", headers=other).status_code == 404
    listed = next(r for r in client.get(path, headers=partner).json() if r["id"] == invite["id"])
    assert listed["uses"] == 1

    # The other solo user is untouched.
    assert client.get("/api/me", headers=other).json()["workspace"] == other_user["workspace"]


def test_admin_lists_workspaces_and_toggles_the_coach(client, alice, bob):
    site, _ = alice
    bob_headers, _ = bob
    invite = client.post("/api/admin/invites", headers=site, json={"workspace_kind": "personal"}).json()
    friend = client.post("/api/auth/signup", json={"username": "friend", "display_name": "Friend",
                         "password": "password1", "signup_code": invite["code"]}).json()
    friend_headers = {"Authorization": "Bearer " + friend["token"]}
    solo = friend["user"]["workspace"]["id"]

    for headers in (bob_headers, friend_headers):
        assert client.get("/api/admin/workspaces", headers=headers).status_code == 403
        assert client.patch(f"/api/admin/workspaces/{solo}", headers=headers,
                            json={"ai_coach_enabled": True}).status_code == 403

    rows = client.get("/api/admin/workspaces", headers=site).json()
    assert [(r["kind"], r["members"], r["ai_coach_enabled"]) for r in rows] == [
        ("household", ["Alice", "Bob"], True), ("personal", ["Friend"], False)]
    assert rows[1]["id"] == solo and rows[1]["member_count"] == 1

    res = client.patch(f"/api/admin/workspaces/{solo}", headers=site, json={"ai_coach_enabled": True})
    assert res.status_code == 200 and res.json()["ai_coach_enabled"] is True
    assert client.get("/api/me", headers=friend_headers).json()["capabilities"]["ai_coach"] is True
    client.patch(f"/api/admin/workspaces/{solo}", headers=site, json={"ai_coach_enabled": False})
    assert client.get("/api/me", headers=friend_headers).json()["capabilities"]["ai_coach"] is False
    assert client.patch("/api/admin/workspaces/missing", headers=site,
                        json={"ai_coach_enabled": True}).status_code == 404
