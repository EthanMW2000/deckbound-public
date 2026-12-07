import React, { useEffect, useRef, useState } from "react";
import { api, loadGuide } from "./api";
import type { Card, DeckSummary } from "./types";
import { useApp } from "./App";

export const DOMAINS = ["Fury", "Calm", "Mind", "Body", "Chaos", "Order"];
export const TYPES = ["Unit", "Spell", "Gear", "Legend", "Rune", "Battlefield"];

/** Props that make a div act like a button for keyboard users too. */
export function pressable(onPress: () => void) {
  return {
    role: "button" as const, tabIndex: 0, onClick: onPress,
    onKeyDown: (e: React.KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPress(); } },
  };
}

const ICONS: Record<string, React.ReactNode> = {
  collection: <><rect x="7" y="3" width="13" height="17" rx="2" /><path d="M4 7v12a2 2 0 0 0 2 2h10" /></>,
  cards: <><rect x="3" y="3" width="7" height="9" rx="1.5" /><rect x="14" y="3" width="7" height="9" rx="1.5" /><rect x="3" y="15" width="7" height="6" rx="1.5" /><rect x="14" y="15" width="7" height="6" rx="1.5" /></>,
  decks: <><path d="m12 3 9 5-9 5-9-5 9-5Z" /><path d="m3 13 9 5 9-5" /><path d="m3 17.5 9 5 9-5" opacity=".5" /></>,
  activity: <path d="M3 12h4l3-8 4 16 3-8h4" />,
  search: <><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></>,
  plus: <path d="M12 5v14M5 12h14" />,
  minus: <path d="M5 12h14" />,
  close: <path d="M6 6l12 12M18 6 6 18" />,
  logout: <><path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3" /><path d="M10 17l-5-5 5-5M5 12h11" /></>,
  spark: <path d="M12 3l1.9 5.6L19.5 10l-5.6 1.9L12 17.5l-1.9-5.6L4.5 10l5.6-1.4L12 3ZM19 16l.8 2.2 2.2.8-2.2.8L19 22l-.8-2.2-2.2-.8 2.2-.8L19 16Z" />,
  bulb: <><path d="M9 18h6M10 21h4" /><path d="M12 3a6 6 0 0 0-3.6 10.8c.7.6 1.1 1.3 1.1 2.2h5c0-.9.4-1.6 1.1-2.2A6 6 0 0 0 12 3Z" /></>,
  check: <path d="m5 12.5 4.5 4.5L19 7.5" />,
  book: <><path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2V5Z" /><path d="M4 19a2 2 0 0 1 2-2h13" /><path d="M9 7h6" /></>,
};

export function Icon({ name }: { name: keyof typeof ICONS }) {
  return <svg className="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{ICONS[name]}</svg>;
}

export function Logo() {
  return <svg className="mark" viewBox="0 0 32 32" aria-hidden="true">
    <defs>
      <linearGradient id="lg-gold" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#f6dc9b" /><stop offset="1" stopColor="#d9a441" /></linearGradient>
    </defs>
    <rect x="4" y="6" width="16" height="22" rx="3" fill="#2a2e44" transform="rotate(-12 12 17)" />
    <rect x="11" y="3" width="16" height="22" rx="3" fill="url(#lg-gold)" transform="rotate(8 19 14)" />
    <path d="M19.6 9.5l1.3 3.7 3.7 1.3-3.7 1.3-1.3 3.7-1.3-3.7-3.7-1.3 3.7-1.3 1.3-3.7Z" fill="#1d1505" transform="rotate(8 19 14)" />
  </svg>;
}

export function Legal() {
  return <footer className="legal">
    Deckbound was created under Riot Games' "Legal Jibber Jabber" policy using assets owned by Riot Games. Riot Games
    does not endorse or sponsor this project. Card data and prices from RiftHunt.
  </footer>;
}

export function Domains({ domains }: { domains: string[] }) {
  return <span className="doms">{domains.filter((d) => d !== "Colorless").map((d) => (
    <span key={d} className="dom" title={d} style={{ background: `var(--${d})` }} />))}</span>;
}

export const money = (v: number | null | undefined) => (v == null ? "—" : `$${v.toFixed(2)}`);

export function CardImg({ card, className = "" }: { card: Card; className?: string }) {
  return <img src={card.img_url} alt={card.name} loading="lazy"
    className={`cardimg ${card.orientation === "landscape" ? "landscape" : ""} ${className}`} />;
}

export function CardBack() {
  return <div className="card-back"><Logo /></div>;
}

/** A card shown as art first: the image, optional corner chips, then a short caption. */
export function CardTile({ card, onOpen, corner, children }:
  { card: Card; onOpen: () => void; corner?: React.ReactNode; children?: React.ReactNode }) {
  return <div className="tile" {...pressable(onOpen)}>
    <div className="art"><CardImg card={card} />{corner && <div className="corner">{corner}</div>}</div>
    <div className="meta">{children}</div>
  </div>;
}

export function useKeywords() {
  const [keywords, setKeywords] = useState<Record<string, string>>({});
  useEffect(() => { loadGuide().then((g) => setKeywords(g.keywords)).catch(() => undefined); }, []);
  return keywords;
}

/** [Keyword] and [Keyword 2] spans get their glossary meaning as a tooltip. */
function withKeywords(text: string, keywords: Record<string, string>) {
  const bits = text.split(/(\[[A-Z][\w-]*(?: \d+)?\])/g);
  return bits.map((b, i) => {
    const k = i % 2 ? b.slice(1, -1).replace(/ \d+$/, "") : "";
    return k && keywords[k] ? <abbr key={i} className="kw" title={keywords[k]} tabIndex={0}>{b}</abbr> : b;
  });
}

