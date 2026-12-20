import { useState } from "react";
import { clearActivity, useActivity, type Entry } from "../lib/activity";

const time = (ms: number) => new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const LABEL = { pending: "Working", ok: "Done", info: "Note", error: "Failed" } as const;

function asText(entries: Entry[]): string {
  return entries.map((e) => [
    `${time(e.at)}  ${LABEL[e.level]}: ${e.title}${e.ms !== undefined ? ` (${e.ms} ms)` : ""}`,
    ...e.details.map((d) => `    ${d}`),
    ...(e.error ? [`    Error${e.error.status ? ` (HTTP ${e.error.status})` : ""}: ${e.error.message}`, `    What it means: ${e.error.meaning}`] : []),
    ...e.http.map((h) => `    ${h}`),
  ].join("\n")).join("\n\n");
}

/** A collapsible log, at the foot of every page, of what the app asked of the server and what came back. */
export default function ActivityLog() {
  const entries = useActivity();
  const [opened, setOpened] = useState(false);
  const [dismissed, setDismissed] = useState(0);         // the last error the planner closed the log on
  const [copied, setCopied] = useState(false);
  const errors = entries.filter((e) => e.level === "error").length;
  const lastError = [...entries].reverse().find((e) => e.level === "error")?.id ?? 0;
  // a new error opens the log, so it is never missed
  const open = opened || lastError > dismissed;
  const toggle = (now: boolean) => { setOpened(now); if (!now) setDismissed(lastError); };

  const copy = async () => {
    await navigator.clipboard.writeText(asText(entries)).catch(() => undefined);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  return (
    <details className="activity" open={open} onToggle={(e) => { const now = (e.target as HTMLDetailsElement).open; if (now !== open) toggle(now); }}>
      <summary>
        <span>Activity log</span>
        <span className="activity-count">{entries.length ? `${entries.length} ${entries.length === 1 ? "entry" : "entries"}` : "empty"}</span>
        {errors > 0 && <span className="activity-errors">{errors} failed</span>}
      </summary>
      <div className="activity-body">
        <div className="activity-tools">
          <p>Everything this page asked of the server, step by step, and what came back. Failed steps say what the error means.</p>
          <button className="btn small" onClick={copy} disabled={!entries.length}>{copied ? "Copied" : "Copy the log"}</button>
          <button className="btn small quiet" onClick={clearActivity} disabled={!entries.length}>Clear</button>
        </div>
        {entries.length === 0
          ? <p className="activity-empty">Nothing yet. Actions appear here as you use the page.</p>
          : (
            <ol className="activity-list">
              {[...entries].reverse().map((e) => (
                <li key={e.id} className={`activity-entry is-${e.level}`}>
                  <div className="activity-head">
                    <span className="activity-state">{LABEL[e.level]}</span>
                    <span className="activity-title">{e.title}</span>
                    <span className="activity-time">{time(e.at)}{e.ms !== undefined ? `, ${e.ms < 1000 ? `${e.ms} ms` : `${(e.ms / 1000).toFixed(1)} s`}` : ""}</span>
                  </div>
                  {e.error && (
                    <div className="activity-error">
                      <p><strong>Error{e.error.status ? ` (HTTP ${e.error.status})` : ""}:</strong> {e.error.message}</p>
                      <p><strong>What it means:</strong> {e.error.meaning}</p>
                    </div>
                  )}
                  {(e.details.length > 0 || e.http.length > 0) && (
                    <ul className="activity-details">
                      {e.details.map((d, i) => <li key={i}>{d}</li>)}
                      {e.http.map((h, i) => <li key={`h${i}`} className="activity-http">{h}</li>)}
                    </ul>
                  )}
                </li>
              ))}
            </ol>
          )}
      </div>
    </details>
  );
}
