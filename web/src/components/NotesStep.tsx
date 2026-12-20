// Step 2: the planner's notes about guests become rules, but only the ones the planner accepts.
// The reader proposes; deterministic checks flag or reject; hard rules need their own click; nothing is applied silently.
import { useMemo, useState, type ReactNode } from "react";
import { Badge, Badges, Card } from "./ui";
import { backend, type Action, type NoteResult, type Proposal } from "../lib/backend";
import type { Instance } from "../lib/types";
import { suggestNotes } from "../lib/notes";

const MAX_NOTE = 2000;
const BATCH = 10;                      // the API reads at most ten notes per call

interface Item { guest: string; note: string }

interface Props {
  instance: Instance;
  explain: (e: unknown) => string;
  onApplied: (instance: Instance) => void;
  onSkip: () => void;
}

const KIND: Record<string, string> = {
  apart: "Keep apart", together: "Seat together", flag: "Need", diet: "Food", age: "Age", language: "Language",
};
const READER: Record<string, { label: string; tip: string }> = {
  rules: { label: "Rule reader", tip: "Read by the built-in rule reader. It knows common Hindi and English phrasings; anything it couldn't read is listed under each note." },
  "claude-cli": { label: "Claude", tip: "Read by Claude Sonnet 5, then checked against the guest list by deterministic rules." },
  bedrock: { label: "Qwen3 on Bedrock", tip: "Read by Qwen3 235B on Amazon Bedrock, then checked against the guest list by deterministic rules." },
  mock: { label: "Mock reader", tip: "The lab's scripted reader: it only finds guests named in full." },
};

const key = (i: number, p: Proposal) => `${i}:${p.id}`;

