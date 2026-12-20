// Example notes for any guest list: the kind a family sends the planner ("Chachu ko Fufaji se door rakhna").
// Written from templates and the list itself (names, ages, households, sides, food), so they are free, instant and
// the same for the same list. The words come from the note reader's own lexicon (solver/shaadi/nl/lexicon.py), so
// the free rule reader can read them; a few use negation and "ji" to show the harder cases. Other guests are always
// named in full, so a note never points at the wrong person.
import type { Guest, Instance } from "./types";

export interface NoteItem { guest: string; note: string }

type Pick = <T>(xs: readonly T[]) => T;

const APART: ((a: string, b: string) => string)[] = [
  (a, b) => `${a} ko ${b} se door rakhna, purani ladai hai`,
  (a, b) => `Keep ${a} away from ${b}, they had a fight at the last wedding`,
  (a, b) => `${a} aur ${b} ki property ko lekar jhagda hai, alag table pe rakhna`,
  (_a, b) => `${b} ke saath bilkul mat bithana`,
  (a, b) => `${a} and ${b} stopped talking after Diwali, separate tables please`,
];
const TOGETHER: ((a: string, b: string) => string)[] = [
  (_a, b) => `${b} ke saath bithana, college mein saath padhe the`,
  (a, b) => `${a} and ${b} were roommates, seat them together`,
  (a, b) => `${a} ko ${b} ke paas bithana, dono ek hi office mein hain`,
  (a, b) => `Seat ${a} next to ${b}, they haven't met in years`,
];
const COLD: ((a: string) => string)[] = [
  (a) => `${a} ji ko thand jaldi lagti hai, heater ke paas bithana`,
  (a) => `${a} ji ko sugar ki problem hai aur thand se dikkat hai`,
  (a) => `${a} has asthma, keep them out of the cold`,
];
const WALK: ((a: string) => string)[] = [
  (a) => `${a} ji stick lekar chalte hain, chalne mein dikkat hai`,
  (a) => `${a} uses a walking cane, keep the path clear`,
];
const FOOD: ((a: string) => string)[] = [
  (a) => `${a} pure veg hain, shakahari khana only`,
  (a) => `${a} Jain khana khate hain, no onion garlic`,
];

/** A small seeded random number generator (mulberry32), so a list always gets the same notes. */
function rng(seed: number) {
  let t = seed >>> 0;
  return () => {
    t = (t + 0x6d2b79f5) >>> 0;
    let r = Math.imul(t ^ (t >>> 15), 1 | t);
    r = (r + Math.imul(r ^ (r >>> 7), 61 | r)) ^ r;
    return ((r ^ (r >>> 14)) >>> 0) / 4294967296;
  };
}
const hash = (s: string) => [...s].reduce((h, c) => Math.imul(h ^ c.charCodeAt(0), 16777619), 2166136261);

/**
 * Up to `count` notes about guests on this list (by default about one per dozen guests, 4 to 12), skipping anyone in
 * `skip` (guests who already have a note). `round` gives a different set for "add more".
 */
export function suggestNotes(instance: Instance, opts: { count?: number; skip?: Set<string>; round?: number } = {}): NoteItem[] {
  const skip = opts.skip ?? new Set<string>();
  const people = instance.guests.filter((g) => g.rsvp !== "declined" && !g.plus_one_of && g.name.trim().includes(" "));
  // a note names the other guest in full, so only guests whose full name is theirs alone can be named
  const count = new Map<string, number>();
  for (const g of instance.guests) count.set(g.name.trim().toLowerCase(), (count.get(g.name.trim().toLowerCase()) ?? 0) + 1);
  const unique = (g: Guest) => count.get(g.name.trim().toLowerCase()) === 1;
  const target = opts.count ?? Math.max(4, Math.min(12, Math.round(people.length / 12)));
  const rand = rng(hash(people.map((g) => g.id).join(",") + `#${opts.round ?? 0}`));
  const pick: Pick = (xs) => xs[Math.floor(rand() * xs.length)];
  const shuffle = <T,>(xs: T[]) => { for (let i = xs.length - 1; i > 0; i--) { const j = Math.floor(rand() * (i + 1)); [xs[i], xs[j]] = [xs[j], xs[i]]; } return xs; };

  const first = (g: Guest) => g.name.trim().split(/\s+/)[0];
  const age = (g: Guest) => g.age ?? 40;
  // different homes and different first names, so "Gopal and Gopal Verma" never happens
  const sameHome = (a: Guest, b: Guest) => (!!a.household && a.household === b.household) || first(a) === first(b);
  const used = new Set(skip);              // one note per guest, and nobody named in two notes
  const free = (g: Guest) => !used.has(g.id);
  const take = (...gs: Guest[]) => gs.forEach((g) => used.add(g.id));
  const out: NoteItem[] = [];

  const pair = (ok: (a: Guest, b: Guest) => boolean): [Guest, Guest] | null => {
    const as = shuffle(people.filter(free));
    for (const a of as.slice(0, 40)) {
      const b = shuffle(people.filter((x) => x.id !== a.id && free(x) && unique(x) && ok(a, x)))[0];
      if (b) return [a, b];
    }
    return null;
  };
  const one = (ok: (g: Guest) => boolean) => shuffle(people.filter((g) => free(g) && ok(g)))[0];

  // the mix a real family sends: feuds and friendships first, then the cold, walking and food
  const plan = ["apart", "together", "cold", "apart", "together", "walk", "food", "cold", "apart", "together", "food", "walk"];
  for (let i = 0; out.length < target && i < plan.length * 2; i++) {
    const kind = plan[i % plan.length];
    if (kind === "apart") {
      const p = pair((a, b) => age(a) >= 25 && age(b) >= 25 && !sameHome(a, b) && a.side === b.side);
      if (p) { take(...p); out.push({ guest: p[0].id, note: pick(APART)(first(p[0]), p[1].name) }); }
    } else if (kind === "together") {
      const p = pair((a, b) => !sameHome(a, b) && age(a) >= 18 && Math.abs(age(a) - age(b)) <= 12);
      if (p) { take(...p); out.push({ guest: p[0].id, note: pick(TOGETHER)(first(p[0]), p[1].name) }); }
    } else if (kind === "cold") {
      const g = one((x) => age(x) >= 70 && !x.flags.includes("health_sensitive"));
      if (g) { take(g); out.push({ guest: g.id, note: pick(COLD)(first(g)) }); }
    } else if (kind === "walk") {
      const g = one((x) => age(x) >= 68 && !x.flags.includes("walker") && !x.flags.includes("wheelchair"));
      if (g) { take(g); out.push({ guest: g.id, note: pick(WALK)(first(g)) }); }
    } else {
      const g = one((x) => age(x) >= 18 && x.diet !== "veg" && x.diet !== "jain");
      if (g) { take(g); out.push({ guest: g.id, note: pick(FOOD)(first(g)) }); }
    }
  }
  return out;
}
