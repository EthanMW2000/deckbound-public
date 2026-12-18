import React, { useEffect, useId, useState } from "react";
import {
  Button as AriaButton, Dialog, Group, Header, Input, Label, ListBox, ListBoxItem, ListBoxSection, Menu, MenuItem, MenuTrigger,
  Modal as AriaModal, ModalOverlay, NumberField, Popover, Select as AriaSelect, SelectValue, Separator, Tab, TabList, TabPanel,
  Tabs, ToggleButton, ToggleButtonGroup,
} from "react-aria-components";
import type { Key } from "react-aria-components";
import { api, loadGuide } from "./api";
import type { Card, DeckSummary, Game } from "./types";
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
  chevron: <path d="m6 9 6 6 6-6" />,
  more: <><circle cx="5" cy="12" r="1.2" /><circle cx="12" cy="12" r="1.2" /><circle cx="19" cy="12" r="1.2" /></>,
  book: <><path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2V5Z" /><path d="M4 19a2 2 0 0 1 2-2h13" /><path d="M9 7h6" /></>,
};

export function Icon({ name }: { name: keyof typeof ICONS }) {
  return <svg className="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{ICONS[name]}</svg>;
}

export function Logo() {
  const gradId = `lg-copper-${useId()}`;
  return <svg className="mark" viewBox="0 0 32 32" aria-hidden="true">
    <defs>
      <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#f6c09b" /><stop offset="1" stopColor="#b9714a" /></linearGradient>
    </defs>
    <rect x="4" y="6" width="16" height="22" rx="3" fill="#77554b" transform="rotate(-12 12 17)" />
    <rect x="11" y="3" width="16" height="22" rx="3" fill={`url(#${gradId})`} transform="rotate(8 19 14)" />
    <path d="M19.6 9.5l1.3 3.7 3.7 1.3-3.7 1.3-1.3 3.7-1.3-3.7-3.7-1.3 3.7-1.3 1.3-3.7Z" fill="#1d1505" transform="rotate(8 19 14)" />
  </svg>;
}

export function Legal() {
  return <footer className="legal">
    Deckbound was created under Riot Games' "Legal Jibber Jabber" policy using assets owned by Riot Games. Riot Games
    does not endorse or sponsor this project. Card data and prices from RiftHunt.
  </footer>;
}

const hue = (d: string) => ({ "--domain": `var(--${d}, var(--Colorless))` } as React.CSSProperties);

/** Riftbound domains and Magic colors as labeled tags in their own hue; `compact` keeps only the dot. */
export function Domains({ domains, compact = false }: { domains: string[]; compact?: boolean }) {
  const shown = domains.filter((d) => d !== "Colorless");
  if (!shown.length) return null;
  return <span className={`doms ${compact ? "compact" : ""}`}>{shown.map((d) => (
    <span key={d} className="domain-tag" title={d} style={hue(d)}>{compact ? <span className="sr-only">{d}</span> : d}</span>))}</span>;
}

export const money = (v: number | null | undefined) => (v == null ? "—" : `$${v.toFixed(2)}`);

export function CardImg({ card, className = "" }: { card: Card; className?: string }) {
  return <img src={card.img_url} alt={card.name} loading="lazy"
    className={`cardimg ${card.orientation === "landscape" ? "landscape" : ""} ${className}`} />;
}

export function CardBack({ sleeve }: { sleeve?: string | null } = {}) {
  return <div className={`card-back${sleeve ? ` sleeve-${sleeve}` : ""}`}><Logo /></div>;
}

/** A card shown as art first: the image, optional corner chips, then a short caption.
 * `actions` sit over the bottom of the art but outside the pressable tile, so using them never opens the card. */
