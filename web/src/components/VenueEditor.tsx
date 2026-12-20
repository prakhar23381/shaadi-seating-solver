import { useEffect, useMemo, useRef, useState } from "react";
import { Badge, Badges, Card, Info } from "./ui";
import type { ChangeEvent, PointerEvent as ReactPointerEvent } from "react";
import type { Area, Instance, Landmark, LandmarkKind, LayoutSpec, SolverEvent, TableType, Venue } from "../lib/types";
import { backend } from "../lib/backend";
import { deployed, SolverUnavailable, type LayoutResponse } from "../lib/api";
import { joinRuns } from "../lib/wedding";
import { CHAIR_R, chairSpots, isRect, metres, sightlines, tableR, tableSize, viewBox, walkways } from "../lib/venue";
import { zoneWarmth } from "../lib/warmth";
import { fitRoom, grow, resizeVenue } from "../lib/room";

interface Props {
  instance: Instance;
  onSeated: (instance: Instance, events: SolverEvent[]) => void;
  onHome: () => void;
  onSeating: () => void;
  /** In the step-by-step flow: no own header, and the primary button hands the placed tables to the Solve step. */
  onPlaced?: (instance: Instance, layoutEvents: SolverEvent[]) => void;
}

type Item = { kind: "lm"; i: number } | { kind: "area"; i: number } | { kind: "backdrop" };
const key = (it: Item | null) => (it ? (it.kind === "backdrop" ? "backdrop" : `${it.kind}:${it.i}`) : "");

const NAMES: Record<LandmarkKind, string> = {
  stage: "Stage", dj: "DJ", washroom: "Washrooms", counter_veg: "Veg food", counter_jain: "Jain food",
  counter_nonveg: "Non-veg food", entrance: "Gate", dance_floor: "Dance floor", bar: "Bar",
};
const ADDABLE: { label: string; make: (W: number, D: number) => { lm?: Landmark; area?: Area } }[] = [
  { label: "Stage", make: (W) => ({ lm: { kind: "stage", x: Math.round(W / 2), y: 30, w: 120, h: 50, name: "Stage" } }) },
  { label: "DJ booth", make: (W, D) => ({ lm: { kind: "dj", x: Math.round(W / 2), y: Math.round(D / 2), w: 30, h: 30, name: "DJ" } }) },
  { label: "Washrooms", make: (W, D) => ({ lm: { kind: "washroom", x: Math.round(W / 2), y: Math.round(D / 2), w: 16, h: 40, name: "Washrooms" } }) },
  { label: "Veg food", make: (W, D) => ({ lm: { kind: "counter_veg", x: Math.round(W / 2), y: Math.round(D / 2), w: 60, h: 14, name: "Veg" } }) },
  { label: "Jain food", make: (W, D) => ({ lm: { kind: "counter_jain", x: Math.round(W / 2), y: Math.round(D / 2), w: 30, h: 14, name: "Jain" } }) },
  { label: "Non-veg food", make: (W, D) => ({ lm: { kind: "counter_nonveg", x: Math.round(W / 2), y: Math.round(D / 2), w: 60, h: 14, name: "Non-veg" } }) },
  { label: "Bar", make: (W, D) => ({ lm: { kind: "bar", x: Math.round(W / 2), y: Math.round(D / 2), w: 40, h: 14, name: "Bar" } }) },
  { label: "Gate", make: (W, D) => ({ lm: { kind: "entrance", x: Math.round(W / 2), y: D - 2, w: 40, h: 4, name: "Gate" } }) },
  { label: "Covered hall", make: (W, D) => ({ area: { kind: "indoor", x: Math.round(W / 4), y: Math.round(D / 2), w: 100, h: 100, name: "Covered hall" } }) },
  { label: "Keep-clear spot", make: (W, D) => ({ area: { kind: "blocked", x: Math.round(W / 2), y: Math.round(D / 2), w: 20, h: 20, name: "Pillar" } }) },
];

