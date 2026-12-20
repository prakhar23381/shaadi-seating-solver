#!/usr/bin/env node
// lab:shots: walks every flow step x state x viewport in headless Chrome against the running dev server, saves a PNG
// per shot plus one contact sheet, and fails if any page threw or logged an error. No dependencies: Chrome's DevTools
// protocol over Node's built-in WebSocket.
//
//   npm run dev                      (in another terminal; and scripts/dev_api.py for --backend local)
//   npm run lab:shots                # mock backend, 1440 and 390
//   node scripts/lab-shots.mjs --all-viewports --backend local --only solve
//
// Options: --url http://localhost:5179  --out lab-shots  --backend mock|local  --all-viewports  --only <scenario id>
//          --check-bundle (also checks dist/ for lab-only text; run after vite build)
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { join, resolve } from "node:path";

const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i > 0 ? process.argv[i + 1] : d; };
const flag = (k) => process.argv.includes(`--${k}`);
const URL0 = arg("url", "http://localhost:5179");
const OUT = resolve(arg("out", "lab-shots"));
const BACKEND = arg("backend", "mock");
const ONLY = arg("only", null);
const VIEWPORTS = flag("all-viewports") ? [1440, 1024, 768, 390] : [1440, 390];
const PORT = 9400 + Math.floor(Math.random() * 400);

