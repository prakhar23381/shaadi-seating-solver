# Re-solve benchmarks

Each wedding (seed 2026, default generator settings) is solved once; each change is then re-solved anchored on that plan (stages: tier-1 warmth, fewest moves, then the usual order). "Moved" counts guests who were already seated and changed zone. Times are wall-clock on one laptop.

| Guests | Change | Status | Time (s) | Moved | Newly seated | Tier-1 warm | Verified |
|---|---|---|---|---|---|---|---|
| 100 | no change | optimal | 0.2 | 0 | 0 | 5/5 | yes |
| 100 | 5 late RSVPs | optimal | 0.2 | 0 | 5 | 5/5 | yes |
| 100 | heater H1 fails (4 tier-1 cold) | optimal | 0.4 | 11 | 0 | 5/5 | yes |
| 100 | table Z06 closed (11 seated) | optimal | 0.8 | 14 | 0 | 5/5 | yes |
| 400 | no change | optimal | 2.4 | 0 | 0 | 30/30 | yes |
| 400 | 10 late RSVPs | optimal | 8.5 | 1 | 10 | 31/31 | yes |
| 400 | heater H3 fails (7 tier-1 cold) | feasible | 13.5 | 22 | 0 | 30/30 | yes |
| 400 | table Z01 closed (12 seated) | feasible | 16.6 | 14 | 0 | 30/30 | yes |
| 1000 | no change | optimal | 22.6 | 0 | 0 | 59/59 | yes |
| 1000 | 10 late RSVPs | feasible | 61.0 | 6 | 10 | 60/60 | yes |
| 1000 | heater H1 fails (7 tier-1 cold) | feasible | 61.2 | 32 | 0 | 59/59 | yes |
| 1000 | table Z108 closed (13 seated) | feasible | 62.8 | 22 | 0 | 59/59 | yes |
