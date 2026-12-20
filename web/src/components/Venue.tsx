import { memo, useMemo } from "react";
import type { KeyboardEvent, MouseEvent } from "react";
import type { Guest, Landmark } from "../lib/types";
import { FALLOFF } from "../lib/warmth";
import { tables, type Model } from "../lib/plan";
import type { SeatPlan, TableSeats } from "../lib/seat";
import { chairSpots, isRect, measured, metres, sightlines, tableR, tableSize, viewBox, walkways } from "../lib/venue";

const LABEL: Record<Landmark["kind"], string> = {
  stage: "Stage",
  dj: "DJ",
  washroom: "Washrooms",
  counter_veg: "Veg food",
  counter_jain: "Jain food",
  counter_nonveg: "Non-veg food",
  entrance: "Entrance",
  dance_floor: "Dance floor",
  bar: "Bar",
};

const DIRECTION: Record<string, string> = { N: "north", S: "south", E: "east", W: "west" };

export type Lens = "warmth" | "side";

interface Props {
  model: Model;
  seats: Map<string, string>;
  selectedGuest?: string | null;
  selectedTable?: string | null;
  /** guests to emphasise (search matches) */
  highlight?: Set<string> | null;
  showHeat?: boolean;
  showSight?: boolean;
  lens?: Lens;
  onGuest?: (id: string) => void;
  onTable?: (id: string) => void;
  /** non-interactive rendering for the landing page */
  preview?: boolean;
  /** each guest's chair (the seats-within-a-table solve); without it guests fill the chairs in list order */
  chairs?: SeatPlan;
}

/** Who sits on which chair round one table, and whose lap each baby is on. */
function arrange(guests: Guest[], capacity: number, t: TableSeats | undefined) {
  const sitting = guests.filter((g) => !g.flags.includes("infant"));
  const babies = guests.filter((g) => g.flags.includes("infant"));
  const solved = !!t && sitting.every((g) => t.seat[g.id]) && babies.every((b) => t.lap[b.id]);
  const n = solved ? t!.chairs : Math.max(capacity, sitting.length);
  const at: (Guest | undefined)[] = Array.from({ length: n });
  if (solved) for (const g of sitting) at[t!.seat[g.id] - 1] = g;
  else sitting.forEach((g, i) => { at[i] = g; });
  return { sitting, babies, n, at, lap: solved ? t!.lap : undefined };
}

// chair glyphs: the shape is the need tier, so it reads without colour
const CHAIR = { dot: 1.6, big: 2.2, diamond: 2.2, empty: 1.7 };

function Chair({ x, y, tier, fill, selected, hit, onClick, title }: {
  x: number; y: number; tier: 1 | 2 | 3; fill: string; selected: boolean; hit: boolean;
  onClick?: (e: MouseEvent) => void; title?: string;
}) {
  const cls = `chair t${tier}${selected ? " selected" : ""}${hit ? " hit" : ""}`;
  const t = title ? <title>{title}</title> : null;
  if (tier === 1) {
    const s = CHAIR.diamond * (selected ? 1.3 : 1);
    return <rect x={x - s} y={y - s} width={s * 2} height={s * 2} transform={`rotate(45 ${x} ${y})`} className={cls}
                 style={{ fill }} onClick={onClick}>{t}</rect>;
  }
  const r = (tier === 2 ? CHAIR.big : CHAIR.dot) * (selected ? 1.35 : 1);
  return <circle cx={x} cy={y} r={r} className={cls} style={{ fill }} onClick={onClick}>{t}</circle>;
}