// --- scenarios: a wedding preset, then optional clicks and waits -----------------------------------------------------
// steps: ["eval", js] | ["log", js expression] | ["upload", input selector, file path] | ["click", button text] | ["click-prefix", start of button text] | ["wait", ms] | ["until", js expression, timeout ms]
const SCENARIOS = [
  { id: "landing", hash: "" },
  { id: "guests-empty", preset: "fresh" },
  { id: "guests-done", preset: "plan", hash: "#/w/guests" },
  { id: "notes-choice", preset: "notes" },
  { id: "notes-unread", preset: "notes", steps: [["click", "Use notes for this list"]] },
  { id: "notes-bottom", preset: "notes", steps: [["click", "Use notes for this list"], ["eval", "document.querySelector('.wflow-body').scrollTo(0, 1e6); true"], ["wait", 300]] },
  { id: "notes-examples", preset: "plan", hash: "#/w/notes", steps: [["click", "Use notes for this list"], ["wait", 300],
    ["log", "[...document.querySelectorAll('.note-card')].map((c) => c.querySelector('b').innerText + ': ' + c.querySelector('.note-text').innerText).join(' || ')"],
    ["click-prefix", "Read "], ["until", "document.querySelectorAll('.findings').length > 0", 30000],
    ["log", "document.querySelectorAll('.proposal').length + ' proposals from ' + document.querySelectorAll('.note-card').length + ' notes'"]] },
  { id: "notes-read", preset: "notes", steps: [["click", "Use notes for this list"], ["click-prefix", "Read "], ["until", "document.querySelector('.findings')", 20000]] },
  { id: "notes-applied", preset: "notes", steps: [["click", "Use notes for this list"], ["click-prefix", "Read "], ["until", "document.querySelector('.findings')", 20000],
    ["click", "Accept"], ["click-prefix", "Accept the "], ["wait", 300], ["click-prefix", "Use "], ["until", "location.hash === '#/w/venue'", 20000],
    ["until", "JSON.parse(sessionStorage.getItem('shaadi.wedding')).done.notes === true", 5000],
    ["until", "JSON.parse(sessionStorage.getItem('shaadi.wedding')).instance.relations.some((r) => r.kind === 'keep_apart' && [r.a, r.b].includes('g0001') && [r.a, r.b].includes('g0006'))", 3000]] },
  { id: "notes-reader-down", preset: "notes", faults: { parserDown: true }, steps: [["click", "Use notes for this list"], ["click-prefix", "Read "], ["until", "document.querySelector('.flow-error')", 10000]] },
  { id: "activity-log", preset: "notes", faults: { parserDown: true }, steps: [["click", "Use notes for this list"], ["click-prefix", "Read "],
    ["until", "document.querySelector('.activity[open] .activity-entry.is-error .activity-error')", 10000],
    ["log", "document.querySelector('.activity-entry.is-error').innerText.replace(/\\n/g, ' | ')"],
    ["log", "document.querySelector('.activity > summary').innerText.replace(/\\n/g, ' ')"]] },
  { id: "activity-ok", preset: "notes", steps: [["click", "Use notes for this list"], ["click-prefix", "Read "], ["until", "document.querySelector('.findings')", 20000],
    ["click", "Accept"], ["click-prefix", "Accept the "], ["wait", 300], ["click-prefix", "Use "], ["until", "location.hash === '#/w/venue'", 20000],
    ["eval", "document.querySelector('.activity > summary').click(); true"], ["wait", 300],
    ["log", "[...document.querySelectorAll('.activity-entry')].slice(0, 6).map((e) => e.querySelector('.activity-state').innerText + ' ' + e.querySelector('.activity-title').innerText).join(' || ')"],
    ["log", "[...document.querySelectorAll('.activity-entry')].find((e) => e.innerText.includes('rule') && e.innerText.includes('Accept'))?.innerText.replace(/\\n/g, ' | ').slice(0, 600)"]] },
  { id: "venue-empty", preset: "venue" },
  { id: "solve-ready", preset: "solve" },
  { id: "solve-running", preset: "solve", speed: 1, steps: [["click", "Seat the guests"], ["wait", 4000]] },
  { id: "solve-done", preset: "solve", wide: true, steps: [["click", "Seat the guests"], ["until", "location.hash.startsWith('#/w/plan')", 180000], ["wait", 1500]] },
  { id: "solve-fails", preset: "solve", faults: { timeout: true }, steps: [["click", "Seat the guests"], ["until", "document.querySelector('.flow-error')", 60000]] },
  { id: "solve-no-plan", preset: "solve", faults: { noPlan: true }, speed: 0, steps: [["click", "Seat the guests"], ["until", "document.querySelector('.flow-error')", 180000]] },
  { id: "import-template", preset: "fresh", steps: [["upload", "input[type=file]", "public/guest-template.csv"],
    ["until", "document.querySelector('.import-result')", 30000], ["log", "document.querySelector('.import-result').innerText"],
    ["click", "Use these guests"], ["until", "location.hash === '#/w/notes'", 5000]] },
  { id: "sample-feud", preset: "fresh", steps: [
    ["eval", "[...document.querySelectorAll('.sample')].find((c) => c.innerText.includes('family feud')).querySelector('.sample-actions button').click(); true"],
    ["until", "document.querySelector('.import-result')", 30000], ["log", "document.querySelector('.import-result').innerText.replace(/\\n/g, ' | ')"],
    ["click", "Use these guests"], ["until", "location.hash === '#/w/notes'", 5000],
    ["log", "(() => { const w = JSON.parse(sessionStorage.getItem('shaadi.wedding')); return w.instance.guests.length + ' guests, ' + w.instance.relations.filter((r) => r.kind === 'must_together').length + ' plus-one pairs'; })()"]] },
  { id: "sample-hinglish", preset: "fresh", steps: [
    ["eval", "[...document.querySelectorAll('.sample')].find((c) => c.innerText.includes('Hand-typed')).querySelector('.sample-actions button').click(); true"],
    ["wait", 3000], ["log", "document.querySelector('.flow-error')?.textContent ?? document.querySelectorAll('.sample').length + ' sample cards'"],
    ["until", "document.querySelector('.import-result')", 30000], ["log", "document.querySelector('.import-result').innerText.replace(/\\n/g, ' | ')"]] },
  { id: "venue-fit-small", preset: "fresh", steps: [
    ["eval", "[...document.querySelectorAll('.sample')].find((c) => c.innerText.includes('Small Delhi')).querySelector('.sample-actions button').click(); true"],
    ["until", "document.querySelector('.import-result')", 30000], ["click", "Use these guests"], ["until", "location.hash === '#/w/notes'", 5000],
    ["click", "Skip notes"], ["until", "location.hash === '#/w/venue'", 5000],
    ["log", "[...document.querySelectorAll('.ed-side .ed-row')][0].innerText.replace(/\\n/g, ' ')"],
    ["click-prefix", "Place the tables"], ["until", "document.querySelector('.ed-result, .ed-warn')", 400000], ["wait", 2500],
    ["log", "[...document.querySelectorAll('.ed-side .ed-row')][0].innerText.replace(/\\n/g, ' ') + ' | ' + (document.querySelector('.ed-result, .ed-warn')?.innerText.replace(/\\n/g, ' ') ?? '')"]] },
  { id: "venue-fit-big", preset: "fresh", steps: [
    ["eval", "[...document.querySelectorAll('.sample')].find((c) => c.innerText.includes('Big reception')).querySelector('.sample-actions button').click(); true"],
    ["until", "document.querySelector('.import-result')", 30000], ["click", "Use these guests"], ["until", "location.hash === '#/w/notes'", 5000],
    ["click", "Skip notes"], ["until", "location.hash === '#/w/venue'", 5000],
    ["log", "[...document.querySelectorAll('.ed-side .ed-row')][0].innerText.replace(/\\n/g, ' ')"],
    ["click-prefix", "Place the tables"], ["until", "document.querySelector('.ed-result, .ed-warn')", 400000], ["wait", 2500],
    ["log", "[...document.querySelectorAll('.ed-side .ed-row')][0].innerText.replace(/\\n/g, ' ') + ' | ' + (document.querySelector('.ed-result, .ed-warn')?.innerText.replace(/\\n/g, ' ') ?? '')"]] },
  { id: "tooltips", preset: "plan", steps: [
    ["eval", "window.__tips = 0; (async () => { for (const el of document.querySelectorAll('.tip-anchor')) { el.dispatchEvent(new FocusEvent('focusin', { bubbles: true })); el.focus(); await new Promise((r) => setTimeout(r, 30)); el.blur(); window.__tips++; } })(); true"],
    ["until", "window.__tips >= document.querySelectorAll('.tip-anchor').length", 30000], ["log", "window.__tips + ' tooltips opened'"]] },
  { id: "zoom", preset: "plan", steps: [
    ["eval", "document.querySelector('[aria-label=\"Zoom in\"]').click(); document.querySelector('[aria-label=\"Zoom in\"]').click(); true"], ["wait", 400],
    ["eval", "(() => { const z = document.querySelector('.zoom'), r = z.getBoundingClientRect(), cx = r.left + r.width / 2, cy = r.top + r.height / 2; const ev = (t, x, y) => z.dispatchEvent(new PointerEvent(t, { bubbles: true, pointerId: 7, button: 0, clientX: x, clientY: y })); ev('pointerdown', cx, cy); ev('pointermove', cx + 60, cy + 40); ev('pointermove', cx + 160, cy + 90); ev('pointerup', cx + 160, cy + 90); return true; })()"], ["wait", 400],
    ["log", "document.querySelector('.zoom-layer').style.transform + ' | ' + document.querySelector('.zoom-ctl .fit').innerText"]] },
  { id: "back-buttons", preset: "plan", steps: [
    ["eval", "window.__path = [location.hash]; true"],
    ...[1, 2, 3, 4, 5].flatMap(() => [["eval", "document.querySelector('.btn.back').click(); true"], ["wait", 400], ["eval", "window.__path.push(location.hash); true"]]),
    ["log", "window.__path.join(' > ')"],
    ["until", "window.__path.join() === '#/w/plan,#/w/solve,#/w/venue,#/w/notes,#/w/guests,' || window.__path.at(-1) === '#/' || window.__path.at(-1) === ''", 1000]] },
  { id: "solve-socket-cut", preset: "solve", wide: true, steps: [
    ["eval", "window.__ws = []; { const O = WebSocket; window.WebSocket = class extends O { constructor(...a) { super(...a); window.__ws.push(this); } }; } true"],
    ["click", "Seat the guests"], ["wait", 6000], ["log", "window.__ws.length + ' socket(s) open, closing them'"],
    ["eval", "window.__ws.forEach((w) => w.close()); true"],
    ["until", "location.hash.startsWith('#/w/plan')", 300000], ["wait", 2500], ["log", "document.querySelector('.hash')?.textContent"]] },
  { id: "solve-live-aws", preset: "solve", wide: true, steps: [["click", "Seat the guests"], ["wait", 20000],
    ["log", "document.querySelector('.solve-head')?.innerText.replace(/\\n/g, ' | ')"], ["wait", 10000],
    ["log", "document.querySelector('.solve-head')?.innerText.replace(/\\n/g, ' | ')"]] },
  { id: "solve-hash", preset: "solve", wide: true, steps: [["click", "Seat the guests"],
    ["until", "location.hash.startsWith('#/w/plan')", 300000], ["wait", 2500], ["log", "document.querySelector('.hash')?.textContent"]] },
  { id: "plan", preset: "plan" },
  // wedding-day changes: the panel, then (local or AWS) a heater failure re-seated with the fewest moves
  { id: "why-not", preset: "plan", hash: "#/w/plan?guest=g0001", steps: [["click", "Ask"],
    ["until", "document.querySelector('.whynot-answer')", 60000], ["log", "document.querySelector('.whynot-answer').innerText"]] },
  { id: "chairs-table", preset: "plan", hash: "#/w/plan?table=Z08", steps: [["until", "[...document.querySelectorAll('.person')].some((p) => p.innerText.includes('Yash Verma') && p.querySelector('.seat').innerText === '5')", 30000],
    ["log", "[...document.querySelectorAll('.person')].map((p) => p.querySelector('.who').innerText + ' ' + p.querySelector('.seat').innerText).join(', ')"]] },
  { id: "chairs-guest", preset: "plan", hash: "#/w/plan?guest=g0091", steps: [["until", "document.querySelector('.chair-why')", 30000],
    ["log", "document.querySelector('.seat-card').innerText.replace(/\\n/g, ' ') + ' | ' + document.querySelector('.chair-why').innerText.replace(/\\n/g, '; ')"]] },
  { id: "seat-cards", preset: "plan", steps: [["click", "Seat cards"], ["until", "document.querySelectorAll('.qr-card svg').length > 100", 30000],
    ["log", "document.querySelectorAll('.qr-card').length + ' cards'"]] },
  { id: "seat-page", preset: "plan", steps: [["click", "Seat cards"], ["until", "document.querySelector('.qr-code')", 30000],
    ["eval", "location.hash = new URL(document.querySelector('.qr-code').href).hash; true"], ["until", "document.querySelector('.seat-table')", 10000],
    ["log", "document.querySelector('.seat-name').innerText + ' -> ' + document.querySelector('.seat-table').innerText + ' ' + (document.querySelector('.seat-chair')?.innerText ?? '(no seat)')"]] },
  { id: "change-panel", preset: "plan", steps: [["click", "Something changed"], ["wait", 300]] },
  { id: "change-needs-solver", preset: "plan", steps: [["click", "Something changed"], ["click", "Re-seat with fewest moves"],
    ["until", "document.querySelector('.day-error, .day-summary')", 240000], ["log", "(document.querySelector('.day-error') || document.querySelector('.day-summary')).innerText"]] },
  { id: "change-family", preset: "plan", steps: [["click", "Something changed"],
    ["eval", "[...document.querySelectorAll('.day-kind input')][1].click(); true"], ["click", "Re-seat with fewest moves"],
    ["until", "document.querySelector('.day-error, .day-summary')", 240000], ["log", "(document.querySelector('.day-error') || document.querySelector('.day-summary')).innerText"],
    ["eval", "document.querySelector('.day-summary') ? ([...document.querySelectorAll('.day-panel .btn')].find((b) => b.innerText === 'Keep the new plan').click(), true) : true"], ["wait", 800],
    ["log", "JSON.parse(sessionStorage.getItem('shaadi.wedding')).instance.guests.filter((g) => g.id.startsWith('late')).length + ' late guests kept'"]] },
  { id: "plan-stale", preset: "stale" },
];

