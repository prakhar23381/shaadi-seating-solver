// The solver's event log, retold as a short decision timeline: what was decided, when, and why.
// Raw messages stay available behind "Details"; zone ids become table names everywhere.
import type { SolverEvent } from "./types";
import type { Model } from "./plan";

export type Kind = "LAYOUT" | "HEAT" | "NEED" | "STAGE" | "MOVE" | "VERIFY";

export interface Chip { label: string; tone?: "met" | "unmet" | "heat" }

export interface Line {
  /** index of the event this line ends at (seek here to see it) */
  at: number;
  /** index of the first event folded into this line */
  from: number;
  t: number;
  kind: Kind;
  /** a few words, always shown */
  title: string;
  /** the numbers, as badges */
  chips: Chip[];
  /** the full sentence, in a tooltip */
  text: string;
  raw: string[];
}

const STAGE_NAME: Record<string, string> = { warmth: "Warm seats", social: "Families", rest: "Comfort" };

/** "Z07" -> "Table 7", in any solver sentence. */
export function tableNames(text: string): string {
  return text.replace(/\bZ0*(\d+)\b/g, "Table $1");
}

/** A solver move line, made readable: "Vijay Verma +1 Z15→Z13 (makes room)" -> "Vijay Verma and 1 more, Table 15 → Table 13 (makes room)". */
function moves(text: string): string {
  return tableNames(
    text
      .replace(/^[A-Za-z]+: better plan \(-?\d+\)\.\s*/, "")
      .replace(/ \+(\d+) (Z\d+)/g, " and $1 more, $2")
      .replace(/ (Z\d+)→(Z\d+)/g, " $1 → $2")
      .replace(/\(\+social \+(\d+)\)/g, "(+$1 familiar)")
      .replace(/\(−social -(\d+)\)/g, "(−$1 familiar)")
      .replace(/, and (\d+) more\.$/, ", and $1 more moves."),
  );
}

export function knowSomeone(m: Model, negLonely: number): [number, number] {
  const counted = m.attending.filter((g) => !g.flags.includes("infant")).length;
  return [counted + negLonely, counted];
}

