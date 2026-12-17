# Benchmarks

Synthetic weddings from the seeded generator (seed 2026); capacity slack tight = 5%, loose = 25%; warm seats scarce = 15%, plentiful = 45% of seats needed. Every plan is checked by the independent verifier; all have zero hard-rule violations unless marked. Times are wall-clock on one laptop.

| Instance | Solver | Status | Time (s) | Tier-1 warm | Warm (t1, t2, t3) | Social | Lonely | Comfort penalty | Under-filled |
|---|---|---|---|---|---|---|---|---|---|
| 100-tight-scarce | greedy | feasible | 0.0 | 100.0% | [5, 2, 20] | 110 | 33 | 7 | 1 |
| 100-tight-scarce | cpsat seed 1 | feasible | 26.9 | 100.0% | [5, 2, 28] | 498 | 2 | 10 | 0 |
| 100-tight-scarce | portfolio 1,2,3 (seed 3) | feasible | 63.2 | 100.0% | [5, 2, 28] | 501 | 2 | 10 | 0 |
| 100-tight-plentiful | greedy | feasible | 0.0 | 100.0% | [5, 2, 30] | 114 | 31 | 7 | 1 |
| 100-tight-plentiful | cpsat seed 1 | feasible | 27.8 | 100.0% | [5, 2, 38] | 505 | 3 | 10 | 0 |
| 100-tight-plentiful | portfolio 1,2,3 (seed 3) | feasible | 51.8 | 100.0% | [5, 2, 38] | 506 | 2 | 10 | 0 |
| 100-loose-scarce | greedy | feasible | 0.0 | 100.0% | [5, 2, 3] | 110 | 32 | 7 | 2 |
| 100-loose-scarce | cpsat seed 1 | feasible | 20.9 | 100.0% | [5, 2, 26] | 509 | 5 | 12 | 0 |
| 100-loose-scarce | portfolio 1,2,3 (seed 1) | feasible | 39.7 | 100.0% | [5, 2, 26] | 509 | 5 | 12 | 0 |
| 100-loose-plentiful | greedy | feasible | 0.0 | 100.0% | [5, 2, 24] | 114 | 30 | 7 | 1 |
| 100-loose-plentiful | cpsat seed 1 | feasible | 20.8 | 100.0% | [5, 2, 56] | 514 | 3 | 10 | 0 |
| 100-loose-plentiful | portfolio 1,2,3 (seed 3) | feasible | 53.6 | 100.0% | [5, 2, 56] | 515 | 3 | 12 | 0 |
| 400-tight-scarce | greedy | feasible | 0.0 | 100.0% | [30, 12, 15] | 421 | 134 | 30 | 1 |
| 400-tight-scarce | cpsat seed 1 | feasible | 20.6 | 100.0% | [30, 14, 13] | 1424 | 24 | 13 | 0 |
| 400-tight-scarce | portfolio 1,2,3 (seed 2) | feasible | 40.0 | 100.0% | [30, 14, 13] | 1427 | 24 | 13 | 0 |
| 400-tight-plentiful | greedy | feasible | 0.0 | 100.0% | [30, 19, 110] | 430 | 134 | 54 | 1 |
| 400-tight-plentiful | cpsat seed 1 | feasible | 24.4 | 100.0% | [30, 19, 132] | 1644 | 15 | 22 | 0 |
| 400-tight-plentiful | portfolio 1,2,3 (seed 1) | feasible | 43.9 | 100.0% | [30, 19, 132] | 1644 | 15 | 22 | 0 |
| 400-loose-scarce | greedy | feasible | 0.0 | 100.0% | [30, 18, 17] | 429 | 132 | 87 | 1 |
| 400-loose-scarce | cpsat seed 1 | feasible | 18.4 | 100.0% | [30, 18, 17] | 1383 | 24 | 22 | 1 |
| 400-loose-scarce | portfolio 1,2,3 (seed 2) | feasible | 36.7 | 100.0% | [30, 18, 17] | 1390 | 26 | 25 | 0 |
| 400-loose-plentiful | greedy | feasible | 0.0 | 100.0% | [30, 19, 26] | 420 | 135 | 75 | 1 |
| 400-loose-plentiful | cpsat seed 1 | feasible | 22.5 | 100.0% | [30, 19, 120] | 1623 | 18 | 46 | 0 |
| 400-loose-plentiful | portfolio 1,2,3 (seed 2) | feasible | 41.2 | 100.0% | [30, 19, 120] | 1635 | 17 | 35 | 1 |
| 1000-tight-scarce | greedy | feasible | 0.0 | 100.0% | [59, 57, 33] | 975 | 365 | 426 | 2 |
| 1000-tight-scarce | cpsat seed 1 | feasible | 38.5 | 100.0% | [59, 57, 41] | 3456 | 102 | 290 | 0 |
| 1000-tight-scarce | portfolio 1,2,3 (seed 1) | feasible | 75.2 | 100.0% | [59, 57, 41] | 3456 | 102 | 290 | 0 |
| 1000-tight-plentiful | greedy | feasible | 0.0 | 100.0% | [59, 57, 272] | 969 | 369 | 417 | 1 |
| 1000-tight-plentiful | cpsat seed 1 | feasible | 41.1 | 100.0% | [59, 57, 326] | 4046 | 71 | 300 | 1 |
| 1000-tight-plentiful | portfolio 1,2,3 (seed 2) | feasible | 75.1 | 100.0% | [59, 57, 327] | 4009 | 68 | 306 | 0 |
| 1000-loose-scarce | greedy | feasible | 0.0 | 100.0% | [59, 57, 33] | 964 | 371 | 449 | 0 |
| 1000-loose-scarce | cpsat seed 1 | feasible | 37.7 | 100.0% | [59, 57, 35] | 3202 | 106 | 296 | 0 |
| 1000-loose-scarce | portfolio 1,2,3 (seed 2) | feasible | 72.9 | 100.0% | [59, 57, 35] | 3262 | 116 | 298 | 2 |
| 1000-loose-plentiful | greedy | feasible | 0.0 | 100.0% | [59, 57, 102] | 968 | 371 | 459 | 1 |
| 1000-loose-plentiful | cpsat seed 1 | feasible | 39.4 | 100.0% | [59, 57, 307] | 3906 | 80 | 322 | 1 |
| 1000-loose-plentiful | portfolio 1,2,3 (seed 3) | feasible | 76.7 | 100.0% | [59, 57, 324] | 3808 | 73 | 311 | 2 |
