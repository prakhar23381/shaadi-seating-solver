// Drawing geometry for a measured venue (decimetres). Mirrors solver/shaadi/geometry.py closely enough to draw what
// the layout solver decided (the stage frame, walkways, each table's clear line to the stage); it never decides.
import type { Dir, LayoutSpec, Venue, Zone } from "./types";

export interface Box { x: number; y: number; w: number; h: number }

/** Legacy demo data has no sizes: draw those tables at this radius. */
export const LEGACY_TABLE_R = 10.5;
export const CHAIR_R = 2.2;
const CHAIR_OUT = 3.2;            // chair centre beyond the table edge

export const measured = (v: Venue) => !!v.width && !!v.depth;

export function tableR(z: Zone): number {
  return z.w ? z.w / 2 : LEGACY_TABLE_R;
}

export function isRect(z: Zone): boolean {
  return !!z.w && !!z.h;
}

/** Table-top size on the plan (after rotation). */
export function tableSize(z: Zone): { w: number; h: number } {
  if (!isRect(z)) return { w: 2 * tableR(z), h: 2 * tableR(z) };
  return z.rot === 90 ? { w: z.h!, h: z.w! } : { w: z.w!, h: z.h! };
}

export function chairSpots(z: Zone, n: number): { x: number; y: number }[] {
  if (!isRect(z)) {
    const r = tableR(z) + CHAIR_OUT;
    return Array.from({ length: n }, (_, i) => {
      const a = (i / n) * Math.PI * 2 - Math.PI / 2;
      return { x: z.x + Math.cos(a) * r, y: z.y + Math.sin(a) * r };
    });
  }
  // Chairs along the two long sides, the odd one at an end.
  const { w, h } = tableSize(z);
  const along = w >= h;
  const long = along ? w : h;
  const perSide = Math.floor(n / 2);
  const out: { x: number; y: number }[] = [];
  for (const side of [-1, 1]) {
    for (let i = 0; i < perSide; i++) {
      const t = -long / 2 + (long * (i + 0.5)) / perSide;
      const off = side * ((along ? h : w) / 2 + CHAIR_OUT);
      out.push(along ? { x: z.x + t, y: z.y + off } : { x: z.x + off, y: z.y + t });
    }
  }
  if (n % 2) out.push(along ? { x: z.x + w / 2 + CHAIR_OUT, y: z.y } : { x: z.x, y: z.y + h / 2 + CHAIR_OUT });
  return out;
}

/** The part of the plan to show: the room (plus a margin for labels) or, for unmeasured data, everything placed. */
export function viewBox(v: Venue, pad = 26): Box {
  if (measured(v)) return { x: -pad, y: -pad, w: v.width! + 2 * pad, h: v.depth! + 2 * pad };
  const xs = [...v.zones.map((z) => z.x), ...v.landmarks.map((l) => l.x), ...v.heaters.map((h) => h.x)];
  const ys = [...v.zones.map((z) => z.y), ...v.landmarks.map((l) => l.y), ...v.heaters.map((h) => h.y)];
  const x = Math.min(...xs) - 24;
  const y = Math.min(...ys) - 20;
  return { x, y, w: Math.max(...xs) + 24 - x, h: Math.max(...ys) + 24 - y };
}

// --- the stage frame -----------------------------------------------------------------------------------------------

const FACE: Record<Dir, [number, number]> = { N: [0, -1], S: [0, 1], E: [1, 0], W: [-1, 0] };

export interface StageFrame {
  ox: number; oy: number; fx: number; fy: number; ux: number; uy: number; halfWidth: number; facing: Dir;
}

