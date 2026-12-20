import { logHttp } from "./activity";
// The deployed API's plumbing: base URL, JSON requests and the sandbox session. lib/backend.ts builds on it.
import type { SolverEvent, Venue } from "./types";

export interface LayoutResponse {
  status: "ok" | "no_room" | "no_warmth" | "invalid";
  message: string;
  metrics: Record<string, number>;
  symmetric: boolean;
  venue: Venue;
  events: SolverEvent[];
  check: { ok: boolean; problems: string[] } | null;
}

export class SolverUnavailable extends Error {}

/** The API answered with an error status. */
export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) { super(message); this.status = status; }
}

export const API = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "");
export const deployed = !!API;

export async function request<T>(url: string, method: string, body?: unknown, token?: string): Promise<T> {
  let r: Response;
  const t0 = performance.now();
  try {
    r = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    logHttp(method, url, "offline", Math.round(performance.now() - t0));
    throw new SolverUnavailable("offline");
  }
  logHttp(method, url, r.status, Math.round(performance.now() - t0));
  if (!API && (r.status === 502 || r.status === 504 || r.status === 404)) throw new SolverUnavailable(String(r.status));
  const data = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  if (!r.ok) throw new ApiError(data.error ?? `HTTP ${r.status}`, r.status);
  return data as T;
}

// --- the deployed sandbox ------------------------------------------------------------------------------------------
export interface Sandbox { token: string; event_id: string; expires_at: number; ws_url?: string | null }
const KEY = "shaadi.sandbox";

export async function sandbox(): Promise<Sandbox> {
  const saved = sessionStorage.getItem(KEY);
  if (saved) {
    const s = JSON.parse(saved) as Sandbox;
    if (s.expires_at * 1000 > Date.now() + 60_000 && "ws_url" in s) return s;
  }
  const s = await request<Sandbox>(`${API}/sandbox`, "POST", {});
  sessionStorage.setItem(KEY, JSON.stringify(s));
  return s;
}
