// One interface for everything the flow asks of a server, with three implementations:
// - local: scripts/dev_api.py through Vite's /api proxy (real solvers, streamed over server-sent events);
// - mock:  no network; replays the recorded demo run with its real timing, canned import and parser answers;
// - aws:   the deployed API (live streaming over the WebSocket arrives in 5c-3; until then it polls and replays).
// The lab picks one and can inject faults into any of them (withFaults).
import { deployed, runLayout, runSolve, SolverUnavailable, type LayoutResponse } from "./api";
import { labConfig, type Faults } from "./lab";
import { parseJsonl } from "./replay";
import type { Guest, Instance, SolverEvent } from "./types";

export type BackendId = "mock" | "local" | "aws";

export interface Issue { severity: "error" | "warning"; code: string; message: string; guests?: string[]; row?: number | null }
export interface Action { type: string; [k: string]: unknown }

export interface ImportResult {
  guests: Guest[];
  actions: Action[];
  issues: Issue[];
  questions: { kind?: string; message?: string; [k: string]: unknown }[];
  unparsed_notes: unknown;
}

export interface GuestList { guests: Guest[]; relations: Instance["relations"]; settings: Instance["settings"] }

export interface Proposal {
  id: string;
  status: string;                // "no_issues" | "flagged" | "rejected" ...
  model: string;
  kind: string;
  hard: boolean;
  bulk_ok: boolean;
  quote: string;
  span: [number, number] | null;  // where the quote sits in the note
  text: string;
  reasons: { level: "info" | "flag" | "reject"; code: string; text: string }[];
  agreed_by: string[];
  action: Action | null;
}

export interface NoteResult {
  guest: string;
  note: string;
  proposals: Proposal[];
  uncovered: { text?: string; span?: [number, number]; why?: string }[];
  questions: unknown[];
  tag_actions: Action[];
  extractors: Record<string, unknown>;
}

export interface NotesParsed { extractor: string; results: NoteResult[] }

export interface SolveResult {
  status: string;                // "optimal" | "feasible" | "no_plan" | ...
  events: SolverEvent[];
  live: boolean;                 // events arrived while solving (false: polled, then replayed)
}

/** Called with each batch of solver events as they arrive. */
export type OnEvents = (batch: SolverEvent[]) => void;

export interface Backend {
  id: BackendId;
  label: string;
  layout(inst: Instance): Promise<LayoutResponse>;
  solve(inst: Instance, onEvents: OnEvents, signal?: AbortSignal): Promise<SolveResult>;
  importSheet(file: File): Promise<ImportResult>;
  generate(guests: number, seed: number): Promise<GuestList>;
  parseNotes(inst: Instance, items: { guest: string; note: string }[]): Promise<NotesParsed>;
  confirmNote(inst: Instance, guest: string, note: string, accept: string[]): Promise<{ actions: Action[] }>;
  apply(inst: Instance, actions: Action[]): Promise<{ instance: Instance; issues: Issue[] }>;
}

export class NotAvailable extends Error {}

const sleep = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((res, rej) => {
    const id = setTimeout(res, ms);
    signal?.addEventListener("abort", () => { clearTimeout(id); rej(new DOMException("cancelled", "AbortError")); }, { once: true });
  });

const forSolver = (inst: Instance): Instance => ({ ...inst, venue: { ...inst.venue, backdrop: null } });

