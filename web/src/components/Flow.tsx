import { useCallback, useEffect, useMemo, useReducer, useRef, useState, type ChangeEvent } from "react";
import Planner from "./Planner";
import GuestTable from "./GuestTable";
import NotesStep from "./NotesStep";
import SolveStory from "./SolveStory";
import Decisions from "./Decisions";
import Venue from "./Venue";
import VenueEditor from "./VenueEditor";
import { Badge, Badges, Card, Info, Stat } from "./ui";
import { backend, type ImportResult, NotAvailable } from "../lib/backend";
import { SolverUnavailable } from "../lib/api";
import { buildModel } from "../lib/plan";
import { frames as toFrames } from "../lib/replay";
import type { Instance, SolverEvent } from "../lib/types";
import {
  demoWedding, joinRuns, loadWedding, nextStep, reachable, reduce, saveWedding, STEP_LABEL, STEPS,
  type Step, type Wedding,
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

/** The planner's path through a wedding: one step at a time, each building on the last. */
export default function Flow({ step, demo, go }: Props) {
  const [w, change] = useReducer(reduce, null, () => loadWedding() ?? demoWedding(demo.instance, demo.events));
  useEffect(() => saveWedding(w), [w]);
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
                <button aria-current={s === step ? "step" : undefined} disabled={!open} onClick={() => go(s)}
                        className={w.stale[s] ? "stale" : w.done[s] ? "done" : ""}>
                  <span className="n" aria-hidden>{w.done[s] && !w.stale[s] ? "✓" : i + 1}</span>
                  {STEP_LABEL[s]}
                  {w.stale[s] && <span className="sr-only"> (out of date)</span>}
                </button>
              </li>
            );
          })}
        </ol>
        <span className="spacer" />
        <Badges>
          {import.meta.env.DEV && <Badge tip={`Calls go to: ${backend().label}`}>{backend().id}</Badge>}
          <Badge>{w.instance.guests.filter((x) => x.rsvp !== "declined").length} guests</Badge>
        </Badges>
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
        {step === "plan" && <PlanStep w={w} go={go} onResolve={() => { setAuto(true); go("solve"); }} />}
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
    <button className="btn back" onClick={() => go(prev)} aria-label={`Back to ${label}`}>
      {label}
    </button>
  );
}

