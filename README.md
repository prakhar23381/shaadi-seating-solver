# Shaadi Seating Solver

Seats 400+ wedding guests so the warm spots go to the people who need them most, re-seats with the fewest moves when
plans change, and explains every decision. Every plan is deterministic: the same inputs always give the same seating.

Built for WeMakeDevs × AWS Winter Hacks (Bharat Builds Tour), 17–20 December 2026. Full design: [PLAN.md](PLAN.md).

**Live site: https://shaadi-seating-solver-cy5ek7.amplify.app**

## For judges

**Try it in two minutes, no sign-up:** open the live site, click **See the demo wedding**, then **Seat the guests**.
The plan is solved on AWS and streams to your screen as it improves. Then:

1. Click any table or guest. The side panel says **why they sit there**, citing the rule or note behind it, and
   **Why not another table?** says what would break if they moved.
2. Open **Why this chair**: inside each table, couples sit side by side, feuding relatives don't, wheelchair users
   get the chair nearest the entrance, elders face the stage and babies sit on a parent's lap away from the music.
3. Use **Something changed**: a heater stops working, a table can't be used, or a family arrives unannounced.
   The new plan moves as few guests as possible and shows exactly who moved. **Keep the new plan** or **Undo the change**.
4. **Print the cards**: each guest gets a QR code that opens their own table and chair on their phone, and follows
   later re-seats.

The **Activity log** at the bottom left of every planner page lists each request the page made, what was sent, what
came back and how long it took; if something fails, it opens by itself and says what the error means.

**The problem.** December pheras run past midnight in open mandaps, and elders sit for hours in the cold. A planner
seating 400 guests has a few heaters, a Nani who is 84, a wheelchair user, two uncles who don't speak, and late RSVPs
on the day. Spreadsheets and drag-and-drop tools leave the hard part to them: who gets the warm seats, and how to
re-seat without reshuffling everyone.

**What it does differently.**

- **Warm seats go by need, not by who asks.** Warmth is computed from heater positions, power and wind; elders,
  infants, pregnant guests and health-sensitive guests get it first, then as many other guests as possible.
- **Exact optimisation, in stages.** OR-Tools CP-SAT solves hard rules first (capacity, keep-apart, must-sit-together,
  wheelchair access), then need, then family and friends, then comfort, each stage fixed before the next.
  A second, small exact solve per table picks each chair.
- **Fewest moves when plans change.** Re-solves are anchored on the accepted plan.
- **Explains itself.** "Why here?", "why not there?", and when no plan exists, the smallest set of rules that
  conflict, with suggested fixes.
- **Deterministic.** The same inputs give the same plan hash; any accepted plan can be **reproduced** on demand.
- **Hinglish notes become rules, safely.** "Chachu ko Fufaji se door rakhna" is proposed as a keep-apart rule.
  Deterministic checks reject or flag bad proposals, and a planner confirms each rule before the solver sees it.
  No language model ever chooses a seat.

**Where AWS fits.** Every solve on the live site runs on AWS (ap-south-1, one CDK stack):

```mermaid
flowchart LR
  B[Browser on Amplify] -- HTTP --> API[API Gateway HTTP API<br/>+ Lambda authorizer]
  API --> A[Lambda ApiFn]
  A --> D[(DynamoDB)]
  A --> S3[(S3: weddings, plans,<br/>decision logs)]
  A -- start --> SF[Step Functions Solve]
  SF --> P[Prepare] --> PAR{{Parallel}}
  PAR --> M[Map: one CP-SAT Lambda per seed]
  PAR --> G[Greedy Lambda]
  M & G --> PK[Pick best] --> PE[Persist] --> N[Notify]
  N -- events --> WS[API Gateway WebSocket] -- live progress --> B
  D -- stream --> PI[EventBridge Pipe] --> EB[EventBridge bus] --> Q[SQS debounce] --> SF
  A -. notes .-> BR[Amazon Bedrock: Qwen3]
  CW[CloudWatch dashboard,<br/>Budgets alarm, throttling]
```

Wedding-day edits land in DynamoDB; its stream goes through an EventBridge pipe and an SQS queue that debounces a
burst of edits into one re-solve. Demo visitors get a sandbox token that expires after a day; planners sign in with
Cognito. Every route is throttled and a budget alarm is on.

