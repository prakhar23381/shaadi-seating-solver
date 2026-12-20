import { useCallback, useEffect, useMemo, useReducer, useRef, useState, type ChangeEvent } from "react";
import Planner from "./Planner";
import DayChanges, { type Proposal } from "./DayChanges";
import QrSheet from "./QrSheet";
import GuestTable from "./GuestTable";
import NotesStep from "./NotesStep";
import SolveStory from "./SolveStory";
import Decisions from "./Decisions";
import Venue from "./Venue";
import ZoomPan from "./ZoomPan";
import VenueEditor from "./VenueEditor";
import { Badge, Badges, Card, Stat } from "./ui";
import { backend, type ImportResult, NotAvailable } from "../lib/backend";
import { SolverUnavailable } from "../lib/api";
import { logActivity } from "../lib/activity";
import { buildModel } from "../lib/plan";
import { frames as toFrames } from "../lib/replay";
import { storyLines } from "../lib/story";
import type { Instance, SolverEvent } from "../lib/types";
import {
  demoWedding, joinRuns, loadWedding, nextStep, reachable, reduce, saveWedding, STEP_LABEL, STEPS,
  type Change, type Step, type Wedding,
} from "../lib/wedding";

interface Props {
  step: Step;
  demo: { instance: Instance; events: SolverEvent[] };
  go: (step: Step | null) => void;      // null = the landing page
}

const UNAVAILABLE = import.meta.env.DEV
  ? "The local solver isn't running. Start it with .venv/bin/python scripts/dev_api.py and try again."
  : "Can't reach the server. Check your connection and try again.";
const explain = (e: unknown) =>
  e instanceof SolverUnavailable ? UNAVAILABLE : e instanceof NotAvailable ? e.message : (e as Error).message;

/** One wedding change in words, for the activity log: a title and its details. */
function describeChange(c: Change): [string, string[]] {
  switch (c.type) {
    case "guests": return [`Guest list set: ${c.guests.length} guests (${c.source})`, [`${c.relations.length} relations between them`]];
    case "notes": return ["Rules from notes added to the wedding", [`${c.instance.relations.length} relations in the wedding now`]];
    case "notes-skipped": return ["Skipped the notes step", []];
    case "venue": return ["Room and tables set", [`${c.instance.venue.zones.length} tables, ${c.instance.venue.heaters.length} heaters`]];
    case "solved": return ["Seating plan made", [`${c.events.length} solver events kept for the replay`]];
    case "changed": return ["Wedding-day change kept: the new plan replaces the old one", []];
    case "reset": return ["Started over", [`Source: ${c.wedding.source}`]];
  }
}

