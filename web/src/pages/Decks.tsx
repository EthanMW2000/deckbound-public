import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import type { AutoStyle, Card, Deck } from "../types";
import { CardBack, CardImg, Field, Icon, Modal, useDecks } from "../ui";

const STYLES: { id: AutoStyle; label: string; hint: string }[] = [
  { id: "balanced", label: "Balanced", hint: "A bit of everything" },
  { id: "aggressive", label: "Aggressive", hint: "Cheap units, attack early" },
  { id: "defensive", label: "Defensive", hint: "Removal and blockers" },
  { id: "spells", label: "Spells", hint: "Card draw and tricks" },
  { id: "big", label: "Big units", hint: "High Might, overpower" },
];

function BuildForMe({ onClose }: { onClose: () => void }) {
  const nav = useNavigate();
  const [legends, setLegends] = useState<Card[]>([]);
  const [legend, setLegend] = useState("");
  const [style, setStyle] = useState<AutoStyle>("balanced");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => {
    (async () => {
      const cs: Card[] = [];
      for (let offset = 0; ; offset += 200) {
        const page = await api<Card[]>("/cards", { query: { type: "Legend", limit: 200, offset } });
        cs.push(...page);
        if (page.length < 200) break;
      }
      return cs;
    })().then((cs) => {
      const byName = new Map<string, Card>();
      for (const c of cs) {
        const prev = byName.get(c.clean_name);
        if (!prev || (c.owned ?? 0) > (prev.owned ?? 0)) byName.set(c.clean_name, { ...c, owned: Math.max(c.owned ?? 0, prev?.owned ?? 0) });
      }
      const list = [...byName.values()].sort((a, b) => Number((b.owned ?? 0) > 0) - Number((a.owned ?? 0) > 0) || a.clean_name.localeCompare(b.clean_name));
      setLegends(list);
      setLegend((l) => l || list[0]?.id || "");
    }).catch((e) => setErr(e.message));
  }, []);
  const owned = legends.filter((c) => (c.owned ?? 0) > 0);
  const build = async () => {
    setBusy(true);
    setErr("");
    try {
      const d = await api<Deck>("/decks/autobuild", { method: "POST", body: { legend_id: legend, style } });
      nav(`/decks/${d.id}`);
    } catch (e) {
      setErr((e as Error).message);
      setBusy(false);
    }
  };
  return <Modal onClose={onClose}>
    <div className="autobuild">
      <div><h2>Build for me</h2><div className="muted">Fills a 40-card Idea deck from cards you have, then the best cards you'd need. Cards in your built decks stay put.</div></div>
      <Field label="Legend">
        <select value={legend} onChange={(e) => setLegend(e.target.value)}>
          {owned.length > 0 && <optgroup label="You own">{owned.map((c) => <option key={c.id} value={c.id}>{c.clean_name}</option>)}</optgroup>}
          <optgroup label="All Legends">{legends.filter((c) => !owned.includes(c)).map((c) => <option key={c.id} value={c.id}>{c.clean_name}</option>)}</optgroup>
        </select>
      </Field>
      <Field label="Play style">
        <div className="styles" role="radiogroup">
          {STYLES.map((s) => <button key={s.id} type="button" role="radio" aria-checked={style === s.id} className={style === s.id ? "on" : ""} onClick={() => setStyle(s.id)}>
            <b>{s.label}</b><small>{s.hint}</small>
          </button>)}
        </div>
      </Field>
      {err && <div className="error">{err}</div>}
      <button className="primary" disabled={!legend || busy} onClick={build}><Icon name="spark" />{busy ? "Building…" : "Build deck"}</button>
    </div>
  </Modal>;
}

export default function Decks() {
  const decks = useDecks();
  const nav = useNavigate();
  const [name, setName] = useState("");
  const [auto, setAuto] = useState(false);
  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    const d = await api<Deck>("/decks", { method: "POST", body: { name } });
    nav(`/decks/${d.id}`);
  };
  return <>
    <div className="page-head">
      <div><h1>Decks</h1><div className="sub">{decks.length} {decks.length === 1 ? "deck" : "decks"} built from the shared collection.</div></div>
      <form className="actions new-deck" onSubmit={create}>
        <input placeholder="New deck name" aria-label="New deck name" value={name} onChange={(e) => setName(e.target.value)} />
        <button className="primary"><Icon name="plus" />Create</button>
        <button type="button" onClick={() => setAuto(true)}><Icon name="spark" />Build for me</button>
      </form>
    </div>
    {decks.length === 0 && <div className="empty">No decks yet. Name one above to start building.</div>}
    <div className="grid">
      {decks.map((d) => <Link key={d.id} to={`/decks/${d.id}`} className="tile deck-tile">
        <div className="art">
          {d.legend ? <CardImg card={d.legend} /> : <CardBack />}
          <div className="shade" />
          <div className="corner">{d.status === "idea" && <span className="chip">Idea</span>}{d.legal ? <span className="chip good">Legal</span> : <span className="chip bad">Not legal yet</span>}</div>
          <div className="over">
            <div className="name">{d.name}</div>
            <div className="sub">{d.owner_name} · {d.count} cards{d.missing > 0 && <> · missing {d.missing}</>}</div>
          </div>
        </div>
      </Link>)}
    </div>
    {auto && <BuildForMe onClose={() => setAuto(false)} />}
  </>;
}
