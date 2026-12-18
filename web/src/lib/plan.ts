// Everything the planner screens derive from an instance plus a seating: groups, warmth, and plain-language
// reasons for where each guest sits. Pure functions; the solver's decision is never recomputed here, only explained.
import type { Guest, Instance, SolverEvent, Zone } from "./types";
import { tier, zoneWarmth } from "./warmth";

export interface Group {
  id: string;
  label: string;
  side: Guest["side"];
  guests: Guest[];
}

export interface Model {
  instance: Instance;
  guests: Map<string, Guest>;
  attending: Guest[];
  zones: Map<string, Zone>;
  warmth: Record<string, number>;
  warm: (zoneId: string | undefined) => boolean;
  tierOf: Map<string, 1 | 2 | 3>;
  groups: Group[];
  groupOf: Map<string, Group>;
  /** guest -> [other guest, relation kind, weight] */
  links: Map<string, { other: string; kind: string; weight: number }[]>;
}

const SIDE_LABEL: Record<string, string> = { bride: "Bride's", groom: "Groom's", both: "Both sides'" };

function groupLabel(tag: string, members: Guest[]): string {
  const [side, kind] = tag.split("-");
  if (kind === "family") {
    const counts = new Map<string, number>();
    for (const g of members) {
      const surname = g.household?.split("-")[1];
      if (surname) counts.set(surname, (counts.get(surname) ?? 0) + 1);
    }
    const top = [...counts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0];
    return top ? `${top} family` : `${SIDE_LABEL[side]} family`;
  }
  if (kind === "parents") return "Parents' friends";
  const what: Record<string, string> = { office: "office", college: "college friends", neighbours: "neighbours", school: "school friends" };
  return `${SIDE_LABEL[side] ?? ""} ${what[kind] ?? kind}`.trim();
}

export function buildModel(instance: Instance): Model {
  const guests = new Map(instance.guests.map((g) => [g.id, g]));
  const attending = instance.guests.filter((g) => g.rsvp !== "declined");
  const zones = new Map(instance.venue.zones.map((z) => [z.id, z]));
  const warmth = zoneWarmth(instance.venue);
  const warm = (z: string | undefined) => z !== undefined && (warmth[z] ?? 0) >= instance.settings.warm_threshold;
  const tierOf = new Map(attending.map((g) => [g.id, tier(g, instance.settings)]));

  const byTag = new Map<string, Guest[]>();
  for (const g of attending) {
    const t = g.tags[0] ?? `${g.side}-other`;
    if (!byTag.has(t)) byTag.set(t, []);
    byTag.get(t)!.push(g);
  }
  const sideOrder = { bride: 0, groom: 1, both: 2 };
  const groups: Group[] = [...byTag.entries()]
    .map(([id, members]) => ({ id, label: groupLabel(id, members), side: members[0].side, guests: members }))
    .sort((a, b) => sideOrder[a.side] - sideOrder[b.side] || b.guests.length - a.guests.length);
  const groupOf = new Map<string, Group>();
  for (const gr of groups) for (const g of gr.guests) groupOf.set(g.id, gr);

  const links = new Map<string, { other: string; kind: string; weight: number }[]>();
  const add = (a: string, b: string, kind: string, weight: number) => {
    if (!links.has(a)) links.set(a, []);
    links.get(a)!.push({ other: b, kind, weight });
  };
  for (const r of instance.relations) {
    add(r.a, r.b, r.kind, r.weight);
    add(r.b, r.a, r.kind, r.weight);
  }
  return { instance, guests, attending, zones, warmth, warm, tierOf, groups, groupOf, links };
}

export function firstName(g: Guest): string {
  return g.name.split(" ")[0];
}

