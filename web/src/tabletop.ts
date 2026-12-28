import { useCallback, useEffect, useRef, useState } from "react";
import { token } from "./api";
import type { Card, DeckFormat, Game } from "./types";

export type TableMode = "any" | "owned" | "theory";
export type RulesMode = "freeform" | "guided";
export type TableBattlefieldChoice = { id: string; name: string; img_url: string | null };
export type TableToken = {
  id: string;
  name: string;
  img_url: string | null;
  type: string;
  might: number | null;
  text: string;
  domains: string[];
};
export type TableDeck = {
  name: string;
  badge: "owned" | "theory";
  collection_verified: boolean;
  eligible: boolean;
  battlefields?: TableBattlefieldChoice[];
};
export type TableCardInfo = Pick<Card, "id" | "name" | "img_url" | "orientation"> & Partial<Pick<
  Card,
  "type" | "supertype" | "domains" | "energy" | "might" | "power" | "text" | "set_code" | "extra"
>>;
export type TableCard = {
  instance_id: string;
  card: TableCardInfo;
  tapped: boolean;
  counters: Record<string, number>;
  revealed: boolean;
  face_down?: boolean;
  is_token?: boolean;
  row?: "front" | "back";
  owner_seat?: number;
  controller_seat?: number;
};
export type TableZone = { count: number; cards?: TableCard[] };
export type RunePoolState = { energy: number; power: Record<string, number> };
export type TableBattlefield = {
  id: string;
  name: string;
  card: TableCardInfo | null;
  owner_seat: number | null;
  controller_seat: number | null;
  contested: boolean;
  cards: TableCard[];
};
export type TableTurn = {
  active_seat: number;
  number: number;
  phase: string;
  priority_seat: number;
  showdown: boolean;
  focus_seat?: number | null;
  showdown_battlefield_id?: string | null;
  showdown_passed?: number[];
  started?: boolean;
  channeled?: number;
  drawn?: number;
  expected_channels?: number;
  expected_draws?: number;
};
export type TableStackItem = {
  id: string;
  controller_seat: number;
  owner_seat: number;
  source_zone: string | null;
  card: TableCard | null;
  label: string;
  target_ref: string | null;
  countered: boolean;
  passed_seats: number[];
};
export type TableSeat = {
  seat: number;
  display_name: string;
  deck: TableDeck | null;
  deck_id?: string | null;
  battlefield_id?: string | null;
  playmat?: string | null;
  sleeve?: string | null;
  life?: number;
  counters?: Record<string, number>;
  rune_pool?: RunePoolState;
  mulligan_done?: boolean;
  zones?: Record<string, TableZone>;
};
export type TableState = {
  id: string;
  version: number;
  name: string;
  game: Game;
  format: DeckFormat;
  mode: TableMode;
  rules_mode?: RulesMode;
  capacity: number;
  status: "lobby" | "started";
  your_seat: number;
  is_spectator?: boolean;
  spectators?: { display_name: string }[];
  host_seat: number;
  playmat?: string | null;
  turn?: TableTurn;
  stack?: TableStackItem[];
  battlefields?: TableBattlefield[];
  can_undo?: boolean;
  can_redo?: boolean;
  undo_label?: string;
  redo_label?: string;
  last_undo?: string;
  seats: TableSeat[];
  invite_code?: string;
};
export type TableAction =
  | { type: "draw"; count: number; effect?: boolean }
  | { type: "mulligan"; count?: number; card_ids?: string[] }
  | { type: "move"; from_zone: string; to_zone: string; card_id?: string; position: "top" | "bottom"; row?: "front" | "back"; face_down?: boolean; effect?: boolean }
  | { type: "flip"; zone: string; card_id: string; face_down: boolean }
  | { type: "tap"; zone: string; card_id: string; tapped: boolean }
  | { type: "counter"; name: string; value: number; zone?: string; card_id?: string }
  | { type: "life"; value: number }
  | { type: "shuffle"; zone: string }
  | { type: "reveal"; zone: string; card_id: string; revealed: boolean }
  | { type: "set_playmat"; playmat: string | null; scope: "seat" | "table" }
  | { type: "set_sleeve"; sleeve: string | null }
  | { type: "pass_turn" }
  | { type: "set_phase"; phase: string }
  | { type: "set_showdown"; active: boolean; battlefield_id?: string | null }
  | { type: "pass_focus" }
  | { type: "claim_battlefield"; battlefield_id: string; controller_seat?: number | null; contested?: boolean }
  | { type: "rune_pool"; energy?: number; domain?: string; value?: number }
  | { type: "push_stack"; from_zone?: string; card_id?: string; label?: string; target_ref?: string }
  | { type: "pass_priority" }
  | { type: "counter_stack"; stack_id: string; countered: boolean }
  | { type: "resolve_stack"; stack_id?: string; to_zone?: string }
  | { type: "undo" }
  | { type: "redo" }
  | { type: "set_rules_mode"; rules_mode: RulesMode }
  | { type: "spawn_token"; to_zone: string; card_id?: string; name?: string; might?: number; text?: string; count?: number }
  | { type: "remove_token"; zone: string; card_id: string }
  | { type: "auto_pay_runes"; energy: number; power: number; domains?: string[]; label?: string }
  | { type: "auto_start_turn" }
  | { type: "conquer_battlefield"; battlefield_id: string; score?: boolean };

