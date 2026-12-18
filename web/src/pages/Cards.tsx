import React, { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useApp } from "../App";
import type { Card, FriendHave, Game } from "../types";
import { GAME_LABEL } from "../tabletop";
import { CardDialog, CardTile, DeckSelect, Domains, DOMAINS, Icon, money, PageTabs, Pill, Select, Stepper, TYPES, useDecks } from "../ui";

export function useCardSearch(initial: { q?: string; type?: string; domain?: string; owned?: boolean } = {}, game: Game = "riftbound") {
  const [f, setF] = useState({ q: "", type: "", domain: "", set: "", owned: false, ...initial });
  const [cards, setCards] = useState<Card[]>([]);
  const [more, setMore] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const load = async (offset = 0) => {
    const r = await api<Card[]>("/cards", { query: { ...f, game, limit: 60, offset } });
    setCards((c) => (offset ? [...c, ...r] : r));
    setMore(r.length === 60);
    setLoaded(true);
  };
  useEffect(() => {
    setLoaded(false);
    const t = setTimeout(() => load(0), 200);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [f.q, f.type, f.domain, f.set, f.owned, game]);
  const replace = (card: Card) => setCards((cs) => cs.map((c) => (c.id === card.id ? card : c)));
  return { f, setF, cards: cards.filter((card) => card.game === game), more, loaded, loadMore: () => load(cards.length), reload: () => load(0), replace };
}

export function SearchBar({ f, setF, children, game = "riftbound" }: {
  f: ReturnType<typeof useCardSearch>["f"]; setF: (v: ReturnType<typeof useCardSearch>["f"]) => void; children?: React.ReactNode; game?: Game;
}) {
  return <div className="toolbar">
    <label className="search"><Icon name="search" />
      <input placeholder="Search name, text or tag" aria-label="Search cards" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} />
    </label>
    {game === "riftbound" && <>
      <Select label="Domain" hideLabel value={f.domain} onChange={(domain) => setF({ ...f, domain })}
        options={[{ id: "", label: "All domains" }, ...DOMAINS.map((t) => ({ id: t, label: t }))]} />
      <Select label="Card type" hideLabel value={f.type} onChange={(type) => setF({ ...f, type })}
        options={[{ id: "", label: "All types" }, ...TYPES.map((t) => ({ id: t, label: t }))]} />
    </>}
    <Pill selected={f.owned} onChange={(owned) => setF({ ...f, owned })}>Owned only</Pill>
    {children}
  </div>;
}

/** Spare binder copies other people on this server have, so a trade can replace a purchase. */
export function FriendsHave({ card }: { card: Card }) {
  const [have, setHave] = useState<FriendHave[]>([]);
  useEffect(() => {
    setHave([]);
    api<FriendHave[]>(`/cards/${card.id}/friends`).then(setHave).catch(() => setHave([]));
  }, [card.id]);
  if (!have.length) return null;
  return <div className="friends-have">
    <span className="k">Friends with spares</span>
    {have.map((f) => <span key={f.name} className="chip good">{f.name} has {f.qty}</span>)}
  </div>;
}

export function friendsChip(friends: FriendHave[] | undefined) {
  if (!friends?.length) return null;
  const [f, ...rest] = friends;
  return <span className="chip good" title={friends.map((x) => `${x.name} has ${x.qty}`).join(", ")}>
    {f.name} has {f.qty}{rest.length > 0 && ` +${rest.length}`}</span>;
}

export function AddCard({ card, onClose, onAdded }: { card: Card; onClose: () => void; onAdded: () => void }) {
  const decks = useDecks(card.game).filter((d) => d.status === "built" && d.owner_id);
  const [deck, setDeck] = useState("");
  const [qty, setQty] = useState(1);
  const [finish, setFinish] = useState(card.finishes[0] ?? "normal");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [owned, setOwned] = useState(card.owned);
  const add = async () => {
    setMsg("");
    setErr("");
    try {
      await api("/copies", { method: "POST", body: { card_id: card.id, unassigned: true, deck_id: deck || null, qty, finish } });
      setMsg(`Added ${qty}.`);
      setOwned((n) => n + qty);
      onAdded();
    } catch (e) { setErr((e as Error).message); }
  };
  return <CardDialog card={card} onClose={onClose}>
    <div className="owned-line">In the collection <b className="num">{owned}</b></div>
    <FriendsHave card={card} />
    <div className="actions-panel">
      <div className="fields">
        <Stepper label="Copies" min={1} max={99} value={qty} onChange={(v) => setQty(Math.min(99, Math.max(1, v || 1)))} />
        {card.finishes.length > 1 && <Select label="Finish" value={finish} onChange={setFinish}
          options={card.finishes.map((x) => ({ id: x, label: x === "normal" ? "Standard" : x[0].toUpperCase() + x.slice(1) }))} />}
        <DeckSelect value={deck} onChange={setDeck} decks={decks} />
      </div>
      <div className="btns">
        <button className="primary" onClick={add}><Icon name="plus" />Add {qty} {qty === 1 ? "copy" : "copies"}</button>
        {msg && <span className="good notice">{msg}</span>}
      </div>
      {err && <div className="error">{err}</div>}
    </div>
  </CardDialog>;
}