/** The planner's path through a wedding: one step at a time, each building on the last. */
export default function Flow({ step, demo, go }: Props) {
  const [w, dispatch] = useReducer(reduce, null, () => loadWedding() ?? demoWedding(demo.instance, demo.events));
  // every change to the wedding goes through here, so each one is in the activity log
  const change = useCallback((c: Change) => { logActivity(...describeChange(c), "ok"); dispatch(c); }, []);
  useEffect(() => saveWedding(w), [w]);
  useEffect(() => logActivity(`Opened the step: ${STEP_LABEL[step]}`), [step]);
  const [auto, setAuto] = useState(false);   // Re-solve from the plan starts the solve without a second click

  // a step that can't be opened yet sends the planner to the first one still to do
  useEffect(() => {
    if (!reachable(w, step)) go(nextStep(w));
  }, [w, step, go]);

  return (
    <div className={`wflow at-${step}`}>
      <header className="bar wflow-bar">
        <button className="word" onClick={() => go(null)} aria-label="Shaadi Seating, back to the overview">Shaadi Seating</button>
        <span className="bar-event">{w.instance.event_name.replace("Demo wedding: ", "")}</span>
        <BackButton step={step} go={go} />
        <span className="spacer" />
        <ol className="stepper" aria-label="Steps">
          {STEPS.map((s, i) => {
            const open = reachable(w, s);
            return (
              <li key={s}>
                <button aria-current={s === step ? "step" : undefined} disabled={!open} onClick={() => go(s)} title={STEP_LABEL[s]}
                        className={w.stale[s] ? "stale" : w.done[s] ? "done" : ""}>
                  <span className="n" aria-hidden>{w.done[s] && !w.stale[s] ? "✓" : i + 1}</span>
                  <span className="label">{STEP_LABEL[s]}</span>
                  {w.stale[s] && <span className="sr-only"> (out of date)</span>}
                </button>
              </li>
            );
          })}
        </ol>
        <span className="spacer" />
        {import.meta.env.DEV && <Badge tip={`Calls go to: ${backend().label}`}>{backend().id}</Badge>}
        <span className="guest-count">{w.instance.guests.filter((x) => x.rsvp !== "declined").length} guests</span>
      </header>

      <main className="wflow-body">
        {step === "guests" && <GuestsStep w={w} demo={demo.instance} onDone={(c) => { if (c) change(c); go("notes"); }} />}
        {step === "notes" && (
          <NotesStep key={w.instance.guests.length} instance={w.instance} explain={explain}
                     onApplied={(instance) => { change({ type: "notes", instance }); go("venue"); }}
                     onSkip={() => { change({ type: "notes-skipped" }); go("venue"); }} />
        )}
        {step === "venue" && (
          <VenueEditor key={w.instance.venue.zones.length} instance={w.instance} onHome={() => go(null)} onSeating={() => go("plan")}
                       onSeated={() => {}}
                       onPlaced={(instance, layoutEvents) => { change({ type: "venue", instance, layoutEvents }); go("solve"); }} />
        )}
        {step === "solve" && <SolveStep w={w} auto={auto} onSolved={(events) => { setAuto(false); change({ type: "solved", events }); go("plan"); }} />}
        {step === "plan" && <PlanStep w={w} go={go} onResolve={() => { setAuto(true); go("solve"); }}
                                      onChanged={(instance, events) => change({ type: "changed", instance, events })} />}
      </main>
    </div>
  );
}

/** Pairs the sheet itself sets (a plus-one sits with their host) become must-sit-together relations. */
function sheetPairs(r: ImportResult): Instance["relations"] {
  return r.actions.filter((a) => a.type === "must_together")
    .map((a) => ({ a: a.a as string, b: a.b as string, kind: "must_together" as const, weight: 0, source: a.source as never }));
}

/** Back one step; from the first step, back to the overview. */
function BackButton({ step, go }: { step: Step; go: (s: Step | null) => void }) {
  const i = STEPS.indexOf(step);
  const prev = i > 0 ? STEPS[i - 1] : null;
  const label = prev ? STEP_LABEL[prev] : "Overview";
  return (
    <button className="btn quiet sm back" onClick={() => go(prev)} aria-label={`Back to ${label}`}>
      {label}
    </button>
  );
}

/** Ready-made guest sheets in public/samples (written by scripts/make_samples.py), each showing a different case. */
const SAMPLES = [
  { file: "small-delhi-wedding.csv", title: "Small Delhi wedding", guests: 46, facts: "46 guests, 2 notes",
    tip: "Two families and college friends. The quickest way through every step." },
  { file: "elders-and-access.csv", title: "Elders and access needs", guests: 83, facts: "83 guests, wheelchairs",
    tip: "A Tamil-Bengali wedding with many elders who need step-free seats, walkers and quiet tables." },
  { file: "family-feud-notes.csv", title: "The family feud", guests: 94, facts: "94 guests, 9 notes",
    tip: "Hinglish notes about who must sit apart or together, for the Notes step." },
  { file: "hand-typed-hinglish.csv", title: "Hand-typed sheet", guests: 54, facts: "54 guests, Hindi headers",
    tip: "Headers like Naam and Paksh, values like haan and 72 saal. Two rows are broken on purpose." },
  { file: "big-reception.csv", title: "Big reception", guests: 300, facts: "300 guests, 30 plus-ones",
    tip: "Twenty households, office and school friends, plus-ones and VIPs." },
] as const;

