import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError } from "../api";
import { useApp } from "../App";
import { FORMAT_LABEL } from "../tabletop";
import type { Card, Deck, DeckLine, DeckStatus, Pick, Suggestions, Zone } from "../types";
import { ActionMenu, CardDialog, CardImg, CardTile, Domains, Icon, money, PersonSelect, pressable, Select, Stepper } from "../ui";
import { FriendsHave, friendsChip, SearchBar, useCardSearch } from "./Cards";
import DeckCoach from "./DeckCoach";

const ZONES: { zone: Zone; title: string }[] = [
  { zone: "main", title: "Main deck" }, { zone: "rune", title: "Runes" },
  { zone: "battlefield", title: "Battlefields" }, { zone: "side", title: "Sideboard" },
];
const MAGIC_ZONES: typeof ZONES = [
  { zone: "main", title: "Main deck" }, { zone: "commander", title: "Commanders" }, { zone: "side", title: "Sideboard" },
];

function zoneFor(card: Card): Zone {
  if (card.type === "Rune") return "rune";
  if (card.type === "Battlefield") return "battlefield";
  return "main";
}

function Line({ card, qty, onView, children }: { card: Card; qty?: number; onView: (c: Card) => void; children?: React.ReactNode }) {
  return <div className="line">
    <CardImg card={card} className="strip" />
    {qty != null && <span className="n">{qty}</span>}
    <span className={`gem ${card.energy == null ? "blank" : ""}`}>{card.energy ?? ""}</span>
    <span className="nm" {...pressable(() => onView(card))}><Domains domains={card.domains} compact /><span>{card.name}</span></span>
    {children}
  </div>;
}

function PickRow({ p, onView, onAdd }: { p: Pick; onView: (c: Card) => void; onAdd: (c: Card) => void }) {
  return <div className="pick">
    <Line card={p.card} onView={onView}>
      {p.have > 0 ? <span className="chip good">own {p.have}</span> : <span className="chip bad">to buy</span>}
      {p.in_deck > 0 && <span className="chip">{p.in_deck} in deck</span>}
      {p.can_add && <span className="ctl"><button className="icon" aria-label={`Add ${p.card.name}`} onClick={() => onAdd(p.card)}><Icon name="plus" /></button></span>}
    </Line>
    {p.reasons.length > 0 && <div className="why">{p.reasons.join(" · ")}</div>}
  </div>;
}