**Numbers.** 240 fast tests (pytest and Hypothesis property tests) plus a slow determinism and scale suite; an
independent verifier checks every plan; 70 scripted frontend checks run against a mock and a local API before each
push. Solve and re-solve timings for 100 to 1,000 guests: [docs/benchmarks.md](docs/benchmarks.md) and
[docs/resolve-benchmarks.md](docs/resolve-benchmarks.md). Chairs within tables take 1.4 s for 300 guests and 6.2 s
for 1,000. Note reader accuracy: [docs/nl-eval.md](docs/nl-eval.md).

**Known limits.** If Bedrock fails, the rule reader takes over. The screen identifies which reader answered.
Re-solves keep moves small up to 400 guests (16 to 46 moved
after a heater fails or a table closes); at 1,000 guests a heater failure that leaves 11 elders cold moved 654
guests, because the fewest-moves stage runs out of time before it proves its best (it stays correct and verified,
just not minimal).

## Layout

| Folder | What |
|---|---|
| `solver/shaadi/` | Python solver (OR-Tools CP-SAT): table layout, seating, chairs within tables, re-solve, explanations, conflict diagnosis, verifier, generator, sheet import |
| `solver/shaadi/nl/` | Guest-note reader (Bedrock proposals, deterministic checks, rule-based fallback) and its eval |
| `solver/shaadi_aws/` | Lambda handlers: API, Step Functions steps, WebSocket, authorizer |
| `tests/` | pytest + Hypothesis tests, AWS paths tested against moto |
| `infra/` | AWS CDK app (TypeScript) |
| `web/` | React + Vite frontend (hosted on AWS Amplify) |
| `scripts/` | Local API for the frontend, demo data, live smoke test, container solve |
| `docs/` | Benchmarks and the note reader eval |