export function stageFrame(v: Venue, facing?: Dir | null): StageFrame | null {
  const stages = v.landmarks.filter((l) => l.kind === "stage")
    .sort((a, b) => a.x - b.x || a.y - b.y || (a.w ?? 0) - (b.w ?? 0) || (a.h ?? 0) - (b.h ?? 0));
  const s = stages[0];
  if (!s || !measured(v)) return null;
  const w = s.w ?? 0;
  const h = s.h ?? 0;
  let f: Dir = facing ?? "S";
  if (!facing) {
    const gaps: [number, Dir][] = [[2 * s.y - h, "S"], [2 * v.depth! - (2 * s.y + h), "N"],
      [2 * s.x - w, "E"], [2 * v.width! - (2 * s.x + w), "W"]];
    f = gaps.reduce((a, b) => (b[0] < a[0] ? b : a))[1];
  }
  const [fx, fy] = FACE[f];
  const half = Math.ceil((fx === 0 ? h : w) / 2);
  return { ox: s.x + fx * half, oy: s.y + fy * half, fx, fy, ux: fy, uy: -fx,
           halfWidth: Math.floor((fx === 0 ? w : h) / 2), facing: f };
}

export function toLocal(fr: StageFrame, x: number, y: number): [number, number] {
  const dx = x - fr.ox, dy = y - fr.oy;
  return [dx * fr.ux + dy * fr.uy, dx * fr.fx + dy * fr.fy];
}

export function toGlobal(fr: StageFrame, u: number, v: number): [number, number] {
  return [fr.ox + u * fr.ux + v * fr.fx, fr.oy + u * fr.uy + v * fr.fy];
}

/** Points along the stage front that sightlines aim at, the couple (the middle) first. */
export function sightTargets(fr: StageFrame): [number, number][] {
  return [0, -4, 4, -8, 8].map((k) => toGlobal(fr, Math.sign(k) * Math.floor((Math.abs(k) * fr.halfWidth) / 10), 0));
}

/** Tables further than this (decimetres, about a row and a half) in front are seen over: the solver's SIGHT_REACH. */
const SIGHT_REACH = 50;

function blocks(v: [number, number], t: [number, number], b: [number, number], r: number): boolean {
  if ((b[0] - v[0]) ** 2 + (b[1] - v[1]) ** 2 > SIGHT_REACH * SIGHT_REACH) return false;
  const dx = t[0] - v[0], dy = t[1] - v[1];
  const L = dx * dx + dy * dy;
  const p = (b[0] - v[0]) * dx + (b[1] - v[1]) * dy;
  if (p <= 0 || p >= L) return false;
  const cross = (b[0] - v[0]) * dy - (b[1] - v[1]) * dx;
  return (cross * cross) / L < r * r;
}

/** Each table's first clear line to the stage (the couple if possible), as the layout solver measures it. */
export function sightlines(v: Venue, spec: LayoutSpec | null | undefined): { zone: string; to: [number, number]; couple: boolean }[] {
  const fr = stageFrame(v, spec?.stage_facing);
  if (!fr) return [];
  const margin = spec?.sightline_margin ?? 4;
  const targets = sightTargets(fr);
  const depth = new Map(v.zones.map((z) => [z.id, toLocal(fr, z.x, z.y)[1]]));
  const out: { zone: string; to: [number, number]; couple: boolean }[] = [];
  for (const q of v.zones) {
    const i = targets.findIndex((t) => !v.zones.some((p) =>
      depth.get(p.id)! < depth.get(q.id)! &&
      blocks([q.x, q.y], t, [p.x, p.y], Math.max(p.w ?? 0, p.h ?? 0) / 2 + margin)));
    if (i >= 0) out.push({ zone: q.id, to: targets[i], couple: i === 0 });
  }
  return out;
}

/** The clear paths from each entrance to the middle of the stage front. */
export function walkways(v: Venue, spec: LayoutSpec | null | undefined): [number, number, number, number][] {
  const fr = stageFrame(v, spec?.stage_facing);
  if (!fr || !spec) return [];
  return v.landmarks.filter((l) => l.kind === "entrance").map((l) => [l.x, l.y, fr.ox, fr.oy]);
}

export function metres(dm: number): string {
  const m = dm / 10;
  return `${Number.isInteger(m) ? m : m.toFixed(1)} m`;
}
