import { useEffect, useState } from "react";

type Health = { ok: boolean; dynamodb: boolean; s3: boolean; request_id: string };

const API_URL = import.meta.env.VITE_API_URL as string | undefined;

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!API_URL) {
      setError("VITE_API_URL is not set");
      return;
    }
    fetch(`${API_URL}/health`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then(setHealth)
      .catch((e: Error) => setError(e.message));
  }, []);

  return (
    <main>
      <h1>Shaadi Seating Solver</h1>
      <p>Warm seats for the people who need them most. Coming together for Winter Hacks 2026.</p>
      <section aria-live="polite">
        <h2>Backend status</h2>
        {health && (
          <p>
            Connected: DynamoDB {health.dynamodb ? "ok" : "failed"}, S3 {health.s3 ? "ok" : "failed"}
            <br />
            <small>Lambda request {health.request_id}</small>
          </p>
        )}
        {error && <p>Not connected yet ({error}).</p>}
        {!health && !error && <p>Checking…</p>}
      </section>
    </main>
  );
}
