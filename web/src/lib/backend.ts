// One interface for everything the flow asks of a server, with three implementations:
// - local: scripts/dev_api.py through Vite's /api proxy (real solvers, streamed over server-sent events);
// - mock:  no network; replays the recorded demo run with its real timing, canned import and parser answers;
// - aws:   the deployed API: the wedding synced to a sandbox event, solves streamed over the WebSocket, polling as fallback.
// The lab picks one and can inject faults into any of them (withFaults).
import { API, ApiError, deployed, request, sandbox, SolverUnavailable, type LayoutResponse, type Sandbox } from "./api";
import { logHttp, withActivity } from "./activity";
import { labConfig, type Faults } from "./lab";
import { parseJsonl } from "./replay";
import { packedLink, seatCard, type SeatPlan } from "./seat";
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

/** A wedding-day change re-seated: the changed wedding, the new run, and who moved. */
export interface ChangeResult extends SolveResult {
  instance: Instance;
  summary: string;               // the diff in one line: "7 guests moved; ..."
  moved: { guest: string; name: string; from_zone: string; to_zone: string; reason: string }[];
}

/** "Why isn't this guest at that table?": the solver tries it and names the first thing that gets worse. */
export interface WhyNot { possible: boolean; hard_reasons: string[]; worse_term: string | null; summary: string }

export interface ChangeRequest {
  instance: Instance;                      // the wedding before the change
  assignment: Record<string, string>;      // the plan the planner has: the re-seat moves as few of them as it can
  actions: Action[];
  trigger: string;                         // the change in words, kept with the new plan
}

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
  /** Apply a wedding-day change and re-seat with the fewest moves. onStatus says where it is (AWS: which service). */
  change(req: ChangeRequest, onEvents: OnEvents, onStatus: (s: string) => void, signal?: AbortSignal): Promise<ChangeResult>;
  whyNot(inst: Instance, assignment: Record<string, string>, guest: string, table: string): Promise<WhyNot>;
  /** Each guest's chair at their table: a small exact solve per table, after the table plan. */
  seats(inst: Instance, assignment: Record<string, string>): Promise<SeatPlan>;
  /** One "find my seat" link per seated guest, for QR codes. */
  seatLinks(inst: Instance, assignment: Record<string, string>, chairs?: SeatPlan): Promise<Record<string, string>>;
  /** Make this the plan the server serves (seat links, re-seats). Local and mock keep nothing, so it's a no-op there. */
  adopt(inst: Instance, assignment: Record<string, string>): Promise<void>;
}