// --- 1. Guests -------------------------------------------------------------------------------------------------------
function GuestsStep({ w, demo, onDone }: { w: Wedding; demo: Instance; onDone: (c: Parameters<typeof reduce>[1] | null) => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [imported, setImported] = useState<ImportResult | null>(null);
  const [count, setCount] = useState(120);
  const file = useRef<HTMLInputElement>(null);

  const run = async (label: string, f: () => Promise<void>) => {
    setBusy(label);
    setError(null);
    try { await f(); } catch (e) { setError(explain(e)); } finally { setBusy(null); }
  };
  const upload = (e: ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (f) void run("import", async () => setImported(await backend().importSheet(f)));
  };
  const sample = (file: string) => run(`sample:${file}`, async () => {
    const res = await fetch(`/samples/${file}`);
    if (!res.ok) throw new Error(`Couldn't load the sample sheet ${file}.`);
    const f = new File([await res.blob()], file, { type: "text/csv" });
    setImported(await backend().importSheet(f));
  });
  const g = w.instance.guests.filter((x) => x.rsvp !== "declined");
  const elders = g.filter((x) => (x.age ?? 0) >= 65).length;

  return (
    <div className="step-page">
      <div className="step-intro">
        <h1>Who's coming?</h1>
        <p>Start from your own guest sheet, or try the app with a ready-made list.</p>
      </div>
      <div className="choices">
        <Card className="choice">
          <b>Your guest sheet</b>
          <p>A CSV or Excel file with one guest per row. Hindi column names like naam and paksh work too.</p>
          <a className="link" href="/guest-template.csv" download>Download the template</a>
          <input ref={file} type="file" accept=".csv,.xlsx,.xlsm" hidden onChange={upload} />
          <button className="btn primary" disabled={busy !== null} onClick={() => file.current?.click()}>
            {busy === "import" ? "Reading the sheet…" : "Upload a sheet"}
          </button>
        </Card>
        <Card className="choice">
          <b>The demo wedding</b>
          <p>{demo.guests.filter((x) => x.rsvp !== "declined").length} guests from both sides, with elders, babies and a few feuds.</p>
          <button className="btn" disabled={busy !== null}
                  onClick={() => onDone({ type: "guests", guests: demo.guests, relations: demo.relations, settings: demo.settings, source: "demo" })}>
            Use the demo list
          </button>
        </Card>
        <Card className="choice">
          <b>A random wedding</b>
          <p>Made-up families of any size, to see how the seating copes.</p>
          <div className="row">
            <label className="ed-field"><span>Guests</span>
              <input type="number" min={10} max={1500} value={count} onChange={(e) => setCount(Math.max(10, Math.min(1500, +e.target.value || 10)))} />
            </label>
            <button className="btn" disabled={busy !== null}
                    onClick={() => run("generate", async () => {
                      const r = await backend().generate(count, 1);
                      onDone({ type: "guests", ...r, source: "generated" });
                    })}>
              {busy === "generate" ? "Generating…" : "Generate"}
            </button>
          </div>
        </Card>
      </div>

      <section className="samples" aria-labelledby="samples-h">
        <h2 id="samples-h" className="section-h">Sample sheets</h2>
        <ul className="sample-list">
          {SAMPLES.map((x) => (
            <li key={x.file} className="sample">
              <div>
                <b>{x.title}</b>
                <p>{x.tip}</p>
              </div>
              <span className="facts-line">{x.facts}</span>
              <div className="sample-actions">
                <button className="btn sm" disabled={busy !== null} onClick={() => void sample(x.file)}>
                  {busy === `sample:${x.file}` ? "Reading…" : "Import"}
                </button>
              </div>
            </li>
          ))}
        </ul>
      </section>

      {error && <p className="flow-error" role="alert">{error}</p>}

      {imported && (
        <Card className="import-result">
          <Badges>
            <Badge tone={imported.guests.length ? "met" : "unmet"}>{imported.guests.length} guests read</Badge>
            {imported.issues.map((i, k) => (
              <Badge key={k} tone={i.severity === "error" ? "unmet" : "neutral"} tip={i.message}>
                {i.row ? `Row ${i.row}: ` : ""}{i.code.toLowerCase().replace(/_/g, " ")}
              </Badge>
            ))}
            {imported.questions.length > 0 && <Badge tone="strong">{imported.questions.length} to check</Badge>}
          </Badges>
          <button className="btn primary" disabled={!imported.guests.length}
                  onClick={() => onDone({ type: "guests", guests: imported.guests, relations: sheetPairs(imported), source: "import" })}>
            Use these guests
          </button>
        </Card>
      )}

      {imported && imported.guests.length > 0 && <GuestTable guests={imported.guests} />}

      {w.done.guests && !imported && (
        <>
          <div className="step-head">
            <h2>Current list</h2>
            <span className="spacer" />
            <button className="btn primary" onClick={() => onDone(null)}>Continue with these guests</button>
          </div>
          <div className="current">
            <Stat value={String(g.length)} label={w.source === "demo" ? "guests in the demo" : w.source === "import" ? "guests from your sheet" : "generated guests"} />
            <Stat value={String(elders)} label="65 or older" />
            <Stat value={String(new Set(g.map((x) => x.household)).size)} label="households" />
          </div>
          <GuestTable guests={w.instance.guests} />
        </>
      )}
    </div>
  );
}

// --- 4. Solve: the plan fills in as decisions arrive ------------------------------------------------------------------
function SolveStep({ w, auto, onSolved }: { w: Wedding; auto: boolean; onSolved: (events: SolverEvent[]) => void }) {
  const model = useMemo(() => buildModel(w.instance), [w.instance]);
  const [events, setEvents] = useState<SolverEvent[]>([]);
  const [state, setState] = useState<"idle" | "running" | "error" | "no_plan">("idle");
  const [error, setError] = useState<string | null>(null);
  const [live, setLive] = useState(true);
  const abort = useRef<AbortController | null>(null);

  // a large run streams many batches: collect them and render at most once per animation frame
  const pending = useRef<SolverEvent[]>([]);
  const frame = useRef(0);
  const push = useCallback((batch: SolverEvent[]) => {
    pending.current.push(...batch);
    if (frame.current) return;
    frame.current = requestAnimationFrame(() => {
      frame.current = 0;
      const next = pending.current;
      pending.current = [];
      setEvents((e) => [...e, ...next]);
    });
  }, []);

  const all = useMemo(() => joinRuns(w.layoutEvents, events), [w.layoutEvents, events]);
  const fr = useMemo(() => toFrames(all), [all]);
  const seats = fr[fr.length - 1]?.seats ?? new Map<string, string>();

  const start = useCallback(async () => {
    abort.current = new AbortController();
    pending.current = [];
    setEvents([]);
    setError(null);
    setLive(true);
    setState("running");
    try {
      const res = await backend().solve(w.instance, push, abort.current.signal);
      setLive(res.live);
      if (res.status === "optimal" || res.status === "feasible") onSolved(joinRuns(w.layoutEvents, res.events));
      else setState("no_plan");
    } catch (e) {
      if ((e as Error).name === "AbortError") return setState("idle");
      setError(explain(e));
      setState("error");
    }
  }, [w.instance, w.layoutEvents, push, onSolved]);

  const started = useRef(false);
  useEffect(() => {
    if (auto && !started.current) { started.current = true; void start(); }
  }, [auto, start]);
  useEffect(() => () => { abort.current?.abort(); cancelAnimationFrame(frame.current); }, []);

  const last = useMemo(() => (events.length ? storyLines(all, model).at(-1) : undefined), [events.length, all, model]);
  const at = all.length - 1;
  return (
    <div className="solve-step">
      <div className="solve-main">
        <div className="map">
          <ZoomPan><Venue model={model} seats={seats} preview /></ZoomPan>
        </div>
        {all.length > 1 && <SolveStory model={model} events={all} frames={fr} at={at} onAt={() => {}} />}
      </div>
      <aside className="solve-side">
        <div className="solve-head">
          <h1>Seat the guests</h1>
          <Badges>
            <Badge>{seats.size}/{model.attending.length} seated</Badge>
            {state === "running" && <Badge tone="heat">Seating now</Badge>}
            {!live && <Badge tone="unmet" tip="The live connection dropped; the rest of the run was fetched at the end.">Not live</Badge>}
          </Badges>
          {state === "idle" && !events.length && (
            <p className="muted">{model.attending.length} guests, {w.instance.venue.zones.length} tables and {w.instance.venue.heaters.length} heaters.
              Guests who feel the cold get warm seats first, then families sit together, then everyone gets a comfortable spot.</p>
          )}
          {last && state === "running" && <p className="solve-last"><b>{last.title}.</b> {last.text}</p>}
          {state === "error" && <p className="flow-error" role="alert">{error}</p>}
          {state === "no_plan" && <p className="flow-error" role="alert">No seating plan fits these tables. Add seats or heaters in the Venue step.</p>}
          {state === "running"
            ? <button className="btn" onClick={() => abort.current?.abort()}>Stop</button>
            : <button className="btn primary lg" onClick={start}>{state === "idle" ? "Seat the guests" : "Try again"}</button>}
        </div>
        {events.length > 0 && <Decisions model={model} events={all} at={at} onAt={() => {}} />}
      </aside>
    </div>
  );
}

// --- 5. Plan ---------------------------------------------------------------------------------------------------------
function PlanStep({ w, go, onResolve, onChanged }: {
  w: Wedding; go: Props["go"]; onResolve: () => void; onChanged: (instance: Instance, events: SolverEvent[]) => void;
}) {
  const [changing, setChanging] = useState(false);
  const [cards, setCards] = useState(false);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  // while a change is proposed the map shows the new plan; the kept plan stays in the wedding until "Keep"
  const instance = proposal?.instance ?? w.instance;
  const events = useMemo(() => (proposal ? joinRuns(w.layoutEvents, proposal.events) : w.events), [proposal, w.layoutEvents, w.events]);
  const model = useMemo(() => buildModel(instance), [instance]);
  const fr = useMemo(() => toFrames(events), [events]);
  const keptSeats = useMemo(() => {
    const f = toFrames(w.events);
    return f[f.length - 1]?.seats ?? new Map<string, string>();
  }, [w.events]);
  const exportCsv = () => {
    const seats = fr[fr.length - 1]?.seats ?? new Map<string, string>();
    const zone = new Map(w.instance.venue.zones.map((z) => [z.id, z.name]));
    const q = (v: string) => (/[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);
    const rows = model.attending
      .map((g) => ({ g, z: seats.get(g.id) ?? "" }))
      .sort((a, b) => (zone.get(a.z) ?? "~").localeCompare(zone.get(b.z) ?? "~", undefined, { numeric: true }) || a.g.name.localeCompare(b.g.name));
    const csv = ["table,guest,side,household", ...rows.map(({ g, z }) => [zone.get(z) ?? "unseated", g.name, g.side, g.household ?? ""].map(q).join(","))].join("\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([csv + "\n"], { type: "text/csv" }));
    a.download = "seating-plan.csv";
    a.click();
    URL.revokeObjectURL(a.href);
  };
  return (
    <>
      <Planner key={proposal ? "proposal" : "kept"} model={model} events={events} frames={fr} onHome={() => go(null)}
               onVenue={() => go("venue")} embedded
               actions={<>
                 <button className="btn" onClick={() => setChanging(true)} aria-pressed={changing}
                         title="A heater failed, a family turned up, a table can't be used: re-seat with the fewest moves">Something changed</button>
                 <button className="btn" onClick={onResolve} title="Seat everyone again with the same guests, notes and tables">Seat again</button>
                 <button className="btn" onClick={() => setCards(true)} disabled={!!proposal}
                         title="A QR code per guest: they scan it and see their table">Seat cards</button>
                 <button className="btn primary" onClick={exportCsv} title="A CSV with every guest's table">Download the plan</button>
               </>} />
      {cards && <QrSheet model={model} seats={keptSeats} onClose={() => setCards(false)} />}
      {changing && (
        <DayChanges instance={w.instance} seats={keptSeats} onPreview={setProposal} onClose={() => setChanging(false)}
                    onKeep={(p) => {
                      const events = joinRuns(w.layoutEvents, p.events);
                      onChanged(p.instance, events);
                      // the server serves seat links from its accepted plan: make it this one (AWS only)
                      const f = toFrames(events);
                      backend().adopt(p.instance, Object.fromEntries(f[f.length - 1]?.seats ?? [])).catch(() => {});
                      setProposal(null); setChanging(false);
                    }} />
      )}
    </>
  );
}
