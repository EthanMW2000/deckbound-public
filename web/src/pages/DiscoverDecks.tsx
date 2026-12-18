import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import type { Card, Deck, Game } from "../types";
import { FORMAT_LABEL } from "../tabletop";
import { CardBack, Domains, Icon, Modal, PillGroup, Select } from "../ui";

interface PreconItem {
  id: string;
  game: Game;
  format: string;
  name: string;
  code: string;
  type: string;
  release_date: string;
  source: string;
  domains?: string[];
  description?: string;
  img_url?: string | null;
}

interface PreconListResponse {
  items: PreconItem[];
  total: number;
  types: string[];
}

interface PreconLine {
  card: Card;
  qty: number;
  zone: string;
  owned: number;
}

interface PreconDetail extends PreconItem {
  legend: Card | null;
  champion: Card | null;
  cards: PreconLine[];
  unmatched: string[];
}

interface CommunityDeck {
  id: string;
  game: Game;
  format: string;
  name: string;
  status: string;
  owner_name: string;
  lead_name: string | null;
  img_url: string | null;
  domains: string[];
  card_count: number;
  is_yours: boolean;
  updated_at: string;
}

type DiscoverSource = "precons" | "meta" | "community";

export function DiscoverDecks({ game }: { game: Game }) {
  const nav = useNavigate();
  const [source, setSource] = useState<DiscoverSource>("precons");
  const [q, setQ] = useState("");
  const [deckType, setDeckType] = useState("");
  const [types, setTypes] = useState<string[]>([]);
  const [precons, setPrecons] = useState<PreconItem[]>([]);
  const [total, setTotal] = useState(0);
  const [community, setCommunity] = useState<CommunityDeck[]>([]);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<PreconDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);

  useEffect(() => {
    setDeckType("");
    setSelectedId(null);
    setDetail(null);
    if (game !== "riftbound" && source === "meta") setSource("precons");
  }, [game]);

  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(async () => {
      setLoading(true);
      setErr("");
      try {
        if (source === "precons") {
          const res = await api<PreconListResponse>("/discover/precons", {
            query: { game, q: q.trim() || undefined, type: deckType || undefined, limit: 48 },
          });
          if (!active) return;
          setPrecons(res.items);
          setTotal(res.total);
          setTypes(res.types);
        } else if (source === "meta") {
          const res = await api<{ items: PreconItem[]; total: number }>("/discover/meta", {
            query: { q: q.trim() || undefined, limit: 48 },
          });
          if (!active) return;
          setPrecons(res.items);
          setTotal(res.total);
          setTypes([]);
        } else {
          const res = await api<CommunityDeck[]>("/discover/community", {
            query: { game, q: q.trim() || undefined, limit: 48 },
          });
          if (!active) return;
          setCommunity(res);
        }
      } catch (e) {
        if (active) setErr((e as Error).message);
      } finally {
        if (active) setLoading(false);
      }
    }, q ? 180 : 0);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [game, source, q, deckType]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    let active = true;
    setDetailLoading(true);
    setErr("");
    api<PreconDetail>(`/discover/precons/${encodeURIComponent(selectedId)}`)
      .then((res) => { if (active) setDetail(res); })
      .catch((e) => { if (active) setErr((e as Error).message); })
      .finally(() => { if (active) setDetailLoading(false); });
    return () => { active = false; };
  }, [selectedId]);

  const importPrecon = async (preconId: string, playtest = false) => {
    setBusyId(preconId);
    setErr("");
    try {
      const created = await api<Deck>(`/discover/precons/${encodeURIComponent(preconId)}/import`, {
        method: "POST",
        body: { status: "idea" },
      });
      if (playtest) {
        const t = await api<{ id: string }>("/tables", {
          method: "POST",
          body: {
            game: created.game,
            format: created.format,
            mode: "any",
            rules_mode: "guided",
            capacity: 1,
            name: `${created.name} · Solo`,
          },
        });
        await api(`/tables/${t.id}/seat`, { method: "PUT", body: { deck_id: created.id } });
        await api(`/tables/${t.id}/start`, { method: "POST" });
        nav(`/table/${t.id}`);
      } else {
        nav(`/decks/${created.id}`);
      }
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusyId(null);
    }
  };

  const cloneCommunity = async (deckId: string) => {
    setBusyId(deckId);
    setErr("");
    try {
      const created = await api<Deck>(`/discover/community/${encodeURIComponent(deckId)}/clone`, {
        method: "POST",
      });
      nav(`/decks/${created.id}`);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusyId(null);
    }
  };

  const groupedZones = detail
    ? (["commander", "main", "rune", "battlefield", "side"] as const)
        .map((z) => ({ zone: z, items: detail.cards.filter((c) => c.zone === z) }))
        .filter((g) => g.items.length > 0)
    : [];

  return (
    <div className="discover-wrap">
      <div className="discover-bar">
        <PillGroup
          label="Discover source"
          value={source}
          onChange={setSource}
          options={
            game === "riftbound"
              ? [
                  { id: "precons", label: "Official Precons" },
                  { id: "meta", label: "Meta & Tournament" },
                  { id: "community", label: "Friends & Server Decks" },
                ]
              : [
                  { id: "precons", label: "Official Precons" },
                  { id: "community", label: "Friends & Server Decks" },
                ]
          }
        />
        <input
          type="search"
          placeholder={
            source === "precons"
              ? "Search precons (Commander, Starter, set code…)"
              : source === "meta"
                ? "Search Regional Top-8 legends or domains…"
                : "Search decks by name, legend, or player…"
          }
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        {source === "precons" && types.length > 1 && (
          <Select
            label="Precon type"
            hideLabel
            value={deckType}
            onChange={setDeckType}
            options={[{ id: "", label: "All types" }, ...types.map((t) => ({ id: t, label: t }))]}
          />
        )}
      </div>

      {err && <div className="error">{err}</div>}
      {loading && <div className="muted">Loading {source === "precons" ? "precons" : source === "meta" ? "tournament meta decks" : "decks"}…</div>}

      {(source === "precons" || source === "meta") && !loading && (
        <>
          {total > precons.length && (
            <div className="muted" style={{ marginBottom: 10 }}>
              Showing {precons.length} of {total} {source === "meta" ? "tournament meta archetypes" : "official precons"} — narrow with search or filter.
            </div>
          )}
          {precons.length === 0 && (
            <div className="empty">
              {source === "meta"
                ? "No tournament meta decks found. Try clearing your search filter."
                : "No matching precons found. Try clearing your search filter."}
            </div>
          )}
          <div className="deck-grid">
            {precons.map((p) => (
              <div key={p.id} className="deck-card discover-card">
                <div className="banner" onClick={() => setSelectedId(p.id)} style={{ cursor: "pointer" }}>
                  {p.img_url ? <img src={p.img_url} alt="" loading="lazy" /> : <CardBack />}
                  <b>{p.name}</b>
                </div>
                <div className="deck-card-body">
                  <p>
                    {p.type}{p.code ? ` · ${p.code}` : ""}{p.release_date ? ` · ${p.release_date.slice(0, 4)}` : ""}
                  </p>
                  {p.description && <p className="muted">{p.description}</p>}
                  <div className="row" style={{ gap: 6, flexWrap: "wrap", marginTop: 8 }}>
                    {p.domains && p.domains.length > 0 && <Domains domains={p.domains} />}
                    <span className="tag blue">{FORMAT_LABEL[p.format as keyof typeof FORMAT_LABEL] ?? p.format}</span>
                  </div>
                  <div className="row" style={{ gap: 6, marginTop: 10 }}>
                    <button type="button" onClick={() => setSelectedId(p.id)}>Preview</button>
                    <button
                      type="button"
                      className="primary"
                      disabled={busyId === p.id}
                      onClick={() => importPrecon(p.id, false)}
                    >
                      <Icon name="plus" />{busyId === p.id ? "Importing…" : "Clone"}
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </>
      )}

      {source === "community" && !loading && (
        <>
          {community.length === 0 && (
            <div className="empty">No decks found on this server yet for this game.</div>
          )}
          <div className="deck-grid">
            {community.map((d) => (
              <div key={d.id} className="deck-card discover-card">
                <div className="banner">
                  {d.img_url ? <img src={d.img_url} alt="" loading="lazy" /> : <CardBack />}
                  <b>{d.name}</b>
                </div>
                <div className="deck-card-body">
                  <p>
                    by {d.owner_name} · {d.card_count} cards
                    {d.lead_name ? ` · ${d.lead_name}` : ""}
                  </p>
                  <div className="row" style={{ gap: 6, flexWrap: "wrap", marginTop: 8 }}>
                    {d.domains.length > 0 && <Domains domains={d.domains} />}
                    <span className="tag blue">{FORMAT_LABEL[d.format as keyof typeof FORMAT_LABEL] ?? d.format}</span>
                    {d.is_yours && <span className="tag">Yours</span>}
                  </div>
                  <div className="row" style={{ gap: 6, marginTop: 10 }}>
                    <button
                      type="button"
                      className="primary"
                      disabled={busyId === d.id}
                      onClick={() => cloneCommunity(d.id)}
                    >
                      <Icon name="plus" />{busyId === d.id ? "Cloning…" : "Clone to My Decks"}
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </>
      )}

      {selectedId && (
        <Modal onClose={() => setSelectedId(null)} label="Precon deck preview">
          <div className="precon-modal">
            {detailLoading && <div className="muted">Loading decklist…</div>}
            {!detailLoading && detail && (
              <>
                <div className="precon-modal-head">
                  <div>
                    <h2>{detail.name}</h2>
                    <div className="muted">
                      {detail.type}{detail.code ? ` · ${detail.code}` : ""}{detail.release_date ? ` · ${detail.release_date}` : ""} · {detail.source}
                    </div>
                  </div>
                  <div className="row" style={{ gap: 8 }}>
                    <button
                      type="button"
                      disabled={busyId === detail.id}
                      onClick={() => importPrecon(detail.id, true)}
                    >
                      Playtest solo
                    </button>
                    <button
                      type="button"
                      className="primary"
                      disabled={busyId === detail.id}
                      onClick={() => importPrecon(detail.id, false)}
                    >
                      <Icon name="plus" />{busyId === detail.id ? "Importing…" : "Clone to My Decks"}
                    </button>
                  </div>
                </div>
                {detail.description && <p className="muted">{detail.description}</p>}
                {err && <div className="error">{err}</div>}
                {detail.legend && (
                  <div className="muted" style={{ marginBottom: 8 }}>
                    Legend: <b>{detail.legend.clean_name}</b>
                    {detail.champion && <> · Champion: <b>{detail.champion.clean_name}</b></>}
                  </div>
                )}
                <div className="precon-card-list">
                  {groupedZones.map((g) => (
                    <div key={g.zone} className="precon-zone">
                      <h4>{g.zone} ({g.items.reduce((s, i) => s + i.qty, 0)})</h4>
                      <ul>
                        {g.items.map((line) => (
                          <li key={`${g.zone}-${line.card.id}`}>
                            <span><b>{line.qty}×</b> {line.card.clean_name}</span>
                            <span className={line.owned >= line.qty ? "tag green" : "muted"}>
                              {line.owned >= line.qty ? "Owned" : `${line.owned}/${line.qty}`}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
                {detail.unmatched.length > 0 && (
                  <div className="muted" style={{ marginTop: 8 }}>
                    {detail.unmatched.length} card(s) not yet in local catalog (run Magic catalog sync to match all).
                  </div>
                )}
              </>
            )}
          </div>
        </Modal>
      )}
    </div>
  );
}
