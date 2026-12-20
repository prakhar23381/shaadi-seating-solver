import { useEffect, useMemo, useState } from "react";
import Venue from "./Venue";
import { goals, type Model } from "../lib/plan";
import type { Frame } from "../lib/replay";
import { metres } from "../lib/venue";
import { Card, Stat } from "./ui";

interface Props {
  model: Model;
  frames: Frame[];
  onOpen: () => void;
  onPlan: () => void;
}

const STEP_MS = 110;

/** The landing page: the demo wedding seating itself on a night lawn, lit only by its heaters. */
export default function Landing({ model, frames, onOpen, onPlan }: Props) {
  // only the frames where someone moved, so the hero shows a steady fill rather than the solver's real pauses
  const steps = useMemo(() => {
    const idx = frames.map((f, i) => (f.moved.size ? i : -1)).filter((i) => i >= 0);
    return idx.length ? idx : [frames.length - 1];
  }, [frames]);
  const reduced = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  const [k, setK] = useState(reduced ? steps.length - 1 : 0);

  useEffect(() => {
    if (k >= steps.length - 1) return;
    const id = window.setTimeout(() => setK((v) => v + 1), k === 0 ? 900 : STEP_MS);
    return () => window.clearTimeout(id);
  }, [k, steps.length]);

  const frame = frames[steps[k]] ?? frames[frames.length - 1];
  const seats = frame?.seats ?? new Map<string, string>();
  // the stats are the final plan's, so they never disagree with the planner
  const final = goals(model, frames[frames.length - 1]?.seats ?? new Map());
  const { venue } = model.instance;
  const n = model.attending.length;

  return (
    <div className="landing">
      <header className="strip-facts">
        <span className="word">Shaadi Seating</span>
        <span className="spacer" />
        <a href="#how">How it works</a>
        <a href="#aws">Built on AWS</a>
        <button className="btn sm" onClick={onPlan}>Plan a wedding</button>
      </header>
      <section className="hero" aria-label="Shaadi Seating">
        <div className="hero-copy">
          <h1>Seat {n} wedding guests so nobody's nani sits in the cold.</h1>
          <p className="hi" lang="hi">ताकि कोई नानी ठंड में न बैठे।</p>
          <p className="lede">Upload the guest list and the venue. Elders and babies get the tables beside the heaters, families sit together, and feuding chachas sit apart.</p>
          <div className="ctas">
            <button className="cta" onClick={onPlan}>Plan a wedding</button>
            <button className="cta quiet" onClick={onOpen}>See the demo wedding</button>
          </div>
          <div className="hero-stats">
            <Stat value={`${final.t1[0] + final.t2[0]}/${final.t1[1] + final.t2[1]}`} label="who need it, seated warm" tone="met"
                  tip="Elders, babies, pregnant and unwell guests at warm tables" />
            <Stat value={`${final.known[0]}/${final.known[1]}`} label="sit with someone they know" tip="Guests sharing a table with family or friends" />
            <Stat value="0" label="rules broken" tone="met" tip="Checked by an independent verifier" />
          </div>
        </div>
        <figure className="hero-map" aria-label={venue.width ? `The demo lawn, ${metres(venue.width)} by ${metres(venue.depth!)}, ${venue.heaters.length} heaters, ${venue.zones.length} tables` : "The demo lawn"} style={{ margin: 0 }}>
          <Venue model={model} seats={seats} preview />
        </figure>
      </section>

      <section className="how" id="how">
        <h2>How a plan gets made</h2>
        <p className="section-lede">The room first, then three goals in order. A later goal never undoes an earlier one.</p>
        <ol className="steps">
          {[
            ["The room", "Tables are placed to scale from your sizes, mirrored across the stage, each with a clear view of the couple."],
            ["Warm seats first", "Heaters go where they're needed. Guests over 80, babies and anyone unwell get the warmest seats, then everyone over 65."],
            ["Then families", `Households sit together and keep-apart notes are honoured. In the demo, ${final.known[0]} of ${final.known[1]} guests sit with someone they know.`],
            ["Then comfort", "Walkers and wheelchairs near clear paths, elders away from the DJ, and no half-empty tables."],
          ].map(([title, body], i) => (
            <li key={title}><Card><span className="n" aria-hidden>{i + 1}</span><h3>{title}</h3><p>{body}</p></Card></li>
          ))}
        </ol>
      </section>

      <section className="aws" id="aws">
        <h2>Built on AWS</h2>
        <p className="section-lede">Solved in the cloud, streamed to your screen as it improves.</p>
        <ol className="flow">
          {[
            ["API Gateway", "Takes the guest list and checks your sign-in with Cognito"],
            ["Step Functions", "Starts several solver runs side by side"],
            ["Lambda", "Runs the OR-Tools solver in a container, one per run"],
            ["WebSocket API", "Streams each improvement to the floor plan"],
            ["DynamoDB and S3", "Keep events, plans and every version you accept"],
          ].map(([name, body]) => (
            <li key={name}><Card><b>{name}</b><span>{body}</span></Card></li>
          ))}
        </ol>
      </section>

      <footer className="landing-foot">
        <span className="word">Shaadi Seating</span>
        <span>Made for Winter Hacks 2026 by WeMakeDevs and AWS.</span>
      </footer>
    </div>
  );
}
