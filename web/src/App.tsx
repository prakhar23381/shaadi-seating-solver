import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import ActivityLog from "./components/ActivityLog";
import Flow from "./components/Flow";
import Landing from "./components/Landing";
import Planner from "./components/Planner";
import SeatPage from "./components/SeatPage";
import VenueEditor from "./components/VenueEditor";
import { buildModel, lastPass } from "./lib/plan";
import { frames as toFrames, parseJsonl } from "./lib/replay";
import type { Instance, SolverEvent } from "./lib/types";
import { freshWedding, loadWedding, nextStep, saveWedding, STEPS, type Step } from "./lib/wedding";

// the lab exists only in development builds: in production this is null and the import is dropped
const Lab = import.meta.env.DEV ? lazy(() => import("./lab/Lab")) : null;

function useRoute(): [string, (r: string) => void] {
  const [route, setRoute] = useState(() => window.location.hash.replace(/^#\/?/, "").split("?")[0]);
  useEffect(() => {
    const on = () => setRoute(window.location.hash.replace(/^#\/?/, "").split("?")[0]);
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const go = useCallback((r: string) => { window.location.hash = r ? `/${r}` : ""; window.scrollTo(0, 0); }, []);
  return [route, go];
}

export default function App() {
  const [data, setData] = useState<{ instance: Instance; events: SolverEvent[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [route, go] = useRoute();

  useEffect(() => {
    Promise.all([
      fetch("/demo/instance.json").then((r) => r.json() as Promise<Instance>),
      fetch("/demo/run.jsonl").then((r) => r.text()).then(parseJsonl),
    ])
      .then(([instance, events]) => setData({ instance, events: lastPass(events) }))
      .catch((e: Error) => setError(`The demo wedding didn't load (${e.message}). Reload the page to try again.`));
  }, []);

  const model = useMemo(() => (data ? buildModel(data.instance) : null), [data]);
  const fr = useMemo(() => (data ? toFrames(data.events) : []), [data]);

  const goStep = useCallback((s: Step | null) => go(s ? `w/${s}` : ""), [go]);

  if (Lab && route === "lab") return <Suspense fallback={null}><Lab /></Suspense>;
  if (route.startsWith("seat/")) return <SeatPage token={route.slice(5)} />;
  if (error) return <p className="load-error">{error}</p>;
  if (!data || !model) return <div className="loading" aria-busy="true" />;
  if (route.startsWith("w/")) {
    const step = route.slice(2) as Step;
    return <><Flow step={STEPS.includes(step) ? step : "guests"} demo={data} go={goStep} /><ActivityLog /></>;
  }
  if (route === "venue") {
    return <><VenueEditor instance={data.instance} onHome={() => go("")} onSeating={() => go("plan")}
                        onSeated={(instance, events) => { setData({ instance, events }); go("plan"); }} /><ActivityLog /></>;
  }
  return route === "plan"
    ? <><Planner model={model} events={data.events} frames={fr} onHome={() => go("")} onVenue={() => go("venue")} /><ActivityLog /></>
    : <Landing model={model} frames={fr} onOpen={() => go("plan")}
               onPlan={() => {
                 // carry on with a wedding in progress; otherwise start from an empty guest list
                 const w = loadWedding();
                 const started = w && w.source !== "demo";
                 if (!started) saveWedding(freshWedding(data.instance));
                 goStep(started ? nextStep(w) : "guests");
               }} />;
}
