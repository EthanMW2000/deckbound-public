import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import type {
  LogEntry, TableAction, TableBattlefield, TableCard, TableCardInfo, TableSeat, TableState, TableToken,
} from "../tabletop";
import {
  MAGIC_PHASES, RIFTBOUND_PHASES, RULES_MODE_LABEL, mainPile, playmatOption, zoneLabel,
} from "../tabletop";
import { Avatar, CardBack, CardText, Domains, Icon, Modal, Select } from "../ui";
import { PlaymatPicker } from "./PlaymatPicker";

type Send = (action: TableAction | { type: "refresh" }) => boolean;

type InspectTarget = {
  card: TableCardInfo;
  entry?: TableCard;
  zone?: string;
  seat?: number;
  mine: boolean;
};

type HoverState = {
  card: TableCardInfo;
  entry?: TableCard;
  side: "left" | "right";
};

type DragPayload = {
  fromZone: string;
  cardId?: string;
  name: string;
};

function cardStatsSummary(card: TableCardInfo): string[] {
  const parts: string[] = [];
  if (card.energy != null) parts.push(`Energy ${card.energy}`);
  if (card.power != null) parts.push(`Power ${card.power}`);
  if (card.might != null) parts.push(`Might ${card.might}`);
  const extra = card.extra as Record<string, unknown> | undefined;
  if (extra) {
    if (typeof extra.mana_cost === "string" && extra.mana_cost) parts.push(extra.mana_cost);
    if (extra.power != null && extra.toughness != null) parts.push(`${extra.power}/${extra.toughness}`);
    if (extra.loyalty != null) parts.push(`Loyalty ${extra.loyalty}`);
  }
  return parts;
}

function TableCardTile({
  entry,
  zone,
  mine,
  live,
  game,
  selected,
  compact = false,
  sleeve,
  onInspect,
  onTap,
  onHoverStart,
  onHoverEnd,
  onDragStartCard,
  onDragEndCard,
}: {
  entry: TableCard;
  zone: string;
  mine: boolean;
  live: boolean;
  game: "magic" | "riftbound";
  selected: boolean;
  compact?: boolean;
  sleeve?: string | null;
  onInspect: () => void;
  onTap?: () => void;
  onHoverStart: (e: React.MouseEvent, card: TableCardInfo, entry: TableCard) => void;
  onHoverEnd: () => void;
  onDragStartCard?: (payload: DragPayload) => void;
  onDragEndCard?: () => void;
}) {
  const { card, tapped, counters, revealed, face_down } = entry;
  const hiddenFromViewer = Boolean(face_down && !mine);
  const counterList = Object.entries(counters);
  const canDrag = mine && live && !!onDragStartCard;
  const tapLabel = game === "riftbound" ? (tapped ? "Ready" : "Exhaust") : (tapped ? "Untap" : "Tap");

  return (
    <div
      className={`tt-card ${tapped ? "is-tapped" : ""} ${face_down ? "is-face-down" : ""} ${selected ? "is-selected" : ""} ${compact ? "is-compact" : ""} ${!hiddenFromViewer && card.orientation === "landscape" ? "is-wide" : ""}`}
      role="button"
      tabIndex={0}
      aria-pressed={selected}
      aria-label={`${hiddenFromViewer ? "Hidden card" : card.name}${face_down ? ", hidden face-down" : ""}${tapped ? (game === "riftbound" ? ", exhausted" : ", tapped") : ""}`}
      draggable={canDrag}
      onDragStart={(e) => {
        if (!canDrag) return;
        onHoverEnd();
        const payload: DragPayload = { fromZone: zone, cardId: entry.instance_id, name: card.name };
        e.dataTransfer.setData("application/x-deckbound-card", JSON.stringify(payload));
        e.dataTransfer.effectAllowed = "move";
        onDragStartCard?.(payload);
      }}
      onDragEnd={() => onDragEndCard?.()}
      onClick={(e) => { e.stopPropagation(); if (!hiddenFromViewer) onInspect(); }}
      onDoubleClick={(e) => {
        e.stopPropagation();
        if (mine && live && onTap) onTap();
      }}
      onKeyDown={(e) => {
        if (e.key === " " || e.key === "Enter") {
          e.preventDefault();
          if (!hiddenFromViewer) onInspect();
        } else if ((e.key === "t" || e.key === "T") && mine && live && onTap) {
          e.preventDefault();
          onTap();
        }
      }}
      onMouseEnter={(e) => { if (!hiddenFromViewer) onHoverStart(e, card, entry); }}
      onMouseLeave={onHoverEnd}
    >
      <div className="tt-card-art">
        {!hiddenFromViewer && card.img_url
          ? <img src={card.img_url} alt={card.name} loading="lazy" draggable={false} />
          : <CardBack sleeve={sleeve} />}
        {tapped && <span className="tt-card-state">{game === "riftbound" ? "EXH" : "TAP"}</span>}
        {face_down && <span className="tt-card-hidden">Hidden</span>}
        {revealed && <span className="tt-card-revealed">Shown</span>}
        {counterList.length > 0 && (
          <span className="tt-card-counters">
            {counterList.map(([k, v]) => `${k} ${v}`).join(" · ")}
          </span>
        )}
        {mine && live && onTap && !compact && (
          <button
            type="button"
            className="tt-quick-tap"
            title={`${tapLabel} (double-click or T)`}
            onClick={(e) => { e.stopPropagation(); onTap(); }}
          >
            {tapLabel}
          </button>
        )}
      </div>
      <span className="tt-card-name">{card.name}</span>
    </div>
  );
}

function PileStack({
  label,
  count,
  topCard,
  faceDown = false,
  sleeve,
  zone,
  mine,
  live,
  dragActive,
  isOver,
  onClick,
  onDragStartTop,
  onDragEndCard,
  onDragOverZone,
  onDragLeaveZone,
  onDropZone,
  onHoverStart,
  onHoverEnd,
}: {
  label: string;
  count: number;
  topCard?: TableCard;
  faceDown?: boolean;
  sleeve?: string | null;
  zone: string;
  mine: boolean;
  live: boolean;
  dragActive: boolean;
  isOver: boolean;
  onClick?: () => void;
  onDragStartTop?: (payload: DragPayload) => void;
  onDragEndCard?: () => void;
  onDragOverZone?: (e: React.DragEvent) => void;
  onDragLeaveZone?: (e: React.DragEvent) => void;
  onDropZone?: (e: React.DragEvent) => void;
  onHoverStart?: (e: React.MouseEvent, card: TableCardInfo, entry?: TableCard) => void;
  onHoverEnd?: () => void;
}) {
  const canDragTop = mine && live && count > 0 && !!onDragStartTop && (faceDown || !!topCard);
  return (
    <div
      className={`tt-pile ${dragActive && mine ? "is-drop-ready" : ""} ${isOver ? "is-drop-over" : ""}`}
      onDragOver={onDragOverZone}
      onDragLeave={onDragLeaveZone}
      onDrop={onDropZone}
    >
      <div
        className="tt-pile-stack"
        role="button"
        tabIndex={0}
        aria-label={`${label}, ${count} cards`}
        draggable={canDragTop}
        onDragStart={(e) => {
          if (!canDragTop) return;
          onHoverEnd?.();
          const payload: DragPayload = {
            fromZone: zone,
            cardId: faceDown ? undefined : topCard?.instance_id,
            name: faceDown ? `Top of ${label}` : (topCard?.card.name ?? label),
          };
          e.dataTransfer.setData("application/x-deckbound-card", JSON.stringify(payload));
          e.dataTransfer.effectAllowed = "move";
          onDragStartTop?.(payload);
        }}
        onDragEnd={() => onDragEndCard?.()}
        onClick={onClick}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onClick?.(); } }}
        onMouseEnter={(e) => {
          if (!faceDown && topCard && onHoverStart) onHoverStart(e, topCard.card, topCard);
        }}
        onMouseLeave={() => onHoverEnd?.()}
      >
        {count === 0 ? (
          <div className="tt-pile-empty">Empty</div>
        ) : faceDown || !topCard?.card.img_url ? (
          <CardBack sleeve={sleeve} />
        ) : (
          <img src={topCard.card.img_url} alt={topCard.card.name} loading="lazy" draggable={false} />
        )}
        <span className="tt-pile-count">{count}</span>
      </div>
      <span className="tt-pile-label">{label}</span>
    </div>
  );
}

