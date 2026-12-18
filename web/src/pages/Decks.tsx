import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import { useApp } from "../App";
import type { AutoStyle, Card, Deck, DeckFormat, DeckStatus, Game } from "../types";
import { FORMAT_LABEL, FORMATS, GAME_LABEL } from "../tabletop";
import { CardBack, Domains, Icon, Modal, PageTabs, PillGroup, Select, useDecks } from "../ui";
import { DiscoverDecks } from "./DiscoverDecks";
import { SealedOpener } from "./SealedOpener";
import { TabletopLobby } from "./TableLobby";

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
  return <Modal onClose={onClose} label="Build for me">
    <div className="autobuild">
      <div><h2>Build for me</h2><div className="muted">Fills a 40-card Theory deck from cards you have, then the best cards you'd need. Cards sleeved in Owned decks stay put.</div></div>
      <Select label="Legend" value={legend} onChange={setLegend} options={[
        ...owned.map((c) => ({ id: c.id, label: c.clean_name, group: owned.length ? "You own" : undefined })),
        ...legends.filter((c) => !owned.includes(c)).map((c) => ({ id: c.id, label: c.clean_name, group: owned.length ? "All Legends" : undefined })),
      ]} />
      <div className="field"><span>Play style</span>
        <PillGroup label="Play style" className="styles" value={style} onChange={setStyle}
          options={STYLES.map((s) => ({ id: s.id, textValue: s.label, label: <><b>{s.label}</b><small>{s.hint}</small></> }))} />
      </div>
      {err && <div className="error">{err}</div>}
      <button className="primary" disabled={!legend || busy} onClick={build}><Icon name="spark" />{busy ? "Building…" : "Build deck"}</button>
    </div>
  </Modal>;
}

export default function Decks() {
  const { me } = useApp();
  const isHousehold = me.workspace.kind === "household";
  const enabledGames: Game[] = me.capabilities.games?.length ? me.capabilities.games : ["riftbound", "magic"];
  const [game, setGame] = useState<Game>(enabledGames[0]);
  const [section, setSection] = useState<"mine" | "discover" | "sealed">("mine");
  const [format, setFormat] = useState<DeckFormat>(FORMATS[enabledGames[0]][0]);
  const decks = useDecks(game);
  const nav = useNavigate();
  const [name, setName] = useState("");
  const [status, setStatus] = useState<DeckStatus>("idea");
  const [auto, setAuto] = useState(false);
  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    const d = await api<Deck>("/decks", { method: "POST", body: { name, status, game, format } });
    nav(`/decks/${d.id}`);
  };
  const games = enabledGames.map((id) => ({ id, label: GAME_LABEL[id] }));
  return <>
    <div className="page-head">
      <div><span className="eyebrow">{isHousehold ? me.workspace.name : "My workspace"} / Deck box</span>
        <h1>{isHousehold ? "Decks" : "My decks"}</h1><div className="sub">
        {decks.length} {decks.length === 1 ? "deck" : "decks"} in {isHousehold ? "the shared workspace" : "your workspace"}.
      </div></div>
      {game === "riftbound" && <div className="actions"><button type="button" onClick={() => setAuto(true)}><Icon name="spark" />Build for me</button></div>}
    </div>
    <PageTabs label="Deck game" tabs={games} value={game} onChange={(next) => { setGame(next); setFormat(FORMATS[next][0]); }}>
      <div className="decks-view-bar">
        <PillGroup
          label="Deck view"
          value={section}
          onChange={setSection}
          options={[
            { id: "mine", label: isHousehold ? "Workspace decks" : "My decks" },
            { id: "discover", label: "Discover & Precons" },
            { id: "sealed", label: "Sealed Opener" },
          ]}
        />
      </div>
      {section === "discover" ? (
        <DiscoverDecks game={game} />
      ) : section === "sealed" ? (
        <SealedOpener game={game} />
      ) : <>
      <form className="new-deck" onSubmit={create}>
        <input placeholder="New deck name" aria-label="New deck name" value={name} onChange={(e) => setName(e.target.value)} />
        {game === "magic" && <Select label="New deck format" hideLabel value={format} onChange={(v) => setFormat(v as DeckFormat)}
          options={FORMATS[game].map((id) => ({ id, label: FORMAT_LABEL[id] }))} />}
        <Select label="New deck type" hideLabel value={status} onChange={(v) => setStatus(v as DeckStatus)}
          options={[{ id: "idea", label: "Theory" }, { id: "built", label: "Owned" }]} />
        <button className="primary" disabled={!name.trim()}><Icon name="plus" />New deck</button>
        <small className="muted">Theory decks can use any catalog card; Owned decks only use available collection copies.</small>
      </form>
      {decks.length === 0 && <div className="empty">No decks yet. Name one above to start building.</div>}
      <div className="deck-grid">
        {decks.map((d) => <Link key={d.id} to={`/decks/${d.id}`} className="deck-card">
          <div className="banner">
            {d.legend ? <img src={d.legend.img_url} alt="" loading="lazy" className={d.legend.orientation === "landscape" ? "landscape" : ""} /> : <CardBack />}
            <b>{d.name}</b>
          </div>
          <div className="deck-card-body">
            <p>{d.owner_name ?? "Unassigned"} · {d.game === "magic" ? `${FORMAT_LABEL[d.format]} · ` : ""}{d.count} cards{d.missing > 0 && <> · {d.missing} missing</>}</p>
            <div className="row">
              {d.legend && <Domains domains={d.legend.domains} />}
              {d.status === "idea" ? <span className="tag blue">Theory</span> : d.collection_verified
                ? <span className="tag good"><Icon name="check" />Owned</span> : <span className="tag bad">Owned · unverified</span>}
              {d.legal === false && <span className="tag bad">Not legal yet</span>}
            </div>
          </div>
        </Link>)}
      </div>
      </>}
    </PageTabs>
    {me.capabilities.tabletop !== false && <TabletopLobby />}
    {auto && <BuildForMe onClose={() => setAuto(false)} />}
  </>;
}