export function CardTile({ card, onOpen, corner, actions, children }:
  { card: Card; onOpen: () => void; corner?: React.ReactNode; actions?: React.ReactNode; children?: React.ReactNode }) {
  const tile = <div className="tile" {...pressable(onOpen)}>
    <div className="art"><CardImg card={card} />{corner && <div className="corner">{corner}</div>}</div>
    <div className="meta">{children}</div>
  </div>;
  if (!actions) return tile;
  return <div className="tile-box">
    {tile}
    <div className={`tile-actions ${card.orientation === "landscape" ? "landscape" : ""}`}>{actions}</div>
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

export function useDecks(game: Game = "riftbound") {
  const [decks, setDecks] = useState<DeckSummary[]>([]);
  useEffect(() => {
    let active = true;
    api<DeckSummary[]>("/decks", { query: { game } }).then((data) => { if (active) setDecks(data); }).catch(() => undefined);
    return () => { active = false; };
  }, [game]);
  return decks.filter((deck) => deck.game === game);
}

export type Option = { id: string; label: string; disabled?: boolean; group?: string };
const NONE = "__none__";
const toKey = (v: string) => v === "" ? NONE : v;
const fromKey = (k: Key) => k === NONE ? "" : String(k);

/** React Aria select: label, typeahead, keyboard and a styled popover list. */
export function Select({ label, value, onChange, options, hideLabel = false, disabled = false, className = "", title }: {
  label: string; value: string; onChange: (v: string) => void; options: Option[];
  hideLabel?: boolean; disabled?: boolean; className?: string; title?: string;
}) {
  const groups = [...new Set(options.map((o) => o.group ?? ""))];
  const item = (o: Option) => <ListBoxItem key={toKey(o.id)} id={toKey(o.id)} textValue={o.label} className="option">
    {({ isSelected }) => <><span>{o.label}</span>{isSelected && <Icon name="check" />}</>}
  </ListBoxItem>;
  return <AriaSelect className={`field select ${className}`} selectedKey={toKey(value)} isDisabled={disabled}
    onSelectionChange={(k) => { if (k != null) onChange(fromKey(k)); }}
    disabledKeys={options.filter((o) => o.disabled).map((o) => toKey(o.id))} aria-label={hideLabel ? label : undefined}>
    {!hideLabel && <Label>{label}</Label>}
    <AriaButton className="select-btn" aria-describedby={undefined}><SelectValue className="select-value" /><Icon name="chevron" /></AriaButton>
    {title && <span className="sr-only">{title}</span>}
    <Popover className="popover" offset={4}>
      <ListBox className="listbox">
        {groups.length > 1 ? groups.map((g) => <ListBoxSection key={g || NONE} id={`group-${g || NONE}`}>
          <Header className="listbox-head">{g}</Header>{options.filter((o) => (o.group ?? "") === g).map(item)}
        </ListBoxSection>) : options.map(item)}
      </ListBox>
    </Popover>
  </AriaSelect>;
}

/** React Aria number field with decrement and increment buttons. Clearing the input reports NaN. */
export function Stepper({ label, value, onChange, min, max, hideLabel = false, disabled = false, className = "" }: {
  label: string; value: number; onChange: (v: number) => void; min?: number; max?: number;
  hideLabel?: boolean; disabled?: boolean; className?: string;
}) {
  return <NumberField className={`field stepper ${className}`} value={value} onChange={onChange} minValue={min} maxValue={max}
    isDisabled={disabled} isWheelDisabled aria-label={hideLabel ? label : undefined} formatOptions={{ useGrouping: false, maximumFractionDigits: 0 }}>
    {!hideLabel && <Label>{label}</Label>}
    <Group className="step">
      <AriaButton slot="decrement"><Icon name="minus" /></AriaButton>
      <Input />
      <AriaButton slot="increment"><Icon name="plus" /></AriaButton>
    </Group>
  </NumberField>;
}

/** Tabs whose single panel holds the content for the selected tab. */
export function PageTabs<T extends string>({ label, tabs, value, onChange, children, className = "" }: {
  label: string; tabs: { id: T; label: string }[]; value: T; onChange: (v: T) => void; children: React.ReactNode; className?: string;
}) {
  return <Tabs className={`page-tabs ${className}`} selectedKey={value} onSelectionChange={(k) => onChange(String(k) as T)}>
    <TabList className="tab-list" aria-label={label}>{tabs.map((t) => <Tab key={t.id} id={t.id} className="tab">{t.label}</Tab>)}</TabList>
    <TabPanel id={value} className="tab-panel">{children}</TabPanel>
  </Tabs>;
}

/** An interactive filter pill. Status badges stay plain `.tag` spans. */
export function Pill({ selected, onChange, children, className = "" }:
  { selected: boolean; onChange: (v: boolean) => void; children: React.ReactNode; className?: string }) {
  return <ToggleButton className={`pill ${className}`} isSelected={selected} onChange={onChange}>
    {selected && <Icon name="check" />}{children}
  </ToggleButton>;
}

/** Single choice from a row of pills. */
export function PillGroup<T extends string>({ label, value, onChange, options, className = "" }: {
  label: string; value: T; onChange: (v: T) => void; options: { id: T; label: React.ReactNode; textValue?: string }[]; className?: string;
}) {
  return <ToggleButtonGroup className={`pill-group ${className}`} aria-label={label} selectionMode="single" disallowEmptySelection
    selectedKeys={[value]} onSelectionChange={(keys) => { const [k] = [...keys]; if (k != null) onChange(String(k) as T); }}>
    {options.map((o) => <ToggleButton key={o.id} id={o.id} className="pill" aria-label={o.textValue}>{o.label}</ToggleButton>)}
  </ToggleButtonGroup>;
}

export type MenuAction = { id: string; label: string; danger?: boolean; separatorBefore?: boolean };

/** A button that opens a React Aria menu of actions. */
export function ActionMenu({ label, trigger, actions, onAction, disabled = false, className = "" }: {
  label: string; trigger: React.ReactNode; actions: MenuAction[]; onAction: (id: string) => void; disabled?: boolean; className?: string;
}) {
  return <MenuTrigger>
    <AriaButton className={`menu-btn ${className}`} aria-label={label} isDisabled={disabled}>{trigger}</AriaButton>
    <Popover className="popover" placement="bottom end" offset={6}>
      <Menu className="menu" onAction={(k) => onAction(String(k))}>
        {actions.flatMap((a) => [
          ...(a.separatorBefore ? [<Separator key={`${a.id}-sep`} className="menu-sep" />] : []),
          <MenuItem key={a.id} id={a.id} className={`option ${a.danger ? "danger" : ""}`}>{a.label}</MenuItem>,
        ])}
      </Menu>
    </Popover>
  </MenuTrigger>;
}

export function PersonSelect({ value, onChange, allowNone = false, label = "Owner", hideLabel = false, disabled = false }:
  { value: string; onChange: (v: string) => void; allowNone?: boolean; label?: string; hideLabel?: boolean; disabled?: boolean }) {
  const { people } = useApp();
  return <Select label={label} hideLabel={hideLabel} disabled={disabled} value={value} onChange={onChange}
    options={[...(allowNone ? [{ id: "", label: "Unassigned" }] : []), ...people.map((p) => ({ id: p.id, label: p.display_name }))]} />;
}

export function DeckSelect({ value, onChange, decks, none = "Binder (no deck)", label = "Where" }:
  { value: string; onChange: (v: string) => void; decks: DeckSummary[]; none?: string; label?: string }) {
  return <Select label={label} value={value} onChange={onChange}
    options={[{ id: "", label: none }, ...decks.map((d) => ({ id: d.id, label: d.name }))]} />;
}

export function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="field"><span>{label}</span>{children}</label>;
}

export function Modal({ onClose, children, label = "Dialog" }: { onClose: () => void; children: React.ReactNode; label?: string }) {
  return <ModalOverlay className="modal-bg" isOpen isDismissable onOpenChange={(open) => { if (!open) onClose(); }}>
    <AriaModal className="modal">
      <Dialog className="dialog" aria-label={label}>
        <AriaButton className="icon close" aria-label="Close" onPress={onClose}><Icon name="close" /></AriaButton>
        {children}
      </Dialog>
    </AriaModal>
  </ModalOverlay>;
}

/** Big card art beside its facts and whatever actions the caller passes. */
export function CardDialog({ card, onClose, children }: { card: Card; onClose: () => void; children?: React.ReactNode }) {
  const d = card.domains.find((x) => x !== "Colorless");
  return <Modal onClose={onClose} label={card.name}>
    <div className="big" style={{ "--glow": d ? `var(--${d})` : "transparent" } as React.CSSProperties}>
      <CardImg card={card} />
      <div className="body">
        <span className="eyebrow">{card.set_name}{card.game === "magic" ? " · Magic" : " · Riftbound"}</span>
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
      <Domains domains={card.domains} />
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