async function fileB64(f: File): Promise<string> {
  const bytes = new Uint8Array(await f.arrayBuffer());
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

// --- local (dev_api) -----------------------------------------------------------------------------------------------
async function post<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`/api${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new SolverUnavailable("offline");
  }
  if (r.status === 502 || r.status === 504) throw new SolverUnavailable(String(r.status));
  const data = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  if (!r.ok) throw new Error(data.error ?? `HTTP ${r.status}`);
  return data as T;
}

const local: Backend = {
  id: "local",
  label: "Local solver (dev_api)",
  layout: (inst) => post("/layout", forSolver(inst)),
  async solve(inst, onEvents, signal) {
    let r: Response;
    try {
      r = await fetch("/api/solve/stream", { method: "POST", headers: { "Content-Type": "application/json" },
                                             body: JSON.stringify(forSolver(inst)), signal });
    } catch (e) {
      if ((e as Error).name === "AbortError") throw e;
      throw new SolverUnavailable("offline");
    }
    if (!r.ok || !r.body) throw new SolverUnavailable(String(r.status));
    const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
    const events: SolverEvent[] = [];
    let buf = "";
    let done: { status?: string; error?: string } | null = null;
    while (!done) {
      const { value, done: end } = await reader.read();
      if (end) break;
      buf += value;
      const blocks = buf.split("\n\n");
      buf = blocks.pop() ?? "";
      const batch: SolverEvent[] = [];
      for (const b of blocks) {
        const data = b.split("\n").filter((l) => l.startsWith("data:")).map((l) => l.slice(5).trim()).join("");
        if (!data) continue;
        if (b.startsWith("event: done")) done = JSON.parse(data);
        else batch.push(JSON.parse(data) as SolverEvent);
      }
      if (batch.length) { events.push(...batch); onEvents(batch); }
    }
    if (!done) throw new Error("the solver stopped without finishing");
    if (done.error) throw new Error(done.error);
    return { status: done.status ?? "unknown", events, live: true };
  },
  async importSheet(file) {
    return post("/import", { filename: file.name, data_b64: await fileB64(file) });
  },
  generate: (guests, seed) => post("/generate", { guests, seed }),
  parseNotes: (inst, items) => post("/notes/parse", { instance: forSolver(inst), items }),
  confirmNote: (inst, guest, note, accept) => post("/notes/confirm", { instance: forSolver(inst), guest, note, accept }),
  apply: (inst, actions) => post("/apply", { instance: forSolver(inst), actions }),
};

// --- mock (offline, scripted) --------------------------------------------------------------------------------------
let demoCache: Promise<{ instance: Instance; events: SolverEvent[] }> | null = null;
function demo() {
  demoCache ??= Promise.all([
    fetch("/demo/instance.json").then((r) => r.json() as Promise<Instance>),
    fetch("/demo/run.jsonl").then((r) => r.text()).then(parseJsonl),
  ]).then(([instance, events]) => ({ instance, events }));
  return demoCache;
}

const mock: Backend = {
  id: "mock",
  label: "Mock (offline, recorded demo)",
  async layout(inst) {
    await sleep(400);
    const placed = inst.venue.zones.length > 0;
    return {
      status: placed ? "ok" : "invalid",
      message: placed ? "Mock: kept the tables already placed." : "Mock has no layout solver: switch to Local.",
      metrics: { tables: inst.venue.zones.length, seats: inst.venue.zones.reduce((n, z) => n + z.capacity, 0),
                 heaters: inst.venue.heaters.length },
      symmetric: true, venue: inst.venue, events: [], check: placed ? { ok: true, problems: [] } : null,
    };
  },
  async solve(_inst, onEvents, signal) {
    // the recorded run at its real pace (scaled by the lab's speed), without the layout events
    const { events: all } = await demo();
    const events = all.filter((e) => e.phase !== "LAYOUT");
    const speed = labConfig().speed;
    for (let i = 0; i < events.length; i++) {
      const gap = i ? (events[i].ts - events[i - 1].ts) * 1000 : 300;
      if (speed > 0) await sleep(Math.min(gap / speed, 1500), signal);
      onEvents([events[i]]);
    }
    return { status: "feasible", events, live: true };
  },
  async importSheet(file) {
    await sleep(600);
    const { instance } = await demo();
    return {
      guests: instance.guests, actions: [], questions: [], unparsed_notes: [],
      issues: [{ severity: "warning", code: "mock", message: `Mock import: ignored ${file.name} and returned the demo's ${instance.guests.length} guests.` }],
    };
  },
  async generate() {
    await sleep(300);
    const { instance } = await demo();
    return { guests: instance.guests, relations: instance.relations, settings: instance.settings };
  },
  async parseNotes(inst, items) {
    await sleep(700);
    const byName = new Map(inst.guests.map((g) => [g.name.toLowerCase(), g]));
    return {
      extractor: "mock",
      results: items.map(({ guest, note }, i) => {
        const hit = [...byName.keys()].find((n) => note.toLowerCase().includes(n) && byName.get(n)!.id !== guest);
        const other = hit ? byName.get(hit)! : null;
        const owner = inst.guests.find((g) => g.id === guest);
        const together = /saath|together|with/i.test(note) && !/door|apart|away/i.test(note);
        return {
          guest, note, questions: [], tag_actions: [], extractors: { mock: { ok: true } },
          uncovered: other ? [] : [{ text: note, span: [0, note.length] as [number, number] }],
          proposals: other ? [{
            id: `m${i}`, status: "no_issues", model: "mock", kind: together ? "together" : "apart", hard: false, bulk_ok: true, quote: note,
            span: [0, note.length] as [number, number],
            text: `Seat ${owner?.name ?? guest} and ${other.name} ${together ? "at the same table" : "at different tables"}.`,
            reasons: [], agreed_by: [],
            action: { type: together ? "prefer" : "keep_apart", a: guest, b: other.id, ...(together ? { weight: 5 } : {}) },
          }] : [],
        };
      }),
    };
  },
  async confirmNote(inst, guest, note, accept) {
    const { results: [r] } = await mock.parseNotes(inst, [{ guest, note }]);
    return { actions: r.proposals.filter((p) => accept.includes(p.id) && p.action).map((p) => p.action!) };
  },
  async apply(inst, actions) {
    await sleep(200);
    const relations = [...inst.relations];
    for (const a of actions) {
      if (a.type === "keep_apart" || a.type === "prefer") relations.push({ a: String(a.a), b: String(a.b), kind: a.type, weight: Number(a.weight ?? 0) });
    }
    return { instance: { ...inst, relations }, issues: [] };
  },
};

