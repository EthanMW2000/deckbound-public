import React, { useEffect, useState } from "react";
import { api } from "../api";
import type { Card } from "../types";
import { useApp } from "../App";
import { CardDialog, CardTile, DeckSelect, Domains, DOMAINS, Field, Icon, money, PersonSelect, TYPES, useDecks } from "../ui";

export function useCardSearch(initial: { q?: string; type?: string; domain?: string; owned?: boolean } = {}) {
  const [f, setF] = useState({ q: "", type: "", domain: "", set: "", owned: false, ...initial });
  const [cards, setCards] = useState<Card[]>([]);
  const [more, setMore] = useState(false);
  const load = async (offset = 0) => {
    const r = await api<Card[]>("/cards", { query: { ...f, limit: 60, offset } });
    setCards((c) => (offset ? [...c, ...r] : r));
    setMore(r.length === 60);
  };
  useEffect(() => {
    const t = setTimeout(() => load(0), 200);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [f.q, f.type, f.domain, f.set, f.owned]);
  return { f, setF, cards, more, loadMore: () => load(cards.length), reload: () => load(0) };
}

export function SearchBar({ f, setF, children }: {
  f: ReturnType<typeof useCardSearch>["f"]; setF: (v: ReturnType<typeof useCardSearch>["f"]) => void; children?: React.ReactNode;
}) {
  return <div className="toolbar">
    <label className="search"><Icon name="search" />
      <input placeholder="Search name, text or tag" aria-label="Search cards" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} />
    </label>
    <select value={f.type} aria-label="Type" onChange={(e) => setF({ ...f, type: e.target.value })}>
      <option value="">All types</option>{TYPES.map((t) => <option key={t}>{t}</option>)}
    </select>
    <select value={f.domain} aria-label="Domain" onChange={(e) => setF({ ...f, domain: e.target.value })}>
      <option value="">All domains</option>{DOMAINS.map((t) => <option key={t}>{t}</option>)}
    </select>
    <label className="toggle"><input type="checkbox" checked={f.owned}
      onChange={(e) => setF({ ...f, owned: e.target.checked })} /> Owned only</label>
    {children}
  </div>;
}

export function AddCard({ card, onClose, onAdded }: { card: Card; onClose: () => void; onAdded: () => void }) {
  const { me } = useApp();
  const decks = useDecks();
  const [owner, setOwner] = useState(me.user_id);
  const [deck, setDeck] = useState("");
  const [qty, setQty] = useState(1);
  const [finish, setFinish] = useState(card.finishes[0] ?? "normal");
  const [msg, setMsg] = useState("");
  const [owned, setOwned] = useState(card.owned);
  const add = async () => {
    await api("/copies", { method: "POST", body: { card_id: card.id, owner_id: owner || null, unassigned: !owner, deck_id: deck || null, qty, finish } });
    setMsg(`Added ${qty}.`);
    setOwned((n) => n + qty);
    onAdded();
  };
  return <CardDialog card={card} onClose={onClose}>
    <div className="owned-line">In the collection <b className="num">{owned}</b></div>
    <div className="actions-panel">
      <div className="fields">
        <Field label="Qty"><input type="number" min={1} max={99} value={qty} onChange={(e) => setQty(+e.target.value || 1)} /></Field>
        <Field label="Owner"><PersonSelect value={owner} onChange={setOwner} allowNone /></Field>
        {card.finishes.length > 1 && <Field label="Finish"><select value={finish} onChange={(e) => setFinish(e.target.value)}>
          {card.finishes.map((x) => <option key={x}>{x}</option>)}</select></Field>}
        <Field label="Where"><DeckSelect value={deck} onChange={setDeck} decks={decks} /></Field>
      </div>
      <div className="btns">
        <button className="primary" onClick={add}><Icon name="plus" />Add to collection</button>
        {msg && <span className="good notice">{msg}</span>}
      </div>
    </div>
  </CardDialog>;
}

export default function Cards() {
  const s = useCardSearch();
  const [open, setOpen] = useState<Card | null>(null);
  return <>
    <div className="page-head"><div><h1>All cards</h1><div className="sub">Every Riftbound printing. Tap a card to add it to the collection.</div></div></div>
    <SearchBar f={s.f} setF={s.setF} />
    <div className="grid">
      {s.cards.map((c) => <CardTile key={c.id} card={c} onOpen={() => setOpen(c)}
        corner={c.owned > 0 && <span className="chip gold">own {c.owned}</span>}>
        <div className="name">{c.name}</div>
        <div className="sub"><Domains domains={c.domains} />{c.type}<span className="price">{money(c.price)}</span></div>
      </CardTile>)}
    </div>
    {s.more && <div className="more"><button onClick={s.loadMore}>Show more</button></div>}
    {open && <AddCard card={open} onClose={() => setOpen(null)} onAdded={s.reload} />}
  </>;
}