export default function NotesStep({ instance, explain, onApplied, onSkip }: Props) {
  const attending = useMemo(() => instance.guests.filter((g) => g.rsvp !== "declined"), [instance]);
  const byId = useMemo(() => new Map(instance.guests.map((g) => [g.id, g])), [instance]);
  const sheetNotes = useMemo<Item[]>(() => attending.filter((g) => g.notes.trim()).map((g) => ({ guest: g.id, note: g.notes })), [attending]);
  const [mode, setMode] = useState<"list" | "own" | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [round, setRound] = useState(0);
  const [who, setWho] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<"read" | "apply" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [read, setRead] = useState<{ extractor: string; results: NoteResult[] } | null>(null);
  const [choice, setChoice] = useState<Record<string, boolean>>({});      // key -> accepted (true) / rejected (false)

  const whoGuest = attending.find((g) => g.name.toLowerCase() === who.trim().toLowerCase());
  const add = () => {
    if (!whoGuest || !text.trim()) return;
    setItems((xs) => [...xs, { guest: whoGuest.id, note: text.trim().slice(0, MAX_NOTE) }]);
    setText("");
    setWho("");
    setRead(null);
  };
  const remove = (i: number) => { setItems((xs) => xs.filter((_, k) => k !== i)); setRead(null); };

  // "Use notes for this list": the sheet's own notes, topped up with example notes when the sheet has few
  const useList = () => {
    const extra = sheetNotes.length >= 6 ? [] : suggestNotes(instance, {
      skip: new Set(sheetNotes.map((x) => x.guest)),
      count: Math.max(4, Math.min(12, Math.round(attending.length / 12))) - sheetNotes.length,
    });
    setItems([...sheetNotes, ...extra]);
    setRead(null);
    setMode("list");
  };
  const addExamples = () => {
    const next = round + 1;
    setRound(next);
    setItems((xs) => [...xs, ...suggestNotes(instance, { skip: new Set(xs.map((x) => x.guest)), count: 4, round: next })]);
    setRead(null);
  };
  const choose = (m: "own" | null) => { setItems([]); setRead(null); setChoice({}); setError(null); setMode(m); };

  const readNotes = async () => {
    setBusy("read");
    setError(null);
    try {
      const results: NoteResult[] = [];
      let extractor = "";
      for (let i = 0; i < items.length; i += BATCH) {
        const r = await backend().parseNotes(instance, items.slice(i, i + BATCH));
        extractor = r.extractor;
        results.push(...r.results);
      }
      setRead({ extractor, results });
      setChoice({});
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(null);
    }
  };

  const proposals = read?.results.flatMap((r, i) => r.proposals.map((p) => ({ i, p }))) ?? [];
  const accepted = proposals.filter(({ i, p }) => choice[key(i, p)]);
  const safe = proposals.filter(({ i, p }) => p.bulk_ok && choice[key(i, p)] === undefined);
  const set = (k: string, v: boolean | undefined) => setChoice((c) => {
    const n = { ...c };
    if (v === undefined) delete n[k]; else n[k] = v;
    return n;
  });

  const apply = async () => {
    if (!read) return;
    setBusy("apply");
    setError(null);
    try {
      const actions: Action[] = [];
      for (const [i, r] of read.results.entries()) {
        const ids = r.proposals.filter((p) => choice[key(i, p)]).map((p) => p.id);
        if (!ids.length) continue;
        try {
          actions.push(...(await backend().confirmNote(instance, r.guest, r.note, ids)).actions);
        } catch (e) {
          // say whose note and which rules, not just an id: the activity log has the full detail
          const who = instance.guests.find((g) => g.id === r.guest)?.name ?? r.guest;
          const rules = r.proposals.filter((p) => ids.includes(p.id)).map((p) => `"${p.text || p.kind}"`).join(", ");
          throw new Error(`Couldn't accept ${rules} from ${who}'s note "${r.note.length > 80 ? `${r.note.slice(0, 80)}…` : r.note}": ${explain(e)} Read the notes again and accept the rules again. The activity log at the bottom left has the details.`);
        }
      }
      const res = actions.length ? await backend().apply(instance, actions) : { instance, issues: [] };
      const errors = res.issues.filter((x) => x.severity === "error");
      if (errors.length) throw new Error(errors.map((x) => x.message).join(" "));
      // the notes were read: keep them on the guests so a later visit starts from the same text
      const notes = new Map(items.map((x) => [x.guest, x.note]));
      onApplied({ ...res.instance, venue: { ...res.instance.venue, backdrop: instance.venue.backdrop }, guests: res.instance.guests.map((g) => (notes.has(g.id) ? { ...g, notes: notes.get(g.id)! } : g)) });
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(null);
    }
  };

  const reader = read ? READER[read.extractor] ?? { label: read.extractor, tip: read.extractor } : null;

  return (
    <div className="step-page notes-step">
      <div className="step-intro">
        <div className="step-head">
          <h1>Notes about guests</h1>
          {reader && <Badge tip={reader.tip}>Read by {reader.label}</Badge>}
        </div>
        <p>Write notes the way you'd tell a cousin, like "Chachu ko Fufaji se door rakhna". Each note becomes suggested rules, and nothing is used until you accept it.</p>
      </div>

      {mode === null && (
        <>
          <div className="choices two">
            <Card className="choice">
              <b>Use notes for this list</b>
              <p>{sheetNotes.length >= 6
                ? `The ${sheetNotes.length} notes that came with the sheet.`
                : sheetNotes.length
                  ? `The ${sheetNotes.length} ${sheetNotes.length === 1 ? "note" : "notes"} from the sheet, plus example notes about guests on this list: feuds, friends, elders who feel the cold.`
                  : "Example notes about guests on this list, the kind a family sends: feuds, old friends, elders who feel the cold, food."}</p>
              <button className="btn primary" onClick={useList}>Use notes for this list</button>
            </Card>
            <Card className="choice">
              <b>Write your own</b>
              <p>Pick a guest and write a note in Hindi, English or both. Add as many as you like.</p>
              <button className="btn" onClick={() => choose("own")}>Write your own notes</button>
            </Card>
          </div>
          <div className="step-actions">
            <button className="btn quiet" onClick={onSkip}>Skip notes</button>
          </div>
        </>
      )}

      {mode !== null && items.length > 0 && (
        <ol className="note-list">
          {items.map((it, i) => {
            const r = read?.results[i];
            return (
              <li key={i}>
                <Card className="note-card">
                  <div className="note-top">
                    <b>{byId.get(it.guest)?.name ?? it.guest}</b>
                    <button className="link" onClick={() => remove(i)} aria-label={`Remove the note about ${byId.get(it.guest)?.name}`}>Remove</button>
                  </div>
                  <p className="note-text">{r ? marked(r) : it.note}</p>
                  {r && <NoteFindings r={r} i={i} choice={choice} set={set} />}
                </Card>
              </li>
            );
          })}
        </ol>
      )}

      {mode !== null && <Card className="note-add">
        <label className="ed-field"><span>About</span>
          <input list="note-guests" value={who} onChange={(e) => setWho(e.target.value)} placeholder="Guest name" />
          <datalist id="note-guests">{attending.map((g) => <option key={g.id} value={g.name} />)}</datalist>
        </label>
        <label className="ed-field grow"><span>Note</span>
          <textarea rows={1} maxLength={MAX_NOTE} value={text} onChange={(e) => setText(e.target.value)}
                    placeholder="Chachu ko Fufaji se door rakhna" />
        </label>
        <button className="btn" disabled={!whoGuest || !text.trim()} onClick={add}
                title={who && !whoGuest ? "Pick a guest from the list" : undefined}>Add note</button>
      </Card>}

      {error && <p className="flow-error" role="alert">{error}</p>}

      {mode !== null && <div className="step-actions">
        <button className="btn quiet back" onClick={() => choose(null)}>Back to the choices</button>
        <span className="spacer" />
        {!read && <button className="btn" onClick={addExamples}>Add example notes</button>}
        {read && safe.length > 0 && (
          <button className="btn" onClick={() => setChoice((c) => ({ ...c, ...Object.fromEntries(safe.map(({ i, p }) => [key(i, p), true])) }))}
                  title="Accepts every soft rule and fact the checks found nothing wrong with. Hard rules and flagged ones still need their own click.">
            Accept the {safe.length} safe {safe.length === 1 ? "rule" : "rules"}
          </button>
        )}
        {!read
          ? <button className="btn primary" disabled={!items.length || busy !== null} onClick={readNotes}>
              {busy === "read" ? "Reading…" : `Read ${items.length === 1 ? "the note" : `${items.length} notes`}`}
            </button>
          : <button className={`btn${accepted.length ? " primary" : ""}`} disabled={busy !== null} onClick={apply}>
              {busy === "apply" ? "Saving…" : accepted.length ? `Use ${accepted.length} ${accepted.length === 1 ? "rule" : "rules"} and continue` : "Continue without rules"}
            </button>}
      </div>}
    </div>
  );
}

