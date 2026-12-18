import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import type { Card, Deck, Game } from "../types";
import { CardBack, Domains, Icon, Select } from "../ui";

interface SealedSet {
  code: string;
  name: string;
  count: number;
}

interface SealedPack {
  pack_number: number;
  cards: Card[];
}

interface SealedPoolItem {
  card: Card;
  qty: number;
}

interface SealedOpenResponse {
  game: Game;
  set_code: string;
  set_name: string;
  packs: SealedPack[];
  pool: SealedPoolItem[];
}

export function SealedOpener({ game }: { game: Game }) {
  const nav = useNavigate();
  const [sets, setSets] = useState<SealedSet[]>([]);
  const [setCode, setSetCode] = useState("");
  const [packCount, setPackCount] = useState("6");
  const [result, setResult] = useState<SealedOpenResponse | null>(null);
  const [view, setView] = useState<"packs" | "pool">("packs");
  const [selected, setSelected] = useState<Record<string, number>>({});
  const [opening, setOpening] = useState(false);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    setResult(null);
    setSelected({});
    setSetCode("");
    setErr("");
    let active = true;
    api<SealedSet[]>("/sealed/sets", { query: { game } })
      .then((res) => {
        if (!active) return;
        setSets(res);
        if (res.length > 0) setSetCode(res[0].code);
      })
      .catch((e) => { if (active) setErr((e as Error).message); });
    return () => { active = false; };
  }, [game]);

  const openPacks = async () => {
    setOpening(true);
    setErr("");
    try {
      const res = await api<SealedOpenResponse>("/sealed/open", {
        method: "POST",
        body: { game, set_code: setCode, packs: Number(packCount) },
      });
      setResult(res);
      setSelected({});
      setView("packs");
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setOpening(false);
    }
  };

  const toggleCard = (item: SealedPoolItem, delta: number) => {
    setSelected((prev) => {
      const cur = prev[item.card.id] ?? 0;
      const next = Math.max(0, Math.min(item.qty, cur + delta));
      if (next === 0) {
        const copy = { ...prev };
        delete copy[item.card.id];
        return copy;
      }
      return { ...prev, [item.card.id]: next };
    });
  };

  const selectedCount = Object.values(selected).reduce((a, b) => a + b, 0);

  const saveDeck = async (playtest: boolean) => {
    if (!result) return;
    setSaving(true);
    setErr("");
    try {
      const format = game === "magic" ? "constructed" : "standard";
      const deck = await api<Deck>("/decks", {
        method: "POST",
        body: {
          name: `Sealed · ${result.set_name}`,
          status: "idea",
          game,
          format,
        },
      });
      const sourceItems = selectedCount > 0
        ? result.pool
            .filter((p) => (selected[p.card.id] ?? 0) > 0)
            .map((p) => ({ card: p.card, qty: selected[p.card.id] }))
        : result.pool;

      const lines = sourceItems
        .filter((p) => p.card.type !== "Legend")
        .map((p) => ({
          card_id: p.card.id,
          qty: p.qty,
          zone: p.card.type === "Rune"
            ? "rune"
            : p.card.type === "Battlefield"
              ? "battlefield"
              : "main",
        }));
      const legend = sourceItems.find((p) => p.card.type === "Legend")?.card.id ?? null;

      await api(`/decks/${deck.id}`, {
        method: "PUT",
        body: {
          name: deck.name,
          status: "idea",
          legend_id: legend,
          cards: lines,
        },
      });

      if (playtest) {
        const t = await api<{ id: string }>("/tables", {
          method: "POST",
          body: {
            game,
            format,
            mode: "any",
            rules_mode: "freeform",
            capacity: 1,
            name: `${deck.name} · Solo`,
          },
        });
        await api(`/tables/${t.id}/seat`, { method: "PUT", body: { deck_id: deck.id } });
        await api(`/tables/${t.id}/start`, { method: "POST" });
        nav(`/table/${t.id}`);
      } else {
        nav(`/decks/${deck.id}`);
      }
    } catch (e) {
      setErr((e as Error).message);
      setSaving(false);
    }
  };

  return (
    <div className="discover-wrap">
      <div className="discover-bar">
        <Select
          label="Set"
          hideLabel
          value={setCode}
          onChange={setSetCode}
          options={[
            { id: "", label: "All sets (Chaos Sealed)" },
            ...sets.map((s) => ({ id: s.code, label: `${s.name} (${s.code.toUpperCase()})` })),
          ]}
        />
        <Select
          label="Packs"
          hideLabel
          value={packCount}
          onChange={setPackCount}
          options={[
            { id: "3", label: "3 packs" },
            { id: "6", label: "6 packs (Standard Sealed)" },
            { id: "8", label: "8 packs" },
          ]}
        />
        <button type="button" className="primary" disabled={opening} onClick={openPacks}>
          <Icon name="spark" /> {opening ? "Opening…" : result ? "Crack new pool" : "Open packs"}
        </button>
        {result && (
          <>
            <button type="button" className={view === "packs" ? "primary" : ""} onClick={() => setView("packs")}>
              By pack ({result.packs.length})
            </button>
            <button type="button" className={view === "pool" ? "primary" : ""} onClick={() => setView("pool")}>
              Full pool ({result.pool.reduce((a, b) => a + b.qty, 0)})
            </button>
            <button type="button" disabled={saving} onClick={() => saveDeck(false)}>
              {saving ? "Saving…" : selectedCount > 0 ? `Save selected (${selectedCount})` : "Save pool as deck"}
            </button>
            <button type="button" className="primary" disabled={saving} onClick={() => saveDeck(true)}>
              Playtest solo
            </button>
          </>
        )}
      </div>

      {err && <div className="error">{err}</div>}
      {!result && !opening && (
        <div className="empty">
          Pick a set and click <strong>Open packs</strong> to crack a virtual Sealed pool with friends and save or playtest a deck.
        </div>
      )}

      {result && view === "packs" && (
        <div style={{ display: "grid", gap: 18 }}>
          {result.packs.map((pack) => (
            <section key={pack.pack_number}>
              <h3 style={{ margin: "0 0 8px" }}>Pack {pack.pack_number} · {pack.cards.length} cards</h3>
              <div className="grid">
                {pack.cards.map((c, idx) => (
                  <div key={`${pack.pack_number}-${c.id}-${idx}`} className="tile">
                    <div className="art">
                      {c.img_url ? <img src={c.img_url} alt={c.name} loading="lazy" className="cardimg" /> : <CardBack />}
                      {c.rarity && <div className="corner"><span className="chip">{c.rarity}</span></div>}
                    </div>
                    <div className="meta">
                      <b>{c.name}</b>
                      <small className="muted">{c.type}</small>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          ))}
        </div>
      )}

      {result && view === "pool" && (
        <div className="grid">
          {result.pool.map((item) => {
            const picked = selected[item.card.id] ?? 0;
            return (
              <div key={item.card.id} className="tile">
                <div className="art" onClick={() => toggleCard(item, picked < item.qty ? 1 : -picked)} style={{ cursor: "pointer" }}>
                  {item.card.img_url ? <img src={item.card.img_url} alt={item.card.name} loading="lazy" className="cardimg" /> : <CardBack />}
                  <div className="corner">
                    <span className={`chip ${picked > 0 ? "good" : ""}`}>
                      {picked > 0 ? `${picked}/${item.qty} in deck` : `${item.qty}×`}
                    </span>
                  </div>
                </div>
                <div className="meta">
                  <b>{item.card.name}</b>
                  <div className="row" style={{ gap: 6, marginTop: 4 }}>
                    {item.card.domains && item.card.domains.length > 0 && <Domains domains={item.card.domains} compact />}
                    <button type="button" onClick={() => toggleCard(item, -1)} disabled={picked === 0}>−</button>
                    <button type="button" onClick={() => toggleCard(item, 1)} disabled={picked >= item.qty}>+</button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
