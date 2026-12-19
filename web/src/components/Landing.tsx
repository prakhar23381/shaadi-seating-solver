import { useEffect, useMemo, useState } from "react";
import Venue from "./Venue";
import { goals, type Model } from "../lib/plan";
import type { Frame } from "../lib/replay";
import { metres } from "../lib/venue";
import { Badge, Badges, Card, Stat } from "./ui";

interface Props {
  model: Model;
  frames: Frame[];
  onOpen: () => void;
  onPlan: () => void;
}

const STEP_MS = 110;
const DIRECTION: Record<string, string> = { N: "north", S: "south", E: "east", W: "west" };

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
      <section className="hero" aria-label="Shaadi Seating">
        <div className="strip-facts">
          <span className="word">Shaadi Seating</span>
          {venue.width ? <span><b>Lawn</b> {metres(venue.width)} × {metres(venue.depth!)}</span> : null}
          <span><b>Heaters</b> {venue.heaters.length}</span>
          <span><b>Tables</b> {venue.zones.length}</span>
          <span><b>Guests</b> {n}</span>
          {venue.wind.strength > 0 && <span><b>Wind</b> from the {DIRECTION[venue.wind.direction]}</span>}
          <span className="spacer" />
          <a href="#how">How it works</a>
          <a href="#aws">Built on AWS</a>
        </div>
        <div className="hero-map" aria-hidden>
          <Venue model={model} seats={seats} preview />
        </div>
        <div className="hero-copy">
          <h1>Seat {n} wedding guests so nobody's nani sits in the cold.</h1>
          <p className="hi" lang="hi">ताकि कोई नानी ठंड में न बैठे।</p>
          <p className="lede">Warm tables go to those who need them first. Families stay together.</p>
          <div className="ctas">
            <button className="cta" onClick={onPlan}>Plan a wedding</button>
            <button className="cta quiet" onClick={onOpen}>Open the demo wedding</button>
          </div>
          <Badges>
            <Badge tip="The seating decision is deterministic: the same guest list always gives the same plan, with the same hash.">Same input, same plan</Badge>
            <Badge tip={'Notes like "Chachu ko Fufaji se door rakhna" are read into proposed rules; you accept or reject each one.'}>Notes in Hinglish</Badge>
            <Badge tip="Every seat comes with its reason: select any guest to see why they sit there.">A reason for every seat</Badge>
          </Badges>
        </div>
        <div className="hero-stats">
          <Stat value={`${final.t1[0] + final.t2[0]}/${final.t1[1] + final.t2[1]}`} label="in need, seated warm" tone="met"
                tip="Elders, babies, pregnant and unwell guests at warm tables" />
          <Stat value={`${final.known[0]}/${final.known[1]}`} label="know someone" tip="Guests sharing a table with family or friends" />
          <Stat value="0" label="broken rules" tone="met" tip="Checked by an independent verifier" />
        </div>
      </section>

      <section className="how" id="how">
        <h2>How a plan gets made</h2>
        <p className="section-lede">The room first, then three goals in order. A later goal never undoes an earlier one.</p>
        <ol className="steps">
          <li><Card>
            <h3>The room</h3>
            <Badges>
              <Badge tip="Tables placed from your sizes, drawn to scale">To scale</Badge>
              <Badge tip="Mirrored across the stage">Symmetric</Badge>
              <Badge tip="Every table can see the couple">Clear view</Badge>
            </Badges>
          </Card></li>
          <li><Card>
            <h3>Warm seats first</h3>
            <Badges>
              <Badge tone="w2" tip="From heater distance, wind and shelter">Warmth 0–3</Badge>
              <Badge tip="80+, unwell, pregnant, babies">Most at risk first</Badge>
              <Badge tip="Then guests over 65 or with a walking aid">Then 65+</Badge>
            </Badges>
          </Card></li>
          <li><Card>
            <h3>Then families</h3>
            <Badges>
              <Badge tip="A household sits at one table">Households together</Badge>
              <Badge tone="unmet" tip="People who must be kept apart are">Keep-apart</Badge>
              <Badge tip={`In the demo, ${final.known[0]} of ${final.known[1]} share a table with someone familiar`}>{final.known[0]}/{final.known[1]} know someone</Badge>
            </Badges>
          </Card></li>
          <li><Card>
            <h3>Then comfort</h3>
            <Badges>
              <Badge tip="Walkers and wheelchairs near clear paths">Step-free</Badge>
              <Badge tip="Elders away from the DJ">Quiet for elders</Badge>
              <Badge tip="No half-empty tables">Full tables</Badge>
            </Badges>
          </Card></li>
        </ol>
      </section>

      <section className="aws" id="aws">
        <h2>Built on AWS</h2>
        <p className="section-lede">Solved in the cloud, streamed to your screen as it improves.</p>
        <ol className="flow">
          {[
            ["API Gateway", "Sign-in", "Takes the guest list and checks your sign-in with Cognito"],
            ["Step Functions", "Fan-out", "Starts several solver runs side by side"],
            ["Lambda", "OR-Tools", "Runs the solver in a container, one per run"],
            ["WebSocket API", "Live", "Streams each improvement to the floor plan"],
            ["DynamoDB + S3", "History", "Keeps events, plans and every version you accept"],
          ].map(([name, tag, tip]) => (
            <li key={name}><Card tip={tip}><b>{name}</b><Badge>{tag}</Badge></Card></li>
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
