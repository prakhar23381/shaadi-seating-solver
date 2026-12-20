# Shaadi Seating Solver — Build Plan (Winter Hacks, solo)

Deadline: **Sun 20 Dec 2026, midnight IST**. Internal deadline: **submit by 11 PM Sun**.
Stack: Python 3.12 + OR-Tools CP-SAT · AWS CDK · React (Vite, TS) · Lambda, Step Functions, API Gateway (HTTP + WebSocket), DynamoDB, EventBridge (bus + Pipes), SQS, S3, Cognito, Amplify (amplifygen3), CloudWatch/X-Ray, AWS Budgets. No LLM in the decision path (optional Bedrock assist only).

---

## 1. Product in one paragraph

A wedding planner uploads the guest list and places tables, sofa zones and heaters on the venue map. The solver seats 400+ guests at once, respecting every hard rule (capacity, family feuds, wheelchair access, couples together) and sharing out the scarce **warm seats** by *need* (age, health, infants), not by who shouts loudest. When late RSVPs arrive or a heater fails, it **re-seats with the fewest possible moves**, explains *why* every guest sits where they do, tells you *exactly which rules conflict* when no plan is possible, and reads plain Hinglish notes ("Chachu ko Fufaji se door rakhna") with a deterministic parser. Every decision is reproducible: the same inputs always give the same plan. Guests scan their personal QR at the gate to find their seat.

**Who it's for, this season:** December pheras run past midnight in open mandaps, and elders sit for hours in the cold. Sit-down receptions, destination and hotel weddings, and VIP/elder zones at buffet weddings all need someone to decide who gets the warm spots. The model treats a "table" as any seating zone (round table, sofa cluster near a heater, mandap row), so it fits buffet weddings too.

**What sets it apart:** the scarce-warmth fairness, minimal-disruption re-solve, conflict diagnosis, "why here?" explanations, and provable determinism. Most teams will build a drag-and-drop UI with a greedy algorithm.

---

## 2. Domain model

**Guest:** id, name, side (bride/groom/both), household_id, age, flags {wheelchair, walker, health_sensitive, infant, pregnant, vip}, diet {veg, jain, non-veg}, languages, rsvp {confirmed, maybe(p), declined, pending}, plus_one_of, pinned_zone (manual override), qr_token (random, stored hashed).

**Zone (table):** id, kind {round_table, sofa_cluster, mandap_row, …}, capacity, x/y position, indoor, accessible (ramp + space), stage_distance, washroom_distance, noise (near DJ), status {active, unavailable}. **Warmth is computed, not typed** (below).

**Heater:** id, x/y, power, status {on, failed}. **Wind:** direction + strength for the evening.

**Warmth (deterministic physics):** for each zone, `warmth = 3 if indoor else clamp(Σ_heaters power · falloff(distance) − wind_exposure, 0, 3)`, computed in integer arithmetic (distances in decimetres, falloff from a lookup table) so it's identical on every machine. A heater failing = set it to `failed`; nearby zones lose warmth automatically, and the re-solve follows.

**Relation (edge):** guest_a, guest_b, kind, weight. Kinds:
- `must_together`: hard, only for people who truly can't be separated: couple, caregiver + wheelchair user, parent + infant.
- `keep_apart`: hard (feuds).
- `prefer_together` / `prefer_apart`: soft, weight −5…+5, may be asymmetric.
- **Household is a strong soft preference** (high weight on every pair in the household), not a hard rule. This keeps warm seats fair: Nani doesn't lose her heater because her family is big.

**Capacity in half-seats** (keeps everything integer): adult or child = 2, wheelchair user = 3, infant on lap = 0 (configurable). A zone of 10 chairs = 20 half-seats.

**Plan version:** immutable snapshot {assignment, objective vector, solver stats, run manifest, parent_version, trigger, status {proposed, accepted, superseded}}. Automatic re-solves produce *proposed* plans; the planner accepts with one click (or turns on auto-accept on the wedding day; every accepted plan is in the event log, so replay is still exact). Supports diffs and rollback.

### Preprocessing (keeps the model small)
1. Merge `must_together` edges into **cores** (union-find). A core is usually 1–4 people.
2. Detect contradictions *before* solving: keep_apart inside a core; a core bigger than every zone; a core with a wheelchair user but no accessible zone big enough; a pin that breaks a hard rule. Report them; don't solve.
3. Compute each core's **need tier** for warmth from its members: tier 1 (80+, health_sensitive, infant, pregnant), tier 2 (65–79, walker), tier 3 (everyone else). Thresholds are configurable.
4. Compute zone warmth from heaters and wind.

### 2.1 Inputs (structured + natural language; the decision stays deterministic)

**Principle: no model in the decision path.** The seating plan is a pure function of the confirmed inputs. The same confirmed inputs always give the same plan, byte for byte (§3.1). A language model may *propose* rules from free text; deterministic checks test each proposal against the note, and only rules a planner confirms reach the solver.

Indian wedding data rarely arrives as a clean spreadsheet: a half-filled Excel sheet, notes like "Nani ke ghutne kharab hain, heater ke paas", RSVP messages like "Hum 5 log aayenge, Dadi bhi". The app accepts these, but the solver only ever sees validated, confirmed rules.

| Channel | Example | Becomes |
|---|---|---|
| 1. Guest sheet (CSV/XLSX, template) | name, side, household, age, phone, RSVP, flag columns, **notes** column | guest rows; notes go through the parser |
| 2. Tags in notes (exact syntax) | `#wheelchair #age:84 @with:Rohan @apart:"Chachi (Groom side)"` | rules, no interpretation needed |
| 3. Per-guest notes (free text, Hinglish OK) | "84 saal, wheelchair, beta Rohan saath baithega. Chachi se baat nahi hoti." | proposed: flags {wheelchair, age 84}, together(Nani, Rohan), apart(Nani, Chachi), each confirmed by the planner |
| 4. Rule builder (UI form) | [Guest/group] [keep apart from / seat with / near / away from] [Guest/group/zone] | rules directly |
| 5. Pasted RSVP lines | "Sharma family – 4 log aayenge" / "Mama ji nahi aa payenge" | RSVP updates (parser) |
| 6. Venue | pick a template; place zones, heaters, stage, DJ, ramp on the canvas; set wind | zones, heaters, computed warmth |

**Fixed action list** (the only things any input can produce): `add_guests`, `update_guest(flags)`, `set_rsvp`, `must_together`, `keep_apart`, `prefer_together/apart(weight)`, `group_together(selector)`, `pin(guest, zone)`, `set_zone(status|accessible)`, `set_heater(status)`. Selectors cover groups: `{side, household, tag, age_min, …}`.

**Note parser** (channel 3; `shaadi/nl/`): *a model proposes, checks reject or flag, the planner confirms.*
1. **Tags first:** exact tags go through the tag parser; only the remaining text is sent to a model.
2. **Propose:** Claude on Bedrock (Converse API, one tool whose schema is the proposal list). Each proposal quotes the exact words it came from and writes the other guest's name as the note wrote it. The model sees a privacy-minimal roster (id, name, side, household; filtered for big weddings), never flags, phones or other notes. Default: Claude Sonnet 5 through an India-only (`in.`) inference profile, chosen over Claude Haiku 5.5 on the eval (90% vs 79% of labelled rules found; much stronger on negation and relationship words). An optional second, independent extraction (another model) can be turned on; on the eval it added review work without catching more.
3. **Deterministic checks** (`checks.py`), never a confidence score:
   - **rejected** when provably wrong: malformed, quote not in the note, unknown or declined guest, self-pair, the name isn't in the quote or doesn't match the chosen guest, an age that isn't the number in the quote;
   - **flagged** with a reason when suspicious: together/apart cue words disagree with the proposal, a hard rule without a "never/must/kabhi nahi", a relationship word (nani, chachi: the guest list has no relationships, so always flagged, with an age plausibility check), an ambiguous or partial name (plus a question with the candidates), a flag or diet without a cue word, the second extraction (when on) missed it or read it differently, instruction-like text in the note, a fact assigned to the note's owner while the quote talks about a relative or everyone;
   - **no issues found** otherwise, which means "no check fired", not "correct".