export type PlaymatOption = {
  id: string;
  name: string;
  game: "both" | Game;
  subtitle: string;
  img: string | null;
};

export type SleeveOption = {
  id: string;
  name: string;
  swatch: string;
};

export const SLEEVES: SleeveOption[] = [
  { id: "obsidian", name: "Obsidian", swatch: "#26201c" },
  { id: "crimson", name: "Crimson", swatch: "#8a2727" },
  { id: "cobalt", name: "Cobalt", swatch: "#214e8a" },
  { id: "emerald", name: "Emerald", swatch: "#1f6a47" },
  { id: "amethyst", name: "Amethyst", swatch: "#5d3587" },
  { id: "gold", name: "Gilded", swatch: "#9a7424" },
  { id: "parchment", name: "Parchment", swatch: "#8a785c" },
];

export const PLAYMATS: PlaymatOption[] = [
  { id: "felt", name: "Classic Felt", game: "both", subtitle: "Deckbound dark felt", img: null },
  { id: "god-willow", name: "God-Willow Seedling", game: "riftbound", subtitle: "Ionia · 2048 × 1024", img: "/playmats/mat-god-willow.jpg" },
  { id: "ahri", name: "Ahri · the First Lands", game: "riftbound", subtitle: "Ionia · 2048 × 1024", img: "/playmats/mat-ahri.jpg" },
  { id: "navori", name: "Navori · Pit Professional", game: "riftbound", subtitle: "Navori · 2048 × 1024", img: "/playmats/mat-navori.jpg" },
  { id: "simic", name: "Simic Skyline", game: "magic", subtitle: "Ravnica · 2560 × 1440", img: "/playmats/mat-simic.jpg" },
  { id: "selesnya", name: "Selesnya Sanctuary", game: "magic", subtitle: "Ravnica · 2560 × 1440", img: "/playmats/mat-selesnya.jpg" },
];

export const DEFAULT_PLAYMAT: Record<Game, string> = {
  riftbound: "god-willow",
  magic: "simic",
};

export function playmatOption(id: string | null | undefined, game: Game): PlaymatOption {
  const found = PLAYMATS.find((p) => p.id === id);
  if (found) return found;
  return PLAYMATS.find((p) => p.id === DEFAULT_PLAYMAT[game]) ?? PLAYMATS[0];
}

export const MAGIC_PHASES = [
  { id: "beginning", label: "Beginning" },
  { id: "main1", label: "Main 1" },
  { id: "combat", label: "Combat" },
  { id: "main2", label: "Main 2" },
  { id: "end", label: "End" },
];

export const RIFTBOUND_PHASES = [
  { id: "awaken", label: "Awaken" },
  { id: "beginning", label: "Beginning" },
  { id: "channel", label: "Channel" },
  { id: "draw", label: "Draw" },
  { id: "main", label: "Main" },
  { id: "end", label: "End" },
];

