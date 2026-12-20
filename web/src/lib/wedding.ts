// The wedding being planned, step by step. The browser owns it (sessionStorage); servers are stateless helpers.
// Rule: changing a step marks every later step that was done as stale. Nothing is recomputed behind the planner's back.
import type { Guest, Instance, SolverEvent } from "./types";

export const STEPS = ["guests", "notes", "venue", "solve", "plan"] as const;
export type Step = (typeof STEPS)[number];

export const STEP_LABEL: Record<Step, string> = {
  guests: "Guests", notes: "Notes", venue: "Venue", solve: "Solve", plan: "Plan",
};

export type Source = "demo" | "import" | "generated";

export interface Wedding {
  instance: Instance;
  source: Source;
  done: Record<Step, boolean>;
  stale: Record<Step, boolean>;
  layoutEvents: SolverEvent[];   // the layout run that placed the tables on screen
  events: SolverEvent[];         // layout + seating events of the last solve
}

export type Change =
  | { type: "guests"; guests: Guest[]; relations: Instance["relations"]; settings?: Instance["settings"]; source: Source }
  | { type: "notes"; instance: Instance }
  | { type: "notes-skipped" }
  | { type: "venue"; instance: Instance; layoutEvents: SolverEvent[] }
  | { type: "solved"; events: SolverEvent[] }
  | { type: "changed"; instance: Instance; events: SolverEvent[] }   // a wedding-day change, re-seated and kept
  | { type: "reset"; wedding: Wedding };

const none = (): Record<Step, boolean> => ({ guests: false, notes: false, venue: false, solve: false, plan: false });

/** The demo wedding, every step done: the shortcut from the landing page. */
export function demoWedding(instance: Instance, events: SolverEvent[]): Wedding {
  const all = { guests: true, notes: true, venue: true, solve: true, plan: true };
  return { instance, source: "demo", done: all, stale: none(), layoutEvents: events.filter((e) => e.phase === "LAYOUT"), events };
}

/** A wedding with nothing done yet: the demo's room (walls, stage, gate) without its guests or tables. */
export function freshWedding(demo: Instance): Wedding {
  return { instance: { ...demo, guests: [], relations: [], venue: { ...demo.venue, zones: [] } }, source: "demo",
           done: none(), stale: none(), layoutEvents: [], events: [] };
}

/** Marks `from` done and every later done step stale. */
function advance(w: Wedding, from: Step): Pick<Wedding, "done" | "stale"> {
  const i = STEPS.indexOf(from);
  const done = { ...w.done, [from]: true };
  const stale = { ...w.stale, [from]: false };
  for (const s of STEPS.slice(i + 1)) if (done[s]) stale[s] = true;
  return { done, stale };
}

export function reduce(w: Wedding, c: Change): Wedding {
  switch (c.type) {
    case "guests": {
      // new guests: the tables placed for the old list no longer fit, so the venue keeps its room but loses its tables
      const instance: Instance = {
        ...w.instance, guests: c.guests, relations: c.relations, settings: c.settings ?? w.instance.settings,
        venue: { ...w.instance.venue, zones: [] },
      };
      return { ...w, instance, source: c.source, ...advance(w, "guests"), layoutEvents: [], events: [] };
    }
    case "notes":
      return { ...w, instance: c.instance, ...advance(w, "notes") };
    case "notes-skipped":
      return { ...w, ...advance(w, "notes") };
    case "venue":
      return { ...w, instance: c.instance, layoutEvents: c.layoutEvents, ...advance(w, "venue") };
    case "solved": {
      const s = advance(w, "solve");
      return { ...w, events: c.events, done: { ...s.done, plan: true }, stale: { ...s.stale, plan: false } };
    }
    case "changed":
      // the change is part of the wedding now; every step stays done (the plan was re-seated for it)
      return { ...w, instance: c.instance, events: c.events };
    case "reset":
      return c.wedding;
  }
}

/** The first step that still needs doing (or is stale), so "Continue" lands in the right place. */
export function nextStep(w: Wedding): Step {
  return STEPS.find((s) => !w.done[s] || w.stale[s]) ?? "plan";
}

/** A step can be opened once every step before it is done. */
export function reachable(w: Wedding, s: Step): boolean {
  return STEPS.slice(0, STEPS.indexOf(s)).every((p) => w.done[p]);
}

const KEY = "shaadi.wedding";
export function loadWedding(): Wedding | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as Wedding) : null;
  } catch {
    return null;
  }
}
export function saveWedding(w: Wedding): void {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(w));
  } catch {
    // a floor-plan image can exceed the quota: the wedding still works, it just won't survive a reload
  }
}

/** The layout run followed by a seating run. They were recorded at different times, so the layout's clock is shifted
 * to end just before the seating run starts: the timeline then measures solving, not the gap between the two. */
export function joinRuns(layout: SolverEvent[], run: SolverEvent[]): SolverEvent[] {
  if (!layout.length || !run.length) return [...layout, ...run];
  const shift = run[0].ts - layout[layout.length - 1].ts;
  return [...layout.map((e) => ({ ...e, ts: e.ts + shift })), ...run];
}