## Run locally

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q -m "not slow"      # ~11 min; add -m slow for the long determinism/scale runs
```

Solver from the command line:

```bash
python -m shaadi gen --seed 7 --guests 400 -o wedding.json
python -m shaadi solve wedding.json -o plan.json --events runs/solve.jsonl     # decision log as JSONL
python -m shaadi verify wedding.json plan.json                                # independent checker
python -m shaadi why wedding.json plan.json g0042                             # why is this guest here?
python -m shaadi why wedding.json plan.json g0042 --not Z07                   # ...and why not at Z07?
python -m shaadi solve changed.json -o plan2.json --anchor plan.json --anchor-instance wedding.json
python -m shaadi diagnose impossible.json                                     # minimal conflict set + fixes
python -m shaadi layout wedding.json -o placed.json                           # place tables and heaters in the room
python -m shaadi.bench --out docs/benchmarks.md
python -m shaadi.bench --resolve --out docs/resolve-benchmarks.md
```

Benchmarks: [docs/benchmarks.md](docs/benchmarks.md) (fresh solves) and
[docs/resolve-benchmarks.md](docs/resolve-benchmarks.md) (re-solves after a change).

The web app against a local API (no AWS needed):

```bash
.venv/bin/python scripts/dev_api.py         # real solvers on http://127.0.0.1:8797
cd web && npm ci && npm run dev             # Vite proxies /api to it
npm run lab:check                           # types, lint, build, then a scripted run of the whole flow
```

### Guest notes (natural language)

Free-text notes ("Rohan Mehta ke saath kabhi mat bithana", "Nani ko thand lagti hai") are read by Qwen3 235B on Amazon Bedrock, which only *proposes* rules. Deterministic checks then mark each proposal **rejected** (provably wrong, e.g. the quoted words aren't in the note), **flagged** with a reason (e.g. the cue words say "apart" but the proposal says "together", or "nani" has to be matched to a guest), or **no issues found**. A planner confirms every rule before the solver sees it, so plans stay deterministic. If Bedrock is unavailable, a rule-based extractor proposes instead.

```bash
python -m shaadi.nl.eval                       # labelled notes + mutation harness, rule-based extractor
python -m shaadi.nl.eval --bedrock --record    # also run the Bedrock models and record their answers
```

Report: [docs/nl-eval.md](docs/nl-eval.md). Model: `SHAADI_NL_PRIMARY` (default `qwen.qwen3-235b-a22b-2507-v1:0`, direct inference in Mumbai). An optional second, independent extraction is off unless `SHAADI_NL_SECOND` is set. The historical evaluation compares Claude models only. Its scores do not measure Qwen3. Claude Sonnet 5 outperformed Claude Haiku 5.5 in that evaluation: it found 90% of the labelled rules against 79%, and was much stronger on negation and relationship words. Use `--cli` to run the eval through the Claude Code CLI instead of Bedrock.

## Deploy

```bash
cd infra && npm install
npx cdk bootstrap            # once per account/region
npx cdk deploy               # optional: -c budgetEmail=<your email> for budget alerts
```

Needs Docker: every Python Lambda runs one container image (`solver/Dockerfile`, linux/arm64, OR-Tools pinned).

What gets deployed (ap-south-1):

| Piece | Role |
|---|---|
| Step Functions `Solve` | Prepare → Parallel[ Map over seeds (one Lambda each) \| Greedy ] → Pick best → Persist → Notify, with a Diagnose branch when there's no plan. State passes as S3 keys. |
| Lambda `SolverFn` | The steps above (`shaadi_aws/steps.py`); streams decision events while it solves |
| Lambda `ApiFn` + HTTP API | Events, edits (as actions, optimistic locking), sheet import, note reading, solve, plans (accept / reject / rollback / reproduce), why here and why not, chairs within tables, find-my-seat links and the public seat page (`shaadi_aws/api.py`) |
| Lambda `AuthFn` | Authorizer: demo sandbox tokens or Cognito planner tokens |
| WebSocket API + `WsFn` | Live decision events and AWS step events to the browser |
| DynamoDB (single table) | Events, plan versions, runs, connections, sandbox tokens (TTL) |
| S3 | Instances, plans, manifests, one JSONL decision log per run; `sandbox/` expires after a day |
| Cognito | Planner accounts (demo visitors don't need one) |
| EventBridge Pipe, bus and SQS | Wedding-day edits: the DynamoDB stream feeds a pipe and a bus; an SQS queue (with a dead-letter queue) debounces a burst of edits into one re-solve |
| Amazon Bedrock | Qwen3 235B proposes rules from guest notes in Mumbai |
| CloudWatch, Budgets | A dashboard of solves, Lambda errors and throttles; a monthly budget alarm; throttling on every API route |

End-to-end check against the deployed stack (sandbox → import → solve → late RSVPs → heater failure → why here →
chairs and a guest's find-my-seat page → reproduce, and the Lambda plan hash compared with a local run of the same
image; `--no-local-check` skips that last step):

```bash
.venv/bin/python scripts/smoke.py
```

**Determinism across machines.** The same input gives the same plan hash on the same pinned build. The reference
build is the container image: run `scripts/solve-in-container.sh solve wedding.json -o plan.json` to get exactly
what Lambda gets. OR-Tools' native macOS build can choose a different (equally verified) plan, because CP-SAT's LP
relaxation uses floating point that differs between platforms; turning the LP off made platforms agree but cost a
third of tier-2 warmth at 400 guests, so it stays on.

### Frontend (AWS Amplify)

The web app is hosted on the newer AWS Amplify (`aws amplifygen3`), app `shaadi-seating-solver` in ap-south-1,
connected to this repo's `main` branch. It is configured in the Amplify console, not by a file in the repo:

| Setting (Build settings → Source configuration) | Value |
|---|---|
| Root directory | `web` |
| Install command | `npm ci` |
| Build command | `npm run build` |
| Output directory | `dist` |
| Environment variable `VITE_API_URL` | the stack's `ApiUrl` output |

Check the live settings with `aws amplifygen3 app get --app shaadi-seating-solver --region ap-south-1`.

## AI tools used

- **Claude Code** (Anthropic, Claude Opus models) helped plan, write and test this project; commits it co-wrote say so.
- **At runtime**, Qwen3 235B on Amazon Bedrock proposes rules from guests' notes. It never chooses seats: every
  proposal is checked and confirmed first. If Bedrock is unavailable, a rule-based extractor proposes instead.

## Third-party credits

- [OR-Tools](https://github.com/google/or-tools) (CP-SAT), [Pydantic](https://github.com/pydantic/pydantic),
  [openpyxl](https://foss.heptapod.net/openpyxl/openpyxl), boto3, PyJWT; tests with pytest, Hypothesis and moto.
- React, Vite, TypeScript, oxlint, [qrcode](https://github.com/soldair/node-qrcode).
- Fonts: Anek Devanagari and Rozha One (SIL Open Font License), via Fontsource.
- AWS CDK and AWS Amplify.

All code in this repo was written during the event (17 to 20 December 2026).
