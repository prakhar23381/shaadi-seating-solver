// Folding a run's events into what the floor plan and score show at any point in the run.
import type { SolverEvent } from "./types";

export interface Frame {
  /** guest -> zone after this event */
  seats: Map<string, string>;
  /** guests that moved in this event */
  moved: Set<string>;
  /** latest value of every objective term and stage counter seen so far */
  terms: Record<string, number>;
  /** the lexicographic stage being solved, if any */
  stage: string | null;
  /** solver process the floor plan is following (first seed in a parallel run) */
}

export const TERM_LABEL: Record<string, string> = {
  // In priority order, as the solver and the checker rank plans.
  warm_tier1: "Most vulnerable warm",
  warm_tier2: "Elders warm",
  social: "Together with their people",
  neg_lonely: "Without a familiar face",
  warm_tier3: "Everyone else warm",
  neg_comfort: "Comfort penalty",
  neg_tidiness: "Under-filled tables",
  neg_spare: "Tables used, far from the stage",
};

/** Which process's moves to follow. In a parallel AWS run each seed sends its own moves; the floor plan follows
 * one of them (the first CP-SAT seed) and the final plan replaces it when the run is done. */
export function followedSource(events: SolverEvent[]): string {
  const withMoves = events.find((e) => e.moves && Object.keys(e.moves).length && (e.source ?? "") !== "greedy");
  return withMoves?.source ?? "";
}

export function frames(events: SolverEvent[]): Frame[] {
  const follow = followedSource(events);
  const out: Frame[] = [];
  let seats = new Map<string, string>();
  let terms: Record<string, number> = {};
  let stage: string | null = null;
  for (const e of events) {
    const moved = new Set<string>();
    if (e.moves && (e.source ?? "") === follow) {
      seats = new Map(seats);
      for (const [g, z] of Object.entries(e.moves)) {
        if (seats.get(g) !== z) moved.add(g);
        seats.set(g, z);
      }
    }
    if (e.phase === "STAGE") {
      if (e.kind.endsWith(".start")) stage = e.kind.split(".")[0];
      if (e.kind.endsWith(".locked")) {
        terms = { ...terms, ...e.delta };
        stage = null;
      }
    } else if (e.delta && (e.phase === "PRE" || e.phase === "VERIFY")) {
      terms = { ...terms, ...e.delta };
    }
    out.push({ seats, moved, terms, stage });
  }
  return out;
}

/** "Vikram Menon Z17→Z10 (+warmth, tier 3)" -> reason tags per guest name for the moved-guest flash. */
export function reasonTags(message: string): string[] {
  return [...message.matchAll(/\(([^()]*(?:warmth|social|comfort|room)[^()]*)\)/g)].map((m) => m[1]);
}

export function parseJsonl(text: string): SolverEvent[] {
  return text.split("\n").filter((l) => l.trim()).map((l) => JSON.parse(l) as SolverEvent);
}
