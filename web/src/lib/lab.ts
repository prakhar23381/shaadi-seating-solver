// Settings the lab (#/lab, development only) shares with the app it previews. Kept in localStorage, so the preview
// iframe and the lab read the same values; the production build never reads them (see backend()).
import type { BackendId } from "./backend";

export interface Faults {
  streamDrop: boolean;   // live events stop after 30; the rest arrive at the end, as after a fallback to polling
  slowImport: boolean;   // the sheet import takes 5 s longer
  parserDown: boolean;   // the note reader fails
  noPlan: boolean;       // the solver finds no plan
  timeout: boolean;      // the solve fails part-way through
}

export interface LabConfig {
  backend: BackendId;
  speed: number;         // mock replay speed: 1 = recorded pace, 0 = instant
  faults: Faults;
  tokens: Record<string, string>;   // CSS variable overrides, e.g. {"--w3": "#ffd27a"}
}

const KEY = "shaadi.lab";
export const NO_FAULTS: Faults = { streamDrop: false, slowImport: false, parserDown: false, noPlan: false, timeout: false };
const DEFAULT: LabConfig = { backend: "local", speed: 4, faults: NO_FAULTS, tokens: {} };

export function labConfig(): LabConfig {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "{}") as Partial<LabConfig>;
    return { ...DEFAULT, ...raw, faults: { ...NO_FAULTS, ...raw.faults }, tokens: { ...raw.tokens } };
  } catch {
    return DEFAULT;
  }
}

export function saveLab(c: LabConfig): void {
  localStorage.setItem(KEY, JSON.stringify(c));
}

/** Applies the token overrides to a document (the app at start-up, or the preview iframe live). */
export function applyTokens(tokens: Record<string, string>, doc: Document = document): void {
  const root = doc.documentElement;
  for (let i = root.style.length - 1; i >= 0; i--) {
    const p = root.style[i];
    if (p.startsWith("--")) root.style.removeProperty(p);
  }
  for (const [k, v] of Object.entries(tokens)) root.style.setProperty(k, v);
}

export interface Token { name: string; value: string; group: string; note: string }

/** The design tokens as written in index.css's :root rule, in order, with their comments. */
export function readTokens(doc: Document = document): Token[] {
  const out: Token[] = [];
  for (const sheet of Array.from(doc.styleSheets)) {
    let rules: CSSRuleList;
    try { rules = sheet.cssRules; } catch { continue; }
    for (const r of Array.from(rules)) {
      if (!(r instanceof CSSStyleRule) || r.selectorText !== ":root") continue;
      for (let i = 0; i < r.style.length; i++) {
        const name = r.style[i];
        if (!name.startsWith("--")) continue;
        out.push({ name, value: r.style.getPropertyValue(name).trim(), group: groupOf(name), note: "" });
      }
    }
  }
  return out;
}

function groupOf(n: string): string {
  if (/^--(w\d|heat)/.test(n)) return "Warmth";
  if (/^--(met|unmet|bride|groom|chair|select)/.test(n)) return "Meaning";
  if (/^--(ink)/.test(n)) return "Text";
  if (/^--(fs|lh|font)/.test(n)) return "Type";
  if (/^--(radius|space)/.test(n)) return "Shape";
  if (/(ms|ease)$/.test(n) || n === "--ease") return "Motion";
  return "Surfaces";
}

export const isColour = (v: string) => /^#[0-9a-f]{3,8}$/i.test(v);
