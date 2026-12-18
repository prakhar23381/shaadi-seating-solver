import { useEffect, useMemo, useState } from "react";
import Landing from "./components/Landing";
import Planner from "./components/Planner";
import VenueEditor from "./components/VenueEditor";
import { buildModel, lastPass } from "./lib/plan";
import { frames as toFrames, parseJsonl } from "./lib/replay";
import type { Instance, SolverEvent } from "./lib/types";

function useRoute(): [string, (r: string) => void] {
  const [route, setRoute] = useState(() => window.location.hash.replace(/^#\/?/, "").split("?")[0]);
  useEffect(() => {
    const on = () => setRoute(window.location.hash.replace(/^#\/?/, "").split("?")[0]);
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return [route, (r) => { window.location.hash = r ? `/${r}` : ""; window.scrollTo(0, 0); }];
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

  if (error) return <p className="load-error">{error}</p>;
  if (!data || !model) return <div className="loading" aria-busy="true" />;
  if (route === "venue") {
    return <VenueEditor instance={data.instance} onHome={() => go("")} onSeating={() => go("plan")}
                        onSeated={(instance, events) => { setData({ instance, events }); go("plan"); }} />;
  }
  return route === "plan"
    ? <Planner model={model} events={data.events} frames={fr} onHome={() => go("")} onVenue={() => go("venue")} />
    : <Landing model={model} frames={fr} onOpen={() => go("plan")} />;
}