function SuggestionsPanel({ deck, onView, onAdd }: { deck: Deck; onView: (c: Card) => void; onAdd: (c: Card) => void }) {
  const [s, setS] = useState<Suggestions | null>(null);
  const [all, setAll] = useState(false);
  useEffect(() => { api<Suggestions>(`/decks/${deck.id}/suggestions`).then(setS).catch(() => setS(null)); }, [deck.id, deck.updated_at]);
  if (!s) return null;
  const st = s.stats;
  const picks = s.picks.filter((p) => p.score > 0);
  const types = Object.entries(st.types);
  return <div className="panel section">
    <h2><Icon name="bulb" />Suggestions</h2>
    <div className="statchips">
      {types.length === 0 && <span className="chip">No cards yet</span>}
      {types.map(([k, v]) => <span key={k} className="chip"><b>{v}</b> {k}</span>)}
      {st.avg_energy != null && <span className="chip gold"><b>{st.avg_energy}</b> avg energy</span>}
      <span className="chip"><b>{st.interaction}</b> interaction</span>
      <span className="chip"><b>{st.draw}</b> draw</span>
      <span className="chip"><b>{st.fast}</b> Action/Reaction</span>
    </div>
    {st.warnings.length > 0 && <ul className="problems warn" style={{ marginTop: 12 }}>{st.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
    <h3>From your collection</h3>
    {picks.length === 0 ? <p className="muted">Nothing you own links to this deck yet.</p> :
      <div className="zone-list">{(all ? picks : picks.slice(0, 8)).map((p) => <PickRow key={p.card.id} p={p} onView={onView} onAdd={onAdd} />)}</div>}
    {picks.length > 8 && <button className="link" style={{ marginTop: 8 }} onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${picks.length}`}</button>}
    {s.staples.length > 0 && <>
      <h3>Tournament staples you don't run <span className="faint">· {s.tournament_decks} decks</span></h3>
      <div className="zone-list">{s.staples.map((p) => <PickRow key={p.card.id} p={p} onView={onView} onAdd={onAdd} />)}</div>
    </>}
  </div>;
}

export default function DeckEditor() {
  const { id } = useParams();
  return <DeckEditorRoom key={id} id={id} />;
}

function DeckEditorRoom({ id }: { id?: string }) {
  const { me } = useApp();
  const isHousehold = me.workspace.kind === "household";
  const nav = useNavigate();
  const [deck, setDeck] = useState<Deck | null>(null);
  const [view, setView] = useState<Card | null>(null);
  const [write, setWrite] = useState<"save" | "coach" | null>(null);
  const writing = useRef(false);
  const saving = write !== null;
  const draftChanged = useRef(false);
  const [saveErr, setSaveErr] = useState("");
  const [loadErr, setLoadErr] = useState("");
  const [qty, setQty] = useState(1);
  const s = useCardSearch({}, deck?.game);

  useEffect(() => setQty(1), [view?.id]);

  useEffect(() => {
    let active = true;
    setDeck(null);
    setLoadErr("");
    api<Deck>(`/decks/${id}`).then((result) => {
      if (active) setDeck(result);
    }).catch((error) => {
      if (active) setLoadErr(error instanceof ApiError && error.status === 404 ? "Deck not found." : "Couldn’t load this deck.");
    });
    return () => { active = false; };
  }, [id]);

  const beginWrite = (kind: "save" | "coach") => {
    if (writing.current) return false;
    writing.current = true;
    setWrite(kind);
    return true;
  };
  const endWrite = () => {
    writing.current = false;
    setWrite(null);
  };

  const save = async (next: Partial<Deck> & { lines?: DeckLine[] }) => {
    if (!deck || !beginWrite("save")) return;
    draftChanged.current = false;
    const merged = { ...deck, ...next };
    const lines = next.lines ?? deck.cards;
    const previous = deck;
    setDeck({ ...merged, cards: lines });
    try {
      const r = await api<Deck>(`/decks/${deck.id}`, { method: "PUT", body: {
        name: merged.name.trim() || deck.name, owner_id: merged.owner_id,
        status: next.status, legend_id: merged.legend?.id ?? null,
        champion_id: merged.champion?.id ?? null, notes: merged.notes,
        cards: lines.map((l) => ({ card_id: l.card.id, zone: l.zone, qty: l.qty })),
      } });
      setDeck(r);
      setSaveErr("");
    } catch (e) {
      setDeck(previous);
      setSaveErr((e as Error).message);
    } finally {
      endWrite();
    }
  };

  const draft = (change: { name?: string; notes?: string }) => {
    if (!deck || writing.current) return;
    draftChanged.current = true;
    setDeck({ ...deck, ...change });
  };
  const saveDraft = () => { if (draftChanged.current) void save({}); };

  const bump = (lines: DeckLine[], card: Card, zone: Zone, delta: number) => {
    const i = lines.findIndex((l) => l.card.id === card.id && l.zone === zone);
    if (i >= 0) {
      const qty = lines[i].qty + delta;
      if (qty <= 0) lines.splice(i, 1); else lines[i] = { ...lines[i], qty };
    } else if (delta > 0) {
      lines.push({ card, zone, qty: delta, have: card.owned, sleeved: 0, reserved: 0 });
    }
  };

  const toSide = (card: Card) => {
    if (!deck) return;
    const lines = [...deck.cards];
    bump(lines, card, "main", -1);
    bump(lines, card, "side", 1);
    save({ lines });
  };

  const toMain = (card: Card) => {
    if (!deck) return;
    const lines = [...deck.cards];
    bump(lines, card, "side", -1);
    bump(lines, card, "main", 1);
    save({ lines });
  };

  const add = (card: Card, zone = card.game === "magic" ? "main" : zoneFor(card), delta = 1) => {
    if (!deck) return;
    if (card.game === "riftbound" && card.type === "Legend") return save({ legend: card });
    const lines = [...deck.cards];
    bump(lines, card, zone, delta);
    save({ lines });
  };
  const curve = useMemo(() => {
    const c = Array(8).fill(0) as number[];
    deck?.cards.filter((l) => l.zone === "main").forEach((l) => { c[Math.min(7, l.card.energy ?? 0)] += l.qty; });
    if (deck?.champion) c[Math.min(7, deck.champion.energy ?? 0)] += 1;
    return c;
  }, [deck]);

  if (loadErr) return <div className="empty"><p>{loadErr}</p><Link to="/decks">Back to decks</Link></div>;
  if (!deck) return <p className="muted">Loading…</p>;
  const magic = deck.game === "magic";
  const deckZones = magic ? MAGIC_ZONES.filter((z) => deck.format === "commander" || z.zone !== "commander") : ZONES;
  const showCoach = me.capabilities.ai_coach;
  const max = Math.max(1, ...curve);

  const zone = (zone: Zone, title: string) => {
    const lines = deck.cards.filter((l) => l.zone === zone);
    const n = lines.reduce((a, l) => a + l.qty, 0) + (zone === "main" && deck.champion ? 1 : 0);
    const need = (name: string) => deck.cards.filter((x) => x.card.clean_name === name).reduce((a, x) => a + x.qty, 0)
      + [deck.legend, deck.champion].filter((c) => c?.clean_name === name).length;
    return <div key={zone} className="zone">
      <h3>{title} <span className="chip num">{n}</span></h3>
      <div className="zone-list">
        {lines.length === 0 && <div className="zone-empty">Empty</div>}
        {lines.map((l) => <Line key={l.card.id} card={l.card} onView={setView}>
          {l.have < need(l.card.clean_name) ? <span className="chip bad">own {l.have}</span> : <span className="chip good">own {l.have}</span>}
          {l.sleeved > 0 && <span className="chip">in deck {l.sleeved}</span>}
          {l.have < need(l.card.clean_name) && l.reserved > 0 && <span className="chip" title="Sleeved in other Owned decks">{l.reserved} in other decks</span>}
          {l.have < need(l.card.clean_name) && friendsChip(l.friends)}
          <span className="ctl">
            <Stepper label={`${l.card.name} copies`} hideLabel min={0} value={l.qty}
              onChange={(v) => { if (!saving && !Number.isNaN(v) && v !== l.qty) add(l.card, zone, v - l.qty); }} />
            {zone === "main" && <button className="link" disabled={saving} title="Move to sideboard" onClick={() => toSide(l.card)}>side</button>}
            {zone === "side" && <button className="link" disabled={saving} title="Move to main deck" onClick={() => toMain(l.card)}>main</button>}
          </span>
        </Line>)}
      </div>
    </div>;
  };
  const mainCount = deck.cards.filter((l) => l.zone === "main").reduce((a, l) => a + l.qty, 0) + (deck.champion ? 1 : 0);

  const viewLines = view ? deck.cards.filter((l) => l.card.clean_name === view.clean_name) : [];
  const viewNeed = viewLines.reduce((n, l) => n + l.qty, 0)
    + [deck.legend, deck.champion].filter((c) => c?.clean_name === view?.clean_name).length;
  return <>
    <div className="deck-hero">
      {deck.legend && <img className="bgart" src={deck.legend.img_url} alt="" aria-hidden="true" />}
      <span className="eyebrow">Decks / {magic ? `Magic · ${FORMAT_LABEL[deck.format]}` : "Riftbound"}</span>
      <div className="hero-top">
        <input className="deck-name" aria-label="Deck name" value={deck.name} maxLength={80} readOnly={saving}
          onChange={(e) => draft({ name: e.target.value })} onBlur={saveDraft} />
        {isHousehold && <PersonSelect allowNone hideLabel label="Deck owner" disabled={saving} value={deck.owner_id ?? ""}
          onChange={(v) => save({ owner_id: v || null })} />}
        <Select label="Deck status" hideLabel disabled={saving} value={deck.status} onChange={(v) => save({ status: v as DeckStatus })}
          title="Owned decks may only use available collection copies; Theory decks can use any catalog card"
          options={[{ id: "built", label: "Owned" }, { id: "idea", label: "Theory" }]} />
        {deck.status === "built" && (
          <span className={`tag ${deck.collection_verified ? "good" : "bad"}`} title="Computed live from unreserved workspace copies">
            {deck.collection_verified ? <><Icon name="check" />Collection verified</> : "Not collection verified"}
          </span>
        )}
        {deck.status === "idea" && <span className="tag blue" title="Theory decks are honor-system lists and are not collection verified">Theory deck</span>}
        {saveErr ? <span className="save-state err">Not saved: {saveErr}</span> : <span className={`save-state ${saving ? "busy" : ""}`}>{saving ? "Saving…" : "Saved"}</span>}
        {me.capabilities.tabletop !== false && <button type="button" disabled={saving} onClick={async () => {
          try {
            const table = await api<{ id: string }>("/tables", {
              method: "POST",
              body: {
                name: `${deck.name} · Solo`,
                game: deck.game,
                format: deck.format,
                mode: "any",
                rules_mode: "guided",
                capacity: 1,
              },
            });
            await api(`/tables/${table.id}/seat`, { method: "PUT", body: { deck_id: deck.id } });
            await api(`/tables/${table.id}/start`, { method: "POST" });
            nav(`/table/${table.id}`);
          } catch (e) {
            setSaveErr((e as Error).message);
          }
        }}>Playtest solo</button>}
        <ActionMenu label="Deck actions" disabled={saving} trigger={<>Deck actions<Icon name="chevron" /></>}
          actions={[{ id: "delete", label: "Delete deck…", danger: true }]} onAction={async (action) => {
            if (action !== "delete" || !confirm(`Delete ${deck.name}? Cards sleeved in it go back to the binder.`) || !beginWrite("save")) return;
            try { await api(`/decks/${deck.id}`, { method: "DELETE" }); nav("/decks"); }
            catch (e) { setSaveErr((e as Error).message); }
            finally { endWrite(); }
          }} />
      </div>
      <div className="hero-body">
        {!magic && <div className="slots">
          {(["legend", "champion"] as const).map((k) => <div key={k} className="slot">
            <div className="label">{k === "legend" ? "Legend" : "Champion"}
              {deck[k] && <button className="link" disabled={saving} onClick={() => save({ [k]: null })}>Clear</button>}</div>
            {deck[k] ? <div className="tile" {...pressable(() => setView(deck[k]))}><div className="art"><CardImg card={deck[k]!} /></div></div>
              : <div className="placeholder">{k === "legend" ? "Search Legends below and pick one." : "Pick a champion unit below and choose “Make champion”."}</div>}
          </div>)}
        </div>}
        <div className="deck-stats">
          <div className="kpis">
            <div className="kpi"><div className="v">{mainCount}</div><div className="k">Main deck</div></div>
            <div className="kpi"><div className={`v ${deck.missing ? "bad" : "good"}`}>{deck.missing}</div><div className="k">Missing from the collection</div></div>
            <div className="kpi"><div className="v">{money(deck.value)}</div><div className="k">Value</div></div>
          </div>
          <div>
            <h3 style={{ marginTop: 0 }}>Energy curve</h3>
            <div className="curve">{curve.map((n, i) =>
              <div key={i} data-n={n} style={{ height: `${(n / max) * 100}%` }} title={`${n} at ${i === 7 ? "7+" : i}`}><b>{n}</b><span>{i === 7 ? "7+" : i}</span></div>)}</div>
          </div>
          {!magic && <div className="legality">
            {deck.problems.length === 0 ? <span className="ok"><Icon name="check" />Deck is legal</span> :
              <ul className="problems">{deck.problems.map((p, i) => <li key={i}>{p.message}</li>)}</ul>}
          </div>}
        </div>
      </div>
    </div>
    <div className={showCoach ? "editor" : ""}>
      <div>
        <div className="zones">
          {zone("main", deckZones[0].title)}
          <div className="side-zones zone">{deckZones.slice(1).map(({ zone: z, title }) => zone(z, title))}</div>
        </div>
        {!magic && <fieldset disabled={saving} style={{ display: "contents" }}>
          <SuggestionsPanel deck={deck} onView={setView} onAdd={(c) => add(c)} />
        </fieldset>}
        <div className="section">
          <div className="section-head"><h2>Notes</h2></div>
          <textarea value={deck.notes} readOnly={saving} onChange={(e) => draft({ notes: e.target.value })} onBlur={saveDraft}
            placeholder="Game plan, matchups, cards to try…" />
        </div>
        <div className="section">
          <div className="section-head"><h2>Add cards</h2></div>
          <SearchBar f={s.f} setF={s.setF} game={deck.game} />
          <div className="grid compact">
            {s.cards.map((c) => <CardTile key={c.id} card={c} onOpen={() => setView(c)}
              corner={c.owned > 0 && <span className="chip gold">own {c.owned}</span>}>
              <div className="name">{c.name}</div>
              <div className="sub"><Domains domains={c.domains} />{c.type}</div>
            </CardTile>)}
          </div>
          {s.more && <div className="more"><button onClick={s.loadMore}>Show more</button></div>}
        </div>
      </div>
      {showCoach && <aside><DeckCoach key={deck.id} deck={deck} saving={write === "save"} applying={write === "coach"}
        beginApply={() => beginWrite("coach")} onApplied={(result) => { setDeck(result); setSaveErr(""); }} endApply={endWrite} /></aside>}
    </div>
    {view && <CardDialog card={view} onClose={() => setView(null)}>
      {viewLines.length > 0 && <div className="in-deck">
        {viewLines.map((l) => <span key={`${l.card.id}-${l.zone}`} className="chip">{l.qty} in {deckZones.find((z) => z.zone === l.zone)?.title.toLowerCase()}</span>)}
        <span className={`chip ${viewLines[0].have < viewNeed ? "bad" : "good"}`}>own {viewLines[0].have}</span>
        {viewLines[0].sleeved > 0 && <span className="chip">{viewLines[0].sleeved} sleeved</span>}
      </div>}
      <FriendsHave card={view} />
      <div className="actions-panel"><div className="btns"><fieldset disabled={saving} style={{ display: "contents" }}>
        {magic ? <>
          <Stepper label="Quantity" min={1} max={500} value={qty} onChange={(v) => setQty(Math.max(1, Math.min(500, v || 1)))} />
          {deckZones.map(({ zone: z, title }) => <button key={z} onClick={() => { add(view, z, qty); setView(null); }}>Add to {title.toLowerCase()}</button>)}
        </> : view.type === "Legend" ? <button className="primary" onClick={() => { save({ legend: view }); setView(null); }}>Make Legend</button> : <>
          <button className="primary" onClick={() => { add(view); setView(null); }}><Icon name="plus" />Add to {zoneFor(view) === "main" ? "main deck" : zoneFor(view) === "rune" ? "runes" : "battlefields"}</button>
          {view.type !== "Rune" && view.type !== "Battlefield" && <button onClick={() => { add(view, "side"); setView(null); }}>Add to sideboard</button>}
          {view.supertype === "Champion" && view.type === "Unit" && <button onClick={() => { save({ champion: view }); setView(null); }}>Make champion</button>}
        </>}
      </fieldset></div></div>
    </CardDialog>}
  </>;
}
