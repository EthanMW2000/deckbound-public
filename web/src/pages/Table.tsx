import { useEffect } from "react";
import { Link, useParams } from "react-router-dom";
import { FORMAT_LABEL, GAME_LABEL, MODE_LABEL, useTableSocket } from "../tabletop";
import { TableBoard } from "./TableBoard";
import { TableWaitingRoom } from "./TableLobby";

function TableRoom({ id }: { id: string }) {
  const { table, connection, error, log, send } = useTableSocket(id);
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
        {table && <span className="chip">{table.seats.length}/{table.capacity} seats</span>}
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
  </div>;
}

export default function Table() {
  const { id } = useParams();
  return id ? <TableRoom key={id} id={id} /> : null;
}
