import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import type { Copy, Summary } from "../types";
import { useApp } from "../App";
import { Avatar, CardDialog, CardTile, DeckSelect, Domains, Field, Icon, money, OwnerChip, PersonSelect, useDecks } from "../ui";

function MoveCopy({ copy, onClose, onDone }: { copy: Copy; onClose: () => void; onDone: () => void }) {
  const decks = useDecks();
  const [qty, setQty] = useState(1);
  const [owner, setOwner] = useState(copy.owner_id ?? "");
  const [deck, setDeck] = useState(copy.deck_id ?? "");
  const [err, setErr] = useState("");
  const move = async () => {
    try {
      await api(`/copies/${copy.id}/move`, { method: "POST", body: { qty, owner_id: owner || null, unowned: !owner, deck_id: deck || null, to_binder: !deck } });
      onDone();
    } catch (e) { setErr((e as Error).message); }
  };
  const remove = async () => {
    if (!confirm(`Remove ${qty}× ${copy.card.name} from the collection?`)) return;
    try {
      await api(`/copies/${copy.id}`, { method: "DELETE", query: { qty } });
      onDone();
    } catch (e) { setErr((e as Error).message); }
  };
  return <CardDialog card={copy.card} onClose={onClose}>
    <div className="owned-line">
      <b className="num">{copy.qty}×</b>
      <OwnerChip id={copy.owner_id} name={copy.owner_name} />
      <span className="chip">{copy.deck_name ? `in ${copy.deck_name}` : "in the binder"}</span>
      {copy.finish !== "normal" && <span className="chip gold">{copy.finish}</span>}
    </div>
    <div className="actions-panel">
      <div className="fields">
        <Field label="Move"><input type="number" min={1} max={copy.qty} value={qty}
          onChange={(e) => setQty(Math.min(copy.qty, Math.max(1, +e.target.value || 1)))} /></Field>
        <Field label="To owner"><PersonSelect value={owner} onChange={setOwner} allowNone /></Field>
        <Field label="Where"><DeckSelect value={deck} onChange={setDeck} decks={decks} /></Field>
      </div>
      <div className="btns">
        <button className="primary" onClick={move}>Move</button>
        <span className="spacer" />
        <button className="ghost bad" onClick={remove}>Remove {qty} from collection</button>
      </div>
      {err && <div className="error">{err}</div>}
    </div>
  </CardDialog>;
}

export default function Collection() {
  const { people } = useApp();
  const decks = useDecks();
  const [copies, setCopies] = useState<Copy[]>([]);
  const [summary, setSummary] = useState<Summary[]>([]);
  const [owner, setOwner] = useState("");
  const [deck, setDeck] = useState("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<Copy | null>(null);
  const load = () => {
    api<Copy[]>("/copies", { query: { owner_id: owner, deck_id: deck === "binder" ? "" : deck, unassigned: deck === "binder", q } })
      .then(setCopies);
    api<Summary[]>("/collection/summary").then(setSummary);
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(load, [owner, deck, q]);
  const total = useMemo(() => copies.reduce((n, c) => n + c.qty, 0), [copies]);

  const all = useMemo(() => summary.reduce((t, s) => ({ cards: t.cards + s.cards, value: t.value + s.value }), { cards: 0, value: 0 }), [summary]);

  return <>
    <div className="page-head"><div><h1>Collection</h1><div className="sub">Everything in the binder and in decks, for both of you.</div></div></div>
    {summary.length > 0 && <div className="summary">
      {summary.map((s) => <div key={s.owner_id ?? "none"} className="s">
        <Avatar id={s.owner_id} name={s.owner_name} large />
        <div><div className="label">{s.owner_name}</div>
          <div className="big">{s.cards} <small>cards</small></div>
          <div className="detail">{s.unique} different · {money(s.value)}</div></div>
      </div>)}
      {summary.length > 1 && <div className="s total"><div>
        <div className="label">Together</div>
        <div className="big">{money(all.value)}</div>
        <div className="detail">{all.cards} cards</div></div></div>}
    </div>}
    <div className="toolbar">
      <label className="search"><Icon name="search" />
        <input placeholder="Search the collection" aria-label="Search the collection" value={q} onChange={(e) => setQ(e.target.value)} /></label>
      <select value={owner} aria-label="Owner" onChange={(e) => setOwner(e.target.value)}>
        <option value="">Everyone</option>{people.map((p) => <option key={p.id} value={p.id}>{p.display_name}</option>)}
        <option value="none">Unassigned</option>
      </select>
      <select value={deck} aria-label="Location" onChange={(e) => setDeck(e.target.value)}>
        <option value="">Anywhere</option><option value="binder">Binder only</option>
        {decks.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
      </select>
      <span className="count num">{total} cards</span>
    </div>
    {copies.length === 0 && <div className="empty">No cards here yet. Add some from <Link to="/cards">Cards</Link>.</div>}
    <div className="grid">
      {copies.map((c) => <CardTile key={c.id} card={c.card} onOpen={() => setOpen(c)}
        corner={c.qty > 1 && <span className="chip">×{c.qty}</span>}>
        <div className="name">{c.card.name}</div>
        <div className="sub"><Domains domains={c.card.domains} />
          <OwnerChip id={c.owner_id} name={c.owner_name} />
          {c.deck_name && <span className="chip">{c.deck_name}</span>}</div>
      </CardTile>)}
    </div>
    {open && <MoveCopy copy={open} onClose={() => setOpen(null)} onDone={() => { setOpen(null); load(); }} />}
  </>;
}