const DEFAULT_SPEC: LayoutSpec = {
  table_types: [
    { id: "r5", name: "5 ft round", shape: "round", w: 15, h: 0, seats: 8, available: null, kind: "round_table" },
    { id: "r6", name: "6 ft round", shape: "round", w: 18, h: 0, seats: 10, available: null, kind: "round_table" },
  ],
  heaters_available: 6, heater_power: 1, chair_depth: 6, aisle: 10, wall_gap: 6, stage_gap: 30, landmark_gap: 12,
  walkway: 24, sightline_margin: 4, symmetric: true, seat_slack_pct: 10, warm_slack_pct: 25, accessible_within: 150,
  stage_facing: null,
};

const toM = (dm: number) => +(dm / 10).toFixed(1);
const toDm = (m: number) => Math.max(0, Math.round(m * 10));

function MetreInput({ label, dm, onDm, min = 0.2, max = 300 }: { label: string; dm: number; onDm: (v: number) => void; min?: number; max?: number }) {
  return (
    <label className="ed-field">
      <span>{label}</span>
      <span className="ed-unit">
        <input type="number" step={0.1} min={min} max={max} value={toM(dm)}
               onChange={(e) => { const v = parseFloat(e.target.value); if (!Number.isNaN(v)) onDm(toDm(Math.min(max, Math.max(min, v)))); }} />
        <i>m</i>
      </span>
    </label>
  );
}

