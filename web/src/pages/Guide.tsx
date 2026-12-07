import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import type { Card, Guide } from "../types";
import { CardDialog, CardImg, pressable } from "../ui";

export default function GuidePage() {
  const [g, setG] = useState<Guide | null>(null);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<Card | null>(null);
  useEffect(() => { api<Guide>("/guide").then(setG).catch((e) => setErr(e.message)); }, []);
  const keywords = useMemo(() => Object.entries(g?.keywords ?? {}).sort(([a], [b]) => a.localeCompare(b))
    .filter(([k, v]) => !q || `${k} ${v}`.toLowerCase().includes(q.toLowerCase())), [g, q]);
  if (err) return <div className="error">{err}</div>;
  if (!g) return <div className="center muted">Loading…</div>;
  return <div className="guide">
    <div className="page-head">
      <div><h1>How to play</h1><div className="sub">Riftbound in a few minutes. The <a href={g.rules_url} target="_blank" rel="noreferrer">official rules</a> have every detail.</div></div>
    </div>
    <section className="section">
      <div className="section-head"><h2>The basics</h2></div>
      <ul className="points">{g.basics.map((b) => <li key={b}><Point text={b} /></li>)}</ul>
    </section>
    <section className="section">
      <div className="section-head"><h2>Domains and play styles</h2><span className="muted">Your Legend picks two. This is the general flavor; cards vary.</span></div>
      <div className="domain-grid">
        {g.domains.map((d) => <div key={d.name} className="domain" style={{ "--c": `var(--${d.name})` } as React.CSSProperties}>
          <div className="dname"><span className="pdot" />{d.name}</div>
          <div className="dstyle">{d.style}</div>
          {d.examples.length > 0 && <div className="examples">
            {d.examples.map((c) => <div key={c.id} className="ex" title={c.name} {...pressable(() => setOpen(c))}><CardImg card={c} /></div>)}
          </div>}
        </div>)}
      </div>
    </section>
    <section className="section">
      <div className="section-head"><h2>Building a deck</h2></div>
      <ul className="points">{g.deck_rules.flatMap((r) => r.split(/,\s(?![^(]*\))/)).map((r) => <li key={r}>{r.replace(/\.$/, "")}</li>)}</ul>
      <p className="muted">Not sure where to start? On Decks, tap <b>Build for me</b>, pick a Legend and a style, and tune the result with Suggestions and the coach.</p>
    </section>
    <section className="section">
      <div className="section-head"><h2>Keywords</h2><span className="muted">Hover a [Keyword] on any card to see this too.</span></div>
      <input className="search" placeholder="Search keywords" aria-label="Search keywords" value={q} onChange={(e) => setQ(e.target.value)} />
      <dl className="glossary">{keywords.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
    </section>
    {open && <CardDialog card={open} onClose={() => setOpen(null)} />}
  </div>;
}

/** "Setup: draw 4…" shows its lead-in in bold. */
function Point({ text }: { text: string }) {
  const m = text.match(/^([^:.]{2,24}):\s(.*)$/s);
  return m ? <><b>{m[1]}:</b> {m[2]}</> : <>{text}</>;
}