4. **Omissions are visible:** clauses no proposal used, unused facts (a number, "wheelchair") and guests named in the note that no rule involves are listed next to the note.
5. **Confirm:** the planner sees deterministic wording ("Never seat A and B at the same table") next to the highlighted quote. Hard rules always need their own click; only unflagged soft rules and facts can be bulk-accepted.
6. **Replay:** model answers are cached by hash(note, owner, roster, model, prompt version), stored with the event, so a parse can be reproduced; tests replay recorded answers ("cassettes") and never call a model.
7. **Fallback:** if Bedrock is unavailable, a deterministic rule-based extractor (`baseline.py`) proposes instead, and the same checks apply.
8. **Provenance:** each confirmed rule stores source text, span, prompt version and model, and who confirmed it.

**Measuring it** (`python -m shaadi.nl.eval`, report in `docs/nl-eval.md`):
- **Labelled set:** about 140 hand-written notes against a fixed roster with deliberate name collisions (English, Hinglish, Devanagari, kinship, negation traps, ambiguity, typos, facts, no-rule notes, prompt injection).
- **Mutation harness:** known-correct proposals are broken one way at a time (flip together/apart, swap the guest, invent a quote, change strength or value, drop a rule); the report gives the share each check catches, plus the false-flag rate on correct proposals.
- **Extractors:** recall, precision of what the planner is shown, and the share of each extractor's real mistakes the checks caught, for the rule-based extractor, each model alone, and the model pair.

---

## 3. Optimisation core (CP-SAT) — the part to overengineer

Variables: `x[c,z] ∈ {0,1}` for core c in zone z (≈ 250 cores × 40 zones ≈ 10k booleans).

**Hard constraints:**
- Each core is seated in exactly one zone.
- Half-seats used ≤ half-seat capacity on every active zone.
- keep_apart: `x[c,z] + x[d,z] ≤ 1` for all z.
- Cores with a wheelchair user only in accessible zones.
- Pins: `x[c,pinned] = 1`.
- Critical-need guests (tier 1, configurable) get warmth ≥ 2. If that can't be met, it becomes the first item in the conflict report instead of failing silently.

**Social terms, one variable per relationship** (not per relationship *and* zone):
- Positive weight edge e = (c, d): `y_e ∈ {0,1}` with `y_e + x[c,z] − x[d,z] ≤ 1` for every z. Since c sits in exactly one zone, `y_e = 1` only if d is there too. Reward `w_e · y_e`.
- Negative weight edge: `n_e ≥ x[c,z] + x[d,z] − 1` for every z; penalise `|w_e| · n_e`.
- Households contribute high-weight positive edges.

**Objective, solved lexicographically.** Each stage is solved, its value locked as a constraint (± configured tolerance), then the next stage runs.

*Initial solve:*
1. **Warmth fairness for guests who need it (leximin over need tiers):** maximise warm tier-1 people, then tier-2. Ties broken by `hash(seed, guest_id)`, so nobody is favoured by list order.
2. **Social:** Σ rewards − Σ penalties (includes households).
3. **No one alone among strangers:** counted per *person*, not per core. A guest is lonely when nobody in their zone is tied to them (must_together, a positive prefer, or the same household). Infants are excluded. Penalise the count.
4. **Warmth for everyone else (tier 3).** Changed Dec 20 (Phase 5d): it used to rank before social, so a warm seat for a young guest outranked keeping friends together.
5. **Comfort:** VIPs near the stage; elders away from the DJ, dance floor and bar, and near washrooms; Jain/veg guests near the matching counter. Distances score one point per started 5 m past a free distance, so nearer is always better. (Shared language: not built, see 5d.)
6. **Tidiness:** penalise each *occupied* zone that is below a minimum fill. Unused zones cost 0. Symmetry breaking across identical zones.
7. **Spare tables at the back:** each table in use costs 1 + its distance to the stage in 5 m steps, so the empty tables are the furthest ones.

*Re-solve (late RSVPs, cancellations, heater failure):*
1. Hard rules.
2. **Warmth for everyone who needs it, tier 1 then tier 2** (so a heater failure always re-warms them first). Changed Dec 20: tier 2 used to come after fewest moves, so an over-65 could be left cold to save one move.
3. **Fewest moves:** the number of guests seated in the anchor plan who change zone (each guest counts 1; new guests are free). The anchor is hinted to CP-SAT block by block.
4. Social, loneliness, tier-3 warmth, comfort, tidiness, spare tables.
- The same deterministic LNS as a fresh solve runs after each stage, with the re-solve's own stage order, so "moves" is never traded away for a lower-priority gain.
- The seed portfolio ranks re-solve candidates by (tier-1 warmth, fewest moves, the rest), so the greedy fallback, which ignores the anchor, can't win by reshuffling everyone.
- Output: a proposed plan version with a diff ("1 guest moved, 10 newly seated, 0 of the most vulnerable lost warmth."). Only the newest proposal can be accepted; a result anchored on anything but the current accepted plan is refused as stale; rollback creates a new accepted version (`shaadi/plans.py`).
- Measured (400 guests): no change → 0 moved, same plan hash, 2 s; 10 late RSVPs → 1 moved, 9 s; worst heater failure (7 tier-1 guests went cold) → all 30 tier-1 guests warm again, 22 moved, 14 s.
- Tested against brute force: on random tiny weddings with one change, (tier-1 warmth, moves) equals the exact optimum.

**When there is no feasible plan** (as built in Phase 3, `shaadi/diagnose.py`):
1. Contradictions visible without search are reported by preprocessing (pin to a closed zone, a block bigger than every zone, more guests than seats, ...).
2. Otherwise a relaxation model gives every relaxable rule an enforcement literal: each keep-apart pair of blocks, each pin, each tier-1 warm seat, each accessibility need, each zone's capacity (relaxed = unlimited extra seats there), and one "no extra tables" rule (relaxed = up to 3 virtual warm, accessible tables, used in order).
3. With every literal assumed, CP-SAT returns a sufficient set of assumptions for infeasibility.
4. **Deletion pass:** drop each rule of that set in turn and re-check (single worker, fixed seed, deterministic budget). A rule that's still in conflict without it is dropped, and the set is shrunk again with the solver's own core. A rule shown to be needed stays needed in every smaller set, so each is checked once. The result is a **minimal** conflict set.
5. **Repairs:** for each rule in the set, with every *other* rule of the wedding enforced, find the smallest repair (fewest seats to add at that zone, fewest tables) and whether that change alone fixes the whole plan.
6. Plain English: "No seating plan can satisfy these 4 rules together: Bua and Mausi must sit apart. ... Any one of these fixes works: Add 1 table. / Drop the keep-apart rule between Bua and Mausi."
- Tested against brute force on 600 random tiny weddings: diagnosis says "feasible" exactly when a plan exists, every conflict set is minimal, and every "fixes everything" repair, applied to the instance, really yields a valid plan.