// --- Chrome ----------------------------------------------------------------------------------------------------------
function findChrome() {
  if (process.env.CHROME) return process.env.CHROME;
  const pw = join(homedir(), "Library/Caches/ms-playwright");
  if (existsSync(pw)) {
    for (const d of readdirSync(pw).filter((x) => x.startsWith("chromium_headless_shell")).sort().reverse()) {
      for (const sub of readdirSync(join(pw, d))) {
        const p = join(pw, d, sub, "chrome-headless-shell");
        if (existsSync(p)) return p;
      }
    }
  }
  for (const p of ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome", "/usr/bin/chromium"])
    if (existsSync(p)) return p;
  throw new Error("No Chrome found: set CHROME=/path/to/chrome");
}

async function launch() {
  const profile = join(tmpdir(), `lab-shots-${PORT}`);
  const proc = spawn(findChrome(), ["--headless", "--disable-gpu", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
                                    "--hide-scrollbars", "about:blank"], { stdio: "ignore" });
  for (let i = 0; i < 100; i++) {
    try {
      const tabs = await (await fetch(`http://127.0.0.1:${PORT}/json`)).json();
      const page = tabs.find((t) => t.type === "page");
      if (page) return { proc, profile, ws: page.webSocketDebuggerUrl };
    } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 100));
  }
  proc.kill();
  throw new Error("Chrome did not start");
}

