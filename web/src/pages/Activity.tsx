import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import type { Activity } from "../types";
import { useApp } from "../App";
import { Avatar } from "../ui";

function dayLabel(d: Date) {
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const day = new Date(d); day.setHours(0, 0, 0, 0);
  const diff = Math.round((today.getTime() - day.getTime()) / 86400000);
  if (diff === 0) return "Today";
  if (diff === 1) return "Yesterday";
  return d.toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric", year: day.getFullYear() === today.getFullYear() ? undefined : "numeric" });
}

export default function ActivityPage() {
  const { people } = useApp();
  const [rows, setRows] = useState<Activity[]>([]);
  useEffect(() => { api<Activity[]>("/activity").then(setRows); }, []);
  const days = useMemo(() => {
    const out: { label: string; rows: Activity[] }[] = [];
    for (const a of rows) {
      const label = dayLabel(new Date(a.at));
      if (out[out.length - 1]?.label !== label) out.push({ label, rows: [] });
      out[out.length - 1].rows.push(a);
    }
    return out;
  }, [rows]);
  const idOf = (who: string) => people.find((p) => p.display_name === who)?.id ?? who;
  return <>
    <div className="page-head"><div><h1>Activity</h1><div className="sub">Who added, moved and built what.</div></div></div>
    <div className="feed">
      {days.map((d) => <section key={d.label} className="day">
        <h3>{d.label}</h3>
        <div className="events">{d.rows.map((a, i) => <div key={i} className="event">
          <Avatar id={idOf(a.who)} name={a.who} />
          <div className="what"><b>{a.who}</b> {a.message}</div>
          <time dateTime={a.at} title={new Date(a.at).toLocaleString()}>{new Date(a.at).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}</time>
        </div>)}</div>
      </section>)}
      {rows.length === 0 && <div className="empty">Nothing yet.</div>}
    </div>
  </>;
}