**Explanations ("Why is Nani at Z7?"):** a per-guest breakdown in decision order (hard rules, warmth with the reason for the guest's tier, company with each tie's weight and provenance, itemised comfort). A counterfactual ("why not Z3?") first checks hard reasons (not accessible, not warm for a tier-1 guest, pinned, too small). If none apply, it forces the block into Z3, re-solves just the two tables involved lexicographically (everything else fixed), and reports the first objective term in priority order that gets worse: "Putting Nani at Z3 would mean 1 fewer tier-1 guest in a warm seat (Dadaji (91) would sit somewhere cooler)."

**Deterministic Large Neighbourhood Search (as built in Phase 2).** After each global stage hits its deterministic budget, a custom LNS keeps improving it. CP-SAT's own multi-worker LNS stalled on some 400-guest weddings and is not deterministic across machines.
- Each step frees k zones (default 4) and builds a *sub-model* over only the cores in those zones. Every other core stays fixed, so a step costs milliseconds, not seconds.
- Neighbourhoods are seeded: even steps pick friendship-linked zones, odd steps pick random ones. After 8 failures in a row k grows to 2×; after 60 the stage stops.
- A step is accepted only if the sub-model keeps every earlier stage's value and raises the current one by ≥ 1. Its exact value comes from re-optimising social and rest terms with x fixed.
- Budgets are step counts, never seconds, so the same input and seed give the same plan on any machine. Wall-clock time is only a safety stop.
- When a global stage finds no solution after the lock (1,000 guests), LNS continues from the previous stage's plan.

**Seed portfolio, so there is always an answer and parallelism stays deterministic:**
- A Step Functions **Map** state runs N (default 6) CP-SAT solvers in parallel Lambdas, each single-worker, with fixed seeds 1…N and the same deterministic budget.
- A greedy baseline (need-sorted, first fit) runs alongside as the fallback.
- Every result is scored by the **independent verifier** (§6.1). The best *verified* objective vector wins; ties → lowest seed; greedy last.
- Simulated annealing is an optional Phase 6 extra (a visual "race"), not part of the core.

**Seats within each zone (second, small exact solve; Phase 6):** after zones are fixed, assign actual seats per zone: wheelchair at the aisle seat, elders' backs to the wind, couples side by side, infants away from speakers. Each zone solves in milliseconds; place cards become exact.

**Live progress:** a CP-SAT solution callback emits each improving solution as a diff event (§5.1). Events go into an in-memory queue; a background thread posts them over WebSocket, so the solver never waits on the network.

### 3.1 Determinism (same confirmed inputs ⇒ same plan, byte for byte)

| Source of randomness | How it's removed |
|---|---|
| Input order, IDs, floating point | Instance is canonicalised (sorted by stable IDs, normalised strings) and hashed (`instance_hash`). All weights, half-seats and warmth values are integers. |
| CP-SAT parallel search | Each solver is single-worker with a fixed `random_seed`; parallelism comes from the seed portfolio (separate Lambdas), not from threads inside one solve. |
| Wall-clock time limits | Decisions use only **deterministic budgets** (CP-SAT `max_deterministic_time`; fixed iteration counts elsewhere). A wall-clock limit exists only as a safety stop; if it triggers, the run is marked "not reproducible" and the greedy plan is used. |
| Ties | Broken by `hash(seed, guest_id)`, never by list order or arrival time. |
| Portfolio | Winner = best verified objective vector; ties → lowest seed; greedy last. Finish order doesn't matter. |
| Re-solve history | Re-solves are anchored on the **last accepted plan**. Events are sequence-numbered; state = fold over the ordered event log. How RSVP bursts were batched never changes an accepted plan. |
| Library and machine | OR-Tools version pinned; the same container image runs locally and on Lambda (fixed architecture). |
| Text | Models only propose rules from notes, and only confirmed rules reach the solver (§2.1); answers are cached for replay. Explanations and decision-log messages come from templates. |
| Telemetry | Event timestamps and durations are recorded but **excluded** from the plan hash. |

Every plan stores a **run manifest**: `{instance_hash, solver params, seeds, budgets, OR-Tools version, parser version, plan_hash}`. A "Reproduce" button (and CLI) re-runs from the manifest and checks the plan hash matches, which gives judges a one-click audit.

---

## 4. AWS architecture

```
React (Amplify)         ─┬─ Cognito (planner accounts) ─┐
                         └─ "Try the demo" sandbox token ┴─> API Gateway HTTP (throttled) ──> API Lambdas (CRUD, import, parse, export)
        ▲                                                                                         │
        │ WebSocket: decision events, AWS step events, plan ready                                 ▼
        └──── API Gateway WS <── poster thread ── Solver Lambdas              DynamoDB (single table, TTL on sandboxes)
                                                  (container image, OR-Tools)          │ Streams
                                                          ▲                            ▼
     Step Functions:  Load (S3 key) → Validate → Preprocess → Precheck ─┬─ infeasible → Diagnose (deletion pass)
                                                                        └─ Parallel[ Map(seed 1..N CP-SAT) | Greedy ]
                                                                           → Verify → Pick best → Persist (proposed) → Notify
                                                          ▲
                      EventBridge Pipes (DDB Stream → filter "rsvp/heater/zone changed") → EventBridge bus
                                                          → SQS debounce queue (30 s window) → start execution
S3: imports, exports (PDF chart, place cards, caterer lists), instances + plans + manifests (state passed between steps by S3 key), decision logs (JSONL)
Bedrock (optional, off by default): suggestion for a span the parser couldn't read; never in the solve path
CloudWatch dashboard + X-Ray: solve time, objective vector, optimality gap, guests moved, % tier-1 warm · AWS Budgets alarm
```

- **Infrastructure as code:** everything in AWS CDK, one `cdk deploy`. The frontend is on the newer Amplify (`aws amplifygen3`), connected to the GitHub repo and configured by console build settings (root `web`, `npm ci`, `npm run build`, output `dist`, `VITE_API_URL`), not by a file in the repo.
- **Region:** ap-south-1 (Mumbai).
- **State between steps by S3 key, not by value:** Step Functions limits each step's data to 256 KB; a 400-guest instance with relations is near that. Steps pass `{instance_key, manifest_key}`.
- **Concurrency:** every write to a plan uses optimistic locking (DynamoDB conditional write on `version`). Events are idempotent (event id dedupe), so repeated or out-of-order events don't corrupt state.
- **Determinism in the pipeline:** the canonical instance and manifest travel with the execution; Pick-best uses the fixed tie order; automatic re-solves produce *proposed* plans anchored on the last accepted plan (§3.1).
- **Cold starts:** the OR-Tools container takes a few seconds to start. A warm-up call runs when the solve page opens, and the UI shows "warming up" instead of a frozen screen.
- **Public demo safety:** API Gateway throttling per route, a 1,500-guest cap, sandbox expiry after 24 h (DynamoDB TTL + S3 lifecycle), and an AWS Budgets alarm.
- **Privacy:**
  - QR codes carry a random per-guest token (stored hashed). The guest page shows that guest's name, zone and map only: never flags, notes, reasons or other guests.
  - Health information and notes are visible only to the event's planner.
  - Data encrypted at rest (DynamoDB and S3 defaults); "Delete event" removes everything.

