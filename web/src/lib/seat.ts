// "Find my seat": what a guest sees after scanning their QR code. On AWS the code holds a short token and the page
// asks the server, which reads the accepted plan (so a re-seat on the day moves the guest on their phone too). Without
// a server (local and mock), the card itself is packed into the link.
import type { Instance } from "./types";

/** Chairs within each table (solver/shaadi/seats.py): chair numbers follow venue.ts chairSpots. */
export interface TableSeats {
  zone: string;
  chairs: number;
  seat: Record<string, number>;            // guest -> chair number, 1-based
  lap: Record<string, string>;             // baby -> whose lap
  why: Record<string, string[]>;
  exact: boolean;
}
export interface SeatPlan { tables: Record<string, TableSeats> }

export interface SeatCard {
  event: string;
  name: string;
  table: string | null;
  seat?: number | null;                    // chair number at the table; none for a baby on a lap
  lap?: boolean;
  table_at: { x: number; y: number; w: number } | null;
  venue: { width?: number | null; depth?: number | null };
  landmarks: { kind: string; x: number; y: number; w: number; h: number; name?: string }[];
  tables: { x: number; y: number; w: number }[];
  updated?: number;
}

/** The same card the server builds (GET /seat/{token}): this guest's name and table, nobody else's. */
export function seatCard(inst: Instance, assignment: Record<string, string>, guest: string, chairs?: SeatPlan): SeatCard {
  const g = inst.guests.find((x) => x.id === guest)!;
  const z = inst.venue.zones.find((x) => x.id === assignment[guest]);
  const t = z ? chairs?.tables[z.id] : undefined;
  return {
    event: inst.event_name, name: g.name, table: z ? z.name || z.id : null,
    seat: t?.seat[guest] ?? null, lap: !!t?.lap[guest],
    table_at: z ? { x: z.x, y: z.y, w: z.w || 15 } : null,
    venue: { width: inst.venue.width, depth: inst.venue.depth },
    landmarks: inst.venue.landmarks.filter((l) => ["stage", "entrance", "washroom"].includes(l.kind))
      .map((l) => ({ kind: l.kind, x: l.x, y: l.y, w: l.w ?? 0, h: l.h ?? 0, name: l.name })),
    tables: inst.venue.zones.filter((t) => t.status !== "unavailable").map((t) => ({ x: t.x, y: t.y, w: t.w || 15 })),
  };
}

const b64url = (bytes: Uint8Array) => btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

/** A link that carries the card itself: #/seat/~<base64url JSON>. */
export function packedLink(card: SeatCard): string {
  const short = { ...card, tables: card.tables.map((t) => [t.x, t.y, t.w]) };
  return `${location.origin}${location.pathname}#/seat/~${b64url(new TextEncoder().encode(JSON.stringify(short)))}`;
}

export function unpack(s: string): SeatCard {
  const bin = atob(s.replace(/-/g, "+").replace(/_/g, "/"));
  const raw = JSON.parse(new TextDecoder().decode(Uint8Array.from(bin, (c) => c.charCodeAt(0))));
  return { ...raw, tables: (raw.tables as number[][]).map(([x, y, w]) => ({ x, y, w })) };
}