/** Short description of why a guest needs warmth, or null. */
export function warmthNeed(g: Guest, t: 1 | 2 | 3): string | null {
  if (g.flags.includes("infant")) return "a baby";
  if (g.flags.includes("pregnant")) return "pregnant";
  if (g.flags.includes("health_sensitive")) return "health-sensitive";
  if (t === 1) return `${g.age} years old`;
  if (g.flags.includes("walker") || g.flags.includes("wheelchair")) return "uses a walking aid";
  if (t === 2) return `${g.age} years old`;
  return null;
}

/** Badges shown next to a guest's name. */
export function badges(g: Guest, t: 1 | 2 | 3): string[] {
  const out: string[] = [];
  if (g.flags.includes("infant")) out.push("Baby");
  else if (g.age != null && g.age >= 65) out.push(`${g.age}`);
  if (g.flags.includes("pregnant")) out.push("Pregnant");
  if (g.flags.includes("health_sensitive")) out.push("Health");
  if (g.flags.includes("wheelchair")) out.push("Wheelchair");
  if (g.flags.includes("walker")) out.push("Walker");
  if (t === 3 && out.length) return out.slice(0, 1);
  return out;
}

export interface Reason {
  /** true: satisfied, false: not met, null: neutral fact */
  ok: boolean | null;
  text: string;
  /** a two- or three-word label for a badge; `text` becomes its tooltip */
  short: string;
}

/** Why this guest sits where they do, in the order a planner cares about. */
export function explainGuest(m: Model, id: string, seats: Map<string, string>): Reason[] {
  const g = m.guests.get(id);
  if (!g) return [];
  const zid = seats.get(id);
  if (!zid) return [{ ok: false, text: "Not seated yet.", short: "Not seated" }];
  const z = m.zones.get(zid)!;
  const t = m.tierOf.get(id) ?? 3;
  const out: Reason[] = [];
  const need = warmthNeed(g, t);
  const isWarm = m.warm(zid);
  if (need) {
    out.push(isWarm
      ? { ok: true, text: `Warm table. ${firstName(g)} is ${need}, so a heated seat came first.`, short: "Warm seat first" }
      : { ok: false, text: `Cold table, although ${firstName(g)} is ${need}.`, short: "Cold, needs warmth" });
  } else {
    out.push(isWarm
      ? { ok: null, text: "Warm table, with seats left after everyone in need was seated.", short: "Warm table" }
      : { ok: null, text: "Unheated table. Warm seats went to elders and babies first.", short: "Unheated table" });
  }
  if (z.indoor) out.push({ ok: null, text: `${z.name} is indoors.`, short: "Indoors" });

  const name = (o: string) => m.guests.get(o)?.name ?? o;
  const together: string[] = [];
  let friends = 0;
  let friendsTotal = 0;
  for (const l of m.links.get(id) ?? []) {
    const same = seats.get(l.other) === zid;
    if (l.kind === "must_together") {
      if (same) together.push(name(l.other));
      else out.push({ ok: false, text: `Not with ${name(l.other)}, though they must sit together.`, short: `Apart from ${firstName(m.guests.get(l.other) ?? g)}` });
    } else if (l.kind === "keep_apart") {
      const other = tableName(m, seats.get(l.other));
      out.push(same
        ? { ok: false, text: `At the same table as ${name(l.other)}, though they must be kept apart.`, short: `With ${name(l.other)}` }
        : { ok: true, text: `Kept away from ${name(l.other)}, who sits at ${other}.`, short: `Away from ${name(l.other)}` });
    } else if (l.weight > 0) {
      friendsTotal++;
      if (same) friends++;
    } else if (l.weight < 0 && same) {
      out.push({ ok: false, text: `Shares a table with ${name(l.other)}, whom they'd rather avoid.`, short: `Near ${name(l.other)}` });
    }
  }
  if (together.length) out.push({ ok: true, text: `With ${together.join(", ")}: the household sits together.`, short: "Household together" });

  const group = m.groupOf.get(id);
  const groupHere = group ? group.guests.filter((o) => o.id !== id && seats.get(o.id) === zid).length : 0;
  if (friendsTotal) {
    out.push({
      ok: friends > 0,
      short: `Knows ${friends} of ${friendsTotal} here`,
      text: friends > 0
        ? friendsTotal === 1
          ? `Sits with the one person ${firstName(g)} knows best.`
          : friends === friendsTotal
            ? `Sits with all ${friendsTotal} people ${firstName(g)} knows best.`
            : `Sits with ${friends} of the ${friendsTotal} people ${firstName(g)} knows best.`
        : friendsTotal === 1
          ? `The one person ${firstName(g)} knows best sits at another table.`
          : `None of the ${friendsTotal} people ${firstName(g)} knows best are at this table.`,
    });
  } else if (group) {
    out.push({ ok: groupHere > 0, short: groupHere > 0 ? `${groupHere} from ${group.label}` : "No one from group",
               text: groupHere > 0 ? `${groupHere} others from the ${group.label} at this table.` : `No one else from the ${group.label} here.` });
  }
  if ((g.flags.includes("wheelchair") || g.flags.includes("walker"))) {
    out.push(z.accessible ? { ok: true, text: "Step-free table near a clear path.", short: "Step-free" }
      : { ok: null, text: "Table is not marked step-free.", short: "Not step-free" });
  }
  return out;
}