---

## 5. Frontend

1. **Landing:** "Try the demo wedding" (one click, own sandbox copy, no sign-up) or sign in to plan your own.
2. **Event setup:** upload a guest CSV/XLSX (template provided); venue canvas to place zones, heaters, stage, DJ, ramp, and set wind. Warmth shading updates live as heaters move.
3. **Review cards:** proposed rules in deterministic wording next to the highlighted quote, "rejected / flagged: reason / no issues found" labels, unused text listed, "Which Sunita?" questions, rule builder form.
4. **Floor plan:** SVG canvas with warmth tint and accessibility icons. Hover a guest for "why here?". Drag to pin, which becomes a hard rule and triggers a re-solve.
5. **Live decision view** (§5.1).
6. **Changes feed:** late RSVP / heater failed → proposed plan with diff (who moved, why) → Accept / Reject; rollback.
7. **Conflicts view:** minimal conflict set + suggested fixes, each fix one click.
8. **Reproduce:** shows the manifest and re-runs it; green tick when the hash matches.
9. **Guest page (public, mobile, from personal QR):** your zone on the map, Hindi + English.
10. **Exports:** printable chart, place cards PDF, per-zone lists for caterers (diet counts per zone).

### 5.1 Live decision view (the centrepiece screen)

Shows *what the solver decides, and why, while it is solving*, using the actual guest data.

**Panes:**
- **Floor plan (live):** guests move between zones as the solver finds better plans. Each move animates; the moved guest flashes with a short reason tag ("+warmth: tier 1", "joined cousins", "away from feud").
- **Decision log (scrolling timeline):** one line per decision, in plain language, filterable by guest, zone or rule:
  - `PRE` Nani + Rohan (caregiver) formed one core, because of a must-together rule.
  - `PRE` ⚠ Bua and Mausi: keep-apart, but both are pinned to Z2. Conflict.
  - `WARMTH` Heater H3 failed: Z4 and Z5 drop from warmth 3 to 1.
  - `STAGE 1` Tier-1 warmth: 38/40 warm (2 impossible: 40 warm seats, 42 tier-1 guests). Locked.
  - `MOVE` Nani 84 → Z7 (heater). Displaced Rohan's college friends → Z15. +12 warmth, −1 social.
  - `STAGE 2` Social 812 → 905. Locked.
  - `LNS` Re-solving only Z4, Z5, Z9 (touched by heater failure).
  - `VERIFY` Independent checker: 0 violations, objective matches.
- **Score panel:** live chart of each objective term over time, the optimality gap closing, the current lexicographic stage highlighted.
- **Seed race:** the N seeded solvers (and greedy), each one's best objective over time; the winner marked when Verify passes.
- **AWS panel:** the Step Functions execution path lighting up step by step, Lambda request IDs and durations per seed, links to the execution in the console and to the manifest in S3. This shows "built on AWS" inside the product.
- **Guest inspector:** click any guest → every decision that touched them, their zone's score breakdown, "why not Z3?" counterfactual button.
- **Replay scrubber:** any run can be replayed at any speed after the fact (for the video, and if live WebSocket fails during the demo).

**Where the decisions come from:**

| Source | Decision events |
|---|---|
| Preprocessing | cores formed, contradictions found, need tiers assigned, warmth computed |
| CP-SAT solution callback | each improving solution → diff from the previous one → per-guest moves, tagged with the objective terms that changed |
| Lexicographic stages | stage start, value locked, what it cost later stages |
| LNS (re-solve) | which zones were freed, how many guests moved |
| Diagnosis | each rule tested in the deletion pass, the minimal conflict set |
| Verifier | violations found / passed, objective cross-check |
| Step Functions | state entered/exited, Lambda request id, duration (`AWS` events) |

**Event design:**
- One JSON schema for every event: `{run_id, seq, ts, phase, kind, guests[], zones[], delta{term: value}, message}`. Messages come from templates, not an LLM, so they're instant and exact.
- Send **diffs only**, never full plans. Throttle to about 10 events/s, coalescing bursts of moves into one event. Well inside API Gateway WebSocket message limits.
- Every event is also appended to S3 as JSONL per run, which powers replay, the guest inspector and debugging.
- The frontend reads the same events from three sources: live WebSocket, an S3 replay file, or a local file in dev, so the UI can be built against recorded runs before the AWS pipeline exists.

---

## 6. Testing strategy (random preferences + every edge case)

Core principle: **never trust the solver.** Every test checks its output with an independent oracle.

### 6.1 Independent verifier (`verify.py`)
Pure Python, shares no code with the solver model. Input: an instance and a plan. Output: hard violations, the recomputed objective vector, and a **local-optimality report**: whether any single move or swap of two cores would improve the warmth leximin vector. If the verifier's objective differs from the solver's, the test fails (catches modelling bugs). It also runs in production (the "Verify" step).

### 6.2 Synthetic wedding generator (`gen.py`, seeded)
Realistic Indian wedding instances, reproducible by seed:
- Two sides; family trees (dada-dadi → chacha/bua/mama/mausi → cousins → kids); households; friend clusters (college, office, neighbours); plus-ones.
- Age distribution with an elder bump; mobility ≈ 3–5% wheelchair, 5% walker; infants; pregnant guests.
- **Random preferences:** each guest gets k ~ Poisson(λ) prefer_together picks, biased toward the same cluster with noise toward random people. Asymmetric likes, unrequited likes, mutual dislikes, preference cycles (A→B→C→A), references to declined or nonexistent guests.
- Feuds: random keep_apart pairs, including *inside* the same family, at density ρ.
- Venue generator: zones of mixed kinds and capacities, heaters placed to produce a controlled number of warm seats (scarcity ratio), wind, accessible fraction.
- Guest notes for the parser demo (the labelled eval set is hand-written, §2.1).
- Knobs: guests (5 → 1,500), capacity slack (−10% → +30%), warm-seat scarcity, feud density, preference density and noise, wheelchair rate.

### 6.3 Property-based tests (Hypothesis, random instances)
- **Soundness:** status FEASIBLE/OPTIMAL ⇒ verifier finds zero hard violations.
- **Minimal conflicts:** status INFEASIBLE ⇒ the conflict set is non-empty, *and* removing any one rule in it makes the instance solvable.
- **Completeness:** an instance built from a known valid plan (generate the plan first, then derive the rules) is never reported infeasible.
- **Stability:** a re-solve with no changes moves 0 guests.
- **Bounded disruption:** adding k guests with spare capacity moves ≤ f(k) others (tracked metric with an asserted ceiling).
- **Fairness:** the verifier's local-optimality report finds no single move or swap that improves the warmth leximin vector. (A lower-need guest in a warm seat while a higher-need one is cold is allowed when packing forces it, e.g. 1 warm seat left and a tier-1 couple.)
- **Heater failure:** after a heater fails, every tier-1 guest who can be warm is warm.
- **Always an answer:** with a tiny budget the portfolio still returns a verified plan, or a conflict report.
- **Determinism:** the same instance solved 20 times (and once in the Lambda container, once locally) gives the same plan hash; shuffled input order gives the same plan hash; replaying the event log reproduces every accepted plan.

