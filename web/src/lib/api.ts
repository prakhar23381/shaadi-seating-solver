// Calls to the solvers.
// - Deployed (VITE_API_URL set): a sandbox copy of the demo wedding on AWS. Layout runs in the API Lambda; seating
//   runs through Step Functions and is polled until the run finishes.
// - Development (no VITE_API_URL): scripts/dev_api.py through Vite's /api proxy.
import type { Instance, SolverEvent, Venue } from "./types";

export interface LayoutResponse {
  status: "ok" | "no_room" | "no_warmth" | "invalid";
  message: string;
  metrics: Record<string, number>;
  symmetric: boolean;
  venue: Venue;
  events: SolverEvent[];
  check: { ok: boolean; problems: string[] } | null;
}

export interface SolveResponse {
  status: string;
  events: SolverEvent[];
}

export class SolverUnavailable extends Error {}

const API = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "");
export const deployed = !!API;

async function request<T>(url: string, method: string, body?: unknown, token?: string): Promise<T> {
  let r: Response;
  try {
    r = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new SolverUnavailable("offline");
  }
  if (!API && (r.status === 502 || r.status === 504 || r.status === 404)) throw new SolverUnavailable(String(r.status));
  const data = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  if (!r.ok) throw new Error(data.error ?? `HTTP ${r.status}`);
  return data as T;
}

// --- the deployed sandbox ------------------------------------------------------------------------------------------
interface Sandbox { token: string; event_id: string; expires_at: number }
const KEY = "shaadi.sandbox";

async function sandbox(): Promise<Sandbox> {
  const saved = sessionStorage.getItem(KEY);
  if (saved) {
    const s = JSON.parse(saved) as Sandbox;
    if (s.expires_at * 1000 > Date.now() + 60_000) return s;
  }
  const s = await request<Sandbox>(`${API}/sandbox`, "POST", {});
  sessionStorage.setItem(KEY, JSON.stringify(s));
  return s;
}

const venueForSolver = (v: Venue): Venue => ({ ...v, backdrop: null });
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function layoutOnAws(inst: Instance, save: boolean): Promise<LayoutResponse & { instance_version: number }> {
  const s = await sandbox();
  const ev = await request<{ event: { instance_version: number } }>(`${API}/events/${s.event_id}`, "GET", undefined, s.token);
  return request(`${API}/events/${s.event_id}/layout`, "POST",
                 { venue: venueForSolver(inst.venue), layout: inst.layout, save, expected_version: ev.event.instance_version },
                 s.token);
}

async function solveOnAws(inst: Instance): Promise<SolveResponse> {
  const s = await sandbox();
  await layoutOnAws(inst, true);                         // the tables being seated are the ones on screen
  const { run_id } = await request<{ run_id: string }>(`${API}/events/${s.event_id}/solve`, "POST",
                                                       { seeds: [1], fresh: true, trigger: "venue editor" }, s.token);
  for (let i = 0; i < 120; i++) {
    await sleep(2000);
    const { run } = await request<{ run: { status: string; message?: string } }>(
      `${API}/events/${s.event_id}/runs/${run_id}`, "GET", undefined, s.token);
    if (["proposed", "reproduced", "no_plan", "stale", "failed"].includes(run.status)) {
      const { events } = await request<{ events: SolverEvent[] }>(
        `${API}/events/${s.event_id}/runs/${run_id}/events`, "GET", undefined, s.token);
      return { status: run.status === "proposed" || run.status === "reproduced" ? "feasible" : run.status, events };
    }
  }
  throw new Error("the solve took longer than four minutes");
}

// --- public --------------------------------------------------------------------------------------------------------
export function runLayout(inst: Instance): Promise<LayoutResponse> {
  if (API) return layoutOnAws(inst, false);
  return request("/api/layout", "POST", { ...inst, venue: venueForSolver(inst.venue) });
}

export function runSolve(inst: Instance): Promise<SolveResponse> {
  if (API) return solveOnAws(inst);
  return request("/api/solve", "POST", { ...inst, venue: venueForSolver(inst.venue) });
}