export function storyLines(events: SolverEvent[], m: Model): Line[] {
  const t0 = events[0]?.ts ?? 0;
  const out: Line[] = [];
  const families = events.filter((e) => e.kind === "layout.family");
  const tried = families.length;
  const fit = families.filter((e) => e.delta?.fits).length;
  const greedy = events.find((e) => e.kind === "candidate" && e.message.startsWith("greedy"));
  const need = m.attending.filter((g) => (m.tierOf.get(g.id) ?? 3) < 3).length;

  let group: Line | null = null;
  let groupStage = "";
  let groupCount = 0;
  let firstScore = "";
  const flush = () => { group = null; groupCount = 0; };

  events.forEach((e, i) => {
    const t = e.ts - t0;
    const push = (kind: Kind, title: string, chips: Chip[], text: string) => {
      flush();
      out.push({ at: i, from: i, t, kind, title, chips, text, raw: [e.message] });
    };
    const stage = e.kind.split(".")[0];

    if (e.phase === "MOVE" || e.phase === "LNS") {
      if (e.kind === "first_plan") {
        const n = e.message.match(/all (\d+) guests/)?.[1];
        return push("MOVE", "First full plan", n ? [{ label: `${n} seated` }] : [], e.message);
      }
      const score = e.message.match(/better plan \((-?\d+)\)/)?.[1];
      if (!group || groupStage !== stage) {
        flush();
        group = { at: i, from: i, t, kind: "MOVE", title: "", chips: [], text: "", raw: [] };
        groupStage = stage;
        firstScore = score ?? "";
        out.push(group);
      }
      const g: Line = group;
      groupCount++;
      g.at = i;
      g.t = t;
      g.raw.push(e.message);
      const latest = e.phase === "LNS"
        ? tableNames(e.message.replace(/: (social|rest) ([+-]\d+) \((\d+) guests? moved\)/,
            (_m, k: string, v: string, n: string) => `: ${k === "social" ? "families" : "comfort"} score ${v}, ${n} ${n === "1" ? "guest" : "guests"} moved`))
        : moves(e.message);
      g.title = `${STAGE_NAME[stage] ?? stage}: improving`;
      g.chips = [{ label: `${groupCount} better ${groupCount === 1 ? "plan" : "plans"}` }];
      if (firstScore && score && firstScore !== score) g.chips.push({ label: `score ${firstScore} → ${score}` });
      g.text = `Latest: ${latest}`;
      return;
    }
    switch (e.kind) {
      case "layout.start": {
        const room = e.message.match(/Room ([^,]+), stage on the (\w+) side/);
        const seats = e.message.match(/need (\d+) seats/)?.[1];
        return push("LAYOUT", room ? `Room ${room[1]}` : "Room",
          [...(room ? [{ label: `stage ${room[2]}` }] : []), ...(seats ? [{ label: `${seats} seats needed` }] : [])],
          e.message.replace(/; planning [\d.]+ with (\d+)% spare\.?/, ", plus $1% spare."));
      }
      case "layout.pick": {
        const mix = e.message.match(/: (\d+ tables \([^)]*\)), (\d+) seats/);
        return push("LAYOUT", `${e.delta?.tables} tables placed`,
          [{ label: `${e.delta?.seats} seats` }, { label: `${fit}/${tried} patterns fit` }],
          `${mix ? mix[1] : ""}. Of the patterns that fit, this one keeps tables closest to the stage with the fewest blocked views.`);
      }
      case "layout.heaters":
        return push("HEAT", `${e.delta?.heaters} ${e.delta?.heaters === 1 ? "heater" : "heaters"} placed`,
          [{ label: `${e.delta?.warm_seats} warm seats`, tone: "heat" }], e.message);
      case "tiers": {
        const n = e.message.match(/(\d+) tier-1.*?(\d+) tier-2/);
        return push("NEED", "Who needs warmth", n ? [{ label: `${n[1]} most at risk` }, { label: `${n[2]} over 65` }] : [],
          n ? `${n[1]} guests are most at risk (80+, unwell, babies, pregnant) and ${n[2]} more are over 65 or use a walking aid.` : e.message);
      }
      case "summary": {
        if (e.phase !== "WARMTH") return;
        const seats = e.message.match(/\((\d+) seats\)/)?.[1];
        const names = (e.zones ?? []).map((z) => z.replace(/^Z0*/, "")).join(", ");
        return push("HEAT", `${(e.zones ?? []).length} warm tables`, seats ? [{ label: `${seats} seats`, tone: "heat" }] : [],
          `Warm tables: ${names}, out of ${m.instance.venue.zones.length}.`);
      }
      case "warmth.locked": {
        const d = e.delta ?? {};
        const warm = (d.warm_tier1 ?? 0) + (d.warm_tier2 ?? 0);
        const proven = e.message.includes("proven");
        return push("STAGE", "Warm seats locked",
          [{ label: `${warm}/${need} warm`, tone: warm === need ? "met" : "unmet" }, ...(proven ? [{ label: "proven best", tone: "met" as const }] : [])],
          `${warm === need ? `All ${need}` : `${warm} of ${need}`} guests who need warmth are at warm tables. Later stages can't undo this.`);
      }
      case "social.locked": {
        const proven = e.message.includes("proven");
        return push("STAGE", "Families locked",
          [{ label: `score ${e.delta?.social}` }, { label: proven ? "proven best" : "time budget", tone: proven ? "met" : undefined }],
          `Families and friends seated together at score ${e.delta?.social}, ${proven ? "proven best" : "the best found within the time budget"}.`);
      }
      case "rest.locked": {
        const [k, of] = knowSomeone(m, e.delta?.neg_lonely ?? 0);
        const tidy = -(e.delta?.neg_tidiness ?? 0);
        return push("STAGE", "Comfort locked",
          [{ label: `${k}/${of} know someone` }, { label: tidy ? `${tidy} under-filled` : "no half-empty tables", tone: tidy ? "unmet" : "met" }],
          `${k} of ${of} guests know someone at their table${tidy ? `; ${tidy} tables are under-filled` : ", and no table is half empty"}.`);
      }
      default:
        break;
    }
    if (e.phase === "VERIFY") {
      const v = e.message.match(/(\d+) violations?/)?.[1] ?? "0";
      const gl = greedy?.message.match(/objective \[([^\]]*)\]/)?.[1].split(",").map(Number);
      const base = gl ? knowSomeone(m, gl[4])[0] : null;
      flush();
      out.push({
        at: i, from: i, t, kind: "VERIFY", title: "Independently checked",
        chips: [{ label: `${v} broken rules`, tone: v === "0" ? "met" : "unmet" }, ...(base != null ? [{ label: `greedy: ${base} know someone` }] : [])],
        text: `A separate checker re-verified every rule.${base != null ? ` A simple greedy seating, for comparison, got ${base} guests next to someone they know.` : ""}`,
        raw: [e.message, ...(greedy ? [greedy.message] : [])],
      });
    }
  });
  return out;
}