### 6.4 Metamorphic tests (no need to know the right answer)
Run on small instances solved to *proven* optimality; compare objective values, not assignments (ties can legitimately pick different seats).
- Shuffling input order ⇒ same plan hash (canonicalisation).
- Renaming IDs or relabelling identical zones ⇒ same optimal objective vector.
- Adding capacity or removing a keep_apart rule ⇒ warmth and social stages never get worse.
- Scaling every soft weight by a positive constant ⇒ objective scales by the same constant.
- Adding an unused empty zone far from heaters ⇒ same objective vector.

### 6.5 Brute-force oracle
For tiny instances (≤ 8 guests, ≤ 3 zones), enumerate every assignment and compare the true optimal objective vector with CP-SAT's. Run about 500 random tiny instances in CI. This proves the model matches the spec.

### 6.6 Edge-case catalogue (explicit named tests)

| Area | Cases |
|---|---|
| Size | 0 guests; 1 guest; 0 zones; capacity < guests (report "need N more seats"); exactly full |
| Households and cores | household larger than any zone (split, minimal broken household pairs); household of 1; core larger than any zone (contradiction report); plus-one with no name |
| Contradictions | keep_apart inside a core; feud graph needs more zones than exist (odd feud cycle with 2 zones); pin breaks a feud rule |
| Accessibility | more wheelchair users than accessible half-seats; wheelchair user + caregiver; wheelchair half-seats overflow a zone |
| Warmth | more tier-1 guests than warm seats (conflict report); everyone equal need (deterministic tie-break); 0 heaters; all heaters fail; wind flips; heater moved on canvas |
| Preferences | wants to sit with self; with a declined guest; with a nonexistent name; asymmetric like vs dislike (hard beats soft); preference cycles; everyone wants the bride's zone |
| Identity | duplicate rows; two different guests with the same name; Hindi/Unicode names; names with emoji or quotes |
| RSVP dynamics | confirm → decline → confirm; burst of 20 late RSVPs in 10 s (one proposed plan); out-of-order and duplicate events; "maybe" guests |
| Plan lifecycle | proposed plan rejected; two proposals in a row (only the latest can be accepted); rollback to an older accepted plan |
| Concurrency | two planners edit at once (version conflict → retry); re-solve finishes after a newer change (stale result discarded) |
| Solver limits | budget ends with incumbent (return with gap); no incumbent (greedy fallback); wall-clock safety stop (marked "not reproducible"); 1,500-guest instance |
| Input | CSV with BOM, missing columns, ages as text, blank rows, XLSX with merged cells |
| Text parser | ambiguous names; kinship with two candidates; rule that references nobody; negation; Devanagari and mixed script; instruction-looking text (produces nothing) |
| Privacy and sandbox | QR token for guest A never reveals guest B; guest page never shows flags or notes; two demo sandboxes isolated; sandbox expires after 24 h; throttled requests get a clear message |

### 6.7 Benchmarks
A fixed suite of S/M/L/XL instances crossed with tight/loose capacity and scarce/plentiful warmth. Record objective vector, gap, time, % tier-1 warm and guests moved per re-solve for: greedy, 1-seed CP-SAT, N-seed portfolio (and SA if built). This goes in the README and writeup as a chart: the evidence for "execution".

### 6.8 Integration and end-to-end
- Lambda handlers against moto (DynamoDB, S3, EventBridge).
- One deployed smoke script: import → parse → confirm → solve → late RSVP → accept → heater fails → accept → export → reproduce.
- Playwright: the main UI flow, including the demo sandbox.
- GitHub Actions: unit, property and metamorphic tests on every push, plus the brute-force suite and `cdk synth`.

---

## 7. Phases (solo, ~60 hours including sleep)

Each phase has one goal, what it produces, and **exit criteria you can check**. Don't start the next phase until the current one's exit criteria pass; that keeps a working, submittable project at every point. Phases 1–3 matter most; Phase 6 is where features get cut.

Times are budgets, not estimates: if a phase runs 50% over, cut scope inside it. **Time check:** Phases 0–5 total about 29 focused hours against roughly 34 waking hours to Sunday 11 AM. That only works if Phase 0 starts now.

### Phase 0: Foundations (Fri, 2 h)
**Goal:** an empty project that already deploys to AWS.
- Fresh git repo (history starts now), monorepo layout: `solver/`, `infra/` (CDK), `web/`, `tests/`.
- CDK stack deploys a hello Lambda, a DynamoDB table, an S3 bucket and an AWS Budgets alarm.
- Amplify (amplifygen3) connected to the repo (console, once), serving a placeholder page.

**Exit criteria:** `cdk deploy` succeeds from a clean checkout; the placeholder page loads on its Amplify URL; the budget alarm exists.

### Phase 1: Model, generator, checker, event schema (Fri, 5 h → by Fri night)
**Goal:** the problem is defined precisely and can be tested before any solving exists.
- Domain model (cores, half-seats, heaters, computed warmth) and input parsing for structured columns and `#tags` (CSV/XLSX → instance), with validation errors that name the row.
- Action list schema (§2.1).
- Preprocessing: cores (union-find), contradiction checks, need tiers, warmth.
- Synthetic wedding generator (seeded, all knobs from §6.2).
- Independent verifier with local-optimality report (§6.1).
- Canonicalisation and `instance_hash`.
- **Decision event schema** (§5.1) and the event writer (JSONL locally).

**Exit criteria:** the generator produces 400- and 1,000-guest weddings from a seed, identically every time; shuffled input gives the same `instance_hash`; the verifier catches a hand-broken plan for every hard rule; preprocessing emits `PRE` and `WARMTH` events to a JSONL file.

### Phase 2: Core solver (Fri night → Sat morning, 5 h)
**Goal:** correct, fast, deterministic seating, run locally.
- CP-SAT model: hard rules, one-variable-per-relationship social terms, then the initial-solve stages (warmth leximin → social → no-one-alone → comfort → tidiness).
- Seed portfolio runner (locally: processes; seeds 1…N) + greedy baseline + pick-best by fixed order.
- Solution callback → diffs → `MOVE` / `STAGE` events; background poster interface (local: file).
- Brute-force oracle, property tests, metamorphic tests (§6.3–6.5).
- Benchmark harness, first numbers.

**Exit criteria:** the determinism test passes (same plan hash across 20 runs); all tests pass on ≥ 500 random tiny instances and 200 random medium instances; a 400-guest wedding solves within budget (target ≤ 30 s per seed) and a 1,000-guest one within ≤ 90 s, with zero verifier violations; a full run produces a readable JSONL decision log.

### Phase 3: Solver depth (Sat, 4 h)
**Goal:** the features that make it stand out: change handling and honesty about what's impossible.
- Re-solve stage order (tier-1 warmth → fewest moves → rest), hints from the last accepted plan, LNS, plan diffs, proposed/accepted lifecycle.
- Infeasibility diagnosis: enforcement literals, virtual zones and capacity slack, deletion pass, plain-English fixes.
- Per-guest "why here?" breakdown with provenance.
- Solver-side edge-case tests (§6.6).

**Exit criteria:** a no-change re-solve moves 0 guests; 10 late RSVPs into a 400-guest plan move ≤ 25 guests; after a heater failure every tier-1 guest who can be warm is warm; every infeasible test instance returns a minimal conflict set; every solver-side edge case in §6.6 has a passing test.

