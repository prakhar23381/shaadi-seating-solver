// The three small pieces the interface is built from: a tooltip (the full sentence, on hover or focus), a badge
// (a short fact with one meaning per colour) and a card (a raised block on a panel).
import { useId, useLayoutEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";

type Place = { x: number; y: number; below: boolean };

/** Shows `tip` beside its children on hover or keyboard focus. Rendered into <body>, so scrolling panels never clip it. */
export function Tip({ tip, children, className = "", focusable = false }: {
  tip: ReactNode; children: ReactNode; className?: string;
  /** make the anchor itself focusable (when it holds no button or link) */
  focusable?: boolean;
}) {
  const ref = useRef<HTMLSpanElement>(null);
  const bubble = useRef<HTMLSpanElement>(null);
  const [at, setAt] = useState<Place | null>(null);
  const [shift, setShift] = useState(0);
  const id = useId();
  const show = () => {
    const r = ref.current?.getBoundingClientRect();
    if (!r) return;
    const below = r.top < 90;
    setShift(0);
    setAt({ x: r.left + r.width / 2, y: below ? r.bottom + 8 : r.top - 8, below });
  };
  const hide = () => setAt(null);
  // keep the bubble inside the window
  useLayoutEffect(() => {
    const b = bubble.current?.getBoundingClientRect();
    if (!b) return;
    const pad = 8;
    // measure where the bubble would be without the current shift, or the shift undoes itself and loops forever
    const left = b.left - shift, right = b.right - shift;
    const dx = Math.round(left < pad ? pad - left : right > window.innerWidth - pad ? window.innerWidth - pad - right : 0);
    // the browser snaps positions to fractions of a pixel, so a re-measure is never exact: ignore sub-pixel changes
    if (Math.abs(dx - shift) > 0.5) setShift(dx);
  }, [at, shift]);
  if (!tip) return <span className={className}>{children}</span>;
  return (
    <span ref={ref} className={`tip-anchor ${className}`} tabIndex={focusable ? 0 : undefined}
          onMouseEnter={show} onMouseLeave={hide} onFocus={show} onBlur={hide}
          onKeyDown={(e) => { if (e.key === "Escape") hide(); }}
          aria-describedby={at ? id : undefined}>
      {children}
      {at && createPortal(
        <span ref={bubble} role="tooltip" id={id} className={`tip${at.below ? " below" : ""}`}
              style={{ left: at.x + shift, top: at.y }}>
          {tip}
        </span>, document.body)}
    </span>
  );
}

export type Tone = "neutral" | "met" | "unmet" | "w0" | "w1" | "w2" | "w3" | "bride" | "groom" | "both" | "heat" | "strong";

/** A short fact. Tones keep the system's meanings: warmth steps, met/unmet, side; neutral for everything else. */
export function Badge({ children, tone = "neutral", tip, icon }: {
  children: ReactNode; tone?: Tone; tip?: ReactNode; icon?: ReactNode;
}) {
  const b = <span className={`badge ${tone}`}>{icon && <span className="badge-icon" aria-hidden>{icon}</span>}{children}</span>;
  return tip ? <Tip tip={tip} focusable>{b}</Tip> : b;
}

export function Badges({ children }: { children: ReactNode }) {
  return <div className="badges">{children}</div>;
}

/** A raised block on a panel. */
export function Card({ children, className = "", tip }: { children: ReactNode; className?: string; tip?: ReactNode }) {
  const c = <div className={`card ${className}`}>{children}</div>;
  return tip ? <Tip tip={tip} focusable className="card-tip">{c}</Tip> : c;
}

/** A number with a short label; the explanation lives in the tooltip. */
export function Stat({ value, label, tip, tone }: { value: ReactNode; label: ReactNode; tip?: ReactNode; tone?: "met" | "unmet" }) {
  return (
    <Card className={`stat${tone ? ` ${tone}` : ""}`} tip={tip}>
      <b>{value}</b>
      <span>{label}</span>
    </Card>
  );
}

/** A small "i" that explains the thing beside it. */
export function Info({ tip, label = "More about this" }: { tip: ReactNode; label?: string }) {
  return (
    <Tip tip={tip} className="info-anchor">
      <button type="button" className="info" aria-label={label}>i</button>
    </Tip>
  );
}
