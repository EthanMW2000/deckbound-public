import { useEffect, useMemo, useState } from "react";
import { invites } from "../api";
import { useApp } from "../App";
import type { Invite } from "../types";
import { Avatar, Field, Icon, Select } from "../ui";

function status(invite: Invite): string {
  if (invite.revoked_at) return "Revoked";
  if (invite.uses >= invite.max_uses) return "Used";
  if (invite.expires_at && Date.parse(invite.expires_at) <= Date.now()) return "Expired";
  return "Active";
}

export default function Invites() {
  const { me, people } = useApp();
  const isHousehold = me.workspace.kind === "household";
  const siteAdmin = me.is_admin;
  const solo = !isHousehold && !siteAdmin;
  const requests = useMemo(() => invites(siteAdmin), [siteAdmin]);
  const [rows, setRows] = useState<Invite[] | null>(null);
  const [label, setLabel] = useState("");
  const [kind, setKind] = useState<"personal" | "new_household">("personal");
  const [code, setCode] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    requests.list().then((result) => { if (active) setRows(result); })
      .catch((e) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [requests]);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const { code: createdCode, ...record } = await requests.create(label, kind);
      setCode(createdCode);
      setLabel("");
      setRows((current) => [record, ...(current ?? [])]);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setMessage("Copied.");
    } catch {
      setMessage("Clipboard unavailable. Select and copy the code manually.");
    }
  };

  const revoke = async (id: string) => {
    setBusy(true);
    setError("");
    try {
      await requests.revoke(id);
      setRows(await requests.list());
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  return <>
    <div className="page-head"><div>
      <span className="eyebrow">{isHousehold ? "Workspace / Shared" : "Workspace / Personal"}</span>
      <h1>{isHousehold ? me.workspace.name : solo ? "Invite a partner" : "Invites"}</h1><div className="sub">{isHousehold
        ? "One shared binder. Copy ownership stays with the member."
        : solo ? "Your collection stays personal until your partner joins. Then it becomes a shared household."
        : "Give friends their own private collection, or let them start a shared household."}</div></div></div>
    <div className="household">
    {isHousehold && <section className="panel members">
      <div className="panel-head"><h2>Members</h2><span className="tag">{people.length} {people.length === 1 ? "member" : "members"}</span></div>
      {people.map((p) => <div key={p.id} className="entry">
        <Avatar id={p.id} name={p.display_name} />
        <span className="entry-main"><strong>{p.display_name}</strong>
          <small>{p.id === me.user_id ? "Can manage invites" : "Shared workspace member"}</small></span>
        {p.id === me.user_id && <span className="tag warm">You</span>}
      </div>)}
    </section>}
    <section className="panel actions-panel">
      <h2>{siteAdmin ? "New friend invite" : solo ? "New partner invite" : "New household invite"}</h2>
      <p className="muted">{isHousehold && !siteAdmin ? "Create a code for your partner. Joining the shared workspace is separate from joining a tabletop match. " : ""}
        {solo ? "Create a code for your partner. When they sign up with it, they share your collection and decks. " : ""}
        Each code can be used once and expires after 7 days.</p>
      <form className="btns" onSubmit={create}>
        {siteAdmin && <Select label="Invite type" value={kind} onChange={(v) => setKind(v as typeof kind)}
          options={[{ id: "personal", label: "Personal workspace" }, { id: "new_household", label: "New shared household" }]} />}
        <Field label="Label (optional)"><input value={label} maxLength={80} onChange={(e) => setLabel(e.target.value)} /></Field>
        <button className="primary" disabled={busy || rows === null}><Icon name="plus" />Create invite</button>
      </form>
      {code && <div className="section">
        <p>Share this code privately. It won’t be shown in the list.</p>
        <div className="btns">
          <input aria-label="New invite code" value={code} readOnly onFocus={(e) => e.currentTarget.select()} />
          <button type="button" onClick={copy}>Copy code</button>
          <button type="button" className="ghost" onClick={() => { setCode(""); setMessage(""); }}>Hide code</button>
          <span role="status">{message}</span>
        </div>
      </div>}
      {error && <div className="error" role="alert">{error}</div>}
    </section>
    </div>
    <section className="panel section actions-panel">
      <h2>Invite history</h2>
      {rows === null && !error && <p className="muted">Loading invites…</p>}
      {rows?.length === 0 && <p className="muted">No invites yet.</p>}
      {rows?.map((invite) => {
        const state = status(invite);
        return <div key={invite.id} className="btns invite-row">
          <strong>{invite.label || "Unlabeled invite"}</strong>
          <span className="tag">{invite.workspace_kind === "personal" ? "Personal"
            : invite.workspace_id ? "Join household" : "New household"}</span>
          <span className={`tag ${state === "Active" ? "good" : ""}`}>{state}</span>
          <span className="muted">{invite.uses}/{invite.max_uses} used</span>
          {invite.expires_at && <span className="muted">Expires {new Date(invite.expires_at).toLocaleDateString()}</span>}
          {state === "Active" && <button className="ghost bad" disabled={busy} onClick={() => revoke(invite.id)}
            aria-label={invite.label ? `Revoke ${invite.label}` : "Revoke unlabeled invite"}>Revoke</button>}
        </div>;
      })}
    </section>
  </>;
}
