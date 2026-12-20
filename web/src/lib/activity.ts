// The activity log: every request the app makes of a server, every step change and every error, in plain words,
// so a planner (or a judge) can see what happened and what an error was about. Kept in memory for this tab only.
import { useSyncExternalStore } from "react";
import { ApiError, SolverUnavailable } from "./api";
import type { Action, Backend, NoteResult } from "./backend";
import type { Instance } from "./types";

export type Level = "info" | "ok" | "error";

export interface Entry {
  id: number;
  at: number;                 // ms since epoch
  level: Level | "pending";
  title: string;              // what was asked, in a sentence
  details: string[];          // what was sent, what came back
  error?: { message: string; meaning: string; status?: number };
  ms?: number;
  http: string[];             // the requests made on the way: "POST /events/…/notes/confirm -> 409"
}

const MAX = 300;
let entries: Entry[] = [];
let seq = 0;
const subs = new Set<() => void>();
const emit = () => { entries = [...entries]; subs.forEach((f) => f()); };

export function useActivity(): Entry[] {
  return useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f); }, () => entries);
}

export function clearActivity() { entries = []; emit(); }

function push(e: Omit<Entry, "id" | "at" | "http">): Entry {
  const entry: Entry = { id: ++seq, at: Date.now(), http: [], ...e };
  entries = [...entries.slice(-(MAX - 1)), entry];
  emit();
  return entry;
}

function update(id: number, patch: Partial<Entry>) {
  entries = entries.map((e) => (e.id === id ? { ...e, ...patch } : e));
  subs.forEach((f) => f());
}

/** Something the planner did or saw that isn't a server request (a step change, a local check). */
export function logActivity(title: string, details: string[] = [], level: Level = "info") {
  const last = entries[entries.length - 1];
  if (last && last.title === title && Date.now() - last.at < 1000) return;   // React's development double-run
  push({ level, title, details });
}

/** An error shown on screen, with what it means. */
export function logError(title: string, err: unknown, details: string[] = []) {
  push({ level: "error", title, details, error: describeError(err) });
}

// --- HTTP lines, attached to the request in progress ----------------------------------------------------------------

export function logHttp(method: string, url: string, status: number | "offline", ms: number) {
  const path = url.replace(/^https?:\/\/[^/]+/, "");
  const line = `${method} ${path} -> ${status === "offline" ? "no answer (offline or blocked)" : `HTTP ${status}`} in ${ms} ms`;
  const open = [...entries].reverse().find((e) => e.level === "pending");
  if (open) update(open.id, { http: [...open.http, line] });
  else push({ level: typeof status === "number" && status < 400 ? "info" : "error", title: "Request", details: [line] });
}

// --- what an error means ------------------------------------------------------------------------------------------

export function describeError(err: unknown): { message: string; meaning: string; status?: number } {
  const message = err instanceof Error ? err.message : String(err);
  if (err instanceof DOMException && err.name === "AbortError") return { message, meaning: "Cancelled before it finished." };
  if (err instanceof SolverUnavailable) {
    return { message, meaning: "The server didn't answer. Check your connection; on the local setup, check that scripts/dev_api.py is running." };
  }
  if (err instanceof ApiError) {
    const s = err.status;
    const meaning =
      /unknown proposal/.test(message) ? "The server read the note again to confirm it and did not find this suggested rule among its answers. Read the notes again, then accept the rules again."
      : s === 400 ? "The request was malformed; this is a bug in the page, not in your wedding."
      : s === 401 || s === 403 ? "The demo session was refused, usually because it expired. Reload the page to get a new one."
      : s === 404 ? "The server doesn't have this item, often because the demo session expired (after a day). Reload the page."
      : s === 409 ? "Someone or something changed the wedding (or the note) in between. Reload the data and try again."
      : s === 413 ? "Too much data in one request: shorten the notes or split the list."
      : s === 422 ? "The server understood the request but can't do it with this wedding, for the reason given."
      : s === 429 ? "Too many requests right now (the demo is rate-limited). Wait a few seconds and try again."
      : s >= 500 ? "The server failed while handling this. Try again; if it keeps failing, the message above is what to report."
      : "The server refused the request.";
    return { message, meaning, status: s };
  }
  return { message, meaning: "This step stopped with the error above. Try again; if it happens again, copy the log and report it." };
}

