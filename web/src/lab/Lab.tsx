// The frontend lab (#/lab, development builds only). Preview any screen at any size against any backend, inject
// faults, tune the design tokens live, and see every shared component in every state, before anything is deployed.
import { useEffect, useMemo, useRef, useState } from "react";
import { Badge, Badges, Card, Info, Stat, Tip, type Tone } from "../components/ui";
import { applyTokens, isColour, labConfig, NO_FAULTS, readTokens, saveLab, type Faults, type LabConfig, type Token } from "../lib/lab";
import type { BackendId } from "../lib/backend";
import { demoData, PRESETS } from "./presets";

const SCREENS: { label: string; hash: string; group: string }[] = [
  { label: "Landing", hash: "", group: "Pages" },
  { label: "Demo plan", hash: "#/plan", group: "Pages" },
  { label: "Demo plan, table 3", hash: "#/plan?table=Z03", group: "Pages" },
  { label: "Demo tables view", hash: "#/plan?view=tables", group: "Pages" },
  { label: "Venue editor", hash: "#/venue", group: "Pages" },
  { label: "1 Guests", hash: "#/w/guests", group: "Flow" },
  { label: "2 Notes", hash: "#/w/notes", group: "Flow" },
  { label: "3 Venue", hash: "#/w/venue", group: "Flow" },
  { label: "4 Solve", hash: "#/w/solve", group: "Flow" },
  { label: "5 Plan", hash: "#/w/plan", group: "Flow" },
];
const VIEWPORTS = [1440, 1024, 768, 390];
const FAULTS: { key: keyof Faults; label: string; tip: string }[] = [
  { key: "streamDrop", label: "Live stream drops", tip: "Events stop after 30; the rest arrive at the end, as after a fallback to polling." },
  { key: "slowImport", label: "Slow import", tip: "The sheet import takes 5 s longer." },
  { key: "parserDown", label: "Note reader down", tip: "Parsing notes fails." },
  { key: "noPlan", label: "No plan", tip: "The solver reports that no plan fits." },
  { key: "timeout", label: "Solve fails midway", tip: "The solve throws after 60 events." },
];
const BACKENDS: { id: BackendId; label: string; tip: string }[] = [
  { id: "mock", label: "Mock", tip: "Offline. Replays the recorded demo run; canned import and notes." },
  { id: "local", label: "Local", tip: "scripts/dev_api.py: the real solvers, streamed live." },
  { id: "aws", label: "AWS", tip: "The deployed API. Needs VITE_API_URL when running locally." },
];

