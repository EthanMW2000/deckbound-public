import { createContext, useContext, useEffect, useState } from "react";
import { Link, NavLink, Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { api, clearGuide, token } from "./api";
import type { Me, Person } from "./types";
import Login from "./pages/Login";
import Cards from "./pages/Cards";
import Collection from "./pages/Collection";
import Decks from "./pages/Decks";
import DeckEditor from "./pages/DeckEditor";
import ActivityPage from "./pages/Activity";
import GuidePage from "./pages/Guide";
import Invites from "./pages/Invites";
import Admin from "./pages/Admin";
import Table from "./pages/Table";
import { ActionMenu, Avatar, Icon, Legal, Logo } from "./ui";

type Ctx = { me: Me; people: Person[] };
const AppCtx = createContext<Ctx>(null!);
export const useApp = () => useContext(AppCtx);

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const [loading, setLoading] = useState(!!token.get());
  const nav = useNavigate();

  useEffect(() => {
    if (!token.get()) return;
    Promise.all([api<Me>("/me"), api<Person[]>("/people")])
      .then(([m, p]) => { setMe(m); setPeople(p); })
      .catch(() => token.set(null))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <div className="center muted">Loading…</div>;
  if (!me) return <Login onSignedIn={(m, p) => { setMe(m); setPeople(p); }} />;

  const household = me.workspace.kind === "household";
  const invitePartner = me.capabilities.manage_invites && !household;

  const signOut = async () => {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    token.set(null);
    clearGuide();
    setPeople([]);
    setMe(null);
  };

  return (
    <AppCtx.Provider value={{ me, people }}>
      <header className="app-header">
        <Link to="/collection" className="brand"><Logo /><span className="word">Deckbound</span></Link>
        <nav className="tabs">
          <NavLink to="/collection"><Icon name="collection" />Collection</NavLink>
          <NavLink to="/cards"><Icon name="cards" />Cards</NavLink>
          <NavLink to="/decks"><Icon name="decks" />Decks</NavLink>
          <NavLink to="/activity"><Icon name="activity" />Activity</NavLink>
          <NavLink to="/guide"><Icon name="book" />Guide</NavLink>
          {me.capabilities.manage_invites && household && <NavLink to="/invites"><Icon name="plus" />Household</NavLink>}
        </nav>
        <div className="me">
          <span className="tag workspace" title="Workspace">{me.workspace.name}</span>
          <ActionMenu label={`Account: ${me.display_name}`} className="account"
            trigger={<><Avatar id={me.user_id} name={me.display_name} /><span className="who">{me.display_name}</span></>}
            actions={[...(invitePartner ? [{ id: "invites", label: "Invite a partner" }] : []),
              ...(me.is_admin ? [{ id: "admin", label: "Admin" }] : []),
              { id: "activity", label: "Activity" }, { id: "guide", label: "Guide" },
              { id: "signout", label: "Sign out", separatorBefore: true }]}
            onAction={(id) => { if (id === "signout") void signOut(); else nav(`/${id}`); }} />
        </div>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Navigate to="/collection" replace />} />
          <Route path="/collection" element={<Collection />} />
          <Route path="/cards" element={<Cards />} />
          <Route path="/decks" element={<Decks />} />
          <Route path="/decks/:id" element={<DeckEditor />} />
          {me.capabilities.tabletop !== false && <Route path="/table/:id" element={<Table />} />}
          <Route path="/activity" element={<ActivityPage />} />
          <Route path="/guide" element={<GuidePage />} />
          {me.capabilities.manage_invites && <Route path="/invites" element={<Invites />} />}
          {me.is_admin && <Route path="/admin" element={<Admin />} />}
          <Route path="*" element={<Navigate to="/collection" replace />} />
        </Routes>
      </main>
      <Legal />
    </AppCtx.Provider>
  );
}
