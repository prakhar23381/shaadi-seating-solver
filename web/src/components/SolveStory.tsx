import { useEffect, useMemo, useRef, useState } from "react";
import type { Model } from "../lib/plan";
import type { Frame } from "../lib/replay";
import { stageBars } from "../lib/story";
import type { SolverEvent } from "../lib/types";
import { Tip } from "./ui";

const ABOUT: Record<string, string> = {
  layout: "Tables placed to scale, mirrored across the stage, each with a clear view of the couple; then heaters where the people who need them will sit.",
  warmth: "Guests who need warmth get warm seats first. Proven best: no seating can warm more of them.",
  social: "Households together, keep-apart rules honoured, guests near the people they know. Never undoes the warm seats.",
  rest: "Walkers near clear paths, elders away from the DJ, no half-empty tables. Never undoes the earlier stages.",
  verify: "A separate checker re-verifies every rule on the final plan.",
};

interface Props {
  model: Model;
  events: SolverEvent[];
  frames: Frame[];
  at: number;
  onAt: (i: number) => void;
}

/** The run as one strip under the map: a bar per stage on a shared time axis, a replay button and a scrubber. */
export default function SolveStory({ model, events, frames, at, onAt }: Props) {
  const [playing, setPlaying] = useState(false);
  const t0 = events[0]?.ts ?? 0;
  const { bars, total } = useMemo(() => stageBars(events, model), [events, model]);

  // replay: step through frames, compressing the solver's long quiet stretches
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (!playing || at >= frames.length - 1) return;
    const gap = Math.min(450, Math.max(30, ((events[at + 1]?.ts ?? 0) - (events[at]?.ts ?? 0)) * 1000 / 8));
    timer.current = window.setTimeout(() => onAt(at + 1), gap);
    return () => window.clearTimeout(timer.current);
  }, [playing, at, frames.length, events, onAt]);

  const atEnd = at >= frames.length - 1;
  const isPlaying = playing && !atEnd;
  const play = () => {
    if (atEnd) { onAt(0); setPlaying(true); return; }
    setPlaying(!isPlaying);
  };
  const now = (events[at]?.ts ?? t0) - t0;
  const pct = (t: number) => `${(100 * t) / total}%`;

  return (
    <section className="strip" aria-label="How the plan was made">
      <button className="play" onClick={play} aria-label={isPlaying ? "Pause the replay" : "Replay how the plan was made"}>
        {isPlaying ? <svg viewBox="0 0 16 16" aria-hidden><rect x="3" y="2" width="3.5" height="12" rx="1" /><rect x="9.5" y="2" width="3.5" height="12" rx="1" /></svg>
                   : <svg viewBox="0 0 16 16" aria-hidden><path d="M4 2.5v11l9.5-5.5z" /></svg>}
      </button>
      <div className="runs">
        <ol className="cells" style={{ gridTemplateColumns: `repeat(${bars.length}, minmax(0, 1fr))` }}>
          {bars.map((b) => {
            const state = at >= b.to ? "done" : at >= b.from ? "active" : "todo";
            const end = state === "active" ? Math.max(b.start, now) : b.end;
            return (
              <li key={b.key} className={`cell ${state}`}>
                <Tip tip={ABOUT[b.key]} className="cell-tip">
                <button onClick={() => { setPlaying(false); onAt(b.to); }}>
                  <b>{b.title}</b>
                  <span className="res">{state === "done" ? b.result : state === "active" ? "Working…" : "Waiting"}</span>
                  <span className="track" aria-hidden>
                    {state !== "todo" && (
                      <i className={b.proven && state === "done" ? "proven" : ""}
                         style={{ left: pct(b.start), width: `max(3px, ${pct(end - b.start)})` }} />
                    )}
                  </span>
                </button>
                </Tip>
              </li>
            );
          })}
        </ol>
        <div className="axis" aria-hidden>
          <span>0 s</span>
          <span>{Math.round(total)} s</span>
        </div>
        <input type="range" className="scrub" min={0} max={frames.length - 1} value={at}
               onChange={(e) => { setPlaying(false); onAt(Number(e.target.value)); }}
               aria-label="Point in the solve" aria-valuetext={`${now.toFixed(1)} seconds into the solve`} />
      </div>
    </section>
  );
}