export const GAME_LABEL: Record<Game, string> = { riftbound: "Riftbound", magic: "Magic" };
export const FORMATS: Record<Game, DeckFormat[]> = { riftbound: ["standard"], magic: ["commander", "constructed"] };
export const FORMAT_LABEL: Record<DeckFormat, string> = {
  standard: "Standard", commander: "Commander", constructed: "60-card constructed",
};
export const MODE_LABEL: Record<TableMode, string> = { any: "Any", owned: "Owned only", theory: "Theory only" };
export const RULES_MODE_LABEL: Record<RulesMode, string> = {
  freeform: "Freeform (Sandbox)",
  guided: "Guided (Strict)",
};
const ZONE_LABELS: Record<string, string> = {
  library: "Library", deck: "Main deck", hand: "Hand", battlefield: "Battlefield", board: "Base",
  graveyard: "Graveyard", exile: "Exile", command_zone: "Command zone", runes: "Runes", rune_deck: "Rune deck",
  battlefields: "Battlefields", sideboard: "Sideboard", trash: "Trash", banishment: "Banishment",
  champion: "Chosen Champion", legend: "Legend",
};
export const zoneLabel = (zone: string, battlefields?: TableBattlefield[]) => {
  if (zone.startsWith("bf:")) {
    const id = zone.slice(3);
    return battlefields?.find((b) => b.id === id)?.name ?? `Battlefield ${id}`;
  }
  return ZONE_LABELS[zone] ?? zone.replace(/_/g, " ");
};
export const mainPile = (game: Game) => game === "magic" ? "library" : "deck";
export const isPile = (zone: string) => zone === "library" || zone === "deck" || zone === "rune_deck";

export function inviteCode(text: string) {
  const value = text.trim();
  try {
    return new URL(value, window.location.origin).searchParams.get("invite")?.trim() || value;
  } catch {
    return value;
  }
}

export type LogEntry = { version: number; detail: string };
type Connection = "connecting" | "live" | "offline" | "closed";
type TableMessage = { type: "state"; table: TableState } | { type: "error"; status: number; detail: string } | { type: "closed" };
const countersText = (counters: Record<string, number> = {}) =>
  Object.entries(counters).map(([name, amount]) => `${name} ${amount}`).join(", ") || "none";

// Only describe what changed in this viewer's projection, not the server's private actions.
function describeUpdate(before: TableState, after: TableState) {
  if (after.version > before.version + 1) return "Synced to the latest state; some updates were missed.";
  if (before.status !== after.status) return "The host started the match.";
  if (after.last_undo && after.last_undo !== before.last_undo) return after.last_undo;
  const changes: string[] = [];
  if (before.turn && after.turn) {
    if (after.turn.active_seat !== before.turn.active_seat) {
      const active = after.seats.find((s) => s.seat === after.turn!.active_seat);
      const who = active?.seat === after.your_seat ? "Your" : `${active?.display_name ?? "Seat"}'s`;
      changes.push(`${who} turn (Turn ${after.turn.number}).`);
    } else if (after.turn.phase !== before.turn.phase) {
      changes.push(`Phase → ${after.turn.phase}.`);
    }
    if (after.turn.showdown !== before.turn.showdown) {
      changes.push(after.turn.showdown ? "Showdown opened." : "Showdown closed.");
    }
  }
  const beforeStack = before.stack?.length ?? 0;
  const afterStack = after.stack?.length ?? 0;
  if (afterStack > beforeStack) {
    const top = after.stack?.[afterStack - 1];
    changes.push(`${after.game === "magic" ? "Stack" : "Chain"}: ${top?.label ?? "item added"}.`);
  } else if (afterStack < beforeStack) {
    changes.push(`${after.game === "magic" ? "Stack" : "Chain"} resolved.`);
  }
  for (const bf of after.battlefields ?? []) {
    const prev = before.battlefields?.find((b) => b.id === bf.id);
    if (!prev) continue;
    if (bf.controller_seat !== prev.controller_seat) {
      const ctrl = after.seats.find((s) => s.seat === bf.controller_seat);
      changes.push(`${bf.name}: ${ctrl ? `${ctrl.display_name} controls` : "unclaimed"}.`);
    }
    if (bf.cards.length !== prev.cards.length) {
      changes.push(`${bf.name}: ${prev.cards.length} → ${bf.cards.length} units.`);
    }
  }
  for (const seat of after.seats) {
    const previous = before.seats.find((s) => s.seat === seat.seat);
    const name = seat.seat === after.your_seat ? "You" : seat.display_name;
    if (!previous || previous.display_name !== seat.display_name) {
      changes.push(`${name} took seat ${seat.seat}.`);
      continue;
    }
    if (seat.life !== previous.life) changes.push(`${name} · ${after.game === "riftbound" ? "points" : "life"}: ${previous.life} → ${seat.life}`);
    if (countersText(seat.counters) !== countersText(previous.counters)) {
      changes.push(`${name} · counters: ${countersText(seat.counters)}`);
    }
    for (const [zone, pile] of Object.entries(seat.zones ?? {})) {
      const prior = previous.zones?.[zone];
      if (!prior) continue;
      if (pile.count !== prior.count) changes.push(`${name} · ${zoneLabel(zone)}: ${prior.count} → ${pile.count}`);
      for (const card of pile.cards ?? []) {
        const old = prior.cards?.find((c) => c.instance_id === card.instance_id);
        if (card.revealed && !old?.revealed) changes.push(`${name} revealed ${card.card.name}.`);
        if (old && card.tapped !== old.tapped) {
          changes.push(`${name} ${card.tapped ? (after.game === "riftbound" ? "exhausted" : "tapped") : (after.game === "riftbound" ? "readied" : "untapped")} ${card.card.name}.`);
        }
        if (old && countersText(card.counters) !== countersText(old.counters)) {
          changes.push(`${card.card.name} · counters: ${countersText(card.counters)}`);
        }
      }
    }
  }
  return changes.join(" · ") || "Table updated.";
}