export interface TableSummary {
  zone: Zone;
  guests: Guest[];
  warm: boolean;
  needWarmth: number;
}

export function tables(m: Model, seats: Map<string, string>): TableSummary[] {
  const by = new Map<string, Guest[]>();
  for (const [gid, zid] of seats) {
    const g = m.guests.get(gid);
    if (!g) continue;
    if (!by.has(zid)) by.set(zid, []);
    by.get(zid)!.push(g);
  }
  return m.instance.venue.zones.map((zone) => {
    const guests = (by.get(zone.id) ?? []).sort(
      (a, b) => (m.groupOf.get(a.id)?.id ?? "").localeCompare(m.groupOf.get(b.id)?.id ?? "") ||
        (a.household ?? "").localeCompare(b.household ?? "") || a.name.localeCompare(b.name));
    return { zone, guests, warm: m.warm(zone.id), needWarmth: guests.filter((g) => (m.tierOf.get(g.id) ?? 3) < 3).length };
  });
}

/** Who at this table knows nobody else there. */
export function lonelyGuests(m: Model, seats: Map<string, string>): string[] {
  const out: string[] = [];
  for (const g of m.attending) {
    const z = seats.get(g.id);
    if (!z || g.flags.includes("infant")) continue;
    const knows = (m.links.get(g.id) ?? []).some((l) => (l.kind === "must_together" || l.weight > 0) && seats.get(l.other) === z)
      || m.attending.some((o) => o.id !== g.id && o.household && o.household === g.household && seats.get(o.id) === z);
    if (!knows) out.push(g.id);
  }
  return out;
}

export interface Goals {
  t1: [number, number];
  t2: [number, number];
  t3: [number, number];
  known: [number, number];
  seated: [number, number];
}

export function goals(m: Model, seats: Map<string, string>): Goals {
  const c = { 1: [0, 0], 2: [0, 0], 3: [0, 0] } as Record<1 | 2 | 3, [number, number]>;
  for (const g of m.attending) {
    const t = m.tierOf.get(g.id) ?? 3;
    c[t][1]++;
    if (m.warm(seats.get(g.id))) c[t][0]++;
  }
  const seated = m.attending.filter((g) => seats.has(g.id)).length;
  // as the verifier counts it: babies are not expected to know anyone
  const counted = m.attending.filter((g) => seats.has(g.id) && !g.flags.includes("infant")).length;
  return { t1: c[1], t2: c[2], t3: c[3], known: [counted - lonelyGuests(m, seats).length, counted], seated: [seated, m.attending.length] };
}

/** The recorded file may hold the run more than once; keep the last complete pass. */
export function lastPass(events: SolverEvent[]): SolverEvent[] {
  const ends = events.map((e, i) => (e.phase === "VERIFY" ? i : -1)).filter((i) => i >= 0);
  if (ends.length < 2) return events;
  return events.slice(ends[ends.length - 2] + 1, ends[ends.length - 1] + 1);
}

