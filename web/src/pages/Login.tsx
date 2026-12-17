import { useEffect, useRef, useState } from "react";
import { api, token } from "../api";
import type { Me, Person } from "../types";
import { CardBack, Legal, Logo } from "../ui";

const OIDC_ERRORS: Record<string, string> = {
  cancelled: "SSO sign-in was cancelled.",
  no_account: "No Deckbound account matches your SSO login.",
  invalid_state: "SSO sign-in expired. Try again.",
  discovery_failed: "Could not reach the SSO provider.",
};

export default function Login({ onSignedIn }: { onSignedIn: (m: Me, p: Person[]) => void }) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [f, setF] = useState({ username: "", password: "", display_name: "", signup_code: "" });
  const [err, setErr] = useState("");
  const [sso, setSso] = useState<{ enabled: boolean; name: string }>({ enabled: false, name: "SSO" });
  const [ssoBusy, setSsoBusy] = useState(false);
  const signedInRef = useRef(onSignedIn);
  signedInRef.current = onSignedIn;
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });

  useEffect(() => {
    api<{ enabled: boolean; name: string }>("/auth/oidc/config")
      .then(setSso)
      .catch(() => undefined);

    const hash = window.location.hash.replace(/^#/, "");
    if (!hash) return;
    const params = new URLSearchParams(hash);
    const code = params.get("oidc");
    const oidcErr = params.get("oidc_error");
    if (!code && !oidcErr) return;
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
    if (oidcErr) {
      setErr(OIDC_ERRORS[oidcErr] ?? "SSO sign-in failed. Try again.");
      return;
    }
    if (code) {
      setSsoBusy(true);
      api<{ token: string; user: Me }>("/auth/oidc/exchange", { method: "POST", body: { code } })
        .then(async (r) => {
          token.set(r.token);
          signedInRef.current(r.user, await api<Person[]>("/people"));
        })
        .catch((x) => {
          token.set(null);
          setErr((x as Error).message);
          setSsoBusy(false);
        });
    }
  }, []);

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
      <div className="auth-tagline"><h2>Your cards. Your decks.</h2>
        <p>Track every Riftbound card you own, who owns it and which deck it's sleeved in.</p></div>
    </div>
    <div className="auth-side">
      <div className="auth-form">
        <form onSubmit={submit}>
          <div className="brand"><Logo /><span className="word">Deckbound</span></div>
          <h1>{mode === "login" ? "Welcome back" : "Create your account"}</h1>
          <p className="lede">{mode === "login" ? "Sign in to your collection." : "You'll need an invite code."}</p>
          {mode === "login" && sso.enabled && <>
            <a className="sso-btn" href="/api/auth/oidc/start" aria-disabled={ssoBusy}>
              {ssoBusy ? "Signing in…" : `Sign in with ${sso.name}`}
            </a>
            <div className="auth-divider"><span>or use a local account</span></div>
          </>}
          <input placeholder="Username" aria-label="Username" autoComplete="username" value={f.username} onChange={set("username")} />
          {mode === "signup" && <input placeholder="Your name (shown on cards)" aria-label="Your name" value={f.display_name} onChange={set("display_name")} />}
          <input placeholder="Password" aria-label="Password" type="password" autoComplete={mode === "login" ? "current-password" : "new-password"}
            value={f.password} onChange={set("password")} />
          {mode === "signup" && <input placeholder="Invite code" aria-label="Invite code"
            autoComplete="off" autoCapitalize="none" autoCorrect="off" spellCheck={false}
            value={f.signup_code} onChange={set("signup_code")} />}
          {err && <div className="error">{err}</div>}
          <button className="primary" disabled={ssoBusy}>{mode === "login" ? "Sign in" : "Create account"}</button>
          <button type="button" className="link" onClick={() => { setErr(""); setMode(mode === "login" ? "signup" : "login"); }}>
            {mode === "login" ? "New here? Create an account" : "Have an account? Sign in"}
          </button>
        </form>
      </div>
      <Legal />
    </div>
  </div>;
}