/** One-tap +/- from the grid: counts update immediately and settle to the server's total once taps stop. */
function useQuickAdjust(cards: Card[], replace: (card: Card) => void) {
  const [owned, setOwned] = useState<Record<string, number>>({});
  const ownedRef = useRef(owned);
  const pending = useRef<Record<string, number>>({});
  const [err, setErr] = useState("");
  const write = (next: Record<string, number>) => { ownedRef.current = next; setOwned(next); };
  useEffect(() => {
    write(Object.fromEntries(Object.entries(ownedRef.current).filter(([id]) => pending.current[id])));
  }, [cards]);
  const adjust = async (card: Card, delta: 1 | -1) => {
    const next = (ownedRef.current[card.id] ?? card.owned) + delta;
    if (next < 0) return;
    write({ ...ownedRef.current, [card.id]: next });
    pending.current[card.id] = (pending.current[card.id] ?? 0) + 1;
    setErr("");
    let updated: Card | null = null;
    try {
      updated = await api<Card>(`/cards/${encodeURIComponent(card.id)}/adjust`, { method: "POST", body: { delta } });
    } catch (e) {
      write({ ...ownedRef.current, [card.id]: (ownedRef.current[card.id] ?? card.owned) - delta });
      setErr(`${card.name}: ${(e as Error).message}`);
    }
    pending.current[card.id] -= 1;
    if (pending.current[card.id] > 0) return;
    delete pending.current[card.id];
    if (updated) replace(updated);
  };
  return { owned: (card: Card) => owned[card.id] ?? card.owned, adjust, err };
}

function QuickAdjust({ card, owned, onAdjust }: { card: Card; owned: number; onAdjust: (delta: 1 | -1) => void }) {
  const addRef = useRef<HTMLButtonElement>(null);
  return <div className={`quick-adjust ${owned > 0 ? "owned" : ""}`}>
    {owned > 0 && <>
      <button type="button" aria-label={`Remove one ${card.name}`} onClick={() => {
        if (owned === 1) addRef.current?.focus();
        onAdjust(-1);
      }}><Icon name="minus" /></button>
      <span className="n" aria-label={`${owned} owned`}>{owned}</span>
    </>}
    <button type="button" ref={addRef} aria-label={`Add one ${card.name}`} onClick={() => onAdjust(1)}><Icon name="plus" /></button>
  </div>;
}

export default function Cards() {
  const { me } = useApp();
  const enabledGames: Game[] = me.capabilities.games?.length ? me.capabilities.games : ["riftbound", "magic"];
  const gameTabs = enabledGames.map((id) => ({ id, label: GAME_LABEL[id] }));
  const [game, setGame] = useState<Game>(enabledGames[0]);
  const s = useCardSearch({}, game);
  const quick = useQuickAdjust(s.cards, s.replace);
  const [open, setOpen] = useState<Card | null>(null);
  return <>
    <div className="page-head"><div><span className="eyebrow">Catalog / {GAME_LABEL[game]}</span><h1>All cards</h1>
      <div className="sub">Browse printings. Open a card for details, or use + and − to update your collection.</div></div></div>
    <PageTabs label="Card game" tabs={gameTabs} value={game} onChange={(next) => {
      setGame(next);
      s.setF({ ...s.f, type: "", domain: "", set: "" });
    }}>
      <SearchBar f={s.f} setF={s.setF} game={game} />
      {quick.err && <div className="error" role="alert">{quick.err}</div>}
      {s.loaded && s.cards.length === 0 ? (
        <div className="empty">No cards found. Try a different search or filter.</div>
      ) : (
        <div className="grid">
          {s.cards.map((c) => <CardTile key={c.id} card={c} onOpen={() => setOpen(c)}
            actions={<QuickAdjust card={c} owned={quick.owned(c)} onAdjust={(d) => quick.adjust(c, d)} />}>
            <div className="name">{c.name}</div>
            <div className="sub"><span>{c.set_name}</span><span className="price">{money(c.price)}</span></div>
            <div className="sub"><Domains domains={c.domains} /><span className="type">{c.type}</span></div>
          </CardTile>)}
        </div>
      )}
      {s.more && <div className="more"><button onClick={s.loadMore}>Show more</button></div>}
    </PageTabs>
    {open && <AddCard card={open} onClose={() => setOpen(null)} onAdded={s.reload} />}
  </>;
}
