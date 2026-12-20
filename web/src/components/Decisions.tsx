import { useEffect, useMemo, useRef, useState } from "react";
import type { Model } from "../lib/plan";
import { storyLines } from "../lib/story";
import { Tip } from "./ui";
import type { SolverEvent } from "../lib/types";

interface Props {
  model: Model;
  events: SolverEvent[];
  at: number;
  onAt: (i: number) => void;
}

const KIND_LABEL: Record<string, string> = {
  LAYOUT: "Layout", HEAT: "Heaters", NEED: "Needs", MOVE: "Better", STAGE: "Settled", VERIFY: "Checked",
};

/** The decision timeline: what the solver decided so far, newest at the bottom; select a line to replay to it. */
export default function Decisions({ model, events, at, onAt }: Props) {
  const [raw, setRaw] = useState(false);
  const lines = useMemo(() => storyLines(events.slice(0, at + 1), model), [events, at, model]);
  const total = (events[events.length - 1]?.ts ?? 0) - (events[0]?.ts ?? 0);
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => {
    const el = list.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [lines.length, at]);

  return (
    <section className="panel log" aria-label="Decisions">
      <div className="log-head">
        <h3>What happened, {Math.round(total)} s</h3>
        <button className="det" aria-pressed={raw} onClick={() => setRaw((v) => !v)}>{raw ? "Hide details" : "Details"}</button>
      </div>
      <ol ref={list} aria-live="polite">
        {lines.map((l) => (
          <li key={l.from}>
            <Tip tip={l.text}>
              <button onClick={() => onAt(l.at)} aria-label={`Replay to ${l.t.toFixed(1)} seconds: ${l.title}. ${l.text}`}>
                <span className={`kind ${l.kind.toLowerCase()}`}>{KIND_LABEL[l.kind] ?? l.kind}<small>{l.t.toFixed(1)} s</small></span>
                <span className="what">
                  <b>{l.title}</b>
                  <span className="badges">
                    {l.chips.map((c) => <span key={c.label} className={`badge ${c.tone ?? "neutral"}`}>{c.label}</span>)}
                  </span>
                  {raw && l.raw.slice(-3).map((r, i) => <span key={i} className="raw">{r}</span>)}
                </span>
              </button>
            </Tip>
          </li>
        ))}
      </ol>
    </section>
  );
}