// ------------------------------------------------------------------------------------------- table inspector helpers

/** "Z07" or a zone -> "Table 7" (the zone's own name when it has one). */
export function tableName(m: Model, id: string | undefined): string {
  if (!id) return "no table";
  return m.zones.get(id)?.name ?? `Table ${Number(id.replace(/\D/g, "")) || id}`;
}

/** Short need mark for lists: "85, walker", "baby", "pregnant", "68, unwell", "72". Null for tier 3. */
export function needMark(g: Guest, t: 1 | 2 | 3): string | null {
  if (g.flags.includes("infant")) return "baby";
  if (g.flags.includes("pregnant")) return "pregnant";
  const aid = g.flags.includes("wheelchair") ? "wheelchair" : g.flags.includes("walker") ? "walker" : null;
  if (g.flags.includes("health_sensitive")) return `${g.age != null ? `${g.age}, ` : ""}unwell`;
  if (t === 3) return null;
  return [g.age, aid].filter((x) => x != null).join(", ") || null;
}

export interface Tie { text: string; short: string; apart: boolean }
export interface Household { key: string; label: string; side: Guest["side"]; guests: Guest[]; ties: Tie[] }

function householdLabel(m: Model, key: string, members: Guest[]): string {
  if (key.startsWith("grp:")) return m.groupOf.get(members[0].id)?.label ?? "Guests";
  const names = [...new Set(members.map((g) => g.name.split(" ").slice(-1)[0]))];
  const group = m.groupOf.get(members[0].id)?.label;
  // name a household by its eldest member, so two Joshi households at one table can be told apart
  const eldest = [...members].filter((g) => !g.flags.includes("infant")).sort((a, b) => (b.age ?? 0) - (a.age ?? 0))[0] ?? members[0];
  const base = key.endsWith("-elders") ? `${names.join(" and ")} elders` : `${eldest.name}'s household`;
  return group && !group.startsWith(names[0]) ? `${base} (${group})` : base;
}

/** The people at a table, grouped by household (single guests by their group), most in need first. */
export function householdsAt(m: Model, seats: Map<string, string>, zoneId: string): Household[] {
  const here = m.attending.filter((g) => seats.get(g.id) === zoneId);
  const size = new Map<string, number>();
  for (const g of m.attending) if (g.household) size.set(g.household, (size.get(g.household) ?? 0) + 1);
  const by = new Map<string, Guest[]>();
  for (const g of here) {
    const key = g.household && (size.get(g.household) ?? 0) > 1 ? g.household : `grp:${m.groupOf.get(g.id)?.id ?? g.side}`;
    if (!by.has(key)) by.set(key, []);
    by.get(key)!.push(g);
  }
  const t = (g: Guest) => m.tierOf.get(g.id) ?? 3;
  const name = (id: string) => m.guests.get(id)?.name ?? id;
  const out: Household[] = [...by.entries()].map(([key, guests]) => {
    guests.sort((a, b) => t(a) - t(b) || (b.age ?? 0) - (a.age ?? 0));
    const ties: Tie[] = [];
    const ids = new Set(guests.map((g) => g.id));
    if (guests.some((g) => (m.links.get(g.id) ?? []).some((l) => l.kind === "must_together" && ids.has(l.other)))) {
      ties.push({ text: "This household must sit at one table.", short: "Sit together", apart: false });
    }
    for (const g of guests) {
      for (const l of m.links.get(g.id) ?? []) {
        if (l.kind === "keep_apart") {
          const where = seats.get(l.other);
          ties.push({ text: `${g.name} is kept apart from ${name(l.other)}${where ? `, who sits at ${tableName(m, where)}` : ""}.`,
                      short: `${firstName(g)} apart from ${name(l.other)}`, apart: true });
        } else if (l.kind === "must_together" && !ids.has(l.other) && seats.get(l.other) === zoneId) {
          ties.push({ text: `${g.name} sits with ${name(l.other)}, as asked.`, short: `${firstName(g)} with ${firstName(m.guests.get(l.other) ?? g)}`, apart: false });
        }
      }
    }
    return { key, label: householdLabel(m, key, guests), side: guests[0].side, guests, ties };
  });
  return out.sort((a, b) => Math.min(...a.guests.map(t)) - Math.min(...b.guests.map(t))
    || b.guests.filter((g) => t(g) === 1).length - a.guests.filter((g) => t(g) === 1).length
    || b.guests.length - a.guests.length);
}

