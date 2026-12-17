import { useEffect, useState } from "react";
import { adminWorkspaces } from "../api";
import type { AdminWorkspace } from "../types";

export default function Admin() {
  const [rows, setRows] = useState<AdminWorkspace[] | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    adminWorkspaces.list().then((result) => { if (active) setRows(result); })
      .catch((e) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, []);

  const setCoach = async (row: AdminWorkspace) => {
    setBusy(row.id);
    setError("");
    try {
      const updated = await adminWorkspaces.setCoach(row.id, !row.ai_coach_enabled);
      setRows((current) => current?.map((r) => r.id === updated.id ? updated : r) ?? null);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(""); }
  };

  return <>
    <div className="page-head"><div>
      <span className="eyebrow">Site / Admin</span>
      <h1>Workspaces</h1>
      <div className="sub">Every household and personal workspace. The deck coach uses the server&rsquo;s Claude key.</div>
    </div></div>
    <section className="panel section actions-panel">
      {error && <div className="error" role="alert">{error}</div>}
      {rows === null && !error && <p className="muted">Loading workspaces…</p>}
      {rows?.map((row) => <div key={row.id} className="btns invite-row">
        <strong>{row.name}</strong>
        <span className="tag">{row.kind === "household" ? "Household" : "Personal"}</span>
        <span className="muted">{row.members.join(", ") || "No members"}</span>
        <span className={`tag ${row.ai_coach_enabled ? "good" : ""}`}>Coach {row.ai_coach_enabled ? "on" : "off"}</span>
        <button className="ghost" disabled={busy === row.id} onClick={() => setCoach(row)}
          aria-label={`${row.ai_coach_enabled ? "Turn off" : "Turn on"} the coach for ${row.name}`}>
          {row.ai_coach_enabled ? "Turn coach off" : "Turn coach on"}</button>
      </div>)}
    </section>
  </>;
}