export default function VenueEditor({ instance, onSeated, onHome, onSeating, onPlaced }: Props) {
  const guestCount = instance.guests.filter((g) => g.rsvp !== "declined" && !g.flags.includes("infant")).length;
  // the room fits itself to the guest list until the planner types a size of their own
  const [auto, setAuto] = useState(true);
  const [draft, setDraft] = useState<Instance>(() => {
    const d = { ...instance, layout: instance.layout ?? DEFAULT_SPEC };
    return d.venue.zones.length ? d : { ...d, venue: resizeVenue(d.venue, fitRoom(guestCount, d.venue)) };
  });
  const [sel, setSel] = useState<Item | null>(null);
  const [stale, setStale] = useState(false);
  const [busy, setBusy] = useState<"layout" | "seat" | null>(null);
  const [result, setResult] = useState<LayoutResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState(Infinity);
  const [showSight, setShowSight] = useState(false);
  const svgRef = useRef<SVGSVGElement>(null);
  const drag = useRef<{ dx: number; dy: number; item: Item } | null>(null);

  const v = draft.venue;
  const spec = draft.layout ?? DEFAULT_SPEC;
  const W = v.width ?? 360;
  const D = v.depth ?? 280;
  const box = viewBox(v);
  const hasStage = v.landmarks.some((l) => l.kind === "stage");
  const warmth = useMemo(() => zoneWarmth(v), [v]);
  const lines = useMemo(() => (showSight && !stale ? sightlines(v, spec) : []), [v, spec, showSight, stale]);
  const walks = walkways(v, spec);

  // Tables appear row by row after a layout comes back.
  useEffect(() => {
    if (shown >= v.zones.length) return;
    const t = window.setTimeout(() => setShown((n) => n + 1), 70);
    return () => window.clearTimeout(t);
  }, [shown, v.zones.length]);

  const edit = (fn: (d: Instance) => Instance, invalidates = true) => {
    setDraft((d) => fn(d));
    if (invalidates) setStale(true);
  };
  const setVenue = (patch: Partial<Venue>, invalidates = true) => edit((d) => ({ ...d, venue: { ...d.venue, ...patch } }), invalidates);
  const setSpec = (patch: Partial<LayoutSpec>) => edit((d) => ({ ...d, layout: { ...(d.layout ?? DEFAULT_SPEC), ...patch } }));
  const setLm = (i: number, patch: Partial<Landmark>) => setVenue({ landmarks: v.landmarks.map((l, j) => (j === i ? { ...l, ...patch } : l)) });
  const setArea = (i: number, patch: Partial<Area>) => setVenue({ areas: (v.areas ?? []).map((a, j) => (j === i ? { ...a, ...patch } : a)) });
  const setType = (i: number, patch: Partial<TableType>) => setSpec({ table_types: spec.table_types.map((t, j) => (j === i ? { ...t, ...patch } : t)) });

  // --- dragging on the plan ----------------------------------------------------------------------------------------
  const svgPoint = (e: { clientX: number; clientY: number }) => {
    const svg = svgRef.current!;
    const p = svg.createSVGPoint();
    p.x = e.clientX;
    p.y = e.clientY;
    return p.matrixTransform(svg.getScreenCTM()!.inverse());
  };
  const itemPos = (it: Item) => (it.kind === "lm" ? v.landmarks[it.i] : it.kind === "area" ? (v.areas ?? [])[it.i] : v.backdrop!);
  const startDrag = (it: Item) => (e: ReactPointerEvent) => {
    e.stopPropagation();
    setSel(it);
    const p = svgPoint(e);
    const at = itemPos(it);
    drag.current = { dx: p.x - at.x, dy: p.y - at.y, item: it };
    (e.target as Element).setPointerCapture(e.pointerId);
  };
  const onMove = (e: ReactPointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const p = svgPoint(e);
    const it = d.item;
    if (it.kind === "backdrop") {
      setVenue({ backdrop: { ...v.backdrop!, x: Math.round(p.x - d.dx), y: Math.round(p.y - d.dy) } }, false);
      return;
    }
    const s = itemPos(it);
    const hw = (s.w ?? 0) / 2, hh = (s.h ?? 0) / 2;
    const x = Math.round(Math.min(W - hw, Math.max(hw, p.x - d.dx)));
    const y = Math.round(Math.min(D - hh, Math.max(hh, p.y - d.dy)));
    if (it.kind === "lm") setLm(it.i, { x, y });
    else setArea(it.i, { x, y });
  };
  const endDrag = () => { drag.current = null; };

  const nudge = (dx: number, dy: number) => {
    if (!sel || sel.kind === "backdrop") return;
    const s = itemPos(sel);
    const x = Math.min(W - (s.w ?? 0) / 2, Math.max((s.w ?? 0) / 2, s.x + dx));
    const y = Math.min(D - (s.h ?? 0) / 2, Math.max((s.h ?? 0) / 2, s.y + dy));
    if (sel.kind === "lm") setLm(sel.i, { x, y }); else setArea(sel.i, { x, y });
  };

  const remove = (it: Item) => {
    if (it.kind === "lm") setVenue({ landmarks: v.landmarks.filter((_, j) => j !== it.i) });
    else if (it.kind === "area") setVenue({ areas: (v.areas ?? []).filter((_, j) => j !== it.i) });
    else setVenue({ backdrop: null }, false);
    setSel(null);
  };

  const add = (n: number) => {
    const made = ADDABLE[n].make(W, D);
    if (made.lm) { setVenue({ landmarks: [...v.landmarks, made.lm] }); setSel({ kind: "lm", i: v.landmarks.length }); }
    if (made.area) { setVenue({ areas: [...(v.areas ?? []), made.area] }); setSel({ kind: "area", i: (v.areas ?? []).length }); }
  };

  const upload = (e: ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    const reader = new FileReader();
    reader.onload = () => {
      const url = String(reader.result);
      const img = new Image();
      img.onload = () => {
        const w = W;
        setVenue({ backdrop: { url, x: 0, y: 0, w, h: Math.round((w * img.naturalHeight) / img.naturalWidth), opacity: 45 } }, false);
        setSel({ kind: "backdrop" });
      };
      img.src = url;
    };
    reader.readAsDataURL(f);
    e.target.value = "";
  };

  // --- solving -----------------------------------------------------------------------------------------------------
  const unavailable = "The layout solver isn't running. Start it with .venv/bin/python scripts/dev_api.py and try again.";
  const generate = async () => {
    setBusy("layout");
    setError(null);
    try {
      const empty = (venue: Instance["venue"]) => ({ ...draft, venue: { ...venue, zones: [], heaters: spec.heaters_available === null ? venue.heaters : [] } });
      let venue = v;
      let res = await backend().layout(empty(venue));
      // auto-fit: if the tables don't fit, grow the room by what was missing (area goes with seats) and try again
      for (let k = 0; auto && res.status === "no_room" && k < 4; k++) {
        const most = Math.max(1, Number(res.metrics.max_seats ?? 0));
        venue = resizeVenue(venue, grow(venue, Math.min(1.5, Math.max(1.06, Math.sqrt(seatsNeeded / most) * 1.03))));
        res = await backend().layout(empty(venue));
      }
      setResult(res);
      if (res.venue && res.status !== "invalid" && res.status !== "no_room") {
        setDraft((d) => ({ ...d, venue: { ...res.venue, backdrop: d.venue.backdrop } }));
        setStale(false);
        setShown(0);
      }
    } catch (e) {
      setError(e instanceof SolverUnavailable ? unavailable : `The layout solver failed: ${(e as Error).message}`);
    } finally {
      setBusy(null);
    }
  };
  const seat = async () => {
    if (onPlaced) return onPlaced(draft, result?.events ?? []);
    setBusy("seat");
    setError(null);
    try {
      const res = await backend().solve(draft, () => {});
      if (res.status !== "optimal" && res.status !== "feasible") {
        setError(`No seating plan fits this layout (${res.status}). Check the solver log, or add seats or heaters.`);
        return;
      }
      onSeated(draft, joinRuns(result?.events ?? [], res.events));
    } catch (e) {
      setError(e instanceof SolverUnavailable ? unavailable : `The seating solver failed: ${(e as Error).message}`);
    } finally {
      setBusy(null);
    }
  };

  const seatsNeeded = guestCount;
  const fitNow = () => { setAuto(true); edit((d) => ({ ...d, venue: resizeVenue(d.venue, fitRoom(guestCount, d.venue)) })); };
  const seatsPlaced = v.zones.reduce((n, z) => n + z.capacity, 0);
  const selLm = sel?.kind === "lm" ? v.landmarks[sel.i] : null;
  const selArea = sel?.kind === "area" ? (v.areas ?? [])[sel.i] : null;
  const tried = result?.events.filter((e) => e.kind === "layout.family") ?? [];
  const fitting = tried.filter((e) => e.delta?.fits);
  const story = result?.events.filter((e) => e.kind !== "layout.family") ?? [];

  return (
    <div className={onPlaced ? "editor in-flow" : "editor"}>
      {!onPlaced && <header className="bar">
        <button className="word" onClick={onHome} aria-label="Shaadi Seating, back to the overview">Shaadi Seating</button>
        <span className="bar-event">{draft.event_name.replace("Demo wedding: ", "")}</span>
        <span className="spacer" />
        <div className="seg" role="group" aria-label="Mode">
          <button aria-pressed={false} onClick={onSeating}>Plan</button>
          <button aria-pressed={true}>Venue</button>
          <button aria-pressed={false} onClick={onSeating}>Tables</button>
        </div>
        <span className="spacer" />
        <Badges><Badge>{metres(W)} × {metres(D)}</Badge><Badge>{seatsNeeded} guests</Badge></Badges>
      </header>}

      <div className="ed-panes">
        <aside className="ed-side" aria-label="Venue details">
          <section>
            <h2>Room</h2>
            <label className="toggle ed-auto">
              <input type="checkbox" checked={auto} onChange={(e) => (e.target.checked ? fitNow() : setAuto(false))} />
              <span>Size the room for {draft.guests.filter((g) => g.rsvp !== "declined").length} guests</span>
            </label>
            <div className="ed-row">
              <MetreInput label="Width" dm={W} min={5} max={500} onDm={(w) => { setAuto(false); setVenue({ width: w }); }} />
              <MetreInput label="Depth" dm={D} min={5} max={500} onDm={(d) => { setAuto(false); setVenue({ depth: d }); }} />
            </div>
            <p className="ed-hint">{auto ? "Grows if the tables don't fit. Type a size to use your own venue's." : "Your venue's size. Tick the box above to size it for the guests."}</p>
          </section>

          <section>
            <h2>On the floor</h2>
            <ul className="ed-items">
              {v.landmarks.map((l, i) => (
                <li key={`l${i}`} className={key(sel) === `lm:${i}` ? "on" : ""}>
                  <button onClick={() => setSel({ kind: "lm", i })}>{l.name || NAMES[l.kind]}</button>
                  <span>{metres(l.w ?? 0)} × {metres(l.h ?? 0)}</span>
                </li>
              ))}
              {(v.areas ?? []).map((a, i) => (
                <li key={`a${i}`} className={key(sel) === `area:${i}` ? "on" : ""}>
                  <button onClick={() => setSel({ kind: "area", i })}>{a.name || (a.kind === "indoor" ? "Covered hall" : "Keep clear")}</button>
                  <span>{metres(a.w)} × {metres(a.h)}</span>
                </li>
              ))}
            </ul>
            <label className="ed-add">
              <span className="sr-only">Add to the floor</span>
              <select value="" onChange={(e) => { if (e.target.value !== "") add(+e.target.value); }}>
                <option value="">Add to the floor…</option>
                {ADDABLE.map((a, n) => (a.label === "Stage" && hasStage ? null : <option key={a.label} value={n}>{a.label}</option>))}
              </select>
            </label>
          </section>

          {(selLm || selArea) && (
            <section className="ed-selected" aria-label="Selected item">
              <h2>{selLm ? selLm.name || NAMES[selLm.kind] : selArea!.name} <Info tip="Drag it on the plan, or nudge it with the arrow keys (Shift for 1 m steps). Delete removes it." /></h2>
              <label className="ed-field wide">
                <span>Name</span>
                <input value={(selLm ?? selArea)!.name ?? ""}
                       onChange={(e) => (selLm ? setLm((sel as { i: number }).i, { name: e.target.value }) : setArea((sel as { i: number }).i, { name: e.target.value }))} />
              </label>
              <div className="ed-row">
                <MetreInput label="Width" dm={(selLm ?? selArea)!.w ?? 0} onDm={(w) => (selLm ? setLm((sel as { i: number }).i, { w }) : setArea((sel as { i: number }).i, { w }))} />
                <MetreInput label="Depth" dm={(selLm ?? selArea)!.h ?? 0} onDm={(h) => (selLm ? setLm((sel as { i: number }).i, { h }) : setArea((sel as { i: number }).i, { h }))} />
              </div>
              <button className="link danger" onClick={() => remove(sel!)}>Remove</button>
            </section>
          )}

          <section>
            <h2>Tables you can use</h2>
            <table className="ed-types">
              <thead><tr><th>Table</th><th>Seats</th><th>How many</th></tr></thead>
              <tbody>
                {spec.table_types.map((t, i) => (
                  <tr key={t.id}>
                    <td>{t.name}</td>
                    <td><input type="number" min={1} max={30} value={t.seats} aria-label={`Seats at a ${t.name} table`}
                               onChange={(e) => setType(i, { seats: Math.max(1, +e.target.value || 1) })} /></td>
                    <td><input type="number" min={0} placeholder="any" value={t.available ?? ""} aria-label={`How many ${t.name} tables`}
                               onChange={(e) => setType(i, { available: e.target.value === "" ? null : Math.max(0, +e.target.value) })} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section>
            <h2>Spacing</h2>
            <div className="ed-row">
              <MetreInput label="Aisle" dm={spec.aisle} min={0.4} max={4} onDm={(aisle) => setSpec({ aisle })} />
              <MetreInput label="Walkway" dm={spec.walkway} min={0} max={8} onDm={(walkway) => setSpec({ walkway })} />
            </div>
            <div className="ed-row">
              <MetreInput label="In front of stage" dm={spec.stage_gap} min={0} max={15} onDm={(stage_gap) => setSpec({ stage_gap })} />
              <label className="ed-field">
                <span>Heaters</span>
                <input type="number" min={0} max={60} value={spec.heaters_available ?? ""} placeholder="keep"
                       onChange={(e) => setSpec({ heaters_available: e.target.value === "" ? null : Math.max(0, +e.target.value) })} />
              </label>
            </div>
            <label className="toggle">
              <input type="checkbox" checked={spec.symmetric} onChange={(e) => setSpec({ symmetric: e.target.checked })} />
              <span>Mirror the layout across the stage</span>
            </label>
          </section>

          <section>
            <h2>Floor plan image <Info tip="Set the image width so the drawing's scale matches the grid, drag it into place, then trace the stage and counters over it." /></h2>
            {v.backdrop ? (
              <>
                <MetreInput label="Image width on the floor" dm={v.backdrop.w} min={1} max={600}
                            onDm={(w) => setVenue({ backdrop: { ...v.backdrop!, w, h: Math.round((w * v.backdrop!.h) / v.backdrop!.w) } }, false)} />
                <label className="ed-field wide">
                  <span>Show it at {v.backdrop.opacity}%</span>
                  <input type="range" min={5} max={100} value={v.backdrop.opacity}
                         onChange={(e) => setVenue({ backdrop: { ...v.backdrop!, opacity: +e.target.value } }, false)} />
                </label>
                <button className="link danger" onClick={() => remove({ kind: "backdrop" })}>Remove the image</button>
              </>
            ) : (
              <label className="ed-upload">
                <input type="file" accept="image/png,image/jpeg,image/webp" onChange={upload} />
                <span>Upload the venue's floor plan</span>
              </label>
            )}
          </section>
        </aside>

        <main className="canvas">
          <div className="canvas-tools">
            {stale && v.zones.length ? <Badge tone="unmet" tip="Place the tables again to fit the new room">Room changed</Badge>
              : <Badge tip="Drag items to move them; sizes are in the left panel">Drag to move</Badge>}
            <span className="spacer" />
            <label className="toggle">
              <input type="checkbox" checked={showSight} onChange={(e) => setShowSight(e.target.checked)} />
              <span>Show sightlines</span>
            </label>
          </div>
          <div className="canvas-body" onClick={(e) => { if (e.target === e.currentTarget) setSel(null); }}>
            <svg ref={svgRef} className="venue scaled editing" viewBox={`${box.x} ${box.y} ${box.w} ${box.h}`}
                 onPointerMove={onMove} onPointerUp={endDrag} onPointerCancel={endDrag}
                 onPointerDown={() => setSel(null)} tabIndex={0} aria-label={`Venue plan, ${metres(W)} by ${metres(D)}`}
                 onKeyDown={(e) => {
                   const step = e.shiftKey ? 10 : 1;
                   const m: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
                   if (m[e.key]) { e.preventDefault(); nudge(...m[e.key]); }
                   if ((e.key === "Delete" || e.key === "Backspace") && sel) { e.preventDefault(); remove(sel); }
                   if (e.key === "Escape") setSel(null);
                 }}>
              <defs>
                <pattern id="ed-grid-1m" width="10" height="10" patternUnits="userSpaceOnUse"><path d="M10 0H0V10" fill="none" className="grid-line" /></pattern>
                <pattern id="ed-grid-5m" width="50" height="50" patternUnits="userSpaceOnUse">
                  <rect width="50" height="50" fill="url(#ed-grid-1m)" /><path d="M50 0H0V50" fill="none" className="grid-line major" />
                </pattern>
                <pattern id="ed-hatch" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><path d="M0 0V4" className="hatch-line" /></pattern>
                <radialGradient id="ed-heat"><stop offset="0%" stopColor="#F29F05" stopOpacity="0.45" /><stop offset="40%" stopColor="#F29F05" stopOpacity="0.18" /><stop offset="100%" stopColor="#F29F05" stopOpacity="0" /></radialGradient>
              </defs>
              <rect x={0} y={0} width={W} height={D} className="floor" />
              {v.backdrop && (
                <image href={v.backdrop.url} x={v.backdrop.x} y={v.backdrop.y} width={v.backdrop.w} height={v.backdrop.h}
                       opacity={v.backdrop.opacity / 100} preserveAspectRatio="none"
                       className={`backdrop${key(sel) === "backdrop" ? " on" : ""}`} onPointerDown={startDrag({ kind: "backdrop" })} />
              )}
              <rect x={0} y={0} width={W} height={D} fill="url(#ed-grid-5m)" pointerEvents="none" />
              <g className="dims" aria-hidden>
                <path d={`M0 -9V-5M0 -7H${W}M${W} -9V-5`} /><text x={W / 2} y={-12}>{metres(W)}</text>
                <path d={`M-9 0H-5M-7 0V${D}M-9 ${D}H-5`} /><text x={-12} y={D / 2} transform={`rotate(-90 ${-12} ${D / 2})`}>{metres(D)}</text>
              </g>

              {(v.areas ?? []).map((a, i) => (
                <g key={`a${i}`} className={`area ${a.kind} drag${key(sel) === `area:${i}` ? " on" : ""}`} onPointerDown={startDrag({ kind: "area", i })}>
                  <rect x={a.x - a.w / 2} y={a.y - a.h / 2} width={a.w} height={a.h} fill={a.kind === "blocked" ? "url(#ed-hatch)" : undefined} />
                  <text x={a.x} y={a.y - a.h / 2 + 6}>{a.name}</text>
                </g>
              ))}
              {!stale && walks.map(([x1, y1, x2, y2], i) => (
                <line key={`w${i}`} x1={x1} y1={y1} x2={x2} y2={y2} className="walkway" strokeWidth={spec.walkway} />
              ))}
              {!stale && v.heaters.map((h) => <circle key={`hg${h.id}`} cx={h.x} cy={h.y} r={46} fill="url(#ed-heat)" pointerEvents="none" />)}
              {lines.map((l) => {
                const z = v.zones.find((q) => q.id === l.zone)!;
                return <line key={`s${l.zone}`} x1={z.x} y1={z.y} x2={l.to[0]} y2={l.to[1]} className={`sightline${l.couple ? " couple" : ""}`} />;
              })}

              <g className={stale ? "stale" : ""} pointerEvents="none">
                {v.zones.slice(0, shown).map((z) => {
                  const size = tableSize(z);
                  return (
                    <g key={z.id} className={`table appear w${Math.max(0, Math.min(3, warmth[z.id] ?? 0))}${(warmth[z.id] ?? 0) >= draft.settings.warm_threshold ? " warm" : ""}`}>
                      {chairSpots(z, z.capacity).map((p, i) => <circle key={i} cx={p.x} cy={p.y} r={CHAIR_R} className="chair empty" />)}
                      {isRect(z)
                        ? <rect x={z.x - size.w / 2} y={z.y - size.h / 2} width={size.w} height={size.h} className="top" />
                        : <circle cx={z.x} cy={z.y} r={tableR(z)} className="top" />}
                      <text x={z.x} y={z.y} className="table-num">{z.name.replace("Table ", "")}</text>
                    </g>
                  );
                })}
                {v.heaters.map((h) => (
                  <g key={h.id} className="heater on"><circle cx={h.x} cy={h.y} r={2.4} /><text x={h.x} y={h.y + 7}>{h.id}</text></g>
                ))}
              </g>

              {v.landmarks.map((l, i) => {
                const w = l.w ?? 0, h = l.h ?? 0;
                return (
                  <g key={`l${i}`} className={`landmark ${l.kind} drag${key(sel) === `lm:${i}` ? " on" : ""}`} onPointerDown={startDrag({ kind: "lm", i })}>
                    <rect x={l.x - w / 2} y={l.y - h / 2} width={Math.max(w, 2)} height={Math.max(h, 2)} rx={1} />
                    <text x={l.x} y={l.kind === "entrance" ? l.y - h / 2 - 4 : l.y}
                          transform={h > w * 1.4 ? `rotate(-90 ${l.x} ${l.y})` : undefined}>{l.name || NAMES[l.kind]}</text>
                  </g>
                );
              })}
              <rect x={0} y={0} width={W} height={D} className="walls" />
            </svg>
          </div>
        </main>

        <aside className="ed-run" aria-label="Layout">
          <h2>Layout</h2>
          <p className="muted">Set the room size and what's on the floor, then place the tables. They're mirrored across the stage, an aisle apart, and every table can see the couple.</p>
          <button className="btn primary" onClick={generate} disabled={busy !== null || !hasStage}>
            {busy === "layout" ? "Placing tables…" : v.zones.length ? "Place the tables again" : "Place the tables"}
          </button>
          {!hasStage && <p className="ed-warn">Add the stage first: the tables face it.</p>}
          {error && <p className="ed-warn" role="alert">{error}</p>}

          {result && (
            <div className="ed-result" aria-live="polite">
              <Card tip={result.message}>
                <Badges>
                  <Badge tone={result.status === "ok" ? "met" : "unmet"} icon={result.status === "ok" ? "✓" : "!"}>
                    {result.status === "ok" ? "Layout ready" : result.status === "no_room" ? "Doesn't fit" : result.status === "no_warmth" ? "Not enough warmth" : "Invalid"}
                  </Badge>
                  {result.metrics.tables != null && <Badge>{result.metrics.tables} tables</Badge>}
                  {result.metrics.seats != null && <Badge>{result.metrics.seats} seats</Badge>}
                  {result.metrics.max_seats != null && <Badge tone="unmet">max {result.metrics.max_seats} seats</Badge>}
                  {v.heaters.length > 0 && result.status === "ok" && <Badge tone="heat">{v.heaters.length} heaters</Badge>}
                  {result.metrics.warm_seats != null && <Badge tone="w2">{result.metrics.warm_seats} warm seats</Badge>}
                  {result.status === "ok" && <Badge tip={result.symmetric ? "Mirrored across the stage" : "The room isn't symmetric about the stage, so tables are placed off the mirror line"}>{result.symmetric ? "Symmetric" : "Not mirrored"}</Badge>}
                  {result.metrics.blocked_views != null && <Badge tip="Points of partly blocked view of the stage; every table still sees it">{result.metrics.blocked_views} blocked views</Badge>}
                </Badges>
              </Card>
              {result.status !== "ok" && <p className="ed-warn">{result.message}</p>}
              {result.check && (
                <Badges>
                  <Badge tone={result.check.ok ? "met" : "unmet"} icon={result.check.ok ? "✓" : "!"}
                         tip={result.check.ok ? "Checked independently: every spacing, sightline and warmth rule holds." : result.check.problems.join("; ")}>
                    {result.check.ok ? "Independently checked" : "Check failed"}
                  </Badge>
                  {tried.length > 0 && <Badge tip={tried.map((e) => e.message.replace(/^Tried /, "")).join("\n")}>{fitting.length}/{tried.length} patterns fit</Badge>}
                </Badges>
              )}
              <details>
                <summary>How it was placed</summary>
                <ol className="ed-steps">
                  {story.map((e) => <li key={e.seq}>{e.message}</li>)}
                </ol>
              </details>
            </div>
          )}

          {v.zones.length > 0 && !stale && (
            <div className="ed-next">
              <Badges><Badge>{v.zones.length} tables</Badge><Badge tone={seatsPlaced >= seatsNeeded ? "met" : "unmet"}>{seatsPlaced} seats / {seatsNeeded} guests</Badge></Badges>
              <button className="btn primary" onClick={seat} disabled={busy !== null}>
                {onPlaced ? "Continue to solve" : busy === "seat" ? (deployed ? "Seating the guests on AWS (about a minute)…" : "Seating the guests (about 30 s)…") : "Seat the guests"}
              </button>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
