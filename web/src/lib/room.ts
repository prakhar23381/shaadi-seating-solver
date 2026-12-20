// Sizing the room to the guest list. The floor area comes from a fit to the layout solver itself: for each guest
// count, the smallest room of the demo lawn's shape (with its stage, counters, aisles and walkway) that the solver
// could fill. If a layout still doesn't fit, the editor grows the room by what the solver reports was missing.
import type { Landmark, Venue } from "./types";

/**
 * Floor area in square metres that fits `guests`: a straight line through the layout solver's smallest fits for the
 * demo lawn's shape (40 guests 436 m², 80 guests 623 m², 150 guests 877 m², 300 guests 1520 m²), plus 6% so the
 * worst of those (80 guests, 3% above the line) still fits.
 */
export const AREA_FIXED = 275;     // stage, counters, gate and walkway: the same for any wedding
export const AREA_PER_GUEST = 4.13;
const MARGIN = 1.06;
const MIN_W = 200, MIN_D = 160;    // decimetres: a stage, two aisles and a row of tables

/** Width and depth (decimetres) for `guests`, in the same proportions as `like` (the current room). */
export function fitRoom(guests: number, like: { width?: number; depth?: number }): { width: number; depth: number } {
  const aspect = like.width && like.depth ? like.width / like.depth : 9 / 7;
  const area = (AREA_FIXED + AREA_PER_GUEST * Math.max(guests, 1)) * MARGIN * 100;   // square decimetres
  let width = Math.sqrt(area * aspect);
  let depth = width / aspect;
  if (width < MIN_W) { width = MIN_W; depth = Math.max(MIN_D, area / width); }
  if (depth < MIN_D) { depth = MIN_D; width = Math.max(MIN_W, area / depth); }
  // round to half a metre, the way a planner would quote it
  return { width: Math.ceil(width / 5) * 5, depth: Math.ceil(depth / 5) * 5 };
}

/** The same room grown by `factor` in both directions. */
export function grow(v: Venue, factor: number): { width: number; depth: number } {
  return { width: Math.ceil(((v.width ?? 360) * factor) / 5) * 5, depth: Math.ceil(((v.depth ?? 280) * factor) / 5) * 5 };
}

/**
 * The venue at a new size, with no tables (they are placed again); heaters move like everything else. Things keep their real size. Something
 * centred on an axis (the stage, the gate) stays centred; anything else keeps its distance to the nearer wall, so
 * counters stay along the back and washrooms on the side walls, and side-by-side counters stay side by side.
 */
export function resizeVenue(v: Venue, size: { width: number; depth: number }): Venue {
  const W0 = v.width ?? size.width, D0 = v.depth ?? size.depth;
  const place = (c: number, half: number, old: number, now: number) => {
    const at = Math.abs(c - old / 2) <= 0.05 * old ? now / 2 : c < old / 2 ? c : now - (old - c);
    return Math.round(Math.min(now - half, Math.max(half, at)));
  };
  const move = <T extends { x: number; y: number; w?: number; h?: number }>(t: T): T => ({
    ...t, x: place(t.x, (t.w ?? 0) / 2, W0, size.width), y: place(t.y, (t.h ?? 0) / 2, D0, size.depth),
  });
  return {
    ...v, width: size.width, depth: size.depth, zones: [], heaters: v.heaters.map(move),
    landmarks: unclash(v.landmarks.map(move), size.width), areas: (v.areas ?? []).map(move),
  };
}

/**
 * In a smaller room, things kept at their distance from a wall can run into something centred (the Jain counter
 * into the gate). Centred things stay put; the rest, nearest the centre first, slide sideways toward their own wall
 * until they are clear.
 */
function unclash(ls: Landmark[], W: number): Landmark[] {
  const out = ls.map((l) => ({ ...l }));
  const half = (l: Landmark) => (l.w ?? 0) / 2, halfH = (l: Landmark) => (l.h ?? 0) / 2;
  const hit = (a: Landmark, b: Landmark) =>
    Math.abs(a.x - b.x) < half(a) + half(b) && Math.abs(a.y - b.y) < halfH(a) + halfH(b);
  const fixed = out.filter((l) => Math.abs(l.x - W / 2) < 1);
  const placed = [...fixed];
  const rest = out.filter((l) => !fixed.includes(l)).sort((a, b) => Math.abs(a.x - W / 2) - Math.abs(b.x - W / 2));
  for (const l of rest) {
    const left = l.x < W / 2;
    for (let k = 0; k < placed.length; k++) {
      const o = placed.find((p) => hit(l, p));
      if (!o) break;
      l.x = left ? o.x - half(o) - half(l) : o.x + half(o) + half(l);
      l.x = Math.round(Math.min(W - half(l), Math.max(half(l), l.x)));
    }
    placed.push(l);
  }
  return out;
}