export function TableBoard({
  table,
  live,
  log,
  send,
}: {
  table: TableState;
  live: boolean;
  log: LogEntry[];
  send: Send;
}) {
  const isSpectator = Boolean(table.is_spectator);
  const canAct = live && !isSpectator;
  const own = table.seats.find((s) => s.seat === table.your_seat);
  const opponents = table.seats.filter((s) => s.seat !== table.your_seat);
  const isHost = !isSpectator && table.your_seat === table.host_seat;
  const main = mainPile(table.game);
  const phases = table.game === "magic" ? MAGIC_PHASES : RIFTBOUND_PHASES;
  const stackName = table.game === "magic" ? "Stack" : "Chain";
  const stack = table.stack ?? [];
  const battlefields = table.battlefields ?? [];
  const turn = table.turn;

  const [inspected, setInspected] = useState<InspectTarget | null>(null);
  const [hover, setHover] = useState<HoverState | null>(null);
  const hoverTimer = useRef<number | null>(null);
  const [dragging, setDragging] = useState<DragPayload | null>(null);
  const [dropZone, setDropZone] = useState<string | null>(null);
  const [playmatOpen, setPlaymatOpen] = useState(false);
  const [stackOpen, setStackOpen] = useState(false);
  const [logOpen, setLogOpen] = useState(false);
  const [rulesOpen, setRulesOpen] = useState(false);
  const [tokenOpen, setTokenOpen] = useState(false);
  const [catalogTokens, setCatalogTokens] = useState<TableToken[]>([]);
  const [tokensLoaded, setTokensLoaded] = useState(false);
  const [tokenSearch, setTokenSearch] = useState("");
  const [tokenDest, setTokenDest] = useState<string>(table.game === "magic" ? "battlefield" : "board");
  const [tokenCount, setTokenCount] = useState(1);
  const [customTokenName, setCustomTokenName] = useState(table.game === "magic" ? "1/1 Soldier" : "Recruit");
  const [customTokenMight, setCustomTokenMight] = useState("1");
  const [customTokenText, setCustomTokenText] = useState("");
  const [pileModal, setPileModal] = useState<{ seat: TableSeat; zone: string } | null>(null);
  const [mulliganOpen, setMulliganOpen] = useState(false);
  const [mulliganCount, setMulliganCount] = useState(table.game === "magic" ? 7 : 4);
  const [mulliganPick, setMulliganPick] = useState<string[]>([]);
  const [abilityText, setAbilityText] = useState("");
  const [counterName, setCounterName] = useState("+1/+1");
  const [counterVal, setCounterVal] = useState(1);
  const [moveDest, setMoveDest] = useState<string>(table.game === "magic" ? "battlefield" : "board");
  const [dimArtwork, setDimArtwork] = useState<boolean>(() => {
    try { return localStorage.getItem("deckbound.playmat.dim") === "1"; } catch { return false; }
  });

  useEffect(() => {
    if (!tokenOpen || tokensLoaded) return;
    api<TableToken[]>(`/tables/${table.id}/tokens`)
      .then((list) => { setCatalogTokens(list); setTokensLoaded(true); })
      .catch(() => { setTokensLoaded(true); });
  }, [tokenOpen, tokensLoaded, table.id]);

  // Auto-open Stack/Chain drawer when items appear
  const prevStackLen = useRef(stack.length);
  useEffect(() => {
    if (stack.length > prevStackLen.current) setStackOpen(true);
    prevStackLen.current = stack.length;
  }, [stack.length]);

  const toggleDim = (dim: boolean) => {
    setDimArtwork(dim);
    try { localStorage.setItem("deckbound.playmat.dim", dim ? "1" : "0"); } catch { /* ignore */ }
  };

  // Keep inspected card synced with latest table state
  const liveInspected = useMemo<InspectTarget | null>(() => {
    if (!inspected) return null;
    if (!inspected.entry || !inspected.zone) return inspected;
    const id = inspected.entry.instance_id;
    if (inspected.zone.startsWith("bf:")) {
      const bf = battlefields.find((b) => b.id === inspected.zone!.slice(3));
      const found = bf?.cards.find((c) => c.instance_id === id);
      if (found) return { ...inspected, entry: found, card: found.card };
    }
    for (const s of table.seats) {
      for (const [z, zData] of Object.entries(s.zones ?? {})) {
        const found = zData.cards?.find((c) => c.instance_id === id);
        if (found) {
          return {
            card: found.card,
            entry: found,
            zone: z,
            seat: s.seat,
            mine: s.seat === table.your_seat,
          };
        }
      }
    }
    for (const bf of battlefields) {
      const found = bf.cards.find((c) => c.instance_id === id);
      if (found) {
        return {
          card: found.card,
          entry: found,
          zone: `bf:${bf.id}`,
          seat: found.controller_seat ?? found.owner_seat,
          mine: (found.controller_seat ?? found.owner_seat) === table.your_seat,
        };
      }
    }
    return { card: inspected.card, mine: false };
  }, [inspected, table.seats, table.your_seat, battlefields]);

  const clearHover = useCallback(() => {
    if (hoverTimer.current != null) {
      window.clearTimeout(hoverTimer.current);
      hoverTimer.current = null;
    }
    setHover(null);
  }, []);

  const pinInspect = useCallback((target: InspectTarget) => {
    clearHover();
    setInspected(target);
  }, [clearHover]);

  const handleHoverStart = useCallback((e: React.MouseEvent, card: TableCardInfo, entry?: TableCard) => {
    if (dragging) return;
    if (liveInspected && !stackOpen && (
      (entry && liveInspected.entry?.instance_id === entry.instance_id) ||
      (!entry && liveInspected.card.id === card.id)
    )) return;
    if (hoverTimer.current != null) window.clearTimeout(hoverTimer.current);
    const drawerVisible = Boolean(liveInspected || stackOpen);
    const side: "left" | "right" = drawerVisible || e.clientX > window.innerWidth / 2 ? "left" : "right";
    hoverTimer.current = window.setTimeout(() => {
      setHover({ card, entry, side });
    }, 180);
  }, [dragging, liveInspected, stackOpen]);

  useEffect(() => () => {
    if (hoverTimer.current != null) window.clearTimeout(hoverTimer.current);
  }, []);

  // Global keyboard shortcuts (Escape closes drawers, D draws 1)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      const inInput = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
      if (e.key === "Escape") {
        setInspected(null);
        setStackOpen(false);
        setPlaymatOpen(false);
        setLogOpen(false);
        setPileModal(null);
        setMulliganOpen(false);
        clearHover();
      } else if (!inInput && (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z" && live) {
        if (e.shiftKey && table.can_redo) {
          e.preventDefault();
          send({ type: "redo" });
        } else if (!e.shiftKey && table.can_undo) {
          e.preventDefault();
          send({ type: "undo" });
        }
      } else if (!inInput && !e.metaKey && !e.ctrlKey && !e.altKey && (e.key === "d" || e.key === "D") && live) {
        const guided = table.rules_mode === "guided";
        const mullPend = table.game === "riftbound" && table.seats.some((s) => !(s.mulligan_done ?? true));
        const remDraw = Math.max(0, (turn?.expected_draws ?? 1) - (turn?.drawn ?? 0));
        const allowed = !guided || (!mullPend && turn?.active_seat === table.your_seat && remDraw > 0);
        if (allowed && (own?.zones?.[main]?.count ?? 0) > 0) {
          e.preventDefault();
          send({ type: "draw", count: 1 });
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [live, own, main, send, clearHover, table.can_undo, table.can_redo, table.rules_mode, table.game, table.seats, table.your_seat, turn]);

  const act = (action: TableAction) => {
    if (live) send(action);
  };

  const handleDropTo = (e: React.DragEvent, targetZone: string, row?: "front" | "back") => {
    e.preventDefault();
    setDropZone(null);
    const raw = e.dataTransfer.getData("application/x-deckbound-card");
    const payload: DragPayload | null = raw ? JSON.parse(raw) : dragging;
    setDragging(null);
    if (!payload || !live) return;

    if (targetZone === "__stack__") {
      if (payload.cardId) {
        act({ type: "push_stack", from_zone: payload.fromZone, card_id: payload.cardId });
      }
      return;
    }

    if (payload.fromZone === targetZone && !row) return;
    act({
      type: "move",
      from_zone: payload.fromZone,
      to_zone: targetZone,
      ...(payload.cardId ? { card_id: payload.cardId } : {}),
      position: "bottom",
      ...(row ? { row } : {}),
    });
  };

  const dropProps = (zoneKey: string, targetZone: string, row?: "front" | "back") => ({
    onDragOver: (e: React.DragEvent) => {
      if (!dragging || !live) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      if (dropZone !== zoneKey) setDropZone(zoneKey);
    },
    onDragLeave: (e: React.DragEvent) => {
      if (e.currentTarget.contains(e.relatedTarget as Node | null)) return;
      if (dropZone === zoneKey) setDropZone(null);
    },
    onDrop: (e: React.DragEvent) => handleDropTo(e, targetZone, row),
  });

  const activeMat = playmatOption(own?.playmat ?? table.playmat, table.game);
  const zones = own?.zones ?? {};
  const hand = zones.hand?.cards ?? [];
  const activeSeat = table.seats.find((s) => s.seat === turn?.active_seat);
  const isMyTurn = turn?.active_seat === table.your_seat;
  const prioritySeat = table.seats.find((s) => s.seat === turn?.priority_seat);
  const isMyPriority = turn?.priority_seat === table.your_seat;
  const isGuided = table.rules_mode === "guided";
  const myMulliganDone = table.game !== "riftbound" || (own?.mulligan_done ?? true);
  const mulliganPending = table.game === "riftbound" && table.seats.some((s) => !(s.mulligan_done ?? true));
  const waitingOnOthersMulligan = mulliganPending && myMulliganDone;
  const turnStarted = Boolean(turn?.started);
  const expectedChannels = turn?.expected_channels ?? 2;
  const expectedDraws = turn?.expected_draws ?? 1;
  const remainingChannels = Math.max(0, expectedChannels - (turn?.channeled ?? 0));
  const remainingDraws = Math.max(0, expectedDraws - (turn?.drawn ?? 0));
  const canNormalDraw = !isGuided || (!mulliganPending && isMyTurn && remainingDraws > 0);
  const canNormalChannel = !isGuided || (!mulliganPending && isMyTurn && remainingChannels > 0);
  const canStartTurn = isMyTurn && (!isGuided || (!mulliganPending && !turnStarted));

  const canHideAt = (zone: string) => !isGuided || table.game !== "riftbound"
    || battlefields.some((b) => `bf:${b.id}` === zone && b.controller_seat === table.your_seat);
  const destinationOptions = useMemo(() => {
    const base = Object.keys(zones).map((z) => ({ id: z, label: zoneLabel(z) }));
    if (table.game === "riftbound") {
      for (const bf of battlefields) {
        base.unshift({ id: `bf:${bf.id}`, label: `Battlefield: ${bf.name}` });
      }
    }
    return base;
  }, [zones, table.game, battlefields]);

  const untapAll = () => {
    if (!own || !live) return;
    const zonesToUntap = table.game === "magic" ? ["battlefield"] : ["board", "runes", "legend", "champion"];
    for (const z of zonesToUntap) {
      for (const c of own.zones?.[z]?.cards ?? []) {
        if (c.tapped) act({ type: "tap", zone: z, card_id: c.instance_id, tapped: false });
      }
    }
    if (table.game === "riftbound") {
      for (const bf of battlefields) {
        for (const c of bf.cards) {
          if (c.tapped && (c.controller_seat ?? c.owner_seat) === table.your_seat) {
            act({ type: "tap", zone: `bf:${bf.id}`, card_id: c.instance_id, tapped: false });
          }
        }
      }
    }
  };

  const renderMagicBattlefield = (seat: TableSeat, mine: boolean) => {
    const cards = seat.zones?.battlefield?.cards ?? [];
    const frontCards = cards.filter((c) => (c.row ?? ((c.card.type ?? "").toLowerCase().includes("land") ? "back" : "front")) !== "back");
    const backCards = cards.filter((c) => (c.row ?? ((c.card.type ?? "").toLowerCase().includes("land") ? "back" : "front")) === "back");

    const frontLane = (
      <div
        className={`tt-magic-lane ${mine && dragging ? "is-drop-ready" : ""} ${dropZone === `${seat.seat}:front` ? "is-drop-over" : ""}`}
        {...(mine ? dropProps(`${seat.seat}:front`, "battlefield", "front") : {})}
      >
        <span className="tt-lane-tag">{mine ? "Your creatures & permanents" : `${seat.display_name} · permanents`}</span>
        <div className="tt-card-row">
          {frontCards.length === 0
            ? <span className="tt-lane-empty">{mine ? "Drag cards here to play onto the battlefield" : "No permanents"}</span>
            : frontCards.map((entry) => (
              <TableCardTile
                key={entry.instance_id}
                entry={entry}
                zone="battlefield"
                mine={mine}
                live={live}
                game="magic"
                compact={!mine}
                selected={liveInspected?.entry?.instance_id === entry.instance_id}
                onInspect={() => pinInspect({ card: entry.card, entry, zone: "battlefield", seat: seat.seat, mine })}
                onTap={mine ? () => act({ type: "tap", zone: "battlefield", card_id: entry.instance_id, tapped: !entry.tapped }) : undefined}
                onHoverStart={handleHoverStart}
                onHoverEnd={clearHover}
                onDragStartCard={mine ? setDragging : undefined}
                onDragEndCard={() => { setDragging(null); setDropZone(null); }}
              />
            ))}
        </div>
      </div>
    );

    const backLane = (
      <div
        className={`tt-magic-lane tt-magic-lands ${mine && dragging ? "is-drop-ready" : ""} ${dropZone === `${seat.seat}:back` ? "is-drop-over" : ""}`}
        {...(mine ? dropProps(`${seat.seat}:back`, "battlefield", "back") : {})}
      >
        <span className="tt-lane-tag">{mine ? "Your lands" : `${seat.display_name} · lands`}</span>
        <div className="tt-card-row">
          {backCards.length === 0
            ? <span className="tt-lane-empty">{mine ? "Drop lands here" : "No lands"}</span>
            : backCards.map((entry) => (
              <TableCardTile
                key={entry.instance_id}
                entry={entry}
                zone="battlefield"
                mine={mine}
                live={live}
                game="magic"
                compact={!mine}
                selected={liveInspected?.entry?.instance_id === entry.instance_id}
                onInspect={() => pinInspect({ card: entry.card, entry, zone: "battlefield", seat: seat.seat, mine })}
                onTap={mine ? () => act({ type: "tap", zone: "battlefield", card_id: entry.instance_id, tapped: !entry.tapped }) : undefined}
                onHoverStart={handleHoverStart}
                onHoverEnd={clearHover}
                onDragStartCard={mine ? setDragging : undefined}
                onDragEndCard={() => { setDragging(null); setDropZone(null); }}
              />
            ))}
        </div>
      </div>
    );

    return mine ? <>{frontLane}{backLane}</> : <>{backLane}{frontLane}</>;
  };

  const renderOpponentStrip = (seat: TableSeat) => {
    const oppZones = seat.zones ?? {};
    const isOppTurn = turn?.active_seat === seat.seat;
    const handCount = oppZones.hand?.count ?? 0;
    const revealedHand = oppZones.hand?.cards ?? [];
    const gyZone = table.game === "magic" ? "graveyard" : "trash";
    const gyCards = oppZones[gyZone]?.cards ?? [];
    const oppMat = playmatOption(seat.playmat ?? table.playmat, table.game);

    return (
      <section
        key={seat.seat}
        className={`tt-opponent-card ${isOppTurn ? "is-active-turn" : ""}`}
        style={oppMat.img ? { "--opp-mat": `url(${oppMat.img})` } as React.CSSProperties : undefined}
      >
        <div className="tt-seat-meta">
          <div className="tt-seat-id">
            <Avatar id={`seat-${seat.seat}`} name={seat.display_name} />
            <div>
              <strong>{seat.display_name}</strong>
              <small>Seat {seat.seat}{seat.deck ? ` · ${seat.deck.name}` : ""}</small>
            </div>
          </div>
          <div className="tt-seat-stats">
            {isOppTurn && <span className="chip good">Active turn</span>}
            <span className="tt-life-badge">
              <small>{table.game === "riftbound" ? "Pts" : "Life"}</small>
              <b>{seat.life ?? 0}</b>
            </span>
            <span className="chip">Hand {handCount}</span>
            <span className="chip">{zoneLabel(main)} {oppZones[main]?.count ?? 0}</span>
          </div>
        </div>

        {table.game === "riftbound" ? (
          <div className="tt-opp-riftbound">
            <div className="tt-opp-identity">
              {(["legend", "champion"] as const).map((z) => {
                const c = oppZones[z]?.cards?.[0];
                return c ? (
                  <TableCardTile
                    key={c.instance_id}
                    entry={c}
                    zone={z}
                    mine={false}
                    live={live}
                    game="riftbound"
                    compact
                    selected={liveInspected?.entry?.instance_id === c.instance_id}
                    onInspect={() => pinInspect({ card: c.card, entry: c, zone: z, seat: seat.seat, mine: false })}
                    onHoverStart={handleHoverStart}
                    onHoverEnd={clearHover}
                  />
                ) : <div key={z} className="tt-empty-slot">{z === "legend" ? "Legend" : "Champ"}</div>;
              })}
            </div>
            <div className="tt-opp-base">
              <span className="tt-lane-tag">Base ({oppZones.board?.count ?? 0})</span>
              <div className="tt-card-row">
                {(oppZones.board?.cards ?? []).length === 0
                  ? <span className="tt-lane-empty">No units at base</span>
                  : (oppZones.board?.cards ?? []).map((entry) => (
                    <TableCardTile
                      key={entry.instance_id}
                      entry={entry}
                      zone="board"
                      mine={false}
                      live={live}
                      game="riftbound"
                      compact
                      selected={liveInspected?.entry?.instance_id === entry.instance_id}
                      onInspect={() => pinInspect({ card: entry.card, entry, zone: "board", seat: seat.seat, mine: false })}
                      onHoverStart={handleHoverStart}
                      onHoverEnd={clearHover}
                    />
                  ))}
              </div>
            </div>
            <div className="tt-opp-piles">
              <span className="chip">Runes {oppZones.runes?.count ?? 0}</span>
              <span className="chip">Rune deck {oppZones.rune_deck?.count ?? 0}</span>
              <button type="button" className="tt-mini-btn" onClick={() => setPileModal({ seat, zone: "trash" })}>
                Trash ({gyCards.length})
              </button>
            </div>
          </div>
        ) : (
          <div className="tt-opp-magic">
            {renderMagicBattlefield(seat, false)}
            <div className="tt-opp-piles">
              {table.format === "commander" && (oppZones.command_zone?.cards ?? []).map((c) => (
                <TableCardTile
                  key={c.instance_id}
                  entry={c}
                  zone="command_zone"
                  mine={false}
                  live={live}
                  game="magic"
                  compact
                  selected={liveInspected?.entry?.instance_id === c.instance_id}
                  onInspect={() => pinInspect({ card: c.card, entry: c, zone: "command_zone", seat: seat.seat, mine: false })}
                  onHoverStart={handleHoverStart}
                  onHoverEnd={clearHover}
                />
              ))}
              <button type="button" className="tt-mini-btn" onClick={() => setPileModal({ seat, zone: "graveyard" })}>
                Graveyard ({gyCards.length})
              </button>
              <button type="button" className="tt-mini-btn" onClick={() => setPileModal({ seat, zone: "exile" })}>
                Exile ({oppZones.exile?.count ?? 0})
              </button>
            </div>
          </div>
        )}

        {revealedHand.length > 0 && (
          <div className="tt-opp-revealed">
            <span className="tt-lane-tag">Revealed from hand</span>
            <div className="tt-card-row">
              {revealedHand.map((entry) => (
                <TableCardTile
                  key={entry.instance_id}
                  entry={entry}
                  zone="hand"
                  mine={false}
                  live={live}
                  game={table.game}
                  compact
                  selected={liveInspected?.entry?.instance_id === entry.instance_id}
                  onInspect={() => pinInspect({ card: entry.card, entry, zone: "hand", seat: seat.seat, mine: false })}
                  onHoverStart={handleHoverStart}
                  onHoverEnd={clearHover}
                />
              ))}
            </div>
          </div>
        )}
      </section>
    );
  };

  return (
    <div
      className={`tt-surface tt-game-${table.game} ${activeMat.img ? "has-art-mat" : "has-felt-mat"} ${dimArtwork ? "is-dimmed" : ""} ${liveInspected || stackOpen ? "has-drawer" : ""}`}
      style={activeMat.img ? { "--table-mat": `url(${activeMat.img})` } as React.CSSProperties : undefined}
    >
      {/* Top Toolbar: Turn, Phases, Stack/Chain pill, Playmat, Activity */}
      <div className="tt-turnbar">
        <div className="tt-turn-left">
          {turn && (
            <>
              <span className={`chip ${isMyTurn ? "good" : "gold"}`}>
                {isMyTurn ? "Your turn" : `${activeSeat?.display_name ?? "Opponent"}'s turn`} · T{turn.number}
              </span>
              <div className="tt-phases" role="group" aria-label="Turn phase">
                {phases.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    className={`tt-phase-btn ${turn.phase === p.id ? "is-current" : ""}`}
                    disabled={!live}
                    onClick={() => act({ type: "set_phase", phase: p.id })}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
              {table.game === "riftbound" && (
                <>
                  <button
                    type="button"
                    className={`tt-phase-btn ${turn.showdown ? "is-showdown" : ""}`}
                    disabled={!canAct}
                    onClick={() => act({ type: "set_showdown", active: !turn.showdown })}
                  >
                    {turn.showdown ? "End Showdown" : "Showdown"}
                  </button>
                  {turn.showdown && (() => {
                    const focusSeat = table.seats.find((s) => s.seat === turn.focus_seat);
                    const focusBf = battlefields.find((b) => b.id === turn.showdown_battlefield_id);
                    const isMyFocus = !isSpectator && turn.focus_seat === table.your_seat;
                    return (
                      <span className="tt-showdown-focus">
                        <span className={`chip ${isMyFocus ? "gold" : ""}`}>
                          Focus: {isMyFocus ? "You" : (focusSeat?.display_name ?? `Seat ${turn.focus_seat ?? "?"}`)}
                          {focusBf ? ` · ${focusBf.name}` : ""}
                        </span>
                        {!isSpectator && (
                          <button
                            type="button"
                            className={`tt-phase-btn ${isMyFocus ? "is-showdown" : ""}`}
                            disabled={!canAct || (isGuided && !isMyFocus)}
                            onClick={() => act({ type: "pass_focus" })}
                          >
                            Pass focus
                          </button>
                        )}
                      </span>
                    );
                  })()}
                </>
              )}
              {isMyTurn && (
                <button
                  type="button"
                  className="tt-phase-btn tt-start-turn-btn"
                  disabled={!live || !canStartTurn}
                  title={isGuided && turnStarted
                    ? "Start-of-turn steps already completed this turn"
                    : mulliganPending && isGuided
                      ? "Finish opening mulligan (Keep or Mulligan up to 2) before starting Turn 1"
                      : table.game === "riftbound"
                        ? `Awaken (ready all), score held battlefields, channel ${remainingChannels} rune${remainingChannels === 1 ? "" : "s"}${remainingDraws > 0 ? `, draw ${remainingDraws}` : " (skip T1 draw)"}, and advance to Main`
                        : "Untap all permanents, draw 1 card, and advance to Main 1"}
                  onClick={() => act({ type: "auto_start_turn" })}
                >
                  {isGuided && turnStarted
                    ? "Turn started"
                    : table.game === "riftbound"
                      ? (expectedChannels === 3 ? "Start turn (3 runes)" : expectedDraws === 0 ? "Start turn (no draw)" : "Start turn")
                      : "Untap & draw"}
                </button>
              )}
              <button
                type="button"
                className="primary tt-pass-turn"
                disabled={!live || (isGuided && (!isMyTurn || mulliganPending))}
                onClick={() => act({ type: "pass_turn" })}
              >
                Pass turn
              </button>
            </>
          )}
          {table.host_seat === table.your_seat ? (
            <button
              type="button"
              className={`tt-mode-pill ${table.rules_mode === "guided" ? "is-guided" : ""}`}
              disabled={!live}
              title="Click to toggle Guided (Strict) vs Freeform (Sandbox) mode"
              onClick={() => act({
                type: "set_rules_mode",
                rules_mode: table.rules_mode === "guided" ? "freeform" : "guided",
              })}
            >
              {table.rules_mode === "guided" ? "Guided" : "Freeform"}
            </button>
          ) : (
            <span className={`chip ${table.rules_mode === "guided" ? "gold" : ""}`}>
              {RULES_MODE_LABEL[table.rules_mode ?? "freeform"]}
            </span>
          )}
        </div>

        <div className="tt-turn-right">
          <div className="btns" role="group" aria-label="Undo and redo">
            <button
              type="button"
              disabled={!live || !table.can_undo}
              title={table.can_undo ? `Undo ${table.undo_label ?? "last action"} (Ctrl/⌘+Z)` : "Nothing to undo (locks after a draw, reveal, or opponent action)"}
              onClick={() => act({ type: "undo" })}
            >
              Undo
            </button>
            <button
              type="button"
              disabled={!live || !table.can_redo}
              title={table.can_redo ? `Redo ${table.redo_label ?? "action"} (Ctrl/⌘+Shift+Z)` : "Nothing to redo"}
              onClick={() => act({ type: "redo" })}
            >
              Redo
            </button>
          </div>
          <div
            className={`tt-stack-pill ${stack.length > 0 ? "is-active" : ""} ${dragging ? "is-drop-ready" : ""} ${dropZone === "__stack__" ? "is-drop-over" : ""}`}
            {...dropProps("__stack__", "__stack__")}
          >
            <button type="button" onClick={() => setStackOpen((v) => !v)}>
              <span>{stackName}</span>
              <span className="tt-stack-count">{stack.length}</span>
            </button>
          </div>
          <button type="button" disabled={!live} onClick={() => setTokenOpen(true)}>+ Token</button>
          <button type="button" onClick={() => setPlaymatOpen(true)}>Playmat</button>
          <button type="button" onClick={() => setRulesOpen(true)}>Rules</button>
          <button type="button" onClick={() => setLogOpen((v) => !v)}>Activity ({log.length})</button>
        </div>
      </div>

      <div className="tt-stage-wrap">
        <div className="tt-stage">
          {/* Opponent Band */}
          <div className={`tt-opponents tt-opp-count-${Math.min(opponents.length, 3)}`}>
            {opponents.map(renderOpponentStrip)}
          </div>

          {/* Center Arena: Riftbound Shared Battlefields OR Magic Your Battlefield */}
          {table.game === "riftbound" ? (
            <section className="tt-arena" aria-label="Shared battlefields">
              <div className="tt-arena-head">
                <span className="table-eyebrow">Shared battlefields</span>
                <span className="tt-arena-rule" aria-hidden="true" />
                <span className="muted">Drag units from your Base onto a battlefield to contest or hold it</span>
              </div>
              <div className="tt-battlefields">
                {battlefields.map((bf: TableBattlefield) => {
                  const zoneId = `bf:${bf.id}`;
                  const oppUnits = bf.cards.filter((c) => (c.controller_seat ?? c.owner_seat) !== table.your_seat);
                  const myUnits = bf.cards.filter((c) => (c.controller_seat ?? c.owner_seat) === table.your_seat);
                  const ctrlSeat = table.seats.find((s) => s.seat === bf.controller_seat);
                  const isMineCtrl = bf.controller_seat === table.your_seat;
                  return (
                    <div
                      key={bf.id}
                      className={`tt-bf-location ${bf.contested ? "is-contested" : ""} ${dragging ? "is-drop-ready" : ""} ${dropZone === zoneId ? "is-drop-over" : ""}`}
                      {...dropProps(zoneId, zoneId)}
                    >
                      <div
                        className="tt-bf-info"
                        onMouseEnter={(e) => bf.card && handleHoverStart(e, bf.card)}
                        onMouseLeave={clearHover}
                        onClick={() => bf.card && pinInspect({ card: bf.card, mine: false })}
                      >
                        <div className="tt-bf-title-row">
                          <h3>{bf.name}</h3>
                          {bf.contested && <span className="chip gold">Contested</span>}
                        </div>
                        {bf.card?.text && <div className="tt-bf-text"><CardText text={bf.card.text} /></div>}
                        <div className="tt-bf-controls">
                          <span className={`chip ${isMineCtrl ? "good" : ""}`}>
                            {ctrlSeat ? (isMineCtrl ? "You control" : `${ctrlSeat.display_name} controls`) : "Unclaimed"}
                          </span>
                          {!isMineCtrl && myUnits.length > 0 && (
                            <button
                              type="button"
                              className="tt-mini-btn tt-conquer-btn"
                              disabled={!live}
                              title="Claim this battlefield and score +1 Victory Point"
                              onClick={(e) => {
                                e.stopPropagation();
                                act({ type: "conquer_battlefield", battlefield_id: bf.id, score: true });
                              }}
                            >
                              Conquer +1
                            </button>
                          )}
                          <button
                            type="button"
                            className="tt-mini-btn"
                            disabled={!live}
                            onClick={(e) => {
                              e.stopPropagation();
                              act({
                                type: "claim_battlefield",
                                battlefield_id: bf.id,
                                controller_seat: isMineCtrl ? null : table.your_seat,
                              });
                            }}
                          >
                            {isMineCtrl ? "Clear" : "Claim"}
                          </button>
                          {!isSpectator && (
                            <button
                              type="button"
                              className={`tt-mini-btn ${turn?.showdown && turn?.showdown_battlefield_id === bf.id ? "tt-conquer-btn" : ""}`}
                              disabled={!canAct}
                              onClick={(e) => {
                                e.stopPropagation();
                                const activeHere = Boolean(turn?.showdown && turn?.showdown_battlefield_id === bf.id);
                                act({ type: "set_showdown", active: !activeHere, battlefield_id: activeHere ? null : bf.id });
                              }}
                            >
                              {turn?.showdown && turn?.showdown_battlefield_id === bf.id ? "End Showdown" : "Showdown"}
                            </button>
                          )}
                          <button
                            type="button"
                            className="tt-mini-btn"
                            disabled={!canAct}
                            onClick={(e) => {
                              e.stopPropagation();
                              act({
                                type: "claim_battlefield",
                                battlefield_id: bf.id,
                                controller_seat: bf.controller_seat,
                                contested: !bf.contested,
                              });
                            }}
                          >
                            {bf.contested ? "Uncontest" : "Contest"}
                          </button>
                        </div>
                      </div>
                      <div className="tt-bf-lanes">
                        <div className="tt-bf-lane">
                          <small>Opposing units ({oppUnits.length})</small>
                          <div className="tt-card-row">
                            {oppUnits.length === 0
                              ? <span className="tt-lane-empty">None</span>
                              : oppUnits.map((entry) => (
                                <TableCardTile
                                  key={entry.instance_id}
                                  entry={entry}
                                  zone={zoneId}
                                  mine={false}
                                  live={live}
                                  game="riftbound"
                                  compact
                                  selected={liveInspected?.entry?.instance_id === entry.instance_id}
                                  onInspect={() => pinInspect({ card: entry.card, entry, zone: zoneId, seat: entry.controller_seat, mine: false })}
                                  onHoverStart={handleHoverStart}
                                  onHoverEnd={clearHover}
                                />
                              ))}
                          </div>
                        </div>
                        <div className="tt-bf-lane">
                          <small>Your units ({myUnits.length})</small>
                          <div className="tt-card-row">
                            {myUnits.length === 0
                              ? <span className="tt-lane-empty">Drop units here</span>
                              : myUnits.map((entry) => (
                                <TableCardTile
                                  key={entry.instance_id}
                                  entry={entry}
                                  zone={zoneId}
                                  mine
                                  live={live}
                                  game="riftbound"
                                  selected={liveInspected?.entry?.instance_id === entry.instance_id}
                                  onInspect={() => pinInspect({ card: entry.card, entry, zone: zoneId, seat: table.your_seat, mine: true })}
                                  onTap={() => act({ type: "tap", zone: zoneId, card_id: entry.instance_id, tapped: !entry.tapped })}
                                  onHoverStart={handleHoverStart}
                                  onHoverEnd={clearHover}
                                  onDragStartCard={setDragging}
                                  onDragEndCard={() => { setDragging(null); setDropZone(null); }}
                                />
                              ))}
                          </div>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          ) : own && (
            <section className="tt-arena tt-magic-arena" aria-label="Your battlefield">
              {renderMagicBattlefield(own, true)}
            </section>
          )}

          {/* Your Near-Edge Mat */}
          {own && (
            <section className={`tt-self-mat ${isMyTurn ? "is-active-turn" : ""}`} aria-label="Your playmat">
              <div className="tt-self-head">
                <div className="tt-seat-id">
                  <Avatar id={`seat-${own.seat}`} name={own.display_name} />
                  <div>
                    <strong>{own.display_name} <span className="muted">(You)</span></strong>
                    <small>Seat {own.seat}{own.deck ? ` · ${own.deck.name}` : ""}</small>
                  </div>
                </div>
                <div className="tt-self-controls">
                  {table.game === "riftbound" ? (
                    <div className="tt-points-rail" aria-label="Victory points (first to 8)">
                      <small>Points</small>
                      <button type="button" disabled={!live} onClick={() => act({ type: "life", value: Math.max(0, (own.life ?? 0) - 1) })}>−</button>
                      <div className="tt-points-pips" role="group" aria-label="Points 1 to 8">
                        {[1, 2, 3, 4, 5, 6, 7, 8].map((pt) => {
                          const scored = (own.life ?? 0) >= pt;
                          return (
                            <button
                              key={pt}
                              type="button"
                              disabled={!live}
                              className={`tt-point-pip ${scored ? "is-scored" : ""} ${pt === 8 ? "is-win" : ""}`}
                              title={`Set points to ${pt}`}
                              onClick={() => act({ type: "life", value: (own.life ?? 0) === pt ? pt - 1 : pt })}
                            >
                              {pt}
                            </button>
                          );
                        })}
                      </div>
                      <button type="button" disabled={!live} onClick={() => act({ type: "life", value: (own.life ?? 0) + 1 })}>+</button>
                    </div>
                  ) : (
                    <div className="tt-life-control" aria-label="Life total">
                      <small>Life</small>
                      <button type="button" disabled={!live} onClick={() => act({ type: "life", value: (own.life ?? 0) - 1 })}>−1</button>
                      <b>{own.life ?? 0}</b>
                      <button type="button" disabled={!live} onClick={() => act({ type: "life", value: (own.life ?? 0) + 1 })}>+1</button>
                      <button type="button" disabled={!live} onClick={() => act({ type: "life", value: (own.life ?? 0) - 5 })}>−5</button>
                      <button type="button" disabled={!live} onClick={() => act({ type: "life", value: (own.life ?? 0) + 5 })}>+5</button>
                    </div>
                  )}
                  <button type="button" disabled={!live} onClick={untapAll}>
                    {table.game === "riftbound" ? "Ready all" : "Untap all"}
                  </button>
                  <button type="button" disabled={!live || !(zones[main]?.count)} onClick={() => act({ type: "shuffle", zone: main })}>
                    Shuffle
                  </button>
                </div>
              </div>

              {table.game === "riftbound" ? (
                <div className="tt-self-riftbound">
                  {/* Identity: Legend + Chosen Champion */}
                  <div className="tt-zone-box tt-identity-box">
                    <span className="tt-lane-tag">Legend &amp; Champion</span>
                    <div className="tt-card-row">
                      {(["legend", "champion"] as const).map((z) => {
                        const cards = zones[z]?.cards ?? [];
                        return (
                          <div
                            key={z}
                            className={`tt-slot-drop ${dragging ? "is-drop-ready" : ""} ${dropZone === z ? "is-drop-over" : ""}`}
                            {...dropProps(z, z)}
                          >
                            {cards.length === 0 ? (
                              <div className="tt-empty-slot">{z === "legend" ? "Legend" : "Champion"}</div>
                            ) : cards.map((entry) => (
                              <TableCardTile
                                key={entry.instance_id}
                                entry={entry}
                                zone={z}
                                mine
                                live={live}
                                game="riftbound"
                                selected={liveInspected?.entry?.instance_id === entry.instance_id}
                                onInspect={() => pinInspect({ card: entry.card, entry, zone: z, seat: own.seat, mine: true })}
                                onTap={() => act({ type: "tap", zone: z, card_id: entry.instance_id, tapped: !entry.tapped })}
                                onHoverStart={handleHoverStart}
                                onHoverEnd={clearHover}
                                onDragStartCard={setDragging}
                                onDragEndCard={() => { setDragging(null); setDropZone(null); }}
                              />
                            ))}
                          </div>
                        );
                      })}
                    </div>
                  </div>

                  {/* Base */}
                  <div
                    className={`tt-zone-box tt-base-box ${dragging ? "is-drop-ready" : ""} ${dropZone === "board" ? "is-drop-over" : ""}`}
                    {...dropProps("board", "board")}
                  >
                    <span className="tt-lane-tag">Base ({zones.board?.count ?? 0})</span>
                    <div className="tt-card-row">
                      {(zones.board?.cards ?? []).length === 0
                        ? <span className="tt-lane-empty">Drag units or gear here from your hand</span>
                        : (zones.board?.cards ?? []).map((entry) => (
                          <TableCardTile
                            key={entry.instance_id}
                            entry={entry}
                            zone="board"
                            mine
                            live={live}
                            game="riftbound"
                            selected={liveInspected?.entry?.instance_id === entry.instance_id}
                            onInspect={() => pinInspect({ card: entry.card, entry, zone: "board", seat: own.seat, mine: true })}
                            onTap={() => act({ type: "tap", zone: "board", card_id: entry.instance_id, tapped: !entry.tapped })}
                            onHoverStart={handleHoverStart}
                            onHoverEnd={clearHover}
                            onDragStartCard={setDragging}
                            onDragEndCard={() => { setDragging(null); setDropZone(null); }}
                          />
                        ))}
                    </div>
                  </div>

                  {/* Runes + Rune Pool */}
                  <div
                    className={`tt-zone-box tt-runes-box ${dragging ? "is-drop-ready" : ""} ${dropZone === "runes" ? "is-drop-over" : ""}`}
                    {...dropProps("runes", "runes")}
                  >
                    <div className="tt-runes-head">
                      <span className="tt-lane-tag">Runes ({zones.runes?.count ?? 0})</span>
                      <div className="tt-rune-pool">
                        <span>Energy</span>
                        <button type="button" className="tt-mini-btn" disabled={!live}
                          onClick={() => act({ type: "rune_pool", energy: Math.max(0, (own.rune_pool?.energy ?? 0) - 1) })}>−</button>
                        <b>{own.rune_pool?.energy ?? 0}</b>
                        <button type="button" className="tt-mini-btn" disabled={!live}
                          onClick={() => act({ type: "rune_pool", energy: (own.rune_pool?.energy ?? 0) + 1 })}>+</button>
                        <button
                          type="button"
                          className="tt-mini-btn"
                          disabled={!live || !(zones.rune_deck?.count) || !canNormalChannel}
                          title={canNormalChannel
                            ? `Channel 1 rune (${remainingChannels} left this turn)`
                            : "Already channeled this turn's runes"}
                          onClick={() => act({ type: "move", from_zone: "rune_deck", to_zone: "runes", position: "bottom" })}
                        >
                          Channel
                        </button>
                        {isGuided && !mulliganPending && !canNormalChannel && (zones.rune_deck?.count ?? 0) > 0 && (
                          <button
                            type="button"
                            className="tt-mini-btn"
                            disabled={!live}
                            title="Channel 1 extra rune from a card effect"
                            onClick={() => act({ type: "move", from_zone: "rune_deck", to_zone: "runes", position: "bottom", effect: true })}
                          >
                            +1 Effect
                          </button>
                        )}
                      </div>
                    </div>
                    <div className="tt-card-row">
                      {(zones.runes?.cards ?? []).length === 0
                        ? <span className="tt-lane-empty">Click Channel or drag from Rune deck</span>
                        : (zones.runes?.cards ?? []).map((entry) => (
                          <TableCardTile
                            key={entry.instance_id}
                            entry={entry}
                            zone="runes"
                            mine
                            live={live}
                            game="riftbound"
                            compact
                            selected={liveInspected?.entry?.instance_id === entry.instance_id}
                            onInspect={() => pinInspect({ card: entry.card, entry, zone: "runes", seat: own.seat, mine: true })}
                            onTap={() => act({ type: "tap", zone: "runes", card_id: entry.instance_id, tapped: !entry.tapped })}
                            onHoverStart={handleHoverStart}
                            onHoverEnd={clearHover}
                            onDragStartCard={setDragging}
                            onDragEndCard={() => { setDragging(null); setDropZone(null); }}
                          />
                        ))}
                    </div>
                  </div>

                  {/* Piles: Rune deck, Main deck, Trash, Banishment */}
                  <div className="tt-piles-dock">
                    <PileStack
                      label="Rune deck"
                      count={zones.rune_deck?.count ?? 0}
                      faceDown
                      sleeve={own?.sleeve}
                      zone="rune_deck"
                      mine
                      live={live}
                      dragActive={!!dragging}
                      isOver={dropZone === "rune_deck"}
                      onClick={() => (zones.rune_deck?.count ?? 0) > 0 && canNormalChannel && act({ type: "move", from_zone: "rune_deck", to_zone: "runes", position: "bottom" })}
                      onDragStartTop={setDragging}
                      onDragEndCard={() => { setDragging(null); setDropZone(null); }}
                      {...{
                        onDragOverZone: dropProps("rune_deck", "rune_deck").onDragOver,
                        onDragLeaveZone: dropProps("rune_deck", "rune_deck").onDragLeave,
                        onDropZone: dropProps("rune_deck", "rune_deck").onDrop,
                      }}
                    />
                    <PileStack
                      label="Main deck"
                      count={zones.deck?.count ?? 0}
                      faceDown
                      sleeve={own?.sleeve}
                      zone="deck"
                      mine
                      live={live}
                      dragActive={!!dragging}
                      isOver={dropZone === "deck"}
                      onClick={() => (zones.deck?.count ?? 0) > 0 && canNormalDraw && act({ type: "draw", count: 1 })}
                      onDragStartTop={setDragging}
                      onDragEndCard={() => { setDragging(null); setDropZone(null); }}
                      {...{
                        onDragOverZone: dropProps("deck", "deck").onDragOver,
                        onDragLeaveZone: dropProps("deck", "deck").onDragLeave,
                        onDropZone: dropProps("deck", "deck").onDrop,
                      }}
                    />
                    <PileStack
                      label="Trash"
                      count={zones.trash?.count ?? 0}
                      topCard={zones.trash?.cards?.[zones.trash.cards.length - 1]}
                      zone="trash"
                      mine
                      live={live}
                      dragActive={!!dragging}
                      isOver={dropZone === "trash"}
                      onClick={() => setPileModal({ seat: own, zone: "trash" })}
                      onDragStartTop={setDragging}
                      onDragEndCard={() => { setDragging(null); setDropZone(null); }}
                      onHoverStart={handleHoverStart}
                      onHoverEnd={clearHover}
                      {...{
                        onDragOverZone: dropProps("trash", "trash").onDragOver,
                        onDragLeaveZone: dropProps("trash", "trash").onDragLeave,
                        onDropZone: dropProps("trash", "trash").onDrop,
                      }}
                    />
                    <PileStack
                      label="Banished"
                      count={zones.banishment?.count ?? 0}
                      topCard={zones.banishment?.cards?.[zones.banishment.cards.length - 1]}
                      zone="banishment"
                      mine
                      live={live}
                      dragActive={!!dragging}
                      isOver={dropZone === "banishment"}
                      onClick={() => setPileModal({ seat: own, zone: "banishment" })}
                      onDragStartTop={setDragging}
                      onDragEndCard={() => { setDragging(null); setDropZone(null); }}
                      onHoverStart={handleHoverStart}
                      onHoverEnd={clearHover}
                      {...{
                        onDragOverZone: dropProps("banishment", "banishment").onDragOver,
                        onDragLeaveZone: dropProps("banishment", "banishment").onDragLeave,
                        onDropZone: dropProps("banishment", "banishment").onDrop,
                      }}
                    />
                  </div>
                </div>
              ) : (
                <div className="tt-self-magic">
                  {table.format === "commander" && (
                    <div
                      className={`tt-zone-box tt-cmd-box ${dragging ? "is-drop-ready" : ""} ${dropZone === "command_zone" ? "is-drop-over" : ""}`}
                      {...dropProps("command_zone", "command_zone")}
                    >
                      <span className="tt-lane-tag">Command zone</span>
                      <div className="tt-card-row">
                        {(zones.command_zone?.cards ?? []).length === 0
                          ? <span className="tt-lane-empty">Empty</span>
                          : (zones.command_zone?.cards ?? []).map((entry) => (
                            <TableCardTile
                              key={entry.instance_id}
                              entry={entry}
                              zone="command_zone"
                              mine
                              live={live}
                              game="magic"
                              selected={liveInspected?.entry?.instance_id === entry.instance_id}
                              onInspect={() => pinInspect({ card: entry.card, entry, zone: "command_zone", seat: own.seat, mine: true })}
                              onHoverStart={handleHoverStart}
                              onHoverEnd={clearHover}
                              onDragStartCard={setDragging}
                              onDragEndCard={() => { setDragging(null); setDropZone(null); }}
                            />
                          ))}
                      </div>
                    </div>
                  )}

                  <div className="tt-piles-dock tt-magic-piles">
                    <PileStack
                      label="Library"
                      count={zones.library?.count ?? 0}
                      faceDown
                      sleeve={own?.sleeve}
                      zone="library"
                      mine
                      live={live}
                      dragActive={!!dragging}
                      isOver={dropZone === "library"}
                      onClick={() => (zones.library?.count ?? 0) > 0 && act({ type: "draw", count: 1 })}
                      onDragStartTop={setDragging}
                      onDragEndCard={() => { setDragging(null); setDropZone(null); }}
                      {...{
                        onDragOverZone: dropProps("library", "library").onDragOver,
                        onDragLeaveZone: dropProps("library", "library").onDragLeave,
                        onDropZone: dropProps("library", "library").onDrop,
                      }}
                    />
                    <PileStack
                      label="Graveyard"
                      count={zones.graveyard?.count ?? 0}
                      topCard={zones.graveyard?.cards?.[zones.graveyard.cards.length - 1]}
                      zone="graveyard"
                      mine
                      live={live}
                      dragActive={!!dragging}
                      isOver={dropZone === "graveyard"}
                      onClick={() => setPileModal({ seat: own, zone: "graveyard" })}
                      onDragStartTop={setDragging}
                      onDragEndCard={() => { setDragging(null); setDropZone(null); }}
                      onHoverStart={handleHoverStart}
                      onHoverEnd={clearHover}
                      {...{
                        onDragOverZone: dropProps("graveyard", "graveyard").onDragOver,
                        onDragLeaveZone: dropProps("graveyard", "graveyard").onDragLeave,
                        onDropZone: dropProps("graveyard", "graveyard").onDrop,
                      }}
                    />
                    <PileStack
                      label="Exile"
                      count={zones.exile?.count ?? 0}
                      topCard={zones.exile?.cards?.[zones.exile.cards.length - 1]}
                      zone="exile"
                      mine
                      live={live}
                      dragActive={!!dragging}
                      isOver={dropZone === "exile"}
                      onClick={() => setPileModal({ seat: own, zone: "exile" })}
                      onDragStartTop={setDragging}
                      onDragEndCard={() => { setDragging(null); setDropZone(null); }}
                      onHoverStart={handleHoverStart}
                      onHoverEnd={clearHover}
                      {...{
                        onDragOverZone: dropProps("exile", "exile").onDragOver,
                        onDragLeaveZone: dropProps("exile", "exile").onDragLeave,
                        onDropZone: dropProps("exile", "exile").onDrop,
                      }}
                    />
                    {(zones.sideboard?.count ?? 0) > 0 && (
                      <PileStack
                        label="Sideboard"
                        count={zones.sideboard?.count ?? 0}
                        topCard={zones.sideboard?.cards?.[0]}
                        zone="sideboard"
                        mine
                        live={live}
                        dragActive={!!dragging}
                        isOver={dropZone === "sideboard"}
                        onClick={() => setPileModal({ seat: own, zone: "sideboard" })}
                        onDragStartTop={setDragging}
                        onDragEndCard={() => { setDragging(null); setDropZone(null); }}
                        onHoverStart={handleHoverStart}
                        onHoverEnd={clearHover}
                        {...{
                          onDragOverZone: dropProps("sideboard", "sideboard").onDragOver,
                          onDragLeaveZone: dropProps("sideboard", "sideboard").onDragLeave,
                          onDropZone: dropProps("sideboard", "sideboard").onDrop,
                        }}
                      />
                    )}
                  </div>
                </div>
              )}
            </section>
          )}

          {/* Docked Private Hand */}
          {own && (
            <section
              className={`tt-hand-dock ${dragging ? "is-drop-ready" : ""} ${dropZone === "hand" ? "is-drop-over" : ""}`}
              aria-label="Your hand"
              {...dropProps("hand", "hand")}
            >
              <div className="tt-hand-meta">
                <span className="table-eyebrow">Your hand ({hand.length})</span>
                {!myMulliganDone ? (
                  <>
                    <p className="tt-mulligan-hint">Opening hand — keep or mulligan up to 2 cards.</p>
                    <div className="tt-hand-actions">
                      <button
                        type="button"
                        className="primary"
                        disabled={!live}
                        onClick={() => act({ type: "mulligan", card_ids: [] })}
                      >
                        Keep hand
                      </button>
                      <button
                        type="button"
                        disabled={!live || hand.length === 0}
                        onClick={() => { setMulliganPick([]); setMulliganOpen(true); }}
                      >
                        Mulligan (up to 2)
                      </button>
                    </div>
                  </>
                ) : waitingOnOthersMulligan ? (
                  <p className="tt-mulligan-hint">Hand kept — waiting for opponent to keep or mulligan…</p>
                ) : (
                  <>
                    <p className="muted">Hover to read · Drag to play · Click to inspect</p>
                    <div className="tt-hand-actions">
                      <button
                        type="button"
                        className="primary"
                        disabled={!live || !(zones[main]?.count) || !canNormalDraw}
                        title={canNormalDraw ? "Draw 1 card (D)" : "Turn draw already used — use +1 Effect for card abilities"}
                        onClick={() => act({ type: "draw", count: 1 })}
                      >
                        Draw (D)
                      </button>
                      {isGuided && !canNormalDraw && (zones[main]?.count ?? 0) > 0 && (
                        <button
                          type="button"
                          disabled={!live}
                          title="Draw 1 card from a card or battlefield effect"
                          onClick={() => act({ type: "draw", count: 1, effect: true })}
                        >
                          +1 Effect
                        </button>
                      )}
                      {(!isGuided || table.game === "magic") && (
                        <button
                          type="button"
                          disabled={!live}
                          onClick={() => { setMulliganPick([]); setMulliganOpen(true); }}
                        >
                          Mulligan
                        </button>
                      )}
                    </div>
                  </>
                )}
              </div>
              <div className="tt-hand-cards">
                {hand.length === 0 ? (
                  <span className="tt-lane-empty">Your hand is empty — click Draw or press D to draw from your {zoneLabel(main)}.</span>
                ) : hand.map((entry) => (
                  <TableCardTile
                    key={entry.instance_id}
                    entry={entry}
                    zone="hand"
                    mine
                    live={live}
                    game={table.game}
                    selected={liveInspected?.entry?.instance_id === entry.instance_id}
                    onInspect={() => pinInspect({ card: entry.card, entry, zone: "hand", seat: own.seat, mine: true })}
                    onHoverStart={handleHoverStart}
                    onHoverEnd={clearHover}
                    onDragStartCard={setDragging}
                    onDragEndCard={() => { setDragging(null); setDropZone(null); }}
                  />
                ))}
              </div>
            </section>
          )}

          {/* Shortcut footer */}
          <footer className="tt-shortcuts">
            <span><kbd>Hover</kbd> Enlarge card</span>
            <span><kbd>Drag</kbd> Move / Cast</span>
            <span><kbd>Double-click</kbd> or <kbd>T</kbd> {table.game === "riftbound" ? "Exhaust / Ready" : "Tap / Untap"}</span>
            <span><kbd>D</kbd> Draw</span>
            <span><kbd>Ctrl/⌘+Z</kbd> Undo</span>
            <span><kbd>Esc</kbd> Close drawer</span>
          </footer>
        </div>

        {/* Right-Side Pinned Drawer: Stack/Chain OR Card Inspector */}
        {(stackOpen || liveInspected) && (
          <aside className="tt-drawer" aria-label={stackOpen ? `${stackName} drawer` : "Card inspector"}>
            <div className="tt-drawer-tabs">
              {liveInspected && (
                <button
                  type="button"
                  className={!stackOpen ? "is-active" : ""}
                  onClick={() => setStackOpen(false)}
                >
                  Inspector
                </button>
              )}
              <button
                type="button"
                className={stackOpen ? "is-active" : ""}
                onClick={() => setStackOpen(true)}
              >
                {stackName} ({stack.length})
              </button>
              <button
                type="button"
                className="icon tt-drawer-close"
                aria-label="Close drawer"
                onClick={() => { setStackOpen(false); setInspected(null); }}
              >
                <Icon name="close" />
              </button>
            </div>

            {stackOpen ? (
              <div className="tt-stack-drawer">
                <div className="tt-stack-status">
                  <span className={`chip ${isMyPriority ? "good" : "gold"}`}>
                    {isMyPriority ? "Your priority" : `Priority: ${prioritySeat?.display_name ?? "Opponent"}`}
                  </span>
                  <button type="button" disabled={!live} onClick={() => act({ type: "pass_priority" })}>
                    Pass priority
                  </button>
                </div>

                {stack.length === 0 ? (
                  <p className="muted">
                    Nothing on the {stackName.toLowerCase()} yet. Drag a card from your hand onto the <strong>{stackName}</strong> pill, or add an ability reminder below.
                  </p>
                ) : (
                  <ol className="tt-stack-list">
                    {[...stack].reverse().map((item, idx) => {
                      const ctrl = table.seats.find((s) => s.seat === item.controller_seat);
                      const isTop = idx === 0;
                      const canResolve = live && (!isGuided || isTop || item.countered);
                      return (
                        <li key={item.id} className={`tt-stack-item ${item.countered ? "is-countered" : ""} ${isTop ? "is-top" : ""}`}>
                          <div className="tt-stack-item-head">
                            <span className="tt-stack-order">#{stack.length - idx}{isTop ? " · Top" : ""}</span>
                            <strong>{item.label}</strong>
                            {item.countered && <span className="chip bad">Countered</span>}
                          </div>
                          <small className="muted">
                            {ctrl?.display_name ?? `Seat ${item.controller_seat}`}
                            {item.passed_seats.length > 0 && ` · ${item.passed_seats.length}/${table.seats.length} passed`}
                          </small>
                          {item.card && (
                            <button
                              type="button"
                              className="tt-stack-preview-btn"
                              onMouseEnter={(e) => handleHoverStart(e, item.card!.card, item.card!)}
                              onMouseLeave={clearHover}
                              onClick={() => { pinInspect({ card: item.card!.card, entry: item.card!, mine: false }); setStackOpen(false); }}
                            >
                              View card text
                            </button>
                          )}
                          <div className="tt-stack-item-actions">
                            <button
                              type="button"
                              disabled={!live}
                              onClick={() => act({ type: "counter_stack", stack_id: item.id, countered: !item.countered })}
                            >
                              {item.countered ? "Uncounter" : "Counter"}
                            </button>
                            <button
                              type="button"
                              className="primary"
                              disabled={!canResolve}
                              onClick={() => act({ type: "resolve_stack", stack_id: item.id })}
                            >
                              Resolve
                            </button>
                            {item.card && (
                              <button
                                type="button"
                                disabled={!canResolve}
                                onClick={() => act({ type: "resolve_stack", stack_id: item.id, to_zone: table.game === "magic" ? "graveyard" : "trash" })}
                              >
                                To {table.game === "magic" ? "graveyard" : "trash"}
                              </button>
                            )}
                          </div>
                        </li>
                      );
                    })}
                  </ol>
                )}

                <form
                  className="tt-stack-add"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (!abilityText.trim() || !live) return;
                    act({ type: "push_stack", label: abilityText.trim() });
                    setAbilityText("");
                  }}
                >
                  <input
                    placeholder="Add trigger or ability note…"
                    maxLength={80}
                    value={abilityText}
                    onChange={(e) => setAbilityText(e.target.value)}
                  />
                  <button type="submit" disabled={!live || !abilityText.trim()}>Add</button>
                </form>
              </div>
            ) : liveInspected && (
              <div className="tt-inspector">
                <div className="tt-inspector-art">
                  {liveInspected.card.img_url
                    ? <img src={liveInspected.card.img_url} alt={liveInspected.card.name} />
                    : <CardBack />}
                </div>
                <div className="tt-inspector-body">
                  <h3>{liveInspected.card.name}</h3>
                  <p className="muted tt-inspector-type">
                    {[liveInspected.card.supertype, liveInspected.card.type].filter(Boolean).join(" · ")}
                  </p>
                  {liveInspected.card.domains && liveInspected.card.domains.length > 0 && (
                    <Domains domains={liveInspected.card.domains} />
                  )}
                  {cardStatsSummary(liveInspected.card).length > 0 && (
                    <div className="tt-inspector-stats">
                      {cardStatsSummary(liveInspected.card).map((s) => <span key={s} className="chip">{s}</span>)}
                    </div>
                  )}
                  {liveInspected.card.text && (
                    <div className="tt-inspector-text"><CardText text={liveInspected.card.text} /></div>
                  )}

                  {liveInspected.mine && liveInspected.entry && liveInspected.zone && (
                    <div className="tt-inspector-actions">
                      <div className="tt-inspector-btns">
                        <button
                          type="button"
                          disabled={!live}
                          onClick={() => act({
                            type: "tap",
                            zone: liveInspected.zone!,
                            card_id: liveInspected.entry!.instance_id,
                            tapped: !liveInspected.entry!.tapped,
                          })}
                        >
                          {table.game === "riftbound"
                            ? (liveInspected.entry.tapped ? "Ready" : "Exhaust")
                            : (liveInspected.entry.tapped ? "Untap" : "Tap")}
                        </button>
                        <button
                          type="button"
                          className="primary"
                          disabled={!live}
                          onClick={() => {
                            act({
                              type: "push_stack",
                              from_zone: liveInspected.zone!,
                              card_id: liveInspected.entry!.instance_id,
                            });
                            setStackOpen(true);
                          }}
                        >
                          {table.game === "magic" ? "Cast to Stack" : "Play to Chain"}
                        </button>
                        {(liveInspected.zone === "hand" || liveInspected.zone === "sideboard") && (
                          <button
                            type="button"
                            disabled={!live}
                            onClick={() => act({
                              type: "reveal",
                              zone: liveInspected.zone!,
                              card_id: liveInspected.entry!.instance_id,
                              revealed: !liveInspected.entry!.revealed,
                            })}
                          >
                            {liveInspected.entry.revealed ? "Hide" : "Reveal"}
                          </button>
                        )}
                        {(liveInspected.zone === "board" || liveInspected.zone === "battlefield" || liveInspected.zone.startsWith("bf:")) && (
                          <button
                            type="button"
                            disabled={!live}
                            onClick={() => act({
                              type: "flip",
                              zone: liveInspected.zone!,
                              card_id: liveInspected.entry!.instance_id,
                              face_down: !liveInspected.entry!.face_down,
                            })}
                          >
                            {liveInspected.entry.face_down ? "Flip face-up (Reveal)" : "Hide face-down"}
                          </button>
                        )}
                        {table.game === "riftbound" && ((liveInspected.card.energy ?? 0) > 0 || (liveInspected.card.power ?? 0) > 0) && (
                          <button
                            type="button"
                            disabled={!live}
                            title="Automatically exhaust runes for Energy and recycle matching runes for Power"
                            onClick={() => act({
                              type: "auto_pay_runes",
                              energy: liveInspected.card.energy ?? 0,
                              power: liveInspected.card.power ?? 0,
                              domains: liveInspected.card.domains ?? [],
                              label: liveInspected.card.name,
                            })}
                          >
                            Auto-pay ({liveInspected.card.energy ?? 0}E{liveInspected.card.power ? ` / ${liveInspected.card.power}P` : ""})
                          </button>
                        )}
                        {liveInspected.entry.is_token && (
                          <button
                            type="button"
                            className="danger"
                            disabled={!live}
                            onClick={() => {
                              act({
                                type: "remove_token",
                                zone: liveInspected.zone!,
                                card_id: liveInspected.entry!.instance_id,
                              });
                              setInspected(null);
                            }}
                          >
                            Remove token
                          </button>
                        )}
                      </div>

                      <div className="tt-inspector-move">
                        <Select
                          label="Move to"
                          value={moveDest}
                          onChange={setMoveDest}
                          options={destinationOptions}
                        />
                        <button
                          type="button"
                          disabled={!live}
                          onClick={() => act({
                            type: "move",
                            from_zone: liveInspected.zone!,
                            to_zone: moveDest,
                            card_id: liveInspected.entry!.instance_id,
                            position: "bottom",
                          })}
                        >
                          Move
                        </button>
                        {(moveDest === "board" || moveDest === "battlefield" || moveDest.startsWith("bf:")) && (
                          <button
                            type="button"
                            disabled={!live || !canHideAt(moveDest)}
                            title={canHideAt(moveDest)
                              ? "Place face-down so opponents only see a card back until you flip it face-up"
                              : "Guided mode: cards can only be hidden at a battlefield you control"}
                            onClick={() => act({
                              type: "move",
                              from_zone: liveInspected.zone!,
                              to_zone: moveDest,
                              card_id: liveInspected.entry!.instance_id,
                              position: "bottom",
                              face_down: true,
                            })}
                          >
                            Play hidden
                          </button>
                        )}
                      </div>

                      <form
                        className="tt-inspector-counter"
                        onSubmit={(e) => {
                          e.preventDefault();
                          if (!counterName.trim() || !live) return;
                          act({
                            type: "counter",
                            name: counterName.trim(),
                            value: counterVal,
                            zone: liveInspected.zone!,
                            card_id: liveInspected.entry!.instance_id,
                          });
                        }}
                      >
                        <input
                          aria-label="Counter name"
                          value={counterName}
                          maxLength={32}
                          onChange={(e) => setCounterName(e.target.value)}
                        />
                        <input
                          aria-label="Counter value"
                          type="number"
                          value={counterVal}
                          onChange={(e) => setCounterVal(Number(e.target.value))}
                        />
                        <button type="submit" disabled={!live}>Set</button>
                      </form>
                    </div>
                  )}
                </div>
              </div>
            )}
          </aside>
        )}
      </div>

      {/* Hover-to-Enlarge Card Preview */}
      {hover && !dragging && (
        <div
          className={`tt-hover-preview tt-hover-${hover.side} ${hover.card.orientation === "landscape" ? "is-wide" : ""}`}
          role="tooltip"
          aria-hidden="true"
        >
          {hover.card.img_url && (
            <img className="tt-hover-img" src={hover.card.img_url} alt="" />
          )}
          <div className="tt-hover-meta">
            <strong>{hover.card.name}</strong>
            {(hover.card.type || hover.card.supertype) && (
              <small>{[hover.card.supertype, hover.card.type].filter(Boolean).join(" · ")}</small>
            )}
            {cardStatsSummary(hover.card).length > 0 && (
              <div className="tt-hover-stats">
                {cardStatsSummary(hover.card).map((s) => <span key={s} className="chip">{s}</span>)}
              </div>
            )}
            {hover.card.text && <div className="tt-hover-text"><CardText text={hover.card.text} /></div>}
          </div>
        </div>
      )}

      {/* Playmat & Sleeves Picker Modal */}
      {playmatOpen && (
        <PlaymatPicker
          game={table.game}
          currentSeatMat={own?.playmat}
          currentTableMat={table.playmat}
          currentSleeve={own?.sleeve}
          isHost={isHost}
          dimArtwork={dimArtwork}
          onToggleDim={toggleDim}
          onSelect={(pm, scope) => act({ type: "set_playmat", playmat: pm, scope })}
          onSelectSleeve={!isSpectator ? (sleeve) => act({ type: "set_sleeve", sleeve }) : undefined}
          onClose={() => setPlaymatOpen(false)}
        />
      )}

      {/* Pile Viewer Modal (Graveyard / Trash / Exile / Banishment / Sideboard) */}
      {pileModal && (
        <Modal onClose={() => setPileModal(null)} label={`${pileModal.seat.display_name} · ${zoneLabel(pileModal.zone)}`}>
          <div className="tt-pile-modal">
            <h2>{pileModal.seat.display_name} · {zoneLabel(pileModal.zone)}</h2>
            <div className="tt-card-row tt-pile-modal-grid">
              {(pileModal.seat.zones?.[pileModal.zone]?.cards ?? []).length === 0 ? (
                <p className="muted">No cards in this zone.</p>
              ) : (pileModal.seat.zones?.[pileModal.zone]?.cards ?? []).map((entry) => (
                <div key={entry.instance_id} className="tt-pile-modal-item">
                  <TableCardTile
                    entry={entry}
                    zone={pileModal.zone}
                    mine={pileModal.seat.seat === table.your_seat}
                    live={live}
                    game={table.game}
                    selected={liveInspected?.entry?.instance_id === entry.instance_id}
                    onInspect={() => {
                      pinInspect({
                        card: entry.card,
                        entry,
                        zone: pileModal.zone,
                        seat: pileModal.seat.seat,
                        mine: pileModal.seat.seat === table.your_seat,
                      });
                      setPileModal(null);
                    }}
                    onHoverStart={handleHoverStart}
                    onHoverEnd={clearHover}
                  />
                  {pileModal.seat.seat === table.your_seat && live && (
                    <button
                      type="button"
                      className="tt-mini-btn"
                      onClick={() => act({
                        type: "move",
                        from_zone: pileModal.zone,
                        to_zone: "hand",
                        card_id: entry.instance_id,
                        position: "bottom",
                      })}
                    >
                      To hand
                    </button>
                  )}
                </div>
              ))}
            </div>
          </div>
        </Modal>
      )}

      {/* Mulligan Modal */}
      {mulliganOpen && (
        <Modal onClose={() => setMulliganOpen(false)} label="Mulligan">
          {table.game === "riftbound" ? (
            <form
              className="table-form tt-mulligan-modal"
              onSubmit={(e) => {
                e.preventDefault();
                act({ type: "mulligan", card_ids: mulliganPick });
                setMulliganOpen(false);
                setMulliganPick([]);
              }}
            >
              <h2>Riftbound Mulligan</h2>
              <p className="muted">
                Choose up to 2 cards from your hand to set aside. You&apos;ll draw that many new cards first, then recycle the chosen cards to the bottom of your Main Deck in random order.
              </p>
              <div className="tt-mulligan-grid">
                {hand.map((entry) => {
                  const picked = mulliganPick.includes(entry.instance_id);
                  const disabled = !picked && mulliganPick.length >= 2;
                  return (
                    <button
                      key={entry.instance_id}
                      type="button"
                      className={`tt-mulligan-card ${picked ? "is-picked" : ""}`}
                      disabled={disabled}
                      onClick={() => {
                        setMulliganPick((prev) =>
                          prev.includes(entry.instance_id)
                            ? prev.filter((id) => id !== entry.instance_id)
                            : prev.length < 2 ? [...prev, entry.instance_id] : prev,
                        );
                      }}
                    >
                      <span className="tt-mulligan-art">
                        {entry.card.img_url ? <img src={entry.card.img_url} alt={entry.card.name} /> : <CardBack />}
                        {picked && <span className="tt-mulligan-badge">Recycle</span>}
                      </span>
                      <strong>{entry.card.name}</strong>
                    </button>
                  );
                })}
              </div>
              <div className="btns">
                <button type="submit" className="primary" disabled={!live}>
                  {mulliganPick.length === 0
                    ? "Keep hand (0 recycled)"
                    : `Recycle ${mulliganPick.length} & draw ${mulliganPick.length}`}
                </button>
                <button type="button" onClick={() => setMulliganOpen(false)}>Cancel</button>
              </div>
            </form>
          ) : (
            <form
              className="table-form"
              onSubmit={(e) => {
                e.preventDefault();
                act({ type: "mulligan", count: mulliganCount });
                setMulliganOpen(false);
              }}
            >
              <h2>Mulligan</h2>
              <p className="muted">Shuffle your hand back into your {zoneLabel(main)} and draw a fresh hand.</p>
              <div className="row">
                <label htmlFor="mull-count">Draw count</label>
                <input
                  id="mull-count"
                  type="number"
                  min={0}
                  max={(zones[main]?.count ?? 0) + hand.length}
                  value={mulliganCount}
                  onChange={(e) => setMulliganCount(Number(e.target.value))}
                />
              </div>
              <button className="primary" disabled={!live}>Shuffle &amp; draw {mulliganCount}</button>
            </form>
          )}
        </Modal>
      )}

      {/* Activity Drawer Modal */}
      {logOpen && (
        <Modal onClose={() => setLogOpen(false)} label="Table activity">
          <div className="table-log">
            <h2>Table activity</h2>
            <p className="muted">Recent changes visible to you since you opened this table.</p>
            <ol>
              {log.map(({ version, detail }) => (
                <li key={version}><span className="num">#{version}</span><span>{detail}</span></li>
              ))}
            </ol>
          </div>
        </Modal>
      )}

      {/* Spawn Token Modal */}
      {tokenOpen && (
        <Modal onClose={() => setTokenOpen(false)} label="Spawn token">
          <div className="tt-token-modal">
            <h2>Spawn token</h2>
            <div className="tt-token-dest-row">
              <Select
                label="Destination"
                value={tokenDest}
                onChange={setTokenDest}
                options={table.game === "riftbound"
                  ? [
                    { id: "board", label: "Base" },
                    ...battlefields.map((bf) => ({ id: `bf:${bf.id}`, label: bf.name })),
                  ]
                  : [{ id: "battlefield", label: "Battlefield" }]}
              />
              <label className="tt-token-qty">
                <span>Count</span>
                <input
                  type="number"
                  min={1}
                  max={10}
                  value={tokenCount}
                  onChange={(e) => setTokenCount(Math.max(1, Math.min(10, Number(e.target.value) || 1)))}
                />
              </label>
            </div>

            {catalogTokens.length > 0 && (
              <section className="tt-token-catalog">
                <div className="tt-token-catalog-head">
                  <h3>Catalog tokens</h3>
                  <input
                    placeholder="Filter tokens…"
                    value={tokenSearch}
                    onChange={(e) => setTokenSearch(e.target.value)}
                  />
                </div>
                <div className="tt-token-grid">
                  {catalogTokens
                    .filter((t) => !tokenSearch.trim() || t.name.toLowerCase().includes(tokenSearch.trim().toLowerCase()))
                    .map((t) => (
                      <button
                        key={t.id}
                        type="button"
                        className="tt-token-card-btn"
                        disabled={!live}
                        onClick={() => {
                          act({ type: "spawn_token", to_zone: tokenDest, card_id: t.id, count: tokenCount });
                          setTokenOpen(false);
                        }}
                      >
                        <span className="tt-token-art">
                          {t.img_url ? <img src={t.img_url} alt={t.name} /> : <CardBack />}
                        </span>
                        <strong>{t.name}</strong>
                        {t.might != null && <small>Might {t.might}</small>}
                      </button>
                    ))}
                </div>
              </section>
            )}

            <form
              className="tt-token-custom"
              onSubmit={(e) => {
                e.preventDefault();
                if (!customTokenName.trim() || !live) return;
                const parsedMight = customTokenMight.trim() === "" ? undefined : Number(customTokenMight);
                act({
                  type: "spawn_token",
                  to_zone: tokenDest,
                  name: customTokenName.trim(),
                  might: Number.isFinite(parsedMight) ? parsedMight : undefined,
                  text: customTokenText.trim() || undefined,
                  count: tokenCount,
                });
                setTokenOpen(false);
              }}
            >
              <h3>Custom token</h3>
              <div className="tt-token-custom-fields">
                <input
                  required
                  maxLength={60}
                  placeholder="Token name (e.g. Recruit, Treasure, 1/1 Soldier)"
                  value={customTokenName}
                  onChange={(e) => setCustomTokenName(e.target.value)}
                />
                {table.game === "riftbound" && (
                  <input
                    type="number"
                    min={0}
                    max={99}
                    placeholder="Might"
                    value={customTokenMight}
                    onChange={(e) => setCustomTokenMight(e.target.value)}
                  />
                )}
                <input
                  maxLength={200}
                  placeholder="Optional rules text"
                  value={customTokenText}
                  onChange={(e) => setCustomTokenText(e.target.value)}
                />
                <button type="submit" className="primary" disabled={!live || !customTokenName.trim()}>
                  Spawn {tokenCount}×
                </button>
              </div>
            </form>
          </div>
        </Modal>
      )}

      {/* Quick Rules Manual Modal */}
      {rulesOpen && (
        <Modal onClose={() => setRulesOpen(false)} label={`${table.game === "riftbound" ? "Riftbound" : "Magic"} quick rules`}>
          <div className="tt-rules-manual">
            <h2>{table.game === "riftbound" ? "Riftbound" : "Magic: The Gathering"} Quick Manual</h2>
            {table.game === "riftbound" ? (
              <>
                <section>
                  <h3>Opening hand &amp; Mulligan</h3>
                  <p>Each player starts with <strong>4 cards</strong> in hand. Before Turn 1 begins, take up to one <strong>mulligan</strong>: choose up to 2 cards to set aside, draw that many replacements, then recycle the set-aside cards to the bottom of your Main Deck in random order (or click <strong>Keep hand</strong>).</p>
                </section>
                <section>
                  <h3>Turn order</h3>
                  <ol>
                    <li><strong>Awaken</strong>: Ready all your exhausted units, gear, Legend, and runes.</li>
                    <li><strong>Beginning</strong>: Resolve start-of-turn triggers and score 1 point for each battlefield you hold.</li>
                    <li><strong>Channel</strong>: Channel <strong>2 runes</strong> from your Rune Deck into play (the player going last channels <strong>3 runes</strong> on their very first turn).</li>
                    <li><strong>Draw</strong>: Draw <strong>1 card</strong> from your Main Deck (in 3–4 player games, the first player skips their Turn 1 draw).</li>
                    <li><strong>Main</strong>: Play units to your Base, cast spells/gear, move ready units to Battlefields, or hide cards face-down.</li>
                    <li><strong>End</strong>: Clear temporary damage, empty unused Rune Pool energy, and click <strong>Pass turn</strong>.</li>
                  </ol>
                </section>
                <section>
                  <h3>Battlefields &amp; Showdowns</h3>
                  <p>Drag units from your <strong>Base</strong> onto a shared center <strong>Battlefield</strong> to move or contest it. Click <strong>Showdown</strong> in the top bar when both players have units at a battlefield and exchange reactions on the <strong>Chain</strong>. Score 1 point when you conquer or hold a battlefield (first to 8 points wins).</p>
                </section>
                <section>
                  <h3>Hidden cards (face-down)</h3>
                  <p>Cards with <strong>Hidden</strong> can be played face-down at a battlefield you control (or Base in sandbox). Click a card in your hand → choose a destination → click <strong>Play hidden</strong>. Opponents only see a card back until you click the card and choose <strong>Flip face-up (Reveal)</strong> (which also locks Undo).</p>
                </section>
                <section>
                  <h3>Chain &amp; Responses</h3>
                  <p>Drag a spell onto the <strong>Chain</strong> pill (or click <strong>Play to Chain</strong> in the Inspector). Opponents can respond, click <strong>Pass priority</strong>, <strong>Counter</strong>, or <strong>Resolve</strong> top-down (last in, first out).</p>
                </section>
              </>
            ) : (
              <>
                <section>
                  <h3>Turn order</h3>
                  <ol>
                    <li><strong>Beginning</strong>: Untap all permanents (<strong>Untap all</strong>), resolve upkeep triggers, and draw 1 card (<kbd>D</kbd>).</li>
                    <li><strong>Main 1</strong>: Play a land (auto-places in Lands row), cast creatures and spells.</li>
                    <li><strong>Combat</strong>: Declare attackers (tap with double-click or <kbd>T</kbd>), blockers, and assign combat damage.</li>
                    <li><strong>Main 2</strong>: Cast remaining spells or play a land if you haven't yet.</li>
                    <li><strong>End</strong>: Resolve end-step triggers, discard down to 7, and click <strong>Pass turn</strong>.</li>
                  </ol>
                </section>
                <section>
                  <h3>Stack &amp; Face-down cards</h3>
                  <p>Drag spells onto the <strong>Stack</strong> pill (or click <strong>Cast to Stack</strong>) so opponents can counter or respond before resolving. For Morph/Disguise/Cloak/Manifest, use <strong>Play hidden</strong> in the Inspector and <strong>Flip face-up (Reveal)</strong> when turning it over.</p>
                </section>
              </>
            )}
            <section>
              <h3>Guided vs Freeform mode</h3>
              <p><strong>Guided (Strict)</strong> prevents out-of-turn plays (use <strong>Chain/Stack</strong> to respond on an opponent's turn) and highlights helpers like <strong>Start turn</strong>, <strong>Auto-pay</strong> runes, and <strong>Conquer +1</strong>. <strong>Freeform (Sandbox)</strong> lets anyone move any card at any time. The host can switch modes anytime from the top bar.</p>
            </section>
            <section>
              <h3>Tabletop controls</h3>
              <ul>
                <li><strong>Hover</strong> any card for an enlarged preview · <strong>Click</strong> or <kbd>Space</kbd> to pin the Inspector · <kbd>Esc</kbd> to close.</li>
                <li><strong>Drag &amp; drop</strong> cards between Hand, Base/Battlefield rows, Shared Battlefields, Piles, and Stack/Chain.</li>
                <li><strong>Double-click</strong>, hover <strong>Tap/Exhaust</strong> button, or press <kbd>T</kbd> to tap/exhaust directly.</li>
                <li><strong>+ Token</strong> spawns Riftbound catalog tokens or custom tokens directly to Base or a Battlefield (remove them from the Inspector).</li>
                <li><kbd>Ctrl/⌘+Z</kbd> Undoes consecutive public moves (automatically locks after drawing, revealing/flipping, or an opponent's action).</li>
              </ul>
            </section>
          </div>
        </Modal>
      )}
    </div>
  );
}