/** Without a server, each link carries its card. */
const packedLinks = async (inst: Instance, assignment: Record<string, string>, chairs?: SeatPlan) =>
  Object.fromEntries(Object.keys(assignment).map((g) => [g, packedLink(seatCard(inst, assignment, g, chairs))]));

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
  const t0 = performance.now();
  try {
    r = await fetch(`/api${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    logHttp("POST", `/api${path}`, "offline", Math.round(performance.now() - t0));
    throw new SolverUnavailable("offline");
  }
  logHttp("POST", `/api${path}`, r.status, Math.round(performance.now() - t0));
  if (r.status === 502 || r.status === 504) throw new SolverUnavailable(String(r.status));
  const data = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  if (!r.ok) throw new ApiError(data.error ?? `HTTP ${r.status}`, r.status);
  return data as T;
}

type Done = { status?: string; error?: string; instance?: Instance; diff?: { summary: string; moved: ChangeResult["moved"] } };

/** POST to a dev_api stream: solver events as they happen, then one `done` block. */
async function stream(path: string, body: unknown, onEvents: OnEvents, signal?: AbortSignal): Promise<{ done: Done; events: SolverEvent[] }> {
    let r: Response;
    const t0 = performance.now();
    try {
      r = await fetch(`/api${path}`, { method: "POST", headers: { "Content-Type": "application/json" },
                                       body: JSON.stringify(body), signal });
    } catch (e) {
      if ((e as Error).name === "AbortError") throw e;
      throw new SolverUnavailable("offline");
    }
    logHttp("POST", `/api${path}`, r.status, Math.round(performance.now() - t0));
    if (r.status === 502 || r.status === 504 || !r.body) throw new SolverUnavailable(String(r.status));
    if (!r.ok) {
      const data = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
      throw new ApiError(data.error ?? `HTTP ${r.status}`, r.status);
    }
    const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
    const events: SolverEvent[] = [];
    let buf = "";
    let done: Done | null = null;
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
    return { done, events };
}

const local: Backend = {
  id: "local",
  label: "Local solver (dev_api)",
  layout: (inst) => post("/layout", forSolver(inst)),
  async solve(inst, onEvents, signal) {
    const { done, events } = await stream("/solve/stream", forSolver(inst), onEvents, signal);
    return { status: done.status ?? "unknown", events, live: true };
  },
  seatLinks: packedLinks,
  seats: (inst, assignment) => post<SeatPlan>("/seats", { instance: forSolver(inst), assignment }),
  async adopt() {},
  async whyNot(inst, assignment, guest, table) {
    return (await post<{ why_not: WhyNot }>("/why", { instance: forSolver(inst), assignment, guest, not: table })).why_not;
  },
  async change(req, onEvents, onStatus, signal) {
    onStatus("Re-seating on this computer");
    const { done, events } = await stream("/change/stream", { ...req, instance: forSolver(req.instance) }, onEvents, signal);
    const instance = { ...done.instance!, venue: { ...done.instance!.venue, backdrop: req.instance.venue.backdrop } };
    return { status: done.status ?? "unknown", events, live: true, instance,
             summary: done.diff?.summary ?? "", moved: done.diff?.moved ?? [] };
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
  async change() {
    throw new NotAvailable("Changes on the day need the solver: run with the local solver or on AWS.");
  },
  async whyNot() {
    throw new NotAvailable("Asking why needs the solver: run with the local solver or on AWS.");
  },
  seatLinks: packedLinks,
  async seats(_inst, assignment) {
    // the recorded demo's chairs, only for the recorded demo's plan
    const sp = await fetch("/demo/seats.json").then((r) => r.json() as Promise<SeatPlan>);
    const at = new Map(Object.values(sp.tables).flatMap((t) => [...Object.keys(t.seat), ...Object.keys(t.lap)].map((g) => [g, t.zone])));
    const same = at.size === Object.keys(assignment).length && Object.entries(assignment).every(([g, z]) => at.get(g) === z);
    if (!same) throw new NotAvailable("Chairs need the solver: run with the local solver or on AWS.");
    return sp;
  },
  async adopt() {},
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
// The deployed API keeps each wedding server-side (a sandbox event), while the flow keeps it in the browser. Before
// each call the browser's wedding is uploaded if it changed since the last upload; the server checks it in full.
const notYet = () => Promise.reject(new NotAvailable("Set VITE_API_URL to the deployed API to use AWS from here."));
const DONE = ["proposed", "reproduced", "no_plan", "stale", "failed"];
let synced: { event: string; json: string; version: number } | null = null;

async function sync(inst: Instance): Promise<{ s: Sandbox; version: number }> {
  const s = await sandbox();
  const body = forSolver(inst);
  const json = JSON.stringify(body);
  if (synced?.event === s.event_id && synced.json === json) return { s, version: synced.version };
  const current = async () =>
    (await request<{ event: { instance_version: number } }>(`${API}/events/${s.event_id}`, "GET", undefined, s.token)).event.instance_version;
  let version = synced?.event === s.event_id ? synced.version : await current();
  let r: { instance_version: number };
  try {
    r = await request(`${API}/events/${s.event_id}/instance`, "POST", { instance: body, expected_version: version }, s.token);
  } catch (e) {
    if (!(e instanceof ApiError && e.status === 409)) throw e;
    version = await current();                    // another tab moved it on: the browser's copy wins, as the flow owns it
    r = await request(`${API}/events/${s.event_id}/instance`, "POST", { instance: body, expected_version: version }, s.token);
  }
  synced = { event: s.event_id, json, version: r.instance_version };
  return { s, version: r.instance_version };
}

function openSocket(url: string, ms: number): Promise<WebSocket | null> {
  return new Promise((res) => {
    let ws: WebSocket;
    try { ws = new WebSocket(url); } catch { return res(null); }
    const t = setTimeout(() => { ws.close(); res(null); }, ms);
    ws.onopen = () => { clearTimeout(t); res(ws); };
    ws.onerror = () => { clearTimeout(t); res(null); };
  });
}

type WsMsg = { type: string; run_id?: string; events?: SolverEvent[]; status?: string };
type RunRecord = { status: string; message?: string; version?: number };

/** A WebSocket subscription to one wedding, opened before a run starts; messages wait until their run is known. */
async function listen(s: Sandbox) {
  const ws = s.ws_url ? await openSocket(`${s.ws_url}?event=${encodeURIComponent(s.event_id)}&token=${encodeURIComponent(s.token)}`, 5000) : null;
  const w = { ws, msgs: [] as WsMsg[], heard: Date.now(), onMsg: null as ((m: WsMsg) => void) | null, close: () => ws?.close() };
  if (ws) ws.onmessage = (e) => {
    w.heard = Date.now();
    try {
      const m = JSON.parse(e.data as string) as WsMsg;
      if (w.onMsg) w.onMsg(m); else w.msgs.push(m);
    } catch { /* not ours */ }
  };
  return w;
}

/** Follow one run live until it says it's done; if the socket closes or goes quiet for 10 s, poll its status too.
 *  The saved log is the record: whatever the socket missed is shown at the end. */
async function follow(s: Sandbox, w: Awaited<ReturnType<typeof listen>>, runId: string, onEvents: OnEvents, signal?: AbortSignal) {
  const shown: SolverEvent[] = [];
  let finished = false;
  const handle = (m: WsMsg) => {
    if (m.run_id !== runId) return;
    if (m.type === "events" && m.events?.length) { shown.push(...m.events); onEvents(m.events); }
    if (m.type === "run.done") finished = true;
  };
  w.msgs.splice(0).forEach(handle);
  w.onMsg = handle;
  const run = (path = "") => `${API}/events/${s.event_id}/runs/${runId}${path}`;
  const end = Date.now() + 5 * 60_000;
  for (let tick = 0; !finished; tick++) {
    if (Date.now() > end) throw new Error("the solve took longer than five minutes");
    await sleep(1000, signal);
    const quiet = !w.ws || w.ws.readyState !== WebSocket.OPEN || Date.now() - w.heard > 10_000;
    if (quiet && tick % 2 === 1) {
      const { run: r } = await request<{ run: RunRecord }>(run(), "GET", undefined, s.token);
      if (DONE.includes(r.status)) finished = true;
    }
  }
  const [{ run: r }, { events }] = await Promise.all([
    request<{ run: RunRecord }>(run(), "GET", undefined, s.token),
    request<{ events: SolverEvent[] }>(run("/events"), "GET", undefined, s.token),
  ]);
  if (events.length > shown.length) onEvents(events.slice(shown.length));
  if (r.status === "failed") throw new Error(r.message || "the solve failed on the server");
  return { run: r, events, live: shown.length >= events.length };
}

const aws: Backend = {
  id: "aws",
  label: deployed ? "AWS (deployed API)" : "AWS (set VITE_API_URL to use)",
  async layout(inst) {
    if (!deployed) return notYet();
    const { s } = await sync(inst);
    return request(`${API}/events/${s.event_id}/layout`, "POST", { venue: forSolver(inst).venue, layout: inst.layout, save: false }, s.token);
  },
  async solve(inst, onEvents, signal) {
    if (!deployed) return notYet();
    const { s } = await sync(inst);
    // connect before starting the run, so no event is missed
    const w = await listen(s);
    try {
      const { run_id } = await request<{ run_id: string }>(`${API}/events/${s.event_id}/solve`, "POST",
                                                          { seeds: [1], fresh: true, trigger: "step-by-step flow" }, s.token);
      const { run, events, live } = await follow(s, w, run_id, onEvents, signal);
      const status = run.status === "proposed" || run.status === "reproduced" ? "feasible" : run.status;
      return { status, events, live };
    } finally {
      w.close();
    }
  },
  async seatLinks(inst, assignment) {
    if (!deployed) return notYet();
    const { s } = await sync(inst);
    await request(`${API}/events/${s.event_id}/plans`, "POST", { assignment }, s.token);
    const { tokens } = await request<{ tokens: Record<string, string> }>(`${API}/events/${s.event_id}/seat-links`, "POST", {}, s.token);
    const base = `${location.origin}${location.pathname}#/seat/`;
    return Object.fromEntries(Object.entries(tokens).map(([g, t]) => [g, base + t]));
  },
  async seats(inst, assignment) {
    if (!deployed) return notYet();
    const { s } = await sync(inst);
    return request<SeatPlan>(`${API}/events/${s.event_id}/seats`, "POST", { assignment }, s.token);
  },
  async adopt(inst, assignment) {
    if (!deployed) return;
    const { s } = await sync(inst);
    await request(`${API}/events/${s.event_id}/plans`, "POST", { assignment }, s.token);
  },
  async whyNot(inst, assignment, guest, table) {
    if (!deployed) return notYet();
    const { s } = await sync(inst);
    // the question is about the plan on screen: the server checks it and makes it the plan it explains
    await request(`${API}/events/${s.event_id}/plans`, "POST", { assignment }, s.token);
    const r = await request<{ why_not: WhyNot }>(
      `${API}/events/${s.event_id}/why/${encodeURIComponent(guest)}?not=${encodeURIComponent(table)}`, "GET", undefined, s.token);
    return r.why_not;
  },
  async change(req, onEvents, onStatus, signal) {
    if (!deployed) return notYet();
    const { s, version } = await sync(req.instance);
    // the browser's plan becomes the server's accepted plan, so the re-seat is anchored on what the planner sees
    onStatus("Saving the current plan");
    await request(`${API}/events/${s.event_id}/plans`, "POST", { assignment: req.assignment }, s.token);
    const w = await listen(s);
    try {
      onStatus("Writing the change to DynamoDB");
      const r = await request<{ instance_version: number; change: number }>(`${API}/events/${s.event_id}/actions`, "POST",
        { actions: req.actions, expected_version: version, resolve: true, trigger: req.trigger }, s.token);
      const ev = await request<{ instance: Instance }>(`${API}/events/${s.event_id}`, "GET", undefined, s.token);
      const instance: Instance = { ...ev.instance, venue: { ...ev.instance.venue, backdrop: req.instance.venue.backdrop } };
      synced = { event: s.event_id, json: JSON.stringify(forSolver(instance)), version: r.instance_version };
      // the stream -> EventBridge Pipe -> bus -> SQS -> Lambda path starts the run; the change record names it
      onStatus("EventBridge Pipe → event bus → SQS → Lambda");
      let runId = "";
      for (const end = Date.now() + 90_000; !runId;) {
        if (Date.now() > end) throw new Error("the change wasn't picked up within 90 seconds; try again");
        await sleep(1000, signal);
        const { change } = await request<{ change: { status: string; run_id?: string; reason?: string } }>(
          `${API}/events/${s.event_id}/changes/${r.change}`, "GET", undefined, s.token);
        if (change.status === "skipped") throw new Error(`the change was skipped: ${change.reason ?? "a newer one replaced it"}`);
        runId = change.run_id ?? "";
      }
      onStatus("Step Functions: re-seating with the fewest moves");
      const { run, events, live } = await follow(s, w, runId, onEvents, signal);
      if (run.status !== "proposed") {
        return { status: run.status, events, live, instance, summary: run.message ?? "", moved: [] };
      }
      const { doc } = await request<{ doc: { diff?: { summary: string; moved: ChangeResult["moved"] } } }>(
        `${API}/events/${s.event_id}/plans/${run.version}`, "GET", undefined, s.token);
      return { status: "feasible", events, live, instance, summary: doc.diff?.summary ?? "", moved: doc.diff?.moved ?? [] };
    } finally {
      w.close();
    }
  },
  async importSheet(file) {
    if (!deployed) return notYet();
    const s = await sandbox();
    const { key, url } = await request<{ key: string; url: string }>(`${API}/events/${s.event_id}/uploads`, "POST", { filename: file.name }, s.token);
    const put = await fetch(url, { method: "PUT", body: file }).catch(() => null);
    if (!put?.ok) throw new Error(`the upload failed${put ? ` (HTTP ${put.status})` : ""}; try again`);
    const r = await request<Omit<ImportResult, "guests">>(`${API}/events/${s.event_id}/import`, "POST", { key, filename: file.name }, s.token);
    const add = r.actions.find((a) => a.type === "add_guests");
    return { ...r, guests: (add?.guests as Guest[] | undefined) ?? [], actions: r.actions.filter((a) => a !== add) };
  },
  async generate(guests, seed) {
    if (!deployed) return notYet();
    const s = await sandbox();
    return request(`${API}/events/${s.event_id}/generate`, "POST", { guests, seed }, s.token);
  },
  async parseNotes(inst, items) {
    if (!deployed) return notYet();
    const { s } = await sync(inst);
    return request(`${API}/events/${s.event_id}/notes/parse`, "POST", { items }, s.token);
  },
  async confirmNote(inst, guest, note, accept) {
    if (!deployed) return notYet();
    const { s } = await sync(inst);
    return request(`${API}/events/${s.event_id}/notes/confirm`, "POST", { guest, note, accept }, s.token);
  },
  async apply(inst, actions) {
    if (!deployed) return notYet();
    const { s, version } = await sync(inst);
    const r = await request<{ instance_version: number; issues: Issue[] }>(
      `${API}/events/${s.event_id}/actions`, "POST", { actions, expected_version: version }, s.token);
    const ev = await request<{ instance: Instance }>(`${API}/events/${s.event_id}`, "GET", undefined, s.token);
    synced = { event: s.event_id, json: JSON.stringify(forSolver(ev.instance)), version: r.instance_version };
    return { instance: ev.instance, issues: r.issues };
  },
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
const logged = new Map<Backend, Backend>();
const track = (b: Backend) => { if (!logged.has(b)) logged.set(b, withActivity(b)); return logged.get(b)!; };

export function backend(): Backend {
  if (!import.meta.env.DEV) return track(aws);
  const c = labConfig();
  return withActivity(withFaults(BACKENDS[c.backend], c.faults));
}