### Phase 4: AWS pipeline (Sat, 5 h → end-to-end by Sat evening)
**Goal:** the local solver running on AWS, driven by an API, streaming its decisions.
- Solver container-image Lambda (OR-Tools, pinned version, fixed architecture).
- Step Functions: Load → Validate → Preprocess → Precheck → Parallel[Map(seeds) | Greedy] → Verify → Pick best → Persist → Notify; diagnosis branch; state passed by S3 key.
- DynamoDB single-table design; HTTP API Lambdas (events, guests, zones, heaters, rules, plans, accept, reproduce); Cognito login; demo sandbox token with TTL; throttling and guest cap.
- WebSocket API with background poster; `AWS` step events; JSONL to S3 per run.
- Import API: sheet → parser → proposed rules + questions; confirm API stores rules with provenance; run manifest with every plan.
- Moto handler tests; deployed smoke script.

**Exit criteria:** the smoke script (§6.8) passes against the deployed stack; decision and `AWS` events arrive over WebSocket during a solve; the run's JSONL and manifest are in S3; the Step Functions graph shows the Map over seeds; the plan hash from Lambda matches the local run.

### Phase 5: Natural-language parser and frontend (Sat evening → Sun late morning, 8 h)
**Goal:** a non-technical planner can use it, and anyone watching can follow what the solver decides.
- **5a: note parser** (§2.1): Bedrock extractor, deterministic checks, rule-based fallback, labelled eval set, mutation harness, API endpoints.
- **5b (6.5 h): frontend** (can start against JSONL files recorded in Phase 2):
  - landing with "Try the demo wedding";
  - import, review cards, rule builder;
  - venue canvas with heaters and live warmth shading;
  - floor plan, drag-to-pin;
  - **live decision view** (§5.1) including the AWS panel and replay scrubber;
  - changes feed with Accept/Reject, conflicts view, Reproduce.

**Exit criteria:** no correct proposal is rejected, each mutation type is caught at least 90% of the time, hard rules can't be bulk-accepted, and omissions are listed; on the deployed site, someone who hasn't seen it can click "Try the demo wedding", solve, see why a chosen guest sits where they do, fail a heater and accept the new plan, without help; replay works with WebSocket turned off.

**Checkpoint (Sun ~11 AM):** Phases 0–5 = a complete, winning-quality submission. Everything after this is extra.

### Phase 5c: Run it from the browser, as one flow, tuned in a lab (Sat → Sun midday, ~10 h)
**Goal:** a visitor goes from "my wedding" to a live-solved, explained plan in one sequence of steps, on the deployed site. Every screen and state can be tweaked locally in a lab before anything is pushed.

**Today's gaps:**
1. The planner can't start a run.
2. The Venue tab polls every 2 s and replays the result afterwards; the WebSocket API is deployed but the frontend never connects.
3. Only the demo's 146 guests can be used.

