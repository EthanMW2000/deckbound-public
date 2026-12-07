import { useState } from "react";
import { api, token } from "../api";
import type { Me, Person } from "../types";
import { CardBack, Legal, Logo } from "../ui";

export default function Login({ onSignedIn }: { onSignedIn: (m: Me, p: Person[]) => void }) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [f, setF] = useState({ username: "", password: "", display_name: "", signup_code: "" });
  const [err, setErr] = useState("");
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    try {
      const body = mode === "login" ? { username: f.username, password: f.password } : f;
      const r = await api<{ token: string; user: Me }>(`/auth/${mode}`, { method: "POST", body });
      token.set(r.token);
      onSignedIn(r.user, await api<Person[]>("/people"));
    } catch (x) {
      setErr((x as Error).message);
    }
  };

  return <div className="auth">
    <div className="auth-art" aria-hidden="true">
      <div className="fan"><CardBack /><CardBack /><CardBack /></div>
      <div className="tag"><h2>One binder for the two of you.</h2>
        <p>Track every Riftbound card you own, who owns it and which deck it's sleeved in.</p></div>
    </div>
    <div className="auth-side">
      <div className="auth-form">
        <form onSubmit={submit}>
          <div className="brand"><Logo /><span className="word">Deckbound</span></div>
          <h1>{mode === "login" ? "Welcome back" : "Create your account"}</h1>
          <p className="lede">{mode === "login" ? "Sign in to your shared collection." : "You'll need the sign-up code."}</p>
          <input placeholder="Username" aria-label="Username" autoComplete="username" value={f.username} onChange={set("username")} />
          {mode === "signup" && <input placeholder="Your name (shown on cards)" aria-label="Your name" value={f.display_name} onChange={set("display_name")} />}
          <input placeholder="Password" aria-label="Password" type="password" autoComplete={mode === "login" ? "current-password" : "new-password"}
            value={f.password} onChange={set("password")} />
          {mode === "signup" && <input placeholder="Sign-up code" aria-label="Sign-up code" value={f.signup_code} onChange={set("signup_code")} />}
          {err && <div className="error">{err}</div>}
          <button className="primary">{mode === "login" ? "Sign in" : "Create account"}</button>
          <button type="button" className="link" onClick={() => setMode(mode === "login" ? "signup" : "login")}>
            {mode === "login" ? "New here? Create an account" : "Have an account? Sign in"}
          </button>
        </form>
      </div>
      <Legal />
    </div>
  </div>;
}