// --- describing each backend call -----------------------------------------------------------------------------------

type Args = unknown[];
const nameOf = (inst: unknown, id: string) =>
  (inst as Instance | undefined)?.guests?.find((g) => g.id === id)?.name ?? id;
const quote = (s: string, n = 120) => `"${s.length > n ? `${s.slice(0, n)}…` : s}"`;
const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const plural = (inst: unknown) => {
  const i = inst as Instance | undefined;
  return i?.guests ? `${count(i.guests.length, "guest")}, ${count(i.venue?.zones?.length ?? 0, "table")}` : "";
};

// The suggested rules seen when notes were read, so a later confirm can name them, not just give their ids.
const proposals = new Map<string, string>();

function actionText(a: Action): string {
  const t = (a as { type?: string }).type ?? "action";
  return t.replace(/_/g, " ");
}

interface Describer { title: (a: Args) => string; sent?: (a: Args) => string[]; got?: (r: unknown, a: Args) => string[] }

const DESCRIBE: Record<string, Describer> = {
  layout: {
    title: () => "Place the tables and heaters in the room",
    sent: ([i]) => [`Wedding: ${plural(i)}`],
    got: (r) => {
      const x = r as { status?: string; message?: string };
      return [`Result: ${x.status ?? "?"}${x.message ? `. ${x.message}` : ""}`];
    },
  },
  solve: {
    title: () => "Seat the guests",
    sent: ([i]) => [`Wedding: ${plural(i)}`],
    got: (r) => {
      const x = r as { status: string; events: unknown[]; live: boolean };
      return [`Result: ${x.status}, ${count(x.events.length, "solver event")}${x.live ? ", streamed live" : ", replayed after the solve"}`];
    },
  },
  importSheet: {
    title: ([f]) => `Import the guest sheet ${(f as File)?.name ?? ""}`,
    got: (r) => {
      const x = r as { guests: unknown[]; actions: unknown[]; issues: { message: string }[]; questions: unknown[] };
      return [`Read ${count(x.guests.length, "guest")}, ${count(x.actions.length, "suggested change")}, ${count(x.questions.length, "question")}`,
              ...x.issues.slice(0, 10).map((i) => `Issue: ${i.message}`)];
    },
  },
  generate: {
    title: ([n, s]) => `Make up a guest list of ${n} (seed ${s})`,
    got: (r) => [`Made ${count((r as { guests: unknown[] }).guests.length, "guest")}`],
  },
  parseNotes: {
    title: ([, items]) => `Read ${count((items as unknown[]).length, "note")} about guests`,
    sent: ([i, items]) => (items as { guest: string; note: string }[]).map((x) => `${nameOf(i, x.guest)}: ${quote(x.note)}`),
    got: (r, [i]) => {
      const x = r as { extractor: string; results: NoteResult[] };
      const out = [`Read by: ${x.extractor === "bedrock" ? "the model on Amazon Bedrock (Qwen3 235B)" : x.extractor === "rules" ? "the rule-based reader (Bedrock unavailable)" : x.extractor}`];
      for (const res of x.results) {
        out.push(`${nameOf(i, res.guest)}'s note: ${count(res.proposals.length, "suggested rule")}`);
        for (const p of res.proposals) {
          proposals.set(p.id, `${p.text || p.kind} (from ${nameOf(i, res.guest)}'s note)`);
          const why = p.reasons.filter((r) => r.level !== "info").map((r) => r.text).join(" ");
          out.push(`  [${p.id}] ${p.text || p.kind}: ${p.status.replace("_", " ")}${why ? `. ${why}` : ""}`);
        }
      }
      return out;
    },
  },
  confirmNote: {
    title: ([i, g, , ids]) => `Accept ${count((ids as string[]).length, "rule")} from ${nameOf(i, g as string)}'s note`,
    sent: ([, , note, ids]) => [`Note: ${quote(note as string, 300)}`,
      ...(ids as string[]).map((id) => `Rule [${id}]: ${proposals.get(id) ?? "(not seen in this tab's last reading)"}`)],
    got: (r) => (r as { actions: Action[] }).actions.map((a) => `Became: ${actionText(a)}`),
  },
  apply: {
    title: ([, acts]) => `Apply ${count((acts as unknown[]).length, "change")} to the wedding`,
    sent: ([, acts]) => (acts as Action[]).map((a) => `Change: ${actionText(a)}`),
    got: (r) => {
      const x = r as { issues: { severity: string; message: string }[] };
      return x.issues.length ? x.issues.map((i) => `${i.severity}: ${i.message}`) : ["Applied with no issues"];
    },
  },
  change: {
    title: ([req]) => `Wedding-day change: ${(req as { trigger: string }).trigger}`,
    sent: ([req]) => (req as { actions: Action[] }).actions.map((a) => `Change: ${actionText(a)}`),
    got: (r) => {
      const x = r as { status: string; summary: string; moved: { name: string; from_zone: string; to_zone: string }[] };
      return [`Result: ${x.status}. ${x.summary}`, ...x.moved.slice(0, 30).map((m) => `${m.name}: ${m.from_zone} -> ${m.to_zone}`)];
    },
  },
  whyNot: {
    title: ([i, , g, t]) => `Why isn't ${nameOf(i, g as string)} at ${t}?`,
    got: (r) => [(r as { summary: string }).summary],
  },
  seats: {
    title: () => "Choose each guest's chair at their table",
    got: (r) => [`Chairs chosen at ${count(Object.keys((r as { tables: object }).tables).length, "table")}`],
  },
  seatLinks: {
    title: ([, a]) => `Make find-my-seat links for ${count(Object.keys(a as object).length, "guest")}`,
    got: (r) => [`${count(Object.keys(r as object).length, "link")} ready`],
  },
  adopt: {
    title: () => "Make this the plan the server serves (for seat links and re-seats)",
  },
};

