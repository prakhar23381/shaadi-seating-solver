# Benchmarks

Synthetic weddings from the seeded generator (seed 2026); capacity slack tight = 5%, loose = 25%; warm seats scarce = 15%, plentiful = 45% of seats needed. Every plan is checked by the independent verifier; all have zero hard-rule violations unless marked. Times are wall-clock on one laptop.

| Instance | Solver | Status | Time (s) | Tier-1 warm | Warm (t1, t2, t3) | Social | Lonely | Comfort penalty | Under-filled |
|---|---|---|---|---|---|---|---|---|---|
| 100-tight-scarce | greedy | feasible | 0.0 | 100.0% | [5, 2, 20] | 110 | 33 | 49 | 1 |
| 100-tight-scarce | cpsat seed 1 | feasible | 44.2 | 100.0% | [5, 2, 28] | 504 | 2 | 57 | 0 |
| 100-tight-scarce | portfolio 1,2,3 (seed 1) | feasible | 79.3 | 100.0% | [5, 2, 28] | 504 | 2 | 57 | 0 |
| 100-tight-plentiful | greedy | feasible | 0.0 | 100.0% | [5, 2, 30] | 114 | 31 | 54 | 1 |
| 100-tight-plentiful | cpsat seed 1 | feasible | 52.6 | 100.0% | [5, 2, 38] | 505 | 3 | 55 | 0 |
| 100-tight-plentiful | portfolio 1,2,3 (seed 3) | feasible | 80.0 | 100.0% | [5, 2, 38] | 506 | 2 | 58 | 0 |
| 100-loose-scarce | greedy | feasible | 0.0 | 100.0% | [5, 2, 3] | 110 | 32 | 61 | 2 |
| 100-loose-scarce | cpsat seed 1 | feasible | 51.0 | 100.0% | [5, 2, 26] | 509 | 5 | 34 | 0 |
| 100-loose-scarce | portfolio 1,2,3 (seed 1) | feasible | 65.9 | 100.0% | [5, 2, 26] | 509 | 5 | 34 | 0 |
| 100-loose-plentiful | greedy | feasible | 0.0 | 100.0% | [5, 2, 24] | 114 | 30 | 62 | 1 |
| 100-loose-plentiful | cpsat seed 1 | feasible | 30.9 | 100.0% | [5, 2, 56] | 515 | 3 | 38 | 1 |
| 100-loose-plentiful | portfolio 1,2,3 (seed 1) | feasible | 37.6 | 100.0% | [5, 2, 56] | 515 | 3 | 38 | 1 |
| 400-tight-scarce | greedy | feasible | 0.0 | 100.0% | [30, 12, 15] | 421 | 134 | 449 | 1 |
| 400-tight-scarce | cpsat seed 1 | feasible | 22.6 | 100.0% | [30, 14, 13] | 1423 | 25 | 346 | 0 |
| 400-tight-scarce | portfolio 1,2,3 (seed 2) | feasible | 29.9 | 100.0% | [30, 14, 13] | 1425 | 21 | 346 | 1 |
| 400-tight-plentiful | greedy | feasible | 0.0 | 100.0% | [30, 19, 110] | 430 | 134 | 451 | 1 |
| 400-tight-plentiful | cpsat seed 1 | feasible | 23.1 | 100.0% | [30, 19, 131] | 1629 | 18 | 390 | 0 |
| 400-tight-plentiful | portfolio 1,2,3 (seed 2) | feasible | 36.2 | 100.0% | [30, 19, 130] | 1634 | 17 | 373 | 1 |
| 400-loose-scarce | greedy | feasible | 0.0 | 100.0% | [30, 18, 17] | 429 | 132 | 649 | 1 |
| 400-loose-scarce | cpsat seed 1 | feasible | 19.7 | 100.0% | [30, 18, 17] | 1393 | 25 | 519 | 0 |
| 400-loose-scarce | portfolio 1,2,3 (seed 3) | feasible | 26.1 | 100.0% | [30, 18, 17] | 1397 | 23 | 516 | 0 |
| 400-loose-plentiful | greedy | feasible | 0.0 | 100.0% | [30, 19, 26] | 420 | 135 | 659 | 1 |
| 400-loose-plentiful | cpsat seed 1 | feasible | 17.7 | 100.0% | [30, 19, 120] | 1599 | 20 | 500 | 0 |
| 400-loose-plentiful | portfolio 1,2,3 (seed 3) | feasible | 31.9 | 100.0% | [30, 19, 119] | 1625 | 12 | 509 | 1 |
| 1000-tight-scarce | greedy | feasible | 0.0 | 100.0% | [59, 57, 33] | 975 | 365 | 2669 | 2 |
| 1000-tight-scarce | cpsat seed 1 | feasible | 22.7 | 100.0% | [59, 57, 41] | 3356 | 95 | 2134 | 1 |
| 1000-tight-scarce | portfolio 1,2,3 (seed 2) | feasible | 34.8 | 100.0% | [59, 57, 41] | 3425 | 105 | 2110 | 1 |
| 1000-tight-plentiful | greedy | feasible | 0.0 | 100.0% | [59, 57, 272] | 969 | 369 | 2582 | 1 |
| 1000-tight-plentiful | cpsat seed 1 | feasible | 27.6 | 100.0% | [59, 57, 327] | 3981 | 69 | 2090 | 0 |
| 1000-tight-plentiful | portfolio 1,2,3 (seed 2) | feasible | 36.3 | 100.0% | [59, 57, 327] | 4090 | 65 | 2143 | 1 |
| 1000-loose-scarce | greedy | feasible | 0.0 | 100.0% | [59, 57, 33] | 964 | 371 | 2903 | 0 |
| 1000-loose-scarce | cpsat seed 1 | feasible | 24.2 | 100.0% | [59, 57, 35] | 3279 | 109 | 2301 | 2 |
| 1000-loose-scarce | portfolio 1,2,3 (seed 1) | feasible | 32.0 | 100.0% | [59, 57, 35] | 3279 | 109 | 2301 | 2 |
| 1000-loose-plentiful | greedy | feasible | 0.0 | 100.0% | [59, 57, 102] | 968 | 371 | 2947 | 1 |
| 1000-loose-plentiful | cpsat seed 1 | feasible | 23.7 | 100.0% | [59, 57, 322] | 3791 | 74 | 2253 | 3 |
| 1000-loose-plentiful | portfolio 1,2,3 (seed 2) | feasible | 31.7 | 100.0% | [59, 57, 329] | 3833 | 80 | 2293 | 2 |