/** The reader's rule text without its bracketed details: "Prefer A (groom, office, 28) and B at different tables (-3)" reads "Try to seat A and B at different tables". */
const plain = (t: string) => t.replace(/\s*\([^()]*\)/g, "").replace(/^Prefer /, "Try to seat ").trim();

/** The note with each proposal's quote underlined and the parts nobody read struck through lightly. */
function marked(r: NoteResult): ReactNode {
  const spans = [
    ...r.proposals.filter((p) => p.span).map((p) => ({ s: p.span![0], e: p.span![1], cls: p.status === "rejected" ? "q-rejected" : "q-used" })),
    ...r.uncovered.filter((u) => Array.isArray(u.span)).map((u) => ({ s: u.span![0], e: u.span![1], cls: "q-unread" })),
  ].sort((a, b) => a.s - b.s);
  const out: ReactNode[] = [];
  let at = 0;
  for (const [k, x] of spans.entries()) {
    if (x.s < at) continue;
    if (x.s > at) out.push(r.note.slice(at, x.s));
    out.push(<mark key={k} className={x.cls}>{r.note.slice(x.s, x.e)}</mark>);
    at = x.e;
  }
  out.push(r.note.slice(at));
  return out;
}

function NoteFindings({ r, i, choice, set }: {
  r: NoteResult; i: number;
  choice: Record<string, boolean>; set: (k: string, v: boolean | undefined) => void;
}) {
  return (
    <div className="findings">
      {r.proposals.length === 0 && <p className="muted">No rules found in this note. Try rewording it.</p>}
      {r.proposals.map((p) => {
        const k = key(i, p);
        const c = choice[k];
        const rejected = p.status === "rejected" || !p.action;
        const flags = p.reasons.filter((x) => x.level === "flag" || x.level === "reject");
        return (
          <div key={p.id} className={`proposal ${c === true ? "yes" : c === false ? "no" : ""} ${rejected ? "rejected" : ""}`}>
            <Badges>
              <Badge tone={p.kind === "apart" ? "unmet" : p.kind === "together" ? "met" : "neutral"}>{KIND[p.kind] ?? p.kind}</Badge>
              {p.hard && <Badge tone="strong" tip="A hard rule: the solver will never break it. It needs its own click.">Hard rule</Badge>}
              {flags.map((x, n) => (
                <Badge key={`${x.code}-${n}`} tone="unmet" tip={x.text}>{x.level === "reject" ? "Can't use: " : "Check: "}{x.code.toLowerCase().replace(/_/g, " ")}</Badge>
              ))}
              {p.agreed_by.length > 0 && <Badge tone="met" tip={`Also found by ${p.agreed_by.join(", ")}`}>Both readers agree</Badge>}
            </Badges>
            <p>{plain(p.text) || p.quote}</p>
            {!rejected && (
              <div className="yesno" role="group" aria-label="Accept this rule?">
                <button className="btn sm yes" aria-pressed={c === true} onClick={() => set(k, c === true ? undefined : true)}>Accept</button>
                <button className="btn sm no" aria-pressed={c === false} onClick={() => set(k, c === false ? undefined : false)}>Reject</button>
              </div>
            )}
          </div>
        );
      })}
      {r.uncovered.length > 0 && (
        <p className="unread">Didn't understand: {r.uncovered.map((u) => `"${String(u.text ?? "")}"`).join(", ")}</p>
      )}
      {r.questions.length > 0 && (
        <Badges>
          {(r.questions as { code?: string; message?: string }[]).map((q, k) => (
            <Badge key={k} tone="unmet" tip={q.message}>{(q.code ?? "question").toLowerCase().replace(/_/g, " ")}</Badge>
          ))}
        </Badges>
      )}
    </div>
  );
}
