import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import type { Copy, Game, Summary } from "../types";
import { useApp } from "../App";
import { GAME_LABEL } from "../tabletop";
import { Avatar, CardDialog, CardImg, CardTile, DeckSelect, Domains, Field, Icon, money, OwnerChip, PageTabs, PillGroup, Select, Stepper, useDecks } from "../ui";

const COLLECTION_SORT = {
  catalog: "Catalog order",
  newest: "Newest added",
  price_desc: "Price: high to low",
  price_asc: "Price: low to high",
};

function copyPrice({ card, finish }: Copy) {
  if (finish === "normal") return card.price;
  if (finish === "foil") return card.price_foil;
  if (finish === "etched") return card.price_etched;
  return null;
}

function MoveCopy({ copy, onClose, onDone }: { copy: Copy; onClose: () => void; onDone: () => void }) {
  const decks = useDecks(copy.card.game).filter((d) => d.status === "built" && d.owner_id);
  const [qty, setQty] = useState(1);
  const [deck, setDeck] = useState(copy.deck_id ?? "");
  const [notes, setNotes] = useState(copy.notes);
  const [err, setErr] = useState("");
  const move = async () => {
    try {
      await api(`/copies/${copy.id}/move`, { method: "POST", body: {
        qty, deck_id: deck || null, to_binder: !deck,
      } });
      onDone();
    } catch (e) { setErr((e as Error).message); }
  };
  const saveNotes = async () => {
    try {
      await api(`/copies/${copy.id}`, { method: "PATCH", body: { notes } });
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
      {copy.finish !== "normal" && <span className="tag warm">{copy.finish}</span>}
    </div>
    <div className="actions-panel">
      <div className="fields">
        <Stepper label="Move" min={1} max={copy.qty} value={qty} onChange={(v) => setQty(Math.min(copy.qty, Math.max(1, v || 1)))} />
        <DeckSelect value={deck} onChange={setDeck} decks={decks} />
        <Field label="Stack notes"><input value={notes} maxLength={500} onChange={(e) => setNotes(e.target.value)} /></Field>
      </div>
      <div className="btns">
        <button className="primary" disabled={deck === (copy.deck_id ?? "")} onClick={move}>Move</button>
        <button disabled={notes === copy.notes} onClick={saveNotes}>Save note</button>
        <span className="spacer" />
        <button className="ghost bad" onClick={remove}>Remove {qty} from collection</button>
      </div>
      {err && <div className="error">{err}</div>}
    </div>
  </CardDialog>;
}

type View = "ledger" | "grid";
const VIEW_KEY = "deckbound.collectionView";

export default function Collection() {
  const { me } = useApp();
  const isHousehold = me.workspace.kind === "household";
  const enabledGames: Game[] = me.capabilities.games?.length ? me.capabilities.games : ["riftbound", "magic"];
  const gameTabs = enabledGames.map((id) => ({ id, label: GAME_LABEL[id] }));
  const [game, setGame] = useState<Game>(enabledGames[0]);
  const [sort, setSort] = useState<keyof typeof COLLECTION_SORT>("catalog");
  return <>
    <div className="page-head"><div>
      <span className="eyebrow">{isHousehold ? `Shared binder / ${me.workspace.name}` : "Binder"}</span>
      <h1>{isHousehold ? "Collection" : "My collection"}</h1><div className="sub">
        {isHousehold ? "Everything in the shared binder and decks." : "Your cards in the binder and in decks."}
      </div></div>
      <div className="actions"><Link className="button primary" to="/cards">+ Add cards</Link></div>
    </div>
    <PageTabs label="Card game" tabs={gameTabs} value={game} onChange={setGame}>
      <GameCollection key={game} game={game} sort={sort} onSort={setSort} />
    </PageTabs>
  </>;
}

function GameCollection({ game, sort, onSort }: {
  game: Game; sort: keyof typeof COLLECTION_SORT; onSort: (sort: keyof typeof COLLECTION_SORT) => void;
}) {
  const { me, people } = useApp();
  const [view, setViewState] = useState<View>(() => localStorage.getItem(VIEW_KEY) === "grid" ? "grid" : "ledger");
  const setView = (v: View) => { setViewState(v); localStorage.setItem(VIEW_KEY, v); };
  const isHousehold = me.workspace.kind === "household";
  const decks = useDecks(game);
  const [copies, setCopies] = useState<Copy[]>([]);
  const [summary, setSummary] = useState<Summary[]>([]);
  const [owner, setOwner] = useState("");
  const [deck, setDeck] = useState("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<Copy | null>(null);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    api<Copy[]>("/copies", { query: { game, owner_id: owner, deck_id: deck === "binder" ? "" : deck, unassigned: deck === "binder", q, sort } })
      .then((result) => { if (active) setCopies(result); });
    return () => { active = false; };
  }, [game, owner, deck, q, sort, revision]);
  useEffect(() => {
    let active = true;
    api<Summary[]>("/collection/summary", { query: { game } })
      .then((result) => { if (active) setSummary(result); });
    return () => { active = false; };
  }, [game, revision]);
  const total = useMemo(() => copies.reduce((n, c) => n + c.qty, 0), [copies]);

  const all = useMemo(() => summary.reduce((t, s) => ({ cards: t.cards + s.cards, value: t.value + s.value }), { cards: 0, value: 0 }), [summary]);

  return <>
    {summary.length > 0 && <div className="summary">
      {summary.map((s) => <div key={s.owner_id ?? "none"} className="s">
        <Avatar id={s.owner_id} name={s.owner_name} large />
        <div><div className="label">{s.owner_name}</div>
          <div className="big">{s.cards} <small>cards</small></div>
          <div className="detail">{s.unique} different · {money(s.value)}</div></div>
      </div>)}
      {isHousehold && summary.length > 1 && <div className="s total"><div>
        <div className="label">Together</div>
        <div className="big">{money(all.value)}</div>
        <div className="detail">{all.cards} cards</div></div></div>}
    </div>}
    <div className="toolbar">
      <label className="search"><Icon name="search" /><input placeholder="Search the collection" aria-label="Search the collection" value={q} onChange={(e) => setQ(e.target.value)} /></label>
      {isHousehold && <Select label="Owner" hideLabel value={owner} onChange={setOwner}
        options={[{ id: "", label: "All owners" }, ...people.map((p) => ({ id: p.id, label: p.display_name })), { id: "none", label: "Unassigned" }]} />}
      <Select label="Location" hideLabel value={deck} onChange={setDeck}
        options={[{ id: "", label: "Anywhere" }, { id: "binder", label: "Binder only" }, ...decks.map((d) => ({ id: d.id, label: d.name }))]} />
      <Select label="Sort collection" hideLabel value={sort} onChange={(v) => onSort(v as keyof typeof COLLECTION_SORT)}
        options={Object.entries(COLLECTION_SORT).map(([id, label]) => ({ id, label }))} />
      <span className="count num">{total} cards</span>
      <PillGroup label="Collection view" value={view} onChange={setView}
        options={[{ id: "ledger", label: "Ledger" }, { id: "grid", label: "Grid" }]} />
    </div>
    {copies.length === 0 && <div className="empty">No cards here yet. Add some from <Link to="/cards">Cards</Link>.</div>}
    {view === "ledger" ? <div className="ledger">
      {copies.map((c) => <button key={c.id} type="button" className="entry" onClick={() => setOpen(c)}>
        <span className="thumb"><CardImg card={c.card} /></span>
        <span className="entry-main"><strong>{c.card.name}</strong>
          <small>{c.card.set_name}{c.card.variant && c.card.variant !== "base" ? ` · ${c.card.variant}` : ""} · {c.deck_name ?? "Binder"}</small></span>
        <span className="entry-tags"><Domains domains={c.card.domains} />
          {isHousehold && <OwnerChip id={c.owner_id} name={c.owner_name} />}
          <span className={`tag ${c.finish !== "normal" ? "warm" : ""}`}>{c.finish === "normal" ? "Standard" : c.finish}</span></span>
        <span className="entry-qty num">×{c.qty}</span>
        <span className="price num" title="Market price per copy">{money(copyPrice(c))}</span>
      </button>)}
    </div> : <div className="grid">
      {copies.map((c) => <CardTile key={c.id} card={c.card} onOpen={() => setOpen(c)}
        corner={c.qty > 1 && <span className="chip">×{c.qty}</span>}>
        <div className="name">{c.card.name}</div>
        <div className="sub"><Domains domains={c.card.domains} />
          {c.finish !== "normal" && <span className="tag warm">{c.finish}</span>}
          <OwnerChip id={c.owner_id} name={c.owner_name} />
          {c.deck_name && <span className="tag">{c.deck_name}</span>}
          <span className="price" title="Market price per copy">{money(copyPrice(c))}</span>
        </div>
      </CardTile>)}
    </div>}
    {open && <MoveCopy copy={open} onClose={() => setOpen(null)} onDone={() => {
      setOpen(null);
      setRevision((current) => current + 1);
    }} />}
  </>;
}
