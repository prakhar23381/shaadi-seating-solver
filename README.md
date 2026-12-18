# Shaadi Seating Solver

Seats 400+ wedding guests so the warm spots go to the people who need them most, re-seats with the fewest moves when
plans change, and explains every decision. Every plan is deterministic: the same inputs always give the same seating.

Built for WeMakeDevs × AWS Winter Hacks (Bharat Builds Tour), 17–20 December 2026. Full design: [PLAN.md](PLAN.md).

> Work in progress. A "For judges" section with the demo link will go here.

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

## Deploy

```bash
cd infra && npm install
npx cdk bootstrap            # once per account/region
npx cdk deploy               # optional: -c budgetEmail=<your email> for budget alerts
```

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

Claude Code (Anthropic) helped plan and write this project.
