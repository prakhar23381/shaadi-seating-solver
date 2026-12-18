// Zone warmth: a line-for-line port of solver/shaadi/warmth.py (integer arithmetic), so the venue canvas shades
// zones exactly as the solver sees them. Coordinates are decimetres; y grows south.
import type { Guest, Heater, Settings, Venue, Zone } from "./types";

// (max distance in dm, heat per unit of heater power)
export const FALLOFF: [number, number][] = [[20, 3], [40, 2], [60, 1]];
export const MAX_WARMTH = 3;

export function heaterHeat(z: Zone, h: Heater): number {
  if (h.status !== "on") return 0;
  const d2 = (z.x - h.x) ** 2 + (z.y - h.y) ** 2;
  for (const [r, heat] of FALLOFF) if (d2 <= r * r) return h.power * heat;
  return 0;
}

function upwind(z: Zone, dir: Venue["wind"]["direction"]): number {
  return { N: -z.y, S: z.y, E: z.x, W: -z.x }[dir];
}

export function windExposure(v: Venue): Record<string, number> {
  const out: Record<string, number> = {};
  for (const z of v.zones) out[z.id] = 0;
  const s = v.wind.strength;
  if (s === 0 || v.zones.length === 0) return out;
  const us = v.zones.map((z) => upwind(z, v.wind.direction));
  const lo = Math.min(...us);
  const span = Math.max(...us) - lo + 1;
  v.zones.forEach((z, i) => {
    if (z.indoor || z.sheltered) return;
    const band = Math.floor(((us[i] - lo) * 3) / span);
    out[z.id] = band === 2 ? s : band === 1 ? Math.floor(s / 2) : 0;
  });
  return out;
}

export function zoneWarmth(v: Venue): Record<string, number> {
  const exp = windExposure(v);
  const out: Record<string, number> = {};
  for (const z of v.zones) {
    if (z.indoor) {
      out[z.id] = MAX_WARMTH;
      continue;
    }
    const heat = v.heaters.reduce((a, h) => a + heaterHeat(z, h), 0);
    out[z.id] = Math.max(0, Math.min(MAX_WARMTH, heat - exp[z.id]));
  }
  return out;
}

/** Need tier for warmth (1 = most vulnerable), as solver/shaadi/rules.py defines it. */
export function tier(g: Guest, s: Settings): 1 | 2 | 3 {
  const age = g.age ?? 30;
  const has = (f: string) => g.flags.includes(f as Guest["flags"][number]);
  if (has("infant") || has("pregnant") || has("health_sensitive") || age >= s.tier1_age) return 1;
  if (has("walker") || has("wheelchair") || age >= s.tier2_age) return 2;
  return 3;
}
