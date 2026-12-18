import { useState } from "react";
import type { Game } from "../types";
import { PLAYMATS, SLEEVES, playmatOption } from "../tabletop";
import { Modal } from "../ui";

export function PlaymatPicker({
  game,
  currentSeatMat,
  currentTableMat,
  currentSleeve,
  isHost,
  dimArtwork,
  onToggleDim,
  onSelect,
  onSelectSleeve,
  onClose,
}: {
  game: Game;
  currentSeatMat: string | null | undefined;
  currentTableMat: string | null | undefined;
  currentSleeve?: string | null;
  isHost: boolean;
  dimArtwork: boolean;
  onToggleDim: (dim: boolean) => void;
  onSelect: (playmat: string | null, scope: "seat" | "table") => void;
  onSelectSleeve?: (sleeve: string) => void;
  onClose: () => void;
}) {
  const [scope, setScope] = useState<"seat" | "table">("seat");
  const activeId = (scope === "table" ? currentTableMat : (currentSeatMat ?? currentTableMat)) ?? null;
  const activeOpt = playmatOption(activeId, game);
  const activeSleeve = currentSleeve || "obsidian";

  return <Modal onClose={onClose} label="Choose playmat and sleeves">
    <div className="pm-modal">
      <div className="pm-head">
        <div>
          <span className="table-eyebrow">Table surface</span>
          <h2>Playmat &amp; sleeves</h2>
          <p className="muted">Native high-resolution artwork with a dark scrim so cards stay readable.</p>
        </div>
        {isHost && <div className="btns pm-scope" role="group" aria-label="Playmat scope">
          <button type="button" className={scope === "seat" ? "primary" : ""} onClick={() => setScope("seat")}>My seat</button>
          <button type="button" className={scope === "table" ? "primary" : ""} onClick={() => setScope("table")}>Table default</button>
        </div>}
      </div>
      <div className="pm-grid">
        {PLAYMATS.map((pm) => {
          const selected = activeOpt.id === pm.id;
          return <button
            key={pm.id}
            type="button"
            className={`pm-swatch ${selected ? "selected" : ""}`}
            aria-pressed={selected}
            onClick={() => onSelect(pm.id, scope)}
          >
            <div
              className={`pm-thumb ${pm.img ? "" : "pm-thumb-felt"}`}
              style={pm.img ? { backgroundImage: `linear-gradient(180deg, rgba(25,19,16,.2), rgba(25,19,16,.68)), url(${pm.img})` } : undefined}
            >
              <span className="pm-mini-card" aria-hidden="true" />
              <span className="pm-mini-card pm-mini-card-2" aria-hidden="true" />
              {selected && <span className="chip good pm-active-chip">Active</span>}
            </div>
            <div className="pm-meta">
              <strong>{pm.name}</strong>
              <small>{pm.subtitle}</small>
            </div>
          </button>;
        })}
      </div>
      {onSelectSleeve && (
        <div className="pm-sleeves">
          <span className="table-eyebrow">My card sleeves</span>
          <div className="pm-sleeve-row" role="group" aria-label="Card sleeve color">
            {SLEEVES.map((s) => (
              <button
                key={s.id}
                type="button"
                className={`pm-sleeve-btn ${activeSleeve === s.id ? "selected" : ""}`}
                aria-pressed={activeSleeve === s.id}
                onClick={() => onSelectSleeve(s.id)}
              >
                <span className="pm-sleeve-dot" style={{ background: s.swatch }} aria-hidden="true" />
                <span>{s.name}</span>
              </button>
            ))}
          </div>
        </div>
      )}
      <div className="pm-foot">
        <label className="pm-dim-toggle">
          <input type="checkbox" checked={dimArtwork} onChange={(e) => onToggleDim(e.target.checked)} />
          <span>Extra contrast scrim (local preference)</span>
        </label>
        <button type="button" className="primary" onClick={onClose}>Done</button>
      </div>
    </div>
  </Modal>;
}
