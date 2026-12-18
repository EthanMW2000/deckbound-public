import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useApp } from "../App";
import type { RulesMode, TableMode, TableState } from "../tabletop";
import { FORMAT_LABEL, FORMATS, GAME_LABEL, MODE_LABEL, RULES_MODE_LABEL, inviteCode, playmatOption } from "../tabletop";
import type { DeckFormat, DeckSummary, Game } from "../types";
import { Field, Icon, Modal, Select } from "../ui";
import { PlaymatPicker } from "./PlaymatPicker";
import "../tabletop.css";

export function TableDeckBadge({ badge, verified }: { badge: "theory" | "owned"; verified: boolean }) {
  if (badge === "theory") return <span className="chip">Theory</span>;
  return <span className={`chip ${verified ? "good" : "bad"}`}>{verified ? "Owned · verified" : "Owned · unverified"}</span>;
}

function CreateTable({ onClose }: { onClose: () => void }) {
  const { me } = useApp();
  const enabledGames: Game[] = me.capabilities.games?.length ? me.capabilities.games : ["riftbound", "magic"];
  const nav = useNavigate();
  const [name, setName] = useState("");
  const [game, setGame] = useState<Game>(enabledGames[0]);
  const [format, setFormat] = useState<DeckFormat>(FORMATS[enabledGames[0]][0]);
  const [mode, setMode] = useState<TableMode>("any");
  const [rulesMode, setRulesMode] = useState<RulesMode>("guided");
  const [capacity, setCapacity] = useState(2);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setError("");
    try {
      const table = await api<TableState>("/tables", {
        method: "POST",
        body: { name: name.trim(), game, format, mode, rules_mode: rulesMode, capacity },
      });
      nav(`/table/${table.id}`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  return <Modal onClose={onClose} label="Create a table">
    <form className="table-form" onSubmit={create}>
      <h2>Create a table</h2>
      <p className="muted">Choose a game and deck mode. Share an invite after you create the table.</p>
      <Field label="Table name"><input required maxLength={80} value={name} onChange={(e) => setName(e.target.value)} /></Field>
      <div className="table-form-fields">
        <Select label="Game" value={game} onChange={(v) => {
          const next = v as Game;
          setGame(next);
          setFormat(FORMATS[next][0]);
        }} options={enabledGames.map((id) => ({ id, label: GAME_LABEL[id] }))} />
        <Select label="Format" value={format} onChange={(v) => setFormat(v as DeckFormat)}
          options={FORMATS[game].map((id) => ({ id, label: FORMAT_LABEL[id] }))} />
        <Select label="Seats" value={String(capacity)} onChange={(v) => setCapacity(Number(v))}
          options={[
            { id: "1", label: "1 (Solo / Goldfish)" },
            { id: "2", label: "2" },
            { id: "3", label: "3" },
            { id: "4", label: "4" },
          ]} />
        <Select label="Deck mode" value={mode} onChange={(v) => setMode(v as TableMode)}
          options={Object.entries(MODE_LABEL).map(([id, label]) => ({ id, label }))} />
        <Select label="Play mode" value={rulesMode} onChange={(v) => setRulesMode(v as RulesMode)}
          options={Object.entries(RULES_MODE_LABEL).map(([id, label]) => ({ id, label }))} />
      </div>
      {error && <div className="error" role="alert">{error}</div>}
      <button className="primary" disabled={busy || !name.trim()}>Create table</button>
    </form>
  </Modal>;
}

const PAGE_SIZE = 50;

export function TabletopLobby() {
  const nav = useNavigate();
  const [params] = useSearchParams();
  const invite = params.get("invite") ?? "";
  const [code, setCode] = useState(invite);
  const [create, setCreate] = useState(false);
  const [tables, setTables] = useState<TableState[]>([]);
  const [offset, setOffset] = useState(0);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [joinError, setJoinError] = useState("");
  const [joining, setJoining] = useState(false);

  useEffect(() => setCode(invite), [invite]);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setListError("");
    api<TableState[]>("/tables", { query: { limit: PAGE_SIZE, offset } }).then((data) => {
      if (!active) return;
      setTables(data);
      setMore(data.length === PAGE_SIZE);
    }).catch((err: Error) => { if (active) setListError(err.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [offset]);

  const join = async (e: React.FormEvent) => {
    e.preventDefault();
    const value = inviteCode(code);
    if (!value) return;
    setJoining(true);
    setJoinError("");
    try {
      const table = await api<TableState>("/tables/join", { method: "POST", body: { invite_code: value } });
      nav(`/table/${table.id}`);
    } catch (err) {
      setJoinError((err as Error).message);
      setJoining(false);
    }
  };

  const spectate = async () => {
    const value = inviteCode(code);
    if (!value) return;
    setJoining(true);
    setJoinError("");
    try {
      const table = await api<TableState>("/tables/spectate", { method: "POST", body: { invite_code: value } });
      nav(`/table/${table.id}`);
    } catch (err) {
      setJoinError((err as Error).message);
      setJoining(false);
    }
  };

  return <section className="table-lobby" aria-labelledby="table-lobby-title">
    <div className="table-lobby-head">
      <div><span className="table-eyebrow">Play together</span><h2 id="table-lobby-title">Tabletop lobby</h2>
        <p className="muted">Host or join an invite-only Magic or Riftbound table. Play by hand, without a rules engine.</p></div>
      <button className="primary" onClick={() => setCreate(true)}><Icon name="plus" /> New table</button>
    </div>
    <form className="table-join" onSubmit={join}>
      <Field label="Invite code or link">
        <input placeholder="Paste an invite code or link" autoComplete="off" autoCapitalize="none" autoCorrect="off" spellCheck={false} value={code} onChange={(e) => setCode(e.target.value)} />
      </Field>
      <button disabled={joining || !code.trim()}>{joining ? "Joining…" : "Join table"}</button>
      <button type="button" disabled={joining || !code.trim()} onClick={spectate}>Spectate</button>
    </form>
    {joinError && <div className="error" role="alert">{joinError}</div>}
    <h3>My tables</h3>
    {listError ? <div className="error" role="alert">{listError}</div> : loading ? <p className="muted">Loading tables…</p>
      : tables.length === 0 ? <p className="muted">No tables on this page. Create one or join with an invite.</p>
      : <div className="table-list">{tables.map((table) => <Link key={table.id} className="table-list-row" to={`/table/${table.id}`}>
        <div><strong>{table.name}</strong><small>{GAME_LABEL[table.game]} · {FORMAT_LABEL[table.format]} · {MODE_LABEL[table.mode]} · {RULES_MODE_LABEL[table.rules_mode ?? "freeform"]}</small></div>
        <span className="chip">{table.seats.length}/{table.capacity} seats</span>
        <span className={`chip ${table.status === "started" ? "good" : "gold"}`}>{table.status === "started" ? "In play" : "Lobby"}</span>
      </Link>)}</div>}
    {(offset > 0 || more) && <div className="row table-pagination">
      <button disabled={loading || offset === 0} onClick={() => setOffset(offset - PAGE_SIZE)}>Previous</button>
      <button disabled={loading || !more} onClick={() => setOffset(offset + PAGE_SIZE)}>Next</button>
    </div>}
    {create && <CreateTable onClose={() => setCreate(false)} />}
  </section>;
}

export function TableWaitingRoom({ table, live, refresh }: { table: TableState; live: boolean; refresh: () => void }) {
  const [decks, setDecks] = useState<DeckSummary[]>([]);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [deckError, setDeckError] = useState("");
  const [copied, setCopied] = useState(false);
  const [playmatOpen, setPlaymatOpen] = useState(false);
  const [dimArtwork, setDimArtwork] = useState<boolean>(() => {
    try { return localStorage.getItem("deckbound.playmat.dim") === "1"; } catch { return false; }
  });
  const mine = table.seats.find((seat) => seat.seat === table.your_seat);
  const currentMat = playmatOption(mine?.playmat ?? table.playmat, table.game);
  const isHost = table.host_seat === table.your_seat;
  const minPlayers = table.capacity === 1 ? 1 : 2;
  const canStart = table.seats.length >= minPlayers && table.seats.every((seat) => seat.deck?.eligible);
  const deckBattlefields = mine?.deck?.battlefields ?? [];
  const link = table.invite_code ? `${location.origin}/decks?${new URLSearchParams({ invite: table.invite_code })}` : "";

  const loadDecks = useCallback(async () => {
    try {
      setDecks(await api<DeckSummary[]>("/decks", { query: { game: table.game } }));
      setDeckError("");
    } catch (err) {
      setDeckError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }, [table.game]);

  useEffect(() => {
    void loadDecks();
    const update = () => { if (document.visibilityState === "visible") void loadDecks(); };
    window.addEventListener("focus", update);
    const timer = window.setInterval(update, 15000);
    return () => {
      window.removeEventListener("focus", update);
      window.clearInterval(timer);
    };
  }, [loadDecks]);

  const change = async (
    suffix: "seat" | "start",
    body?: { seat: number } | { deck_id: string | null } | { battlefield_id: string | null },
  ) => {
    setBusy(true);
    setError("");
    try {
      await api(`/tables/${table.id}/${suffix}`, { method: suffix === "seat" ? "PUT" : "POST", body });
    } catch (err) {
      setError((err as Error).message);
      refresh();
      void loadDecks();
    } finally {
      setBusy(false);
    }
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
    } catch {
      setError("Could not copy automatically. Select and copy the invite link below.");
    }
  };
  const matches = decks.filter((d) => d.format === table.format);
  const label = (d: DeckSummary) => d.status === "idea" ? "Theory" : d.collection_verified ? "Owned, verified" : "Owned, unverified";
  const allowed = (d: DeckSummary) => table.mode === "any" || (table.mode === "owned" ? d.collection_verified : d.status === "idea");

  return <div className="table-waiting">
    <section className="table-panel">
      <h2>Seats</h2>
      <ol className="table-seats">
        {Array.from({ length: table.capacity }, (_, i) => i + 1).map((number) => {
          const seat = table.seats.find((s) => s.seat === number);
          return <li key={number}>
            <span className="table-seat-number">{number}</span>
            <div><strong>{seat?.display_name ?? "Open seat"}</strong>
              {seat && <small>{number === table.host_seat ? "Host" : "Player"}{number === table.your_seat && " · You"}</small>}
            </div>
            <div className="table-seat-deck">{seat?.deck ? <>
              <span>{seat.deck.name}</span>
              <TableDeckBadge badge={seat.deck.badge} verified={seat.deck.collection_verified} />
              {!seat.deck.eligible && <span className="chip bad">Not eligible</span>}
            </> : seat ? <span className="muted">No deck selected</span> : <button disabled={busy || !live} onClick={() => void change("seat", { seat: number })}>Move here</button>}</div>
          </li>;
        })}
      </ol>
    </section>
    <section className="table-panel table-setup">
      <h2>Get ready</h2>
      <Select label="Your deck" disabled={busy || loading || !live} value={mine?.deck_id ?? ""}
        onChange={(v) => void change("seat", { deck_id: v || null })} options={[
          { id: "", label: "Select a deck" },
          ...(mine?.deck_id && !matches.some((d) => d.id === mine.deck_id) ? [{ id: mine.deck_id, label: "Selected deck is unavailable", disabled: true }] : []),
          ...matches.map((d) => ({ id: d.id, label: `${d.name} — ${label(d)}`, disabled: !allowed(d) })),
        ]} />
      {table.game === "riftbound" && deckBattlefields.length > 0 && <Select
        label="Starting battlefield"
        disabled={busy || !live}
        value={mine?.battlefield_id ?? deckBattlefields[0].id}
        onChange={(v) => void change("seat", { battlefield_id: v || null })}
        options={deckBattlefields.map((bf) => ({ id: bf.id, label: bf.name }))}
      />}
      {deckError ? <div role="alert" className="error">{deckError}</div> : !loading && matches.length === 0 && <p className="muted">No {FORMAT_LABEL[table.format]} decks in your workspace.</p>}
      <button className="ghost" disabled={busy || !live} onClick={() => { refresh(); void loadDecks(); }}>Refresh deck badges</button>
      <div className="row">
        <button type="button" disabled={busy || !live} onClick={() => setPlaymatOpen(true)}>
          Playmat: {currentMat.name}
        </button>
        <span className="chip">{RULES_MODE_LABEL[table.rules_mode ?? "freeform"]}</span>
      </div>
      {isHost ? <>
        <button className="primary" disabled={!canStart || busy || !live} onClick={() => void change("start")}>
          {table.capacity === 1 ? "Start solo playtest" : "Start match"}
        </button>
        {!canStart && <small className="muted">
          {table.capacity === 1 ? "Pick an eligible deck to start solo playtesting." : "Start with at least two players and an eligible deck in every occupied seat."}
        </small>}
      </> : <p className="muted">The host starts the match after everyone picks an eligible deck.</p>}
      {error && <div role="alert" className="error">{error}</div>}
      {link && <div className="table-invite">
        <Field label="Invite link"><input type="text" readOnly value={link} onFocus={(e) => e.target.select()} /></Field>
        <button onClick={() => void copy()}>{copied ? "Link copied!" : "Copy invite link"}</button>
        <small className="muted">Invite code: <code>{table.invite_code}</code></small>
      </div>}
    </section>
    {playmatOpen && <PlaymatPicker
      game={table.game}
      currentSeatMat={mine?.playmat}
      currentTableMat={table.playmat}
      isHost={isHost}
      dimArtwork={dimArtwork}
      onToggleDim={(d) => {
        setDimArtwork(d);
        try { localStorage.setItem("deckbound.playmat.dim", d ? "1" : "0"); } catch { /* ignore */ }
      }}
      onSelect={(pm, scope) => {
        void api(`/tables/${table.id}/playmat`, { method: "PUT", body: { playmat: pm, scope } })
          .catch((err: Error) => setError(err.message));
      }}
      onClose={() => setPlaymatOpen(false)}
    />}
  </div>;
}