export default function Lab() {
  const [cfg, setCfg] = useState<LabConfig>(labConfig);
  const [screen, setScreen] = useState(SCREENS[0].hash);
  const [vw, setVw] = useState(1440);
  const [tab, setTab] = useState<"preview" | "gallery">("preview");
  const [reloadKey, setReloadKey] = useState(0);
  const frame = useRef<HTMLIFrameElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(1);
  const defaults = useMemo<Token[]>(() => readTokens(), []);

  const update = (c: Partial<LabConfig>, reload = true) => {
    const next = { ...cfg, ...c };
    setCfg(next);
    saveLab(next);
    if (reload) setReloadKey((k) => k + 1);
  };

  // tokens apply live to the lab itself and to the preview, without a reload
  useEffect(() => {
    applyTokens(cfg.tokens);
    const doc = frame.current?.contentDocument;
    if (doc) applyTokens(cfg.tokens, doc);
  }, [cfg.tokens]);

  useEffect(() => {
    const fit = () => {
      const w = stage.current?.clientWidth ?? vw;
      setScale(Math.min(1, (w - 24) / vw));
    };
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [vw]);

  const setToken = (name: string, value: string) => {
    const def = defaults.find((t) => t.name === name)?.value;
    const tokens = { ...cfg.tokens };
    if (value === def) delete tokens[name]; else tokens[name] = value;
    update({ tokens }, false);
  };
  const changed = Object.entries(cfg.tokens);
  const css = `:root {\n${changed.map(([k, v]) => `  ${k}: ${v};`).join("\n")}\n}`;
  const groups = [...new Set(defaults.map((t) => t.group))];
  const height = 900;

  return (
    <div className="lab">
      <aside className="lab-side">
        <header><b className="word">Lab</b><Badges><Badge>dev only</Badge></Badges></header>

        <section>
          <h2>Screen</h2>
          {["Pages", "Flow"].map((g) => (
            <div key={g} className="lab-list">
              {SCREENS.filter((s) => s.group === g).map((s) => (
                <button key={s.hash} aria-pressed={screen === s.hash} onClick={() => { setScreen(s.hash); setTab("preview"); }}>{s.label}</button>
              ))}
            </div>
          ))}
          <div className="seg" role="group" aria-label="Viewport width">
            {VIEWPORTS.map((v) => <button key={v} aria-pressed={vw === v} onClick={() => setVw(v)}>{v}</button>)}
          </div>
          <div className="lab-row">
            <button className="btn" onClick={() => setReloadKey((k) => k + 1)}>Reload</button>
            <button className="btn" onClick={() => { sessionStorage.removeItem("shaadi.wedding"); setReloadKey((k) => k + 1); }}>
              Reset the wedding
            </button>
          </div>
        </section>

        <section>
          <h2>Wedding state <Info tip="Puts a ready-made wedding into the flow and opens its step. Combine with a backend and faults to see loading and error screens." /></h2>
          <div className="lab-list">
            {PRESETS.map((p) => (
              <Tip key={p.id} tip={p.tip}>
                <button onClick={async () => {
                  const { instance, events } = await demoData();
                  sessionStorage.setItem("shaadi.wedding", JSON.stringify(p.make(instance, events)));
                  setScreen(`#/w/${p.step}`);
                  setTab("preview");
                  setReloadKey((k) => k + 1);
                }}>{p.label}</button>
              </Tip>
            ))}
          </div>
        </section>

        <section>
          <h2>Backend</h2>
          <div className="seg" role="group" aria-label="Backend">
            {BACKENDS.map((b) => (
              <Tip key={b.id} tip={b.tip}><button aria-pressed={cfg.backend === b.id} onClick={() => update({ backend: b.id })}>{b.label}</button></Tip>
            ))}
          </div>
          <label className="lab-field">
            <span>Mock speed</span>
            <select value={cfg.speed} onChange={(e) => update({ speed: +e.target.value }, false)}>
              <option value={1}>1× (recorded pace)</option><option value={4}>4×</option><option value={16}>16×</option><option value={0}>Instant</option>
            </select>
          </label>
        </section>

        <section>
          <h2>Faults</h2>
          {FAULTS.map((f) => (
            <label key={f.key} className="lab-check">
              <input type="checkbox" checked={cfg.faults[f.key]} onChange={(e) => update({ faults: { ...cfg.faults, [f.key]: e.target.checked } })} />
              <Tip tip={f.tip}><span>{f.label}</span></Tip>
            </label>
          ))}
          {Object.values(cfg.faults).some(Boolean) && <button className="btn" onClick={() => update({ faults: NO_FAULTS })}>Clear faults</button>}
        </section>

        <section>
          <h2>Tokens <Info tip="Changes apply live. Copy the CSS and paste it into :root in index.css to keep them." /></h2>
          {groups.map((g) => (
            <details key={g} open={g === "Warmth"}>
              <summary>{g}</summary>
              {defaults.filter((t) => t.group === g).map((t) => {
                const v = cfg.tokens[t.name] ?? t.value;
                return (
                  <label key={t.name} className={`lab-token${cfg.tokens[t.name] ? " changed" : ""}`}>
                    <code>{t.name}</code>
                    {isColour(t.value)
                      ? <input type="color" value={v.length === 4 ? `#${[...v.slice(1)].map((c) => c + c).join("")}` : v.slice(0, 7)}
                               onChange={(e) => setToken(t.name, e.target.value.toUpperCase())} />
                      : <input value={v} onChange={(e) => setToken(t.name, e.target.value)} />}
                  </label>
                );
              })}
            </details>
          ))}
          <div className="lab-row">
            <button className="btn" disabled={!changed.length} onClick={() => navigator.clipboard.writeText(css)}>Copy CSS ({changed.length})</button>
            <button className="btn" disabled={!changed.length} onClick={() => update({ tokens: {} }, false)}>Reset</button>
          </div>
        </section>
      </aside>

      <main className="lab-main">
        <div className="lab-tabs seg" role="tablist">
          <button role="tab" aria-selected={tab === "preview"} aria-pressed={tab === "preview"} onClick={() => setTab("preview")}>Preview</button>
          <button role="tab" aria-selected={tab === "gallery"} aria-pressed={tab === "gallery"} onClick={() => setTab("gallery")}>Components</button>
          <Badges><Badge>{vw} px</Badge><Badge>{cfg.backend}</Badge>{Object.entries(cfg.faults).filter(([, v]) => v).map(([k]) => <Badge key={k} tone="unmet">{k}</Badge>)}</Badges>
        </div>
        {tab === "preview" ? (
          <div className="lab-stage" ref={stage}>
            <div className="lab-frame" style={{ width: vw * scale, height: height * scale }}>
              <iframe key={reloadKey} ref={frame} title="Preview" src={`/${screen}`} width={vw} height={height}
                      style={{ transform: `scale(${scale})` }}
                      onLoad={() => { const d = frame.current?.contentDocument; if (d) applyTokens(cfg.tokens, d); }} />
            </div>
          </div>
        ) : <Gallery />}
      </main>
    </div>
  );
}

const TONES: Tone[] = ["neutral", "strong", "met", "unmet", "heat", "w0", "w1", "w2", "w3", "bride", "groom", "both"];

function Gallery() {
  return (
    <div className="lab-gallery">
      <section>
        <h2>Badges</h2>
        <Badges>{TONES.map((t) => <Badge key={t} tone={t} tip={`tone="${t}"`}>{t}</Badge>)}</Badges>
        <Badges><Badge tone="met" icon="✓">Warm seat first</Badge><Badge tone="unmet" icon="!">Knows 0 of 1 here</Badge></Badges>
      </section>
      <section>
        <h2>Stats and cards</h2>
        <div className="lab-cards">
          <Stat value="21/21" label="in need, seated warm" tone="met" tip="Stat with a tip" />
          <Stat value="143/144" label="know someone" />
          <Stat value="3" label="broken rules" tone="unmet" />
          <Card tip="Card with a tip"><b>Table 4</b><Badges><Badge>Full</Badge><Badge tone="w3">Warmth 3/3</Badge></Badges></Card>
        </div>
      </section>
      <section>
        <h2>Need glyphs</h2>
        <Badges>
          <Badge><span className="glyph t1" /> At risk</Badge><Badge><span className="glyph t2" /> 65+</Badge>
          <Badge><span className="glyph t3" /> Others</Badge><Badge><span className="glyph baby" /> Baby</Badge>
        </Badges>
      </section>
      <section>
        <h2>Warmth</h2>
        <Badges>{[0, 1, 2, 3].map((n) => <span key={n} className={`wsw w${n}`} title={`w${n}`} />)}</Badges>
      </section>
      <section>
        <h2>Controls</h2>
        <div className="lab-row">
          <button className="btn">Button</button><button className="btn primary">Primary</button><button className="btn" disabled>Disabled</button>
          <div className="seg" role="group"><button aria-pressed>On</button><button aria-pressed={false}>Off</button></div>
          <Info tip="An info tip" />
        </div>
        <p className="flow-error">An error message, as the flow shows it.</p>
      </section>
    </div>
  );
}
