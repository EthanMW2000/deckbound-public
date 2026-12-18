import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import { FORMAT_LABEL, GAME_LABEL, MODE_LABEL, useTableSocket } from "../tabletop";
import { Modal } from "../ui";
import { TableBoard } from "./TableBoard";
import { TableWaitingRoom } from "./TableLobby";

function TableRoom({ id }: { id: string }) {
  const { table, connection, error, log, send } = useTableSocket(id);
  const navigate = useNavigate();
  const [confirmClose, setConfirmClose] = useState(false);
  const [closing, setClosing] = useState(false);
  const [closeError, setCloseError] = useState("");
  const live = connection === "live";
  const waiting = table?.status === "lobby";
  const started = table?.status === "started";

  useEffect(() => {
    if (!waiting || !live) return;
    const refresh = () => { if (document.visibilityState === "visible") send({ type: "refresh" }); };
    const timer = window.setInterval(refresh, 15000);
    window.addEventListener("focus", refresh);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", refresh);
    };
  }, [waiting, live, send]);

  const handleCloseTable = async () => {
    if (!table || closing) return;
    setClosing(true);
    setCloseError("");
    try {
      await api(`/tables/${encodeURIComponent(table.id)}`, { method: "DELETE" });
      setConfirmClose(false);
      navigate("/decks");
    } catch (e) {
      setCloseError(e instanceof Error ? e.message : "Could not close table.");
      setClosing(false);
    }
  };

  const status = { connecting: "Connecting…", live: "Live", offline: "Reconnecting…", closed: "Disconnected" }[connection];
  return <div className={`table-room ${started ? "table-room-live" : ""}`}>
    <header className="table-room-head">
      <div className="table-room-heading">
        <Link className="table-back-link" to="/decks">← Decks</Link>
        <div>
          <span className="table-eyebrow">{started ? "Match in progress" : "Tabletop"}</span>
          <h1>{table?.name ?? "Tabletop"}</h1>
          {table && <p className="muted">{GAME_LABEL[table.game]} · {FORMAT_LABEL[table.format]} · {MODE_LABEL[table.mode]}</p>}
        </div>
      </div>
      <div className="row">
        <span className={`chip ${live ? "good" : "gold"}`} role="status">{status}</span>
        {table?.is_spectator && <span className="chip gold">Spectating</span>}
        {table && <span className="chip">{table.seats.length}/{table.capacity} seats</span>}
        {table && (table.spectators?.length ?? 0) > 0 && (
          <span className="chip">{table.spectators!.length} watching</span>
        )}
        {table && !table.is_spectator && table.host_seat === table.your_seat && (
          <button type="button" className="danger" onClick={() => { setCloseError(""); setConfirmClose(true); }}>
            Close table
          </button>
        )}
      </div>
    </header>
    {error && <div className="table-alert error" role="alert">{error}</div>}
    {table && (waiting
      ? <TableWaitingRoom table={table} live={live} refresh={() => send({ type: "refresh" })} />
      : <TableBoard table={table} live={live} log={log} send={send} />)}
    {table && waiting && <section className="table-panel table-log" aria-labelledby="table-log-title">
      <h2 id="table-log-title">Table activity</h2>
      <p className="muted">Recent changes visible to you since you opened this table.</p>
      <ol>{log.map(({ version, detail }) => <li key={version}><span className="num">#{version}</span><span>{detail}</span></li>)}</ol>
    </section>}
    {confirmClose && table && (
      <Modal label="Close tabletop session" onClose={() => { if (!closing) setConfirmClose(false); }}>
        <h2>Close tabletop session?</h2>
        <p className="muted">
          This permanently deletes <strong>{table.name}</strong> and disconnects all seated players.
        </p>
        {closeError && <div className="table-alert error" role="alert">{closeError}</div>}
        <div className="btns" style={{ marginTop: 14, justifyContent: "flex-end" }}>
          <button type="button" disabled={closing} onClick={() => setConfirmClose(false)}>Cancel</button>
          <button type="button" className="danger" disabled={closing} onClick={handleCloseTable}>
            {closing ? "Closing…" : "Close table"}
          </button>
        </div>
      </Modal>
    )}
  </div>;
}

export default function Table() {
  const { id } = useParams();
  return id ? <TableRoom key={id} id={id} /> : null;
}
