import { useState } from "react";
import type { Game } from "../types";
import { PLAYMATS, playmatOption } from "../tabletop";
import { Modal } from "../ui";

export function PlaymatPicker({
  game,
  currentSeatMat,
  currentTableMat,
  isHost,
  dimArtwork,
  onToggleDim,
  onSelect,
  onClose,
}: {
  game: Game;
  currentSeatMat: string | null | undefined;
  currentTableMat: string | null | undefined;
  isHost: boolean;
  dimArtwork: boolean;
  onToggleDim: (dim: boolean) => void;
  onSelect: (playmat: string | null, scope: "seat" | "table") => void;
  onClose: () => void;
}) {
  const [scope, setScope] = useState<"seat" | "table">("seat");
  const activeId = (scope === "table" ? currentTableMat : (currentSeatMat ?? currentTableMat)) ?? null;
  const activeOpt = playmatOption(activeId, game);

  return <Modal onClose={onClose} label="Choose playmat">
    <div className="pm-modal">
      <div className="pm-head">
        <div>
          <span className="table-eyebrow">Table surface</span>
          <h2>Playmat artwork</h2>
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