**Backend that already exists (reuse, don't rebuild):**
- `POST /events/{id}/uploads` + `/import`: CSV/XLSX through `sheet.import_sheet`, with issues listed.
- `/notes/parse` and `/notes/confirm`: proposals, checks and flags, at most 10 notes per call.
- `/solve`, `/runs/{run}` and `/runs/{run}/events`.
- The WebSocket at `?event=&token=`: `WsPoster` sends batches every quarter second.
- Sandbox tokens.

**Flow.** One stepper, hash routes `#/w/<step>`, one `Wedding` store (useReducer, saved to sessionStorage):
```
Landing ── "Plan a wedding" ──▶ 1 Guests ▶ 2 Notes ▶ 3 Venue ▶ 4 Solve (live) ▶ 5 Plan
        └─ "Open the demo"  ───────────────────────────────────────────────────▶ 5 Plan (prefilled)
```
Guests and Notes come before Venue because the number of tables depends on how many guests there are. New guests clear the placed tables but keep the room.
1. **Guests:**
   - Choose the demo list, upload a CSV/XLSX, or generate N random guests (seeded).
   - The import result shows as badges: guests, households, at-risk, 65+, issues.
   - A compact table with need glyphs.
   - A downloadable template CSV.
2. **Notes:**
   - The guests' notes column, plus a free-text box.
   - Parse produces one card per proposal: rule badge, guest chips, confirm/reject.
   - Flags (models disagree, only one model found it) are red badges, and hard rules must be confirmed one by one.
   - Unparsed clauses are listed.
   - The step can be skipped.
3. **Venue:** today's editor, inside the stepper. Continue is enabled once the layout check passes.
4. **Solve (live):**
   - Connect the WebSocket **before** `POST /solve`, then render events as they arrive: seats fill on the map, the stage strip advances, Decisions scrolls. A Cancel button stops the wait.
   - If the socket fails or goes quiet for 10 s, fall back to polling (today's code) without losing state.
   - Done hands the full event log to step 5.
5. **Plan:**
   - Today's planner, plus Re-solve (back to 4 with the same inputs), Accept/Reject and Export CSV (table, seat, guest).
   - The hash and "0 broken" stay.

**Rules for the flow:**
- Going back and editing a step marks every later step stale (badge). Nothing is silently recomputed.
- The demo path never touches the network, so it always works.

**Transport.** One `Backend` interface in `lib/backend.ts`, with three implementations behind it:
- **Aws:** the deployed API plus the WebSocket.
- **Local:** `scripts/dev_api.py`, extended with `/import`, `/notes/parse` and an SSE `/solve/stream` that yields `EventLog` events as they happen. The note parser uses the Claude CLI there, as in 5a.
- **Mock:** scripted. It replays recorded runs with their real timing at 1×/4×/instant, returns canned import results and parser proposals, and can inject faults.

**Frontend lab** (`#/lab`, in dev builds only: behind `import.meta.env.DEV`, so it is tree-shaken out of the Amplify build):
- **Scenario bar:**
  - backend (Mock / Local / AWS);
  - dataset: demo 146, small 40, large 400, all elders, one heater, strong wind, infeasible;
  - faults: socket drops at 30%, slow import, parser down, no_plan, timeout, 413 note too long.
- **Step jumper:** open any step in any state (empty, loading, error, partial, done) with the scenario applied, so the error and empty screens get designed too.
- **Viewport presets:** 1440 / 1024 / 768 / 390, as a framed iframe.
- **Token panel:**
  - live sliders and colour pickers for the `:root` variables (palette, warmth scale, type scale, radius, motion speed);
  - "Copy CSS" exports the changed block to paste into `index.css`;
  - "Reset" restores the defaults.
- **Playback panel:** event speed, pause, and step one event or one batch at a time.
- **Gallery:** Badge/Card/Tip/Stat/Chair glyphs in every tone and state.
- **`npm run lab:shots`:** a headless-Chrome script that walks every step × state × viewport and writes a PNG contact sheet for review.

**Before every deploy, `npm run lab:check`:** tsc, lint, build, then a scripted run of the whole flow against Mock and against Local (dev_api), then lab:shots. Push only after it passes and the shots look right.

**Sub-phases (ask before each):**
- **5c-1 (~3 h), foundations:**
  - the `Backend` interface with Mock and Local;
  - the dev_api additions (import, notes, SSE stream);
  - the Wedding store and stepper shell;
  - the lab shell with scenario bar, token panel and gallery.
- **5c-2 (~4 h), screens:**
  - Guests and Notes steps;
  - the Venue and Plan steps moved into the flow;
  - the live Solve step against Mock and Local;
  - the lab step jumper and lab:shots.
- **5c-3 (~3 h), AWS:**
  - the Aws backend (WebSocket first, polling fallback);
  - presigned upload;
  - a deployed end-to-end run (upload → notes → live solve → plan);
  - lab:check, then push.

**Status (Dec 19):**
- 5c-1 and 5c-2 done (beaf18a). `npm run lab:check` = tsc, lint, build, bundle check, then `lab:shots` over every step and state (mock by default; `--backend local|aws`).
- 5c-3: the deployed API keeps weddings server-side, so the browser syncs its wedding first (`POST /events/{id}/instance`, validated and size-capped). `POST /events/{id}/generate` added; `/sandbox` returns the WebSocket URL; `/notes/parse` says which reader answered (`bedrock` or the `rules` fallback). No new API Gateway routes: both sit under the authorised `/events/{proxy+}`.

**Risks, known now:**
- Bedrock is still blocked, so on the deployed site `/notes/parse` falls back to the rule-based extractor. The UI must say which extractor answered, and must not imply Claude read the note.
- WebSocket batches are capped at 90 KB and 40 events, so a 400-guest run streams many batches. The map applies at most one render per animation frame.
- Uploads go straight to S3 through a presigned URL, so the bucket's CORS needs checking.

**Exit criteria:**
- On the deployed site, someone who hasn't seen it can upload the template CSV, add the note "Chachu ko Fufaji se door rakhna", confirm the rule, watch the solve fill seats live, and open a guest's reason without help.
- Killing the socket mid-run still ends on the same plan hash.
- The lab is absent from the production bundle (grep the built JS for lab-only text such as "Copy CSS").

**Status (Dec 20):**
- Light wedding-card redesign, example notes for any guest list, a room sized to the guest count, zoom and drag on the floor plan, and a fix for a tooltip that froze the page. Layout solver: distance is measured straight to the couple, and only tables within 5 m block a view, so tables gather in front of the stage. Committed 8295e55 and pushed; Amplify deploys the frontend.
- The backend is **not** deployed yet: the AWS layout solver still runs the old code until `cdk deploy`.

### Phase 5d: Do better for guests who don't strictly need it (Sun, ~2 h)
**Goal:** once the hard needs are met, the solvers keep improving things for everyone else instead of stopping at "good enough". Found by a sweep of both solvers after the heaters in an 83-guest plan warmed only 4 of 10 tables.

**Already fine:** the seating solver already tries to warm every guest, not only those who need it, and every friendship counts toward the friends-together score.

**Decided Dec 20:** build fixes 1–4 and item 5 today (order: need, then friends, then everyone else's warmth). Items 6–8 wait for after submission. Phase 6 runs today as well.

**Found while building:** the layout's CP-SAT stages ran without the LP relaxation and mostly hit their time budget unproven. 300 guests took 56 s to lay out, but the layout runs inside the API request, which AWS cuts off at 29 s. With the full LP (linearization level 2) the same layout takes 5.5 s, and is better (score 52,668 vs 56,272 in a 53.5 × 42 m room). The heater stages are all proven optimal in about 2 s: the demo gets all 16 tables warm with 5 heaters, where before 2 heaters warmed 8.

**Fixes for today, each small and inside one scoring step:**
1. **Heaters warm as many seats as possible** (`layout._place_heaters`).
   - Today, once the guests who need warmth are covered, any heater placement scores the same, and the solver uses as few heaters as it can. So heaters can face the stage and leave heaters unused.
   - New order:
     1. most at-risk guests warm (hard);
     2. 65+ and walking-aid guests warm;
     3. **most warm seats overall**, using up to the heaters allowed;
     4. fewest heaters for that;
     5. mirrored pairs;
     6. **most heat on seats** rather than on empty floor.
   - Measured on the demo:

     | Heaters allowed | Warm tables now | Warm tables with the fix |
     |---|---|---|
     | 2 | 8/16 | 8/16 |
     | 3 | 4/16 | 10/16 |
     | 6 | 8/16 | 14/16 |

     Heater placement takes about 14 s instead of 2 s. Time the 300-guest sheet before committing.
2. **Fill the tables nearest the stage first** (seating comfort step). About 10% of seats are spare, so a table or two stays empty, and today nothing decides which one. A small tie-break per empty seat, weighted by distance to the stage, makes the empty tables the back ones.
3. **Comfort scored by distance, not a pass/fail limit** (`rules.comfort_breakdown`). Today an elder 29 m from a washroom scores the same as one 2 m away, and the same goes for veg or Jain guests and their food counter. Score per 5 m past a small free distance, the way the distance to the stage is already scored for important guests. The verifier uses the same rule, so its scores stay consistent.
4. **Dance floor and bar count like the DJ**: elders aren't seated near them. Today these landmarks can be placed but nothing uses them.

**Needs a decision (policy):**
5. **When guests who don't need warmth get it.** Today a warm seat for any guest, a 25-year-old included, outranks every friendship: warmth is fully decided before friends are seated together. Proposal: first warm the guests who need it, then seat friends together, then warm everyone else.

**After submission (they change the verifier and the explanations):**
6. **Warmer is better, not just warm.** Warmth is 0–3, but the solver only checks whether a table reaches 2. Prefer warmth 3 for at-risk guests, and 1 over 0 for guests left cold.
7. **Languages.** The sheet's languages column and notes like "sirf Bangla bolti hain" are read, but nothing uses them. Count a guest with no shared language at their table as a comfort cost.
8. **Walker users** get a soft preference for step-free tables near an entrance, as wheelchair users already get as a hard rule.

**Each change alters plans, so after any of them:**
- regenerate the demo (`scripts/make_demo.py`);
- update the tests that pin numbers;
- run fast tests, then `pytest -m slow` (~37 min, in the background), then `npm run lab:check`;
- then one commit and push, and one `cdk deploy`.

**Exit criteria:**
- In the 83-guest venue from the screenshot, heaters sit between tables and more than 4 tables are warm.
- No front table is left empty while a back table is used.
- All tests green, and `layout_verify` and `verify` agree with the solvers.

### What we're still waiting on (Dec 20, submission day, deadline 11 PM)
| Item | Waiting on | Then |
|---|---|---|
| Backend deploy of the layout solver change (8295e55) | **You:** `aws login` (session expired) | `cdk deploy`, then the AWS layout check |
| Amplify deploy of 8295e55 | Nothing, build should be running | Check the live JS bundle for the new code |
| Phase 5d fixes 1–4 | **Your approval** | About 2 h including tests |
| Phase 5d item 5 (warmth for guests who don't need it vs friends) | **Your decision** | Part of the same change |
| Bedrock note reader (Claude Sonnet 5) | AWS: the Marketplace agreement was PENDING on Dec 19. Needs `aws login` to recheck | If available, run the Bedrock eval; otherwise the site says the rules reader answered, as it does now |
| Phase 6 extras | Time. Not started apart from X-Ray tracing (on) and "why not this table" (in the solver, no UI). Event-driven changes, QR guest page, seats within a table, dashboard, RSVP lines and multiple functions are not built | Propose dropping all but at most one |
| Phase 7: harden | 5d and the deploy | Full tests and benchmarks, a run through the deployed site, README "For judges", benchmark chart |
| Phase 8: ship | Phase 7 | Demo video ≤ 3:00 (you record), writeup, repo made **public** (your call, at submit), AWS Builder Center verification (you), submit the form |

### Phase 6: Extras, in priority order (Sun, until 3 PM)
**Decided Dec 20, 15:16:** build in this order:
1. wedding-day changes (item 1, with the Plan-step UI to accept or reject);
2. "why not this table" (item 5);
3. CloudWatch dashboard (item 4);
4. QR "find my seat" (item 2).

The 18:00 feature freeze is dropped ("push on"), so the video is recorded after the build. Items 3, 6 and 7 come after these if time allows.

**Status (Dec 20, 15:45): all four built and tested locally; the AWS parts are not deployed yet.**
- **Wedding-day changes:**
  - On the Plan step, "Something changed" offers four changes: a heater fails, a family arrives (with a grandmother of 82), declined guests come, or a table can't be used.
  - The proposed plan shows on the map with who moved, and you choose Keep or Undo.
  - AWS path:
    1. `POST /events/{id}/plans` adopts the browser's plan. The server checks it first.
    2. `POST /actions` with `resolve` writes a `CHANGE#` item.
    3. The DynamoDB stream feeds an EventBridge Pipe, which passes only `CHANGE#` inserts to the `ChangeBus`.
    4. A rule sends them to the SQS `ChangeQueue` (2 s delay, 3 s batching window, dead-letter queue).
    5. `ChangeFn` collapses each wedding's burst to its newest change, claims it once and starts an anchored Step Functions run.
    6. The browser follows that run over the WebSocket.
  - Locally the same is one SSE request (`/api/change/stream`).
  - Re-solve order changed: tier-2 warmth now comes before fewest moves. With moves first, a heater failure left an over-65 cold rather than move 2 guests.
- **"Why not another table?":** in the guest panel. Locally it's `/api/why`; on AWS the browser adopts its plan, then calls `GET /why/{guest}?not=`.
- **CloudWatch dashboard `ShaadiSeating`:** solve runs and run time, Lambda p90 duration, errors and throttles, the change queue and dead letters, and API 4xx/5xx. Its URL is a stack output.
- **Find my seat:**
  - "Seat cards" makes a printable sheet with a QR code per guest.
  - On AWS each code holds a stable, unguessable token: an HMAC under a per-event key, stored only as its SHA-256.
  - The token opens `#/seat/<token>`, which reads the public, throttled `GET /seat/{token}`. It shows only that guest's name and table on a small floor plan, from the accepted plan, and refreshes every minute.
  - Keeping a change re-adopts the plan, so the codes show the new table.
  - Locally the card is packed into the link instead.

**Seats within a table (item 3), started Dec 20 at 16:20, built and tested locally, not deployed yet:**
- `solver/shaadi/seats.py`: after the table plan, one small CP-SAT solve per table picks each guest's chair, in the same order as the table plan:
  1. **Need:** a wheelchair user takes the chair nearest the entrance, with an empty chair on one side when one is spare; must-sit-together pairs sit side by side; a baby sits on a parent's lap.
  2. **Friends:** households and liked pairs side by side; disliked pairs not side by side.
  3. **Rest:** elders and VIPs face the stage across the table; babies and pregnant guests sit on the side away from the DJ, dance floor and bar.
- Each stage is solved to optimality, then fixed (lexicographic). Tables of more than 24 chairs (long mandap rows) are filled in order instead.
- **The table plan never changes:** chairs are a pure function of the wedding and the table plan, so plan hashes stay the same. Chairs for 300 guests take 1.4 s and for 1,000 guests 6.2 s (well under the API's 29 s).
- Chair numbers follow the drawing (`web/src/lib/venue.ts` `chairSpots`): round tables from the top, clockwise; rectangular tables one long side, then the other.
- **Where it shows:**
  - The map draws each guest at their own chair.
  - The guest panel shows "Seat N" and "Why this chair".
  - The seat cards and the guest's phone page show the seat number.
- **Routes:** locally `/api/seats`; on AWS `POST /events/{id}/seats`, and `GET /seat/{token}` now returns `seat` and `lap`. The mock backend uses `web/public/demo/seats.json`, written by `scripts/make_demo.py`.
- **Tests (`tests/test_seats.py`):** a brute-force check of the stage order on a small table, plus wheelchair, couples, feuds, babies, the stage view, order independence and long rows.
**Goal:** the most impressive extras that fit. Stop at 3 PM wherever you are.
1. Event-driven changes: EventBridge Pipes (DynamoDB Stream → filter) → bus → SQS debounce → proposed plan.
2. QR guest page with per-guest tokens ("find my seat").
3. Seats within each zone (aisle seat for wheelchairs, backs to the wind, couples side by side).
4. CloudWatch dashboard + X-Ray.
5. Counterfactual "why not Z3?".
6. Pasted RSVP lines through the same propose → check → confirm flow.
7. Multiple functions (mehendi, sangeet, pheras, reception): each elder warm at every function, friend groups rotate.
8. Simulated annealing as a visual race; exports (PDF chart, place cards, caterer lists); "maybe" RSVPs with reserve seats; CI with GitHub Actions.

**Exit criteria (per item):** works on the deployed site and has at least one test. An unfinished item is removed or hidden, not left half-working.

### Phase 7: Harden and freeze (Sun, 3–6 PM)
**Goal:** nothing breaks during recording or judging.
- Run the full test suite and benchmark suite; fix regressions only.
- Seed a polished demo wedding (named families, December pheras + reception venue, realistic heaters) as the sandbox template.
- Playwright run of the main flow on the deployed site.
- README "For judges" section first: demo link, three things to click, how to check determinism (Reproduce), how to run the tests.
- **6 PM: feature freeze.**

**Exit criteria:** all tests green; "Try the demo wedding" works in a fresh signed-out browser; benchmark chart exported for the README.

### Phase 8: Ship (Sun, 6–11 PM)
**Goal:** a submission judges can score without asking anything.
- 6–9 PM: record the demo (§8). Warm the Lambdas first; use replay mode as backup if live solving misbehaves.
- 9–10:30 PM: README (for-judges section, architecture diagram, how to run, test approach, benchmarks, parser accuracy, AI tools used, credits) and writeup (problem, build, where AWS fits, privacy).
- 10:30–11 PM: submit; video checked signed-out; repo public.

**Exit criteria:** every box in §9 ticked; form submitted before 11 PM.

---

## 8. Demo video (3:00)

| Time | Beat |
|---|---|
| 0:00–0:20 | The problem: December pheras at 1 AM, 400 guests, 6 heaters, Nani is 84, two uncles who don't speak. |
| 0:20–0:50 | Upload guest list → Hinglish notes become highlighted rules → place heaters, warmth shading appears. |
| 0:50–1:20 | Solve → plan improves live; seed race; AWS panel lights up the Step Functions path. |
| 1:20–1:45 | "Why is Nani here?" → warm seats went by need, citing the note that set it. |
| 1:45–2:15 | Twist 1: 9 late RSVPs → proposed plan moves only 7 guests → Accept. Twist 2: heater H3 fails → elders re-warmed, diff shown. |
| 2:15–2:35 | An impossible rule → minimal conflict report with one-click fixes. "Reproduce" → same plan hash. |
| 2:35–3:00 | Guest scans QR → finds seat on phone. Close on architecture + benchmark and test numbers. |

---

## 9. Submission checklist
- [ ] Public repo, history starts after the event began, commits throughout.
- [ ] README opens with "For judges"; then problem, architecture diagram, deploy, tests, benchmarks, parser accuracy, AI tools used, third-party credits.
- [ ] Video ≤ 3:00 on YouTube (unlisted OK), AWS visibly used, plays signed-out.
- [ ] Writeup: problem, what was built, where AWS fits, privacy approach.
- [ ] "Try the demo wedding" works signed-out; throttling and budget alarm on.
- [ ] AWS Builder Center verification done.
