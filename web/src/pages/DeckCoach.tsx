import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import { api } from "../api";
import type { Deck, Turn, Zone } from "../types";
import { Icon } from "../ui";

type ChangeLine = { card_id: string; name: string; zone: Zone; qty: number };
type Change = { op: "add" | "remove" | "swap"; add: ChangeLine | null; remove: ChangeLine | null };
type Proposal = { revision: string; changes: Change[] };
type CoachTurn = Turn & { proposal?: Proposal; applied?: number[] };
type CoachReply = Proposal & { reply: string };
type Applied = { deck: Deck; revision: string };
const ZONE_LABEL: Record<Zone, string> = {
  main: "Main deck", rune: "Runes", battlefield: "Battlefields", side: "Sideboard", commander: "Commander",
};

function ChangeRow({ line, add }: { line: ChangeLine; add: boolean }) {
  return <span className={add ? "good" : "bad"}>{add ? "+" : "−"}{line.qty} × {line.name}
    <small className="muted"> · {ZONE_LABEL[line.zone]}</small></span>;
}

export default function DeckCoach({ deck, saving, applying, beginApply, onApplied, endApply }: {
  deck: Deck; saving: boolean; applying: boolean; beginApply: () => boolean;
  onApplied: (deck: Deck) => void; endApply: () => void;
}) {
  const [turns, setTurns] = useState<CoachTurn[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [applyError, setApplyError] = useState<{ turn: number; detail: string } | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { if (turns.length) end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }); }, [turns.length]);
  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 120)}px`;
  }, [text]);
  const reset = () => {
    if (busy || applying) return;
    setTurns([]); setText(""); setErr(""); setApplyError(null);
  };
  const ask = async (message: string) => {
    if (!message.trim() || busy || applying || saving) return;
    setBusy(true); setErr(""); setText("");
    const history = turns;
    setTurns([...history, { role: "user", content: message }]);
    try {
      const r = await api<CoachReply>(`/decks/${deck.id}/coach`, {
        method: "POST", body: { message, history: history.slice(-30).map(({ role, content }) => ({ role, content })) },
      });
      setTurns((t) => [...t, { role: "assistant", content: r.reply, proposal: { revision: r.revision, changes: r.changes } }]);
    } catch (e) { setErr((e as Error).message); setTurns(history); setText(message); }
    finally { setBusy(false); }
  };

  const apply = async (turn: number, proposal: Proposal, indices: number[]) => {
    if (applying || saving || busy || !indices.length || !beginApply()) return;
    setApplyError(null);
    const strip = (line: ChangeLine | null) => line && { card_id: line.card_id, zone: line.zone, qty: line.qty };
    try {
      const changes = indices.map((index) => {
        const { op, add, remove } = proposal.changes[index];
        return { op, add: strip(add), remove: strip(remove) };
      });
      const r = await api<Applied>(`/decks/${deck.id}/coach/apply`, { method: "POST", body: { changes, revision: proposal.revision } });
      onApplied(r.deck);
      setTurns((all) => all.map((t, i) => i === turn ? {
        ...t, applied: [...(t.applied ?? []), ...indices], proposal: { ...proposal, revision: r.revision },
      } : t));
    } catch (e) { setApplyError({ turn, detail: (e as Error).message }); }
    finally { endApply(); }
  };

  const starters = deck.game === "magic"
    ? ["What are this deck's weaknesses?", "Suggest upgrades from cards we own", "How's my mana curve and ramp?",
      "What removal or interaction am I missing?"]
    : ["What are this deck's weaknesses?", "Suggest swaps from cards we own", "How should I mulligan?",
      "Fill the deck to 40 with cards we own"];
  return <div className="panel chat">
    <div className="chat-head">
      <h2><Icon name="spark" />Deck coach</h2>
      {turns.length > 0 && <button type="button" className="link" disabled={busy || applying} onClick={reset}>New chat</button>}
    </div>
    <div className="log">
      {turns.length === 0 && <>
        <p className="muted" style={{ margin: 0, fontSize: 14 }}>Ask Claude about this list and the cards in your workspace. Review any suggested changes before applying them.</p>
        <div className="starters">{starters.map((s) => <button key={s} disabled={saving} onClick={() => void ask(s)}>{s}</button>)}</div>
      </>}
      {turns.map((t, i) => {
        const proposal = t.proposal;
        const pending = proposal?.changes.flatMap((_, index) => t.applied?.includes(index) ? [] : [index]) ?? [];
        return <div key={i} className={`msg ${t.role}`}>
          {t.role === "assistant" ? <div className="coach-markdown">
            <ReactMarkdown skipHtml disallowedElements={["img"]}>{t.content}</ReactMarkdown>
          </div> : t.content}
          {proposal && proposal.changes.length > 0 && <section className="coach-proposal">
            <h3>Proposed deck changes</h3>
            <ol>{proposal.changes.map((change, index) => <li key={index}>
              <div>{change.remove && <ChangeRow line={change.remove} add={false} />}
                {change.add && <ChangeRow line={change.add} add />}</div>
              {t.applied?.includes(index) ? <span className="chip good">Applied</span>
                : <button type="button" disabled={applying || saving || busy} onClick={() => void apply(i, proposal, [index])}>Apply</button>}
            </li>)}</ol>
            {pending.length > 0 && <button type="button" className="primary" disabled={applying || saving || busy}
              onClick={() => void apply(i, proposal, pending)}>Apply {pending.length === proposal.changes.length ? "all" : "remaining"}</button>}
            {applyError?.turn === i && <div className="error" role="alert">{applyError.detail}</div>}
          </section>}
        </div>;
      })}
      {busy && <div className="typing" aria-label="Thinking"><i /><i /><i /></div>}
      {err && <div className="error" role="alert">{err}</div>}
      <div ref={end} />
    </div>
    <form className="composer" onSubmit={(e) => { e.preventDefault(); void ask(text); }}>
      <textarea ref={inputRef} rows={1} placeholder="Message" aria-label="Ask about this deck" value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            void ask(text);
          }
        }} />
      <button className="primary" disabled={busy || applying || saving || !text.trim()}>Send</button>
    </form>
  </div>;
}