/** Ready-made guest sheets in public/samples (written by scripts/make_samples.py), each showing a different case. */
const SAMPLES = [
  { file: "small-delhi-wedding.csv", title: "Small Delhi wedding", guests: 46, tags: ["Quick run", "2 notes"],
    tip: "Two families, college friends, one maybe and one decline. The fastest way through every step." },
  { file: "elders-and-access.csv", title: "Elders and access needs", guests: 83, tags: ["Wheelchairs", "3 languages", "Jain food"],
    tip: "A Tamil-Bengali wedding with many elders who need wheelchair access, walkers and quiet seats." },
  { file: "family-feud-notes.csv", title: "The family feud", guests: 94, tags: ["9 notes", "Plus-ones"],
    tip: "Hinglish notes about who must sit apart or together. Read them on the Notes step and accept or reject each one." },
  { file: "hand-typed-hinglish.csv", title: "Hand-typed sheet", guests: 54, tags: ["Hindi headers", "2 bad rows"],
    tip: "Headers like Naam, Paksh, Parivar and values like haan, 72 saal, shakahari. Two rows are broken on purpose to show row-level errors." },
  { file: "big-reception.csv", title: "Big reception", guests: 300, tags: ["300 guests", "30 plus-ones", "VIPs"],
    tip: "The size test: twenty households, office and school friends, plus-ones and VIPs." },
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
      <h1>Who's coming?</h1>
      <div className="choices">
        <Card className="choice">
          <b>The demo guest list</b>
          <Badges><Badge>{demo.guests.filter((x) => x.rsvp !== "declined").length} guests</Badge><Badge>2 sides</Badge></Badges>
          <button className="btn" disabled={busy !== null}
                  onClick={() => onDone({ type: "guests", guests: demo.guests, relations: demo.relations, settings: demo.settings, source: "demo" })}>
            Use the demo list
          </button>
        </Card>
        <Card className="choice">
          <b>Your sheet</b>
          <Badges><Badge>CSV</Badge><Badge>XLSX</Badge><Info tip={"Columns: name, side, household, age, rsvp, wheelchair, walker, health, diet, languages, notes.\nHindi headers work too (naam, paksh, parivar, umar). Other columns are listed and ignored."} /></Badges>
          <a className="det" href="/guest-template.csv" download>Download the template</a>
          <input ref={file} type="file" accept=".csv,.xlsx,.xlsm" hidden onChange={upload} />
          <button className="btn" disabled={busy !== null} onClick={() => file.current?.click()}>
            {busy === "import" ? "Reading the sheet…" : "Upload a sheet"}
          </button>
        </Card>
        <Card className="choice">
          <b>A random wedding</b>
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
        </Card>
      </div>

      <section className="samples" aria-labelledby="samples-h">
        <h2 id="samples-h">Or try a sample sheet</h2>
        <div className="sample-grid">
          {SAMPLES.map((x) => (
            <Card key={x.file} className="sample">
              <b>{x.title}</b>
              <Badges>
                <Badge>{x.guests} guests</Badge>
                {x.tags.filter((t) => !t.startsWith(String(x.guests))).map((t) => <Badge key={t}>{t}</Badge>)}
                <Info tip={x.tip} />
              </Badges>
              <div className="sample-actions">
                <button className="btn" disabled={busy !== null} onClick={() => void sample(x.file)}>
                  {busy === `sample:${x.file}` ? "Reading…" : "Import"}
                </button>
                <a className="det" href={`/samples/${x.file}`} download>CSV</a>
              </div>
            </Card>
          ))}
        </div>
      </section>

      {error && <p className="flow-error" role="alert">{error}</p>}

      {imported && (
        <Card className="import-result">
          <Badges>
            <Badge tone={imported.guests.length ? "met" : "unmet"}>{imported.guests.length} guests read</Badge>
            {imported.issues.map((i, k) => (
              <Badge key={k} tone={i.severity === "error" ? "unmet" : "neutral"} tip={i.message}>
                {i.row ? `Row ${i.row}: ` : ""}{i.code.replace(/_/g, " ")}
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
            <Stat value={String(g.length)} label={w.source === "demo" ? "demo guests" : w.source === "import" ? "from your sheet" : "generated"} />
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

  const last = events[events.length - 1];
  const at = all.length - 1;
  return (
    <div className="solve-step">
      <div className="solve-main">
        <div className="map">
          <Venue model={model} seats={seats} preview />
        </div>
        {all.length > 1 && <SolveStory model={model} events={all} frames={fr} at={at} onAt={() => {}} />}
      </div>
      <aside className="solve-side">
        <div className="solve-head">
          <h1>Seat the guests</h1>
          <Badges>
            <Badge>{seats.size}/{model.attending.length} seated</Badge>
            {state === "running" && <Badge tone="strong">Live</Badge>}
            {!live && <Badge tone="unmet" tip="The live connection dropped; the rest of the run was fetched at the end.">Not live</Badge>}
          </Badges>
          {state === "idle" && !events.length && (
            <p className="muted">{model.attending.length} guests, {w.instance.venue.zones.length} tables, {w.instance.venue.heaters.length} heaters.
              Warm seats go first, then families, then comfort.</p>
          )}
          {last && state === "running" && <p className="solve-last">{last.message}</p>}
          {state === "error" && <p className="flow-error" role="alert">{error}</p>}
          {state === "no_plan" && <p className="flow-error" role="alert">No seating plan fits these tables. Add seats or heaters in the Venue step.</p>}
          {state === "running"
            ? <button className="btn" onClick={() => abort.current?.abort()}>Cancel</button>
            : <button className="btn primary" onClick={start}>{state === "idle" ? "Seat the guests" : "Try again"}</button>}
        </div>
        {events.length > 0 && <Decisions model={model} events={all} at={at} onAt={() => {}} />}
      </aside>
    </div>
  );
}

// --- 5. Plan ---------------------------------------------------------------------------------------------------------
function PlanStep({ w, go, onResolve }: { w: Wedding; go: Props["go"]; onResolve: () => void }) {
  const model = useMemo(() => buildModel(w.instance), [w.instance]);
  const fr = useMemo(() => toFrames(w.events), [w.events]);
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
    <Planner model={model} events={w.events} frames={fr} onHome={() => go(null)} onVenue={() => go("venue")} embedded
             actions={<>
               <button className="btn" onClick={onResolve} title="Run the solver again on the same guests, notes and tables">Re-solve</button>
               <button className="btn" onClick={exportCsv} title="A CSV with every guest's table">Export CSV</button>
             </>} />
  );
}
