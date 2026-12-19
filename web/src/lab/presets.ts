// Ready-made weddings for the lab's step jumper: each puts the flow in one state, so every screen can be opened directly.
import { parseJsonl } from "../lib/replay";
import { demoWedding, type Wedding } from "../lib/wedding";
import type { Instance, SolverEvent } from "../lib/types";

export interface Preset { id: string; label: string; step: string; tip: string; make: (inst: Instance, events: SolverEvent[]) => Wedding }

const none = { guests: false, notes: false, venue: false, solve: false, plan: false };
const upTo = (n: number) => Object.fromEntries(Object.keys(none).map((k, i) => [k, i < n])) as Wedding["done"];

/** Three demo guests get notes: one hard rule, one soft rule and one clause the rule reader can't read. */
function withNotes(inst: Instance): Instance {
  const g = inst.guests;
  const notes: Record<string, string> = {
    [g[0].id]: `${g[0].name.split(" ")[0]} ko ${g[5].name} se door rakhna, must. veg only`,
    [g[10].id]: `${g[12].name} ke saath bithana`,
    [g[20].id]: "Nani ko heater ke paas bithana",
  };
  return { ...inst, guests: g.map((x) => (notes[x.id] ? { ...x, notes: notes[x.id] } : x)) };
}

export const PRESETS: Preset[] = [
  { id: "fresh", label: "Fresh start", step: "guests", tip: "Nothing done yet: the Guests choices.",
    make: (i) => ({ instance: { ...i, guests: [], relations: [], venue: { ...i.venue, zones: [] } }, source: "demo", done: { ...none }, stale: { ...none }, layoutEvents: [], events: [] }) },
  { id: "notes", label: "Notes to read", step: "notes", tip: "Demo guests with three notes: a hard rule, a soft rule and a clause the rule reader can't read.",
    make: (i) => ({ instance: withNotes(i), source: "import", done: upTo(1), stale: { ...none }, layoutEvents: [], events: [] }) },
  { id: "venue", label: "Tables to place", step: "venue", tip: "Guests and notes done; the room has no tables yet.",
    make: (i) => ({ instance: { ...i, venue: { ...i.venue, zones: [] } }, source: "demo", done: upTo(2), stale: { ...none }, layoutEvents: [], events: [] }) },
  { id: "solve", label: "Ready to solve", step: "solve", tip: "Tables placed, nobody seated yet.",
    make: (i, e) => ({ ...demoWedding(i, e), done: upTo(3), events: [] }) },
  { id: "plan", label: "Solved", step: "plan", tip: "The demo wedding, every step done.", make: (i, e) => demoWedding(i, e) },
  { id: "stale", label: "Plan out of date", step: "plan", tip: "Guests changed after solving: Solve and Plan are marked stale.",
    make: (i, e) => ({ ...demoWedding(i, e), stale: { ...none, venue: true, solve: true, plan: true } }) },
];

export async function demoData(): Promise<{ instance: Instance; events: SolverEvent[] }> {
  const [instance, events] = await Promise.all([
    fetch("/demo/instance.json").then((r) => r.json() as Promise<Instance>),
    fetch("/demo/run.jsonl").then((r) => r.text()).then(parseJsonl),
  ]);
  return { instance, events };
}
