# Shaadi Seating Solver

Seats 400+ wedding guests so the warm spots go to the people who need them most, re-seats with the fewest moves when
plans change, and explains every decision. Every plan is deterministic: the same inputs always give the same seating.

Built for WeMakeDevs × AWS Winter Hacks (Bharat Builds Tour), 17–20 December 2026. Full design: [PLAN.md](PLAN.md).

**Live site: https://shaadi-seating-solver-cy5ek7.amplify.app**

> Work in progress. A fuller "For judges" section will go here.

## Layout

| Folder | What |
|---|---|
| `solver/shaadi/` | Python solver (OR-Tools CP-SAT), parser, verifier, generator |
| `tests/` | pytest + Hypothesis tests |
| `infra/` | AWS CDK app (TypeScript) |
| `web/` | React + Vite frontend (hosted on AWS Amplify) |

## Run locally

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q -m "not slow"      # ~4 min; add -m slow for the long determinism/scale runs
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
python -m shaadi.bench --out docs/benchmarks.md
```

Benchmarks: [docs/benchmarks.md](docs/benchmarks.md).

### Guest notes (natural language)

Free-text notes ("Rohan Mehta ke saath kabhi mat bithana", "Nani ko thand lagti hai") are read by Claude on Amazon Bedrock, which only *proposes* rules. Deterministic checks then mark each proposal **rejected** (provably wrong, e.g. the quoted words aren't in the note), **flagged** with a reason (e.g. the cue words say "apart" but the proposal says "together", or "nani" has to be matched to a guest), or **no issues found**. A planner confirms every rule before the solver sees it, so plans stay deterministic. If Bedrock is unavailable, a rule-based extractor proposes instead.

```bash
python -m shaadi.nl.eval                       # labelled notes + mutation harness, rule-based extractor
python -m shaadi.nl.eval --bedrock --record    # also run the Bedrock models and record their answers
```

Report: [docs/nl-eval.md](docs/nl-eval.md). Model: `SHAADI_NL_PRIMARY` (default `in.anthropic.claude-sonnet-5`, an India-only inference profile). An optional second, independent extraction is off unless `SHAADI_NL_SECOND` is set. Claude Sonnet 5 was chosen over Claude Haiku 5.5 on the eval: it found 90% of the labelled rules against 79%, and was much stronger on negation and relationship words. Use `--cli` to run the eval through the Claude Code CLI instead of Bedrock.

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
| Lambda `ApiFn` + HTTP API | Events, edits (as actions, optimistic locking), sheet import, solve, plans (accept / reject / rollback / reproduce), why-here (`shaadi_aws/api.py`) |
| Lambda `AuthFn` | Authorizer: demo sandbox tokens or Cognito planner tokens |
| WebSocket API + `WsFn` | Live decision events and AWS step events to the browser |
| DynamoDB (single table) | Events, plan versions, runs, connections, sandbox tokens (TTL) |
| S3 | Instances, plans, manifests, one JSONL decision log per run; `sandbox/` expires after a day |
| Cognito | Planner accounts (demo visitors don't need one) |

End-to-end check against the deployed stack (sandbox → import → solve → late RSVPs → heater failure → reproduce,
and the Lambda plan hash compared with a local run of the same image):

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

Claude Code (Anthropic) helped plan and write this project. At runtime, Claude models on Amazon Bedrock propose rules from guests' notes; they never choose seats.