export function useTableSocket(id: string) {
  const [table, setTable] = useState<TableState | null>(null);
  const [connection, setConnection] = useState<Connection>("connecting");
  const [error, setError] = useState("");
  const [log, setLog] = useState<LogEntry[]>([]);
  const socket = useRef<WebSocket | null>(null);
  const ready = useRef(false);

  useEffect(() => {
    let stopped = false;
    let last: TableState | null = null;
    let retry = 500;
    let timer: number;
    let authTimer: number;

    const connect = () => {
      const session = token.get();
      if (!session) {
        setError("Sign in again to open this table.");
        setConnection("closed");
        return;
      }
      const protocol = location.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(`${protocol}//${location.host}/ws/tables/${encodeURIComponent(id)}`);
      socket.current = ws;
      authTimer = window.setTimeout(() => ws.close(), 12000);
      ws.onopen = () => ws.send(JSON.stringify({ type: "auth", token: session }));
      ws.onmessage = (event) => {
        if (stopped) return;
        const msg = JSON.parse(event.data) as TableMessage;
        if (msg.type === "closed") {
          stopped = true;
          setConnection("closed");
          setTable(null);
          setLog([]);
          setError("This table was closed by the host.");
          ws.close();
          return;
        }
        if (msg.type === "error") {
          setError(msg.detail);
          return;
        }
        if (msg.type !== "state" || msg.table.id !== id) return;
        window.clearTimeout(authTimer);
        if (!ready.current) setError("");
        ready.current = true;
        setConnection("live");
        retry = 500;
        if (last && msg.table.version < last.version) return;
        if (!last || msg.table.version > last.version) {
          const detail = last ? describeUpdate(last, msg.table) : "Connected to the table.";
          const entry = { version: msg.table.version, detail };
          setLog((entries) => [entry, ...entries].slice(0, 40));
        }
        last = msg.table;
        setTable(msg.table);
      };
      ws.onclose = (event) => {
        if (stopped) return;
        window.clearTimeout(authTimer);
        ready.current = false;
        if (event.code === 4401 || event.code === 4404) {
          setConnection("closed");
          setTable(null);
          setLog([]);
          setError(event.code === 4401 ? "Your session expired. Sign in again to open the table."
            : "Table not found. Join from Decks with an invite code or link first.");
          return;
        }
        setConnection("offline");
        timer = window.setTimeout(connect, retry);
        retry = Math.min(retry * 2, 8000);
      };
    };
    connect();
    return () => {
      stopped = true;
      ready.current = false;
      window.clearTimeout(timer);
      window.clearTimeout(authTimer);
      socket.current?.close();
      socket.current = null;
    };
  }, [id]);

  const send = useCallback((action: TableAction | { type: "refresh" }) => {
    if (!ready.current || socket.current?.readyState !== WebSocket.OPEN) return false;
    if (action.type !== "refresh") setError("");
    socket.current.send(JSON.stringify(action));
    return true;
  }, []);

  return { table, connection, error, log, send };
}
