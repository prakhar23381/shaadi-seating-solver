// The plan hash, computed exactly as solver/shaadi/canonical.py plan_hash does: sha256 over the assignment as JSON
// with sorted keys and no spaces. The same seating always gives the same hash, on any machine.
export async function planHash(seats: Map<string, string>): Promise<string> {
  const keys = [...seats.keys()].sort();
  // built by hand so integer-like ids keep their sorted order (JS objects would reorder them)
  const json = `{${keys.map((k) => `${JSON.stringify(k)}:${JSON.stringify(seats.get(k))}`).join(",")}}`;
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(json));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