function connect(url) {
  const ws = new WebSocket(url);
  let n = 0;
  const waiting = new Map();
  const problems = [];
  ws.onmessage = (m) => {
    const r = JSON.parse(m.data);
    if (r.id && waiting.has(r.id)) {
      const { ok, fail } = waiting.get(r.id);
      waiting.delete(r.id);
      return r.error ? fail(new Error(r.error.message)) : ok(r.result);
    }
    const p = r.params ?? {};
    if (r.method === "Runtime.exceptionThrown") problems.push(`exception: ${p.exceptionDetails?.exception?.description ?? p.exceptionDetails?.text}`.slice(0, 400));
    if (r.method === "Runtime.consoleAPICalled" && p.type === "error")
      problems.push(`console.error: ${p.args.map((a) => a.value ?? a.description ?? "").join(" ")}`.slice(0, 400));
  };
  const send = (method, params = {}) => new Promise((ok, fail) => {
    const id = ++n;
    waiting.set(id, { ok, fail });
    ws.send(JSON.stringify({ id, method, params }));
  });
  return new Promise((ok) => { ws.onopen = () => ok({ send, problems, close: () => ws.close() }); });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function evaluate(c, expression) {
  const r = await c.send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
  return r.result.value;
}

async function load(c, url, sel = "#root > *") {
  await c.send("Page.navigate", { url });
  for (let i = 0; i < 100; i++) {
    await sleep(100);
    if (await evaluate(c, `document.readyState === 'complete' && !!document.querySelector(${JSON.stringify(sel)})`).catch(() => false)) return;
  }
  throw new Error(`page did not render: ${url}`);
}

async function shoot(c, sc, vw) {
  const h = 900;
  await c.send("Emulation.setDeviceMetricsOverride", { width: vw, height: h, deviceScaleFactor: 1, mobile: vw < 500 });
  // the lab's settings (backend, faults, speed) live in localStorage, the wedding in sessionStorage
  await load(c, `${URL0}/`);
  const lab = { backend: BACKEND, speed: sc.speed ?? 16, tokens: {},
                faults: { streamDrop: false, slowImport: false, parserDown: false, noPlan: false, timeout: false, ...(sc.faults ?? {}) } };
  await evaluate(c, `localStorage.setItem("shaadi.lab", ${JSON.stringify(JSON.stringify(lab))}); sessionStorage.clear(); true`);
  if (sc.preset) {
    const hash = await evaluate(c, `(async () => {
      const m = await import("/src/lab/presets.ts");
      const d = await m.demoData();
      const p = m.PRESETS.find((x) => x.id === ${JSON.stringify(sc.preset)});
      sessionStorage.setItem("shaadi.wedding", JSON.stringify(p.make(d.instance, d.events)));
      return "#/w/" + p.step;
    })()`);
    await load(c, `${URL0}/${sc.hash ?? hash}`);
  } else {
    await load(c, `${URL0}/${sc.hash ?? ""}`);
  }
  await sleep(1200);
  for (const [kind, a, b] of sc.steps ?? []) {
    if (kind === "wait") await sleep(a);
    if (kind === "click" || kind === "click-prefix") {
      const match = kind === "click" ? `x.textContent.trim() === ${JSON.stringify(a)}` : `x.textContent.trim().startsWith(${JSON.stringify(a)})`;
      const ok = await evaluate(c, `(() => { const b = [...document.querySelectorAll("button")].find((x) => ${match} && !x.disabled); b?.click(); return !!b; })()`);
      if (!ok) throw new Error(`no enabled button "${a}"`);
    }
    if (kind === "eval") await evaluate(c, a);
    if (kind === "log") console.log(`       ${sc.id}: ${a} = ${JSON.stringify(await evaluate(c, a))}`);
    if (kind === "upload") {
      const { root } = await c.send("DOM.getDocument", { depth: -1, pierce: true });
      const { nodeId } = await c.send("DOM.querySelector", { nodeId: root.nodeId, selector: a });
      if (!nodeId) throw new Error(`no element ${a}`);
      await c.send("DOM.setFileInputFiles", { nodeId, files: [resolve(b)] });
    }
    if (kind === "until") {
      const end = Date.now() + b;
      while (!(await evaluate(c, `!!(${a})`).catch(() => false))) {
        if (Date.now() > end) throw new Error(`timed out waiting for ${a}`);
        await sleep(250);
      }
    }
  }
  await sleep(400);
  const shot = await c.send("Page.captureScreenshot", { format: "png" });
  const file = `${sc.id}-${vw}.png`;
  writeFileSync(join(OUT, file), Buffer.from(shot.data, "base64"));
  return file;
}

function checkBundle() {
  const dist = resolve("dist/assets");
  const js = readdirSync(dist).filter((f) => f.endsWith(".js")).map((f) => readFileSync(join(dist, f), "utf8")).join("\n");
  const leaks = ["Copy CSS", "Reset the wedding", "Wedding state", "lab-shots", "Mock (offline"].filter((t) => js.includes(t));
  if (leaks.length) throw new Error(`lab-only text in the production bundle: ${leaks.join(", ")}`);
  console.log("bundle: no lab-only text");
}

// --- main ------------------------------------------------------------------------------------------------------------
if (flag("check-bundle")) checkBundle();
try { await fetch(URL0); } catch { console.error(`No dev server at ${URL0}: start it with npm run dev -- --port 5179`); process.exit(2); }
rmSync(OUT, { recursive: true, force: true });
mkdirSync(OUT, { recursive: true });
const chrome = await launch();
const c = await connect(chrome.ws);
await c.send("Page.enable");
await c.send("DOM.enable");
await c.send("Runtime.enable");
const rows = [];
let failed = 0;
for (const sc of SCENARIOS.filter((s) => !ONLY || s.id.startsWith(ONLY))) {
  for (const vw of sc.wide ? [1440] : VIEWPORTS) {
    c.problems.length = 0;
    const t = Date.now();
    let file = null, error = null;
    try { file = await shoot(c, sc, vw); } catch (e) { error = e.message; }
    const problems = [...c.problems];
    if (error || problems.length) failed++;
    rows.push({ id: sc.id, vw, file, error, problems });
    console.log(`${error || problems.length ? "FAIL" : "ok  "} ${sc.id} @${vw} ${((Date.now() - t) / 1000).toFixed(1)} s${error ? `: ${error}` : ""}`);
    for (const p of problems) console.log(`       ${p}`);
  }
}

// the contact sheet: an HTML grid, then a full-page screenshot of it
const cell = (r) => `<figure class="${r.error || r.problems.length ? "bad" : ""}">${r.file ? `<img src="${r.file}">` : "<div class=none>no shot</div>"}
  <figcaption><b>${r.id}</b> ${r.vw}px${r.error ? ` <i>${r.error}</i>` : ""}${r.problems.map((p) => `<i>${p.replace(/</g, "&lt;")}</i>`).join("")}</figcaption></figure>`;
writeFileSync(join(OUT, "index.html"), `<!doctype html><meta charset=utf-8><title>lab shots</title><style>
body{margin:0;padding:16px;background:#0c1418;color:#dde;font:13px system-ui}main{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}
figure{margin:0;background:#15232b;border:1px solid #34505e;border-radius:6px;overflow:hidden}figure.bad{border-color:#ff8a76}
img{width:100%;display:block;max-height:420px;object-fit:cover;object-position:top}figcaption{padding:6px 8px}i{display:block;color:#ff8a76}
.none{height:120px;display:grid;place-items:center;color:#ff8a76}</style>
<h1>lab shots: ${rows.length} (${failed} failed), backend ${BACKEND}</h1><main>${rows.map(cell).join("")}</main>`);
await c.send("Emulation.setDeviceMetricsOverride", { width: 1600, height: 900, deviceScaleFactor: 1, mobile: false });
await load(c, `file://${join(OUT, "index.html")}`, "main");
await sleep(800);
const sheet = await c.send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true });
writeFileSync(join(OUT, "contact-sheet.png"), Buffer.from(sheet.data, "base64"));
c.close();
chrome.proc.kill();
rmSync(chrome.profile, { recursive: true, force: true });
console.log(`\n${rows.length - failed}/${rows.length} passed. Contact sheet: ${join(OUT, "contact-sheet.png")}`);
process.exit(failed ? 1 : 0);