/** Seat number of each guest at a table, in the order the map draws the chairs (babies sit on a lap). */
export function seatNumbers(m: Model, seats: Map<string, string>, zoneId: string): Map<string, number> {
  const s = tables(m, seats).find((x) => x.zone.id === zoneId);
  const out = new Map<string, number>();
  s?.guests.filter((g) => !g.flags.includes("infant")).forEach((g, i) => out.set(g.id, i + 1));
  return out;
}

const NEED_WORDS = "65+, unwell, pregnant or a baby";

/** One sentence that says why this table holds who it holds. */
export function tableLead(m: Model, seats: Map<string, string>, zoneId: string): string {
  const s = tables(m, seats).find((x) => x.zone.id === zoneId);
  if (!s) return "";
  const n = s.guests.length;
  if (n === 0) return seats.size ? "Nobody sits here: a spare table from the extra seats the layout keeps." : "Nobody is seated here yet.";
  if (s.warm) {
    return s.needWarmth
      ? `Warm seats went by need: ${s.needWarmth} of the ${n} here are ${NEED_WORDS}.`
      : `A warm table, used for families once everyone in need was seated warm.`;
  }
  return s.needWarmth
    ? `${s.needWarmth} ${s.needWarmth === 1 ? "guest here needs" : "guests here need"} warmth but sit${s.needWarmth === 1 ? "s" : ""} at a cold table.`
    : "No heater reaches this table, so nobody who needs warmth sits here.";
}

export type WhyNot =
  | { kind: "warm"; id: string; name: string; free: number; need: number; guests: number }
  | { kind: "tepid"; ids: string[]; names: string; threshold: number }
  | { kind: "all"; tables: number; used: number; cap: number; need: number };

/** "Why not another warm table": what holds each warm table instead, and why the lukewarm ones don't count. */
export function whyNot(m: Model, seats: Map<string, string>, zoneId: string): WhyNot[] {
  const all = tables(m, seats);
  const me = all.find((x) => x.zone.id === zoneId);
  if (!me || me.guests.length === 0) return [];
  const sitting = (x: TableSummary) => x.guests.filter((g) => !g.flags.includes("infant")).length;
  const warmOthers = all.filter((x) => x.warm && x.zone.id !== zoneId);
  if (!me.warm && me.needWarmth === 0) {
    return [{
      kind: "all", tables: warmOthers.length, used: warmOthers.reduce((a, x) => a + sitting(x), 0),
      cap: warmOthers.reduce((a, x) => a + x.zone.capacity, 0), need: warmOthers.reduce((a, x) => a + x.needWarmth, 0),
    }];
  }
  const out: WhyNot[] = warmOthers.map((x) => ({
    kind: "warm", id: x.zone.id, name: x.zone.name, free: Math.max(0, x.zone.capacity - sitting(x)), need: x.needWarmth, guests: x.guests.length,
  }));
  const tepid = all.filter((x) => !x.warm && (m.warmth[x.zone.id] ?? 0) > 0 && x.zone.id !== zoneId);
  if (tepid.length) {
    out.push({ kind: "tepid", ids: tepid.map((x) => x.zone.id), names: tepid.map((x) => x.zone.name.replace("Table ", "")).join(", "),
               threshold: m.instance.settings.warm_threshold });
  }
  return out;
}