const safe = (f: () => string[]) => { try { return f(); } catch { return []; } };

/** Wrap a backend so each call lands in the activity log. */
export function withActivity(b: Backend): Backend {
  return new Proxy(b, {
    get(target, prop, recv) {
      const v = Reflect.get(target, prop, recv);
      const d = DESCRIBE[prop as string];
      if (typeof v !== "function" || !d) return v;
      return async (...args: Args) => {
        const t0 = performance.now();
        const e = push({ level: "pending", title: safe(() => [d.title(args)])[0] ?? String(prop),
                         details: [`Server: ${target.label}`, ...(d.sent ? safe(() => d.sent!(args)) : [])] });
        try {
          const r = await (v as (...a: Args) => Promise<unknown>).apply(target, args);
          const cur = entries.find((x) => x.id === e.id) ?? e;
          update(e.id, { level: "ok", ms: Math.round(performance.now() - t0),
                         details: [...cur.details, ...(d.got ? safe(() => d.got!(r, args)) : [])] });
          return r;
        } catch (err) {
          update(e.id, { level: "error", ms: Math.round(performance.now() - t0), error: describeError(err) });
          throw err;
        }
      };
    },
  });
}

// uncaught errors, so nothing fails silently
if (typeof window !== "undefined") {
  window.addEventListener("error", (ev) => logError("The page hit an error", ev.error ?? ev.message));
  window.addEventListener("unhandledrejection", (ev) => logError("A background task failed", ev.reason));
}