/** Card rules text with :rb_*: tokens drawn as small symbols. */
export function CardText({ text }: { text: string }) {
  const keywords = useKeywords();
  const parts = text.split(/:rb_(\w+):/g);
  return <div className="cardtext">{parts.map((p, i) => {
    if (i % 2 === 0) return <React.Fragment key={i}>{withKeywords(p, keywords)}</React.Fragment>;
    const energy = p.match(/^energy_(\d+)$/);
    if (energy) return <span key={i} className="sym energy" title={`${energy[1]} energy`}>{energy[1]}</span>;
    const rune = p.match(/^rune_(\w+)$/);
    if (rune) {
      const d = rune[1][0].toUpperCase() + rune[1].slice(1);
      const label = d === "Rainbow" ? "Any-domain rune" : `${d} rune`;
      return <span key={i} className="sym rune" title={label} aria-label={label} style={{ "--c": `var(--${d}, var(--Colorless))` } as React.CSSProperties}>{d}</span>;
    }
    return <span key={i} className="sym">{p.replace(/_/g, " ")}</span>;
  })}</div>;
}

const HUES = [38, 200, 330, 150, 265, 15, 95];
export function personColor(id: string | null | undefined) {
  if (!id) return "var(--surface-3)";
  let h = 0;
  for (const ch of id) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return `hsl(${HUES[h % HUES.length]} 75% 66%)`;
}

export function Avatar({ id, name, large = false }: { id: string | null | undefined; name: string | null | undefined; large?: boolean }) {
  return <span className={`avatar ${large ? "lg" : ""} ${id ? "" : "none"}`} style={{ background: personColor(id) }} title={name ?? "Unassigned"}>
    {(name ?? "?").trim().charAt(0).toUpperCase() || "?"}
  </span>;
}

export function OwnerChip({ id, name }: { id: string | null; name: string | null }) {
  return <span className="chip"><span className="pdot" style={{ background: id ? personColor(id) : "var(--faint)" }} />{name ?? "Unassigned"}</span>;
}

export function useDecks() {
  const [decks, setDecks] = useState<DeckSummary[]>([]);
  useEffect(() => { api<DeckSummary[]>("/decks").then(setDecks).catch(() => undefined); }, []);
  return decks;
}

export function PersonSelect({ value, onChange, allowNone = false }:
  { value: string; onChange: (v: string) => void; allowNone?: boolean }) {
  const { people } = useApp();
  return <select value={value} onChange={(e) => onChange(e.target.value)}>
    {allowNone && <option value="">Unassigned</option>}
    {people.map((p) => <option key={p.id} value={p.id}>{p.display_name}</option>)}
  </select>;
}

export function DeckSelect({ value, onChange, decks, none = "Binder (no deck)" }:
  { value: string; onChange: (v: string) => void; decks: DeckSummary[]; none?: string }) {
  return <select value={value} onChange={(e) => onChange(e.target.value)}>
    <option value="">{none}</option>
    {decks.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
  </select>;
}

export function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="field"><span>{label}</span>{children}</label>;
}

export function Modal({ onClose, children }: { onClose: () => void; children: React.ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { box.current?.focus(); }, []);
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { window.removeEventListener("keydown", k); document.body.style.overflow = overflow; };
  }, [onClose]);
  return <div className="modal-bg" onClick={onClose}>
    <div className="modal" role="dialog" aria-modal="true" tabIndex={-1} ref={box} onClick={(e) => e.stopPropagation()}>
      <button className="icon close" aria-label="Close" onClick={onClose}><Icon name="close" /></button>
      {children}
    </div>
  </div>;
}

/** Big card art beside its facts and whatever actions the caller passes. */
export function CardDialog({ card, onClose, children }: { card: Card; onClose: () => void; children?: React.ReactNode }) {
  const d = card.domains.find((x) => x !== "Colorless");
  return <Modal onClose={onClose}>
    <div className="big" style={{ "--glow": d ? `var(--${d})` : "transparent" } as React.CSSProperties}>
      <CardImg card={card} />
      <div className="body">
        <CardFacts card={card} />
        {children}
      </div>
    </div>
  </Modal>;
}

export function CardFacts({ card }: { card: Card }) {
  return <div className="facts">
    <h2>{card.name}</h2>
    <div className="chips">
      {card.domains.filter((d) => d !== "Colorless").map((d) => <span key={d} className="chip"><span className="pdot" style={{ background: `var(--${d})` }} />{d}</span>)}
      <span className="chip">{card.type}{card.supertype ? ` · ${card.supertype}` : ""}</span>
      {card.rarity && <span className="chip">{card.rarity}</span>}
      {card.energy != null && <span className="chip gold">{card.energy} energy</span>}
      {card.might != null && <span className="chip">{card.might} might</span>}
    </div>
    {card.text && <CardText text={card.text} />}
    <dl>
      <dt>Set</dt><dd>{card.set_name} #{card.num}{card.variant && card.variant !== "base" ? ` · ${card.variant}` : ""}</dd>
      <dt>Price</dt><dd>{money(card.price)}{card.price_foil != null ? ` · foil ${money(card.price_foil)}` : ""}</dd>
      {card.tags.length > 0 && <><dt>Tags</dt><dd>{card.tags.join(", ")}</dd></>}
    </dl>
  </div>;
}