export interface StageBar {
  key: string;
  title: string;
  start: number;
  end: number;
  /** event indexes */
  from: number;
  to: number;
  proven: boolean;
  result: string;
}

/** The run as five bars on one time axis (the layout, three solver stages, the check). */
export function stageBars(events: SolverEvent[], m: Model): { bars: StageBar[]; total: number } {
  const t0 = events[0]?.ts ?? 0;
  const total = Math.max(0.1, (events[events.length - 1]?.ts ?? t0) - t0);
  const idx = (k: string) => events.findIndex((e) => e.kind === k);
  const at = (i: number) => (i >= 0 ? events[i].ts - t0 : -1);
  const bars: StageBar[] = [];
  const ls = idx("layout.start");
  const lh = idx("layout.heaters") >= 0 ? idx("layout.heaters") : idx("layout.pick");
  if (ls >= 0 && lh >= 0) {
    const pick = events[idx("layout.pick")]?.delta ?? {};
    const heat = events[lh]?.delta ?? {};
    const nT = pick.tables ?? m.instance.venue.zones.length;
    const nH = heat.heaters ?? m.instance.venue.heaters.length;
    bars.push({ key: "layout", title: "Tables", start: at(ls), end: at(lh), from: ls, to: lh, proven: false,
                result: `${nT} ${nT === 1 ? "table" : "tables"}, ${nH} ${nH === 1 ? "heater" : "heaters"}` });
  }
  const need = m.attending.filter((g) => (m.tierOf.get(g.id) ?? 3) < 3).length;
  for (const [key, title] of [["warmth", "Warm seats"], ["social", "Families"], ["rest", "Comfort"]] as const) {
    const s = idx(`${key}.start`);
    const e = idx(`${key}.locked`);
    if (s < 0) continue;
    const d = e >= 0 ? events[e].delta ?? {} : {};
    const proven = e >= 0 && events[e].message.includes("proven");
    const dur = e >= 0 ? at(e) - at(s) : 0;
    const time = dur < 1 ? "under 1 s" : `${Math.round(dur)} s`;
    const result = e < 0 ? "" : key === "warmth"
      ? `${(d.warm_tier1 ?? 0) + (d.warm_tier2 ?? 0)} of ${need} warm, ${proven ? "proven best" : `best in ${time}`}`
      : key === "social"
        ? `Score ${d.social}, ${proven ? "proven best" : `best in ${time}`}`
        : `${knowSomeone(m, d.neg_lonely ?? 0).join(" of ")} know someone`;
    bars.push({ key, title, start: at(s), end: e >= 0 ? at(e) : at(s), from: s, to: e >= 0 ? e : events.length, proven, result });
  }
  const v = events.findIndex((e) => e.phase === "VERIFY");
  if (v >= 0) {
    const n = events[v].message.match(/(\d+) violations?/)?.[1] ?? "0";
    bars.push({ key: "verify", title: "Checked", start: at(v), end: at(v), from: v, to: v, proven: n === "0",
                result: `${n} broken rules, ${Math.round(total)} s` });
  }
  return { bars, total };
}
