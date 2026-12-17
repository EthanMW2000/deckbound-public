import type { AdminWorkspace, Game, Guide, Invite } from "./types";

const TOKEN_KEY = "deckbound.token";

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export const token = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string | null) => (t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY)),
};

type ApiQuery = { game?: Game } & Record<string, unknown>;

export async function api<T>(path: string, opts: { method?: string; body?: unknown; query?: ApiQuery } = {}): Promise<T> {
  const q = opts.query
    ? "?" + new URLSearchParams(Object.entries(opts.query).filter(([, v]) => v !== "" && v !== undefined && v !== null && v !== false)
        .map(([k, v]) => [k, String(v)])).toString()
    : "";
  const headers: Record<string, string> = {};
  const t = token.get();
  if (t) headers.Authorization = `Bearer ${t}`;
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  const r = await fetch(`/api${path}${q}`, {
    method: opts.method ?? "GET", headers, body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  if (r.status === 401 && t) {
    token.set(null);
    window.location.reload();
  }
  if (!r.ok) {
    let msg = r.statusText;
    try {
      const j = await r.json();
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch { /* not json */ }
    throw new ApiError(r.status, msg);
  }
  return (r.status === 204 ? undefined : await r.json()) as T;
}

let guideReq: Promise<Guide> | null = null;
/** The guide, fetched once per page load (keywords never change). */
export function loadGuide(): Promise<Guide> {
  guideReq ??= api<Guide>("/guide").catch((e) => { guideReq = null; throw e; });
  return guideReq;
}

export function clearGuide() {
  guideReq = null;
}

export const adminWorkspaces = {
  list: () => api<AdminWorkspace[]>("/admin/workspaces"),
  setCoach: (id: string, enabled: boolean) => api<AdminWorkspace>(
    `/admin/workspaces/${id}`, { method: "PATCH", body: { ai_coach_enabled: enabled } }),
};

export function invites(siteAdmin: boolean) {
  const path = siteAdmin ? "/admin/invites" : "/workspace/invites";
  return {
    list: () => api<Invite[]>(path),
    create: (label: string, kind: "personal" | "new_household") => api<Invite & { code: string }>(
      path, { method: "POST", body: siteAdmin ? { label, workspace_kind: kind } : { label } },
    ),
    revoke: (id: string) => api(`${path}/${id}`, { method: "DELETE" }),
  };
}