// --- aws (deployed) ------------------------------------------------------------------------------------------------
const notYet = () => Promise.reject(new NotAvailable("Not on the deployed site yet (arrives in 5c-3). Use Local or Mock."));
const aws: Backend = {
  id: "aws",
  label: deployed ? "AWS (deployed API)" : "AWS (set VITE_API_URL to use)",
  layout: (inst) => (deployed ? runLayout(inst) : notYet()),
  async solve(inst, onEvents) {
    if (!deployed) return notYet();
    const res = await runSolve(inst);
    onEvents(res.events);
    return { status: res.status, events: res.events, live: false };
  },
  importSheet: notYet,
  generate: notYet,
  parseNotes: notYet,
  confirmNote: notYet,
  apply: notYet,
};

// --- faults --------------------------------------------------------------------------------------------------------
/** Wraps a backend with the failures the lab asks for, so every error screen can be seen and designed. */
export function withFaults(b: Backend, f: Faults): Backend {
  if (!Object.values(f).some(Boolean)) return b;
  return {
    ...b,
    async importSheet(file) {
      if (f.slowImport) await sleep(5000);
      return b.importSheet(file);
    },
    async parseNotes(inst, items) {
      if (f.parserDown) throw new Error("the note reader is unavailable (injected fault)");
      return b.parseNotes(inst, items);
    },
    async solve(inst, onEvents, signal) {
      let seen = 0;
      const held: SolverEvent[] = [];
      const res = await b.solve(inst, (batch) => {
        seen += batch.length;
        if (f.streamDrop && seen > 30) held.push(...batch);       // the socket "drops" after 30 events
        else onEvents(batch);
        if (f.timeout && seen > 60) throw new Error("the solve took longer than four minutes (injected fault)");
      }, signal);
      if (held.length) onEvents(held);                           // the fallback delivers the rest at the end
      if (f.noPlan) return { ...res, status: "no_plan", live: res.live && !f.streamDrop };
      return { ...res, live: res.live && !f.streamDrop };
    },
  };
}

const BACKENDS: Record<BackendId, Backend> = { mock, local, aws };

/** The backend in use: the lab's choice in development, AWS on the deployed site. */
export function backend(): Backend {
  if (!import.meta.env.DEV) return aws;
  const c = labConfig();
  return withFaults(BACKENDS[c.backend], c.faults);
}