function Venue({ model, seats, selectedGuest, selectedTable, highlight, showHeat = true, showSight = false,
                 lens = "warmth", onGuest, onTable, preview, chairs }: Props) {
  const { venue, layout, settings } = model.instance;
  // room for the dimension lines above and the scale bar and title block below
  const box = useMemo(() => {
    const b = viewBox(venue, preview ? 4 : 20);
    return preview || !measured(venue) ? b : { ...b, y: b.y - 6, h: b.h + 24 };
  }, [venue, preview]);
  const scaled = measured(venue);
  const W = venue.width ?? 0;
  const D = venue.depth ?? 0;
  const walks = useMemo(() => walkways(venue, layout), [venue, layout]);
  const lines = useMemo(() => (showSight ? sightlines(venue, layout) : []), [venue, layout, showSight]);
  const summary = tables(model, seats);
  const interactive = !preview;
  const zoneAt = new Map(venue.zones.map((z) => [z.id, z]));
  const th = settings.warm_threshold;

  // where each seated guest's chair is, for keep-apart lines; a baby sits beside a parent's chair
  const chairAt = new Map<string, { x: number; y: number }>();
  for (const { zone, guests } of summary) {
    const { sitting, babies, n, at, lap } = arrange(guests, zone.capacity, chairs?.tables[zone.id]);
    const spots = chairSpots(zone, n);
    at.forEach((g, i) => { if (g) chairAt.set(g.id, spots[i]); });
    babies.forEach((b, k) => {
      const parent = lap ? sitting.find((g) => g.id === lap[b.id])
        : sitting.find((g) => g.household && g.household === b.household) ?? sitting[0];
      const p = parent ? chairAt.get(parent.id) : undefined;
      if (p) chairAt.set(b.id, { x: p.x + 2.6 + k * 2.4, y: p.y + 2.2 });
    });
  }

  // keep-apart pairs that involve the selection, drawn as a dashed line between the two chairs
  const focus = new Set<string>();
  if (selectedGuest) focus.add(selectedGuest);
  if (selectedTable) for (const s of summary) if (s.zone.id === selectedTable) for (const g of s.guests) focus.add(g.id);
  const apart: [string, string][] = [];
  if (!preview) {
    for (const id of focus) {
      for (const l of model.links.get(id) ?? []) {
        if (l.kind === "keep_apart" && chairAt.has(id) && chairAt.has(l.other)
            && !apart.some(([a, b]) => (a === l.other && b === id) || (a === id && b === l.other))) {
          apart.push([id, l.other]);
        }
      }
    }
  }

  const dimOthers = !!selectedTable || !!selectedGuest;
  const sideFill = (g: Guest) => (g.side === "bride" ? "var(--bride)" : g.side === "groom" ? "var(--groom)" : "var(--ink-2)");
  const wind = venue.wind;
  const sel = selectedTable ? summary.find((s) => s.zone.id === selectedTable) : undefined;

  return (
    <svg className={`venue${preview ? " preview" : ""}${scaled ? " scaled" : ""}`}
         viewBox={`${box.x} ${box.y} ${box.w} ${box.h}`} preserveAspectRatio="xMidYMid meet"
         role={preview ? "img" : "group"}
         aria-label={scaled ? `Floor plan, ${metres(W)} by ${metres(D)}, drawn to scale` : "Floor plan of the venue"}>
      <defs>
        <radialGradient id="heat-glow">
          <stop offset="0%" stopColor="#F29F05" stopOpacity="0.55" />
          <stop offset="35%" stopColor="#F29F05" stopOpacity="0.28" />
          <stop offset="70%" stopColor="#F29F05" stopOpacity="0.08" />
          <stop offset="100%" stopColor="#F29F05" stopOpacity="0" />
        </radialGradient>
        <pattern id="grid-1m" width="10" height="10" patternUnits="userSpaceOnUse">
          <path d="M10 0H0V10" fill="none" className="grid-line" />
        </pattern>
        <pattern id="grid-5m" width="50" height="50" patternUnits="userSpaceOnUse">
          <rect width="50" height="50" fill="url(#grid-1m)" />
          <path d="M50 0H0V50" fill="none" className="grid-line major" />
        </pattern>
        <pattern id="hatch" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <path d="M0 0V4" className="hatch-line" />
        </pattern>
        <clipPath id="room-clip"><rect x={0} y={0} width={W} height={D} /></clipPath>
      </defs>

      {scaled ? (
        <>
          <rect x={0} y={0} width={W} height={D} className="floor" />
          {venue.backdrop && (
            <image href={venue.backdrop.url} x={venue.backdrop.x} y={venue.backdrop.y} width={venue.backdrop.w}
                   height={venue.backdrop.h} opacity={venue.backdrop.opacity / 100} preserveAspectRatio="none" />
          )}
          <rect x={0} y={0} width={W} height={D} fill="url(#grid-5m)" />
          {!preview && (
            <g className="dims" aria-hidden>
              <path d={`M0 -9V-5M0 -7H${W}M${W} -9V-5`} />
              <text x={W / 2} y={-11}>{metres(W)}</text>
              <path d={`M-9 0H-5M-7 0V${D}M-9 ${D}H-5`} />
              <text x={-11} y={D / 2} transform={`rotate(-90 ${-11} ${D / 2})`}>{metres(D)}</text>
              <g transform={`translate(0 ${D + 8})`}>
                <path d="M0 -2V2M0 0H50M50 -2V2" />
                <text x={56} y={2} className="start">5 m</text>
              </g>
            </g>
          )}
        </>
      ) : (
        <rect x={box.x} y={box.y} width={box.w} height={box.h} fill="url(#grid-1m)" />
      )}

      <g clipPath={scaled ? "url(#room-clip)" : undefined}>
        {(venue.areas ?? []).map((a, i) => (
          <g key={`a${i}`} className={`area ${a.kind}`}>
            <rect x={a.x - a.w / 2} y={a.y - a.h / 2} width={a.w} height={a.h}
                  fill={a.kind === "blocked" ? "url(#hatch)" : undefined} />
            <text x={a.x} y={a.y - a.h / 2 + 6}>{a.name || (a.kind === "indoor" ? "Covered hall" : "Keep clear")}</text>
          </g>
        ))}

        {walks.map(([x1, y1, x2, y2], i) => (
          <line key={`w${i}`} x1={x1} y1={y1} x2={x2} y2={y2} className="walkway" strokeWidth={layout?.walkway ?? 24} />
        ))}

        {/* heater light is the only light on the lawn, out to the real 6 m reach; bands at 2, 4 and 6 m */}
        {showHeat && venue.heaters.filter((h) => h.status === "on").map((h) => (
          <circle key={`g${h.id}`} cx={h.x} cy={h.y} r={FALLOFF[FALLOFF.length - 1][0] + 4} fill="url(#heat-glow)" className="glow" />
        ))}
        {showHeat && !preview && venue.heaters.filter((h) => h.status === "on").map((h) => (
          <g key={`b${h.id}`} className="bands" aria-hidden>
            {FALLOFF.map(([r]) => <circle key={r} cx={h.x} cy={h.y} r={r} />)}
          </g>
        ))}

        {lines.map((l) => {
          const z = zoneAt.get(l.zone)!;
          return <line key={`s${l.zone}`} x1={z.x} y1={z.y} x2={l.to[0]} y2={l.to[1]}
                       className={`sightline${l.couple ? " couple" : ""}`} />;
        })}

        {venue.landmarks.map((l, i) => {
          const w = l.w || (l.kind === "stage" ? 64 : 28);
          const h = l.h || (l.kind === "stage" ? 14 : 8.4);
          const tall = h > w * 1.4;
          const label = l.name || LABEL[l.kind];
          return (
            <g key={i} className={`landmark ${l.kind}`}>
              <rect x={l.x - w / 2} y={l.y - h / 2} width={w} height={h} rx={1} />
              {!preview && (
                <text x={l.x} y={l.kind === "entrance" ? l.y - h / 2 - 4 : l.y}
                      transform={tall ? `rotate(-90 ${l.x} ${l.y})` : undefined}>{label}</text>
              )}
            </g>
          );
        })}

        {summary.map(({ zone: z, guests }) => {
          const w = Math.max(0, Math.min(3, model.warmth[z.id] ?? 0));
          const { sitting, babies, n, at } = arrange(guests, z.capacity, chairs?.tables[z.id]);
          const spots = chairSpots(z, n);
          const selected = selectedTable === z.id;
          const hasSelGuest = !!selectedGuest && guests.some((g) => g.id === selectedGuest);
          const dim = (highlight && !guests.some((g) => highlight.has(g.id))) || (dimOthers && !selected && !hasSelGuest);
          const size = tableSize(z);
          const r = tableR(z);
          const top = {
            onClick: interactive && onTable ? () => onTable(z.id) : undefined,
            role: interactive ? "button" : undefined,
            tabIndex: interactive ? 0 : undefined,
            "aria-label": interactive
              ? `${z.name}, ${sitting.length} of ${z.capacity} seats${babies.length ? ` and ${babies.length === 1 ? "a baby" : `${babies.length} babies`}` : ""}, warmth ${w} of 3`
              : undefined,
            onKeyDown: interactive && onTable
              ? (e: KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onTable(z.id); } }
              : undefined,
          };
          const pipY = isRect(z) ? z.y + size.h / 2 - 2.4 : z.y + r - 2.8;
          return (
            <g key={z.id} className={`table w${w}${w >= th ? " warm" : ""}${selected ? " selected" : ""}${dim ? " dim" : ""}${z.status === "unavailable" ? " closed" : ""}`}>
              {spots.map((p, i) => {
                const g = at[i];
                if (!g) return <circle key={i} cx={p.x} cy={p.y} r={CHAIR.empty} className="chair empty" />;
                const t = model.tierOf.get(g.id) ?? 3;
                const fill = lens === "side" ? sideFill(g) : t < 3 ? "var(--chair-need)" : "var(--chair)";
                return (
                  <Chair key={g.id} x={p.x} y={p.y} tier={t} fill={fill} selected={selectedGuest === g.id}
                         hit={!!highlight?.has(g.id)} title={interactive ? g.name : undefined}
                         onClick={interactive && onGuest ? (e) => { e.stopPropagation(); onGuest(g.id); } : undefined} />
                );
              })}
              {babies.map((b) => {
                const p = chairAt.get(b.id);
                return p ? (
                  <circle key={b.id} cx={p.x} cy={p.y} r={selectedGuest === b.id ? 1.6 : 1.1}
                          className={`baby${selectedGuest === b.id ? " selected" : ""}`}
                          style={lens === "side" ? { fill: sideFill(b) } : undefined}
                          onClick={interactive && onGuest ? (e) => { e.stopPropagation(); onGuest(b.id); } : undefined}>
                    {interactive && <title>{b.name} (baby)</title>}
                  </circle>
                ) : null;
              })}
              {isRect(z)
                ? <rect x={z.x - size.w / 2} y={z.y - size.h / 2} width={size.w} height={size.h} rx={0.8} className="top" {...top} />
                : <circle cx={z.x} cy={z.y} r={r} className="top" {...top} />}
              {!preview && [0, 1, 2].map((i) => (
                <circle key={`p${i}`} cx={z.x - 3 + i * 3} cy={pipY} r={0.8} className={`pip${i < w ? " on" : ""}`} />
              ))}
              {!preview && <text x={z.x} y={z.y - 1} className="table-num">{z.name.replace("Table ", "")}</text>}
              {!preview && guests.length === 0 && seats.size > 0 && (
                <text x={z.x} y={z.y + (isRect(z) ? size.h / 2 : r) + (selected ? 13 : 10)} className="spare">spare</text>
              )}
              {selected && (isRect(z)
                ? <rect x={z.x - size.w / 2 - 6} y={z.y - size.h / 2 - 6} width={size.w + 12} height={size.h + 12} rx={3} className="sel-ring" />
                : <circle cx={z.x} cy={z.y} r={r + 6.6} className="sel-ring" />)}
            </g>
          );
        })}

        {apart.map(([a, b]) => {
          const p = chairAt.get(a)!;
          const q = chairAt.get(b)!;
          const mx = (p.x + q.x) / 2 - (q.y - p.y) * 0.25;
          const my = (p.y + q.y) / 2 + (q.x - p.x) * 0.25;
          const id = `apart-${a}-${b}`;
          return (
            <g key={id} className="apart" aria-hidden>
              <path id={id} d={`M${p.x} ${p.y} Q ${mx} ${my} ${q.x} ${q.y}`} />
              <text dy={-1.5}><textPath href={`#${id}`} startOffset="50%" textAnchor="middle">kept apart</textPath></text>
            </g>
          );
        })}

        {venue.heaters.map((h) => (
          <g key={h.id} className={`heater ${h.status}`}>
            <circle cx={h.x} cy={h.y} r={2.4} />
            {!preview && <text x={h.x} y={h.y + 7}>{h.id}</text>}
            {interactive && <title>Heater {h.id}{h.status === "failed" ? " (failed)" : ""}</title>}
          </g>
        ))}

        {sel && sel.needWarmth > 0 && !preview && (
          <text x={sel.zone.x - tableR(sel.zone) - 8} y={sel.zone.y - tableR(sel.zone) - 6} className="callout">
            {sel.needWarmth} of {sel.guests.length} need warmth
          </text>
        )}

      </g>

      {scaled && !preview && wind.strength > 0 && (
        <text x={72} y={D + 10} className="wind">
          Wind from the {DIRECTION[wind.direction]}: tables on the {DIRECTION[wind.direction]} side lose {wind.strength} warmth
        </text>
      )}

      {scaled && <rect x={0} y={0} width={W} height={D} className="walls" />}
    </svg>
  );
}

export default memo(Venue);
