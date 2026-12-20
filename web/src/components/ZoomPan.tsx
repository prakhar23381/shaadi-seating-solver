// Zoom and pan for the floor plan: + / − / fit buttons, drag to move once zoomed in, and pinch or Ctrl/⌘ + scroll to
// zoom at the pointer. A drag never counts as a click, so letting go after panning doesn't select a table.
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

const MIN = 1, MAX = 6, STEP = 1.5;
const clampK = (k: number) => Math.min(MAX, Math.max(MIN, k));

export default function ZoomPan({ children }: { children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [view, setView] = useState({ k: 1, x: 0, y: 0 });
  const drag = useRef<{ id: number; sx: number; sy: number; x: number; y: number; moved: boolean } | null>(null);
  const dragged = useRef(false);
  const [panning, setPanning] = useState(false);

  // keep the plan covering the frame: at zoom k it can move at most (k - 1) / 2 of the frame each way
  const bound = useCallback((k: number, x: number, y: number) => {
    const r = box.current?.getBoundingClientRect();
    const mx = ((r?.width ?? 0) * (k - 1)) / 2, my = ((r?.height ?? 0) * (k - 1)) / 2;
    return { k, x: Math.min(mx, Math.max(-mx, x)), y: Math.min(my, Math.max(-my, y)) };
  }, []);

  /** Zoom by `f`, keeping the point under (cx, cy) in place (the frame's centre when no point is given). */
  const zoom = useCallback((f: number, cx?: number, cy?: number) => {
    setView((v) => {
      const k = clampK(v.k * f);
      const r = box.current?.getBoundingClientRect();
      const px = r && cx !== undefined ? cx - (r.left + r.width / 2) : 0;
      const py = r && cy !== undefined ? cy - (r.top + r.height / 2) : 0;
      const s = k / v.k;
      return bound(k, px - (px - v.x) * s, py - (py - v.y) * s);
    });
  }, [bound]);

  // pinch on a trackpad arrives as Ctrl + wheel; plain scrolling is left to the page
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      zoom(Math.exp(-e.deltaY / 200), e.clientX, e.clientY);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [zoom]);

  const down = (e: React.PointerEvent) => {
    if (view.k === 1 || e.button !== 0) return;
    drag.current = { id: e.pointerId, sx: e.clientX, sy: e.clientY, x: view.x, y: view.y, moved: false };
  };
  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d || d.id !== e.pointerId) return;
    const dx = e.clientX - d.sx, dy = e.clientY - d.sy;
    if (!d.moved && Math.hypot(dx, dy) < 4) return;          // a small wobble is still a click
    if (!d.moved) {
      d.moved = true;
      setPanning(true);
      // keep the drag going when the pointer leaves the frame; a pointer the browser already let go of can't be captured
      try { box.current?.setPointerCapture(e.pointerId); } catch { /* the drag still works inside the frame */ }
    }
    setView((v) => bound(v.k, d.x + dx, d.y + dy));
  };
  const up = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d || d.id !== e.pointerId) return;
    dragged.current = d.moved;
    drag.current = null;
    setPanning(false);
  };

  const zoomed = view.k > 1;
  return (
    <div ref={box} className={`zoom${zoomed ? " zoomed" : ""}${panning ? " panning" : ""}`}
         onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}
         onClickCapture={(e) => { if (dragged.current) { e.stopPropagation(); e.preventDefault(); dragged.current = false; } }}>
      <div className="zoom-layer" style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.k})` }}>
        {children}
      </div>
      <div className="zoom-ctl" role="group" aria-label="Zoom" onPointerDown={(e) => e.stopPropagation()}>
        <button type="button" onClick={() => zoom(STEP)} disabled={view.k >= MAX} aria-label="Zoom in" title="Zoom in">+</button>
        <button type="button" onClick={() => zoom(1 / STEP)} disabled={!zoomed} aria-label="Zoom out" title="Zoom out">−</button>
        <button type="button" className="fit" onClick={() => setView({ k: 1, x: 0, y: 0 })} disabled={!zoomed}
                aria-label="Fit the whole plan" title="Fit the whole plan">{Math.round(view.k * 100)}%</button>
      </div>
    </div>
  );
}
