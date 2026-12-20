import { useEffect, useMemo, useState, type ReactNode } from "react";
import Venue, { type Lens } from "./Venue";
import GuestSearch from "./GuestSearch";
import ZoomPan from "./ZoomPan";
import Inspector from "./Inspector";
import TablesView from "./TablesView";
import SolveStory from "./SolveStory";
import Decisions from "./Decisions";
import { planHash } from "../lib/hash";
import { backend } from "../lib/backend";
import type { SeatPlan } from "../lib/seat";
import { goals, type Model } from "../lib/plan";
import type { Frame } from "../lib/replay";
import type { SolverEvent } from "../lib/types";
import { metres } from "../lib/venue";
import { Tip } from "./ui";

interface Props {
  model: Model;
  events: SolverEvent[];
  frames: Frame[];
  onHome: () => void;
  onVenue: () => void;
  /** extra buttons for the end of the top bar (the flow's Re-solve and Export) */
  actions?: ReactNode;
  /** inside the step-by-step flow, which has its own wordmark bar */
  embedded?: boolean;
}

export type Selection = { kind: "guest"; id: string } | { kind: "table"; id: string } | null;

/** The map is the screen: controls in the top bar, the inspector and the decision timeline in the right column. */
export default function Planner({ model, events, frames, onHome, onVenue, actions, embedded = false }: Props) {
  // #/plan?guest=g0001, ?table=Z07 or ?view=tables opens there (handy for links and the demo video)
  const [view, setView] = useState<"floor" | "tables">(
    () => (new URLSearchParams(window.location.hash.split("?")[1] ?? "").get("view") === "tables" ? "tables" : "floor"));
  const [sel, setSel] = useState<Selection>(() => {
    const q = new URLSearchParams(window.location.hash.split("?")[1] ?? "");
    const gId = q.get("guest");
    const tId = q.get("table");
    return gId ? { kind: "guest", id: gId } : tId ? { kind: "table", id: tId } : null;
  });
  const [query, setQuery] = useState("");
  const [showHeat, setShowHeat] = useState(true);
  const [showSight, setShowSight] = useState(false);
  const [lens, setLens] = useState<Lens>("warmth");
  const { venue } = model.instance;
  const scaled = !!venue.width;
  const [at, setAt] = useState(frames.length - 1);
  const seats = useMemo(() => frames[at]?.seats ?? new Map<string, string>(), [frames, at]);
  const finished = at === frames.length - 1;
  const g = goals(model, seats);

  // the hash of the seating on screen; kept with the seating it belongs to, so a stale one is never shown
  const [hashed, setHashed] = useState<{ of: Map<string, string>; hash: string } | null>(null);
  useEffect(() => {
    let live = true;
    if (seats.size) planHash(seats).then((hash) => { if (live) setHashed({ of: seats, hash }); });
    return () => { live = false; };
  }, [seats]);
  const hash = hashed?.of === seats ? hashed.hash : "";

  // chairs within each table: a second small solve once the plan is final (kept with the seating it belongs to)
  const [solvedChairs, setChairs] = useState<{ of: Map<string, string>; plan: SeatPlan } | null>(null);
  useEffect(() => {
    if (!finished || !seats.size) return;
    let live = true;
    backend().seats(model.instance, Object.fromEntries(seats))
      .then((plan) => { if (live) setChairs({ of: seats, plan }); })
      .catch(() => { /* no solver here: chairs stay in list order */ });
    return () => { live = false; };
  }, [finished, seats, model]);
  const chairs = solvedChairs?.of === seats ? solvedChairs.plan : undefined;

  const highlight = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return null;
    return new Set(model.attending.filter((x) => x.name.toLowerCase().includes(q)).map((x) => x.id));
  }, [query, model]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !(e.target instanceof HTMLInputElement)) setSel(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const selectedTable = sel?.kind === "table" ? sel.id : null;
  const verify = events.find((e) => e.phase === "VERIFY");
  const broken = verify?.message.match(/(\d+) violations?/)?.[1];

  return (
    <div className="planner">
      <header className="bar">
        {!embedded && <>
          <button className="word" onClick={onHome} aria-label="Shaadi Seating, back to the overview">Shaadi Seating</button>
          <span className="bar-event">{model.instance.event_name.replace("Demo wedding: ", "")}, {model.attending.length} guests</span>
          <span className="spacer" />
        </>}
        <div className="seg" role="group" aria-label="Mode">
          <button aria-pressed={view === "floor"} onClick={() => setView("floor")}>Plan</button>
          <button aria-pressed={false} onClick={onVenue}>Venue</button>
          <button aria-pressed={view === "tables"} onClick={() => setView("tables")}>Tables</button>
        </div>
        <span className="spacer" />
        <GuestSearch model={model} seats={seats} query={query} onQuery={setQuery}
                     onSelect={(id) => { setSel({ kind: "guest", id }); setView("floor"); }} />
        {view === "floor" && (
          <>
            <span className="lenslabel" id="lens-label">Colour by</span>
            <div className="seg" role="group" aria-labelledby="lens-label">
              <button aria-pressed={lens === "warmth"} onClick={() => setLens("warmth")}>Need</button>
              <button aria-pressed={lens === "side"} onClick={() => setLens("side")}>Side</button>
            </div>
            <button className="layer heat" aria-pressed={showHeat} onClick={() => setShowHeat((v) => !v)}><i aria-hidden />Heater reach</button>
            {scaled && <button className="layer sight" aria-pressed={showSight} onClick={() => setShowSight((v) => !v)}><i aria-hidden />Sightlines</button>}
          </>
        )}
        {actions}
      </header>

      <div className="work">
        {view === "floor" ? (
          <main className="map" onClick={(e) => { if (e.target === e.currentTarget) setSel(null); }}>
            <ZoomPan>
              <Venue model={model} seats={seats} chairs={chairs} showHeat={showHeat} showSight={showSight} highlight={highlight} lens={lens}
                     selectedGuest={sel?.kind === "guest" ? sel.id : null} selectedTable={selectedTable}
                     onGuest={(id) => setSel({ kind: "guest", id })} onTable={(id) => setSel({ kind: "table", id })} />
            </ZoomPan>
            <ul className="key" aria-label="Map key">
              {lens === "warmth" ? (
                <>
                  <li><Tip tip="80 or over, unwell or pregnant: seated warm first" focusable><span className="glyph t1" aria-hidden />At risk</Tip></li>
                  <li><Tip tip="Over 65 or with a walking aid: seated warm next" focusable><span className="glyph t2" aria-hidden />65+</Tip></li>
                  <li><Tip tip="Everyone else" focusable><span className="glyph t3" aria-hidden />Others</Tip></li>
                  <li><Tip tip="Babies sit on a lap, beside a parent" focusable><span className="glyph baby" aria-hidden />Baby</Tip></li>
                </>
              ) : (
                <>
                  <li><span className="glyph t2 bride" aria-hidden />Bride</li>
                  <li><span className="glyph t2 groom" aria-hidden />Groom</li>
                  <li><span className="glyph t2 both" aria-hidden />Both</li>
                </>
              )}
              <li className="scale">
                <span className="scale-label">Warmth</span>
                <Tip tip="Table warmth from 0 (out of reach) to 3 (beside a heater). 2 or more counts as warm; wind lowers it." focusable>
                  {[0, 1, 2, 3].map((w) => <span key={w} className={`wsw w${w}`}>{w}</span>)}
                </Tip>
              </li>
            </ul>
            <div className="title-block">
              {scaled && <Tip tip="The plan is drawn to scale" focusable><span className="tb"><small>Venue</small><b>{metres(venue.width!)} × {metres(venue.depth!)}</b></span></Tip>}
              <Tip tip={hash ? `Plan hash ${hash}. The same guest list always gives the same hash.` : "Working out the hash…"} focusable>
                <span className="tb"><small>{finished ? "Plan" : "Replaying"}</small><b className="hash">{hash ? hash.slice(0, 12) : "–"}</b></span>
              </Tip>
              <Tip tip="An independent checker re-verified every rule" focusable>
                <span className="tb"><small>Checked</small><b className={finished && broken === "0" ? "ok" : ""}>{finished && broken != null ? `${broken} broken` : `${g.seated[0]}/${g.seated[1]} seated`}</b></span>
              </Tip>
            </div>
          </main>
        ) : (
          <main className="map tables-mode">
            <TablesView model={model} seats={seats} highlight={highlight} selectedTable={selectedTable}
                        onTable={(id) => setSel({ kind: "table", id })} onGuest={(id) => setSel({ kind: "guest", id })} />
          </main>
        )}
        <SolveStory model={model} events={events} frames={frames} at={at} onAt={setAt} />
      </div>

      <aside className="side">
        <Inspector model={model} seats={seats} chairs={chairs} selection={sel} onSelect={setSel} events={events} />
        <Decisions model={model} events={events} at={at} onAt={setAt} />
      </aside>
    </div>
  );
}
