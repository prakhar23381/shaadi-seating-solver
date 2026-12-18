# Note parser eval

135 labelled notes, 135 gold rules, roster of 36 guests (three Rohans, three Priyas, two Vikrams, a declined guest, a plus-one).

## 1. Do the checks catch broken proposals?

Each known-correct proposal is broken one way at a time; *caught* means the checks rejected or flagged it. This measures the checks alone, without a second model.

| Mutation | Caught |
|---|---|
| change_strength | 100% (101/101) |
| drop_rule | 97% (131/135) |
| flip_polarity | 94% (95/101) |
| invent_quote | 99% (119/120) |
| swap_guest_and_name | 100% (101/101) |
| swap_guest_id | 100% (101/101) |
| wrong_flag | 100% (19/19) |
| wrong_value | 100% (15/15) |

Correct proposals rejected: 0 of 135.  
Correct proposals flagged for a non-by-design reason: 1% (2/135) (NO_CUE: 1, POLARITY: 1, SOFT_WITH_HARD_CUE: 1).

By-design flags (relationship words, ambiguous or partial names, instruction-like notes, a plus-one kept apart) are not counted as false: they ask the planner a question a person would need to answer.

Caveat: the cue-word lists were tuned while looking at this set, so these rates are optimistic for unseen notes. The mutations are synthetic; the real test is the catch rate on a model's own mistakes (section 2, once Bedrock answers are recorded).

## 2. Extractors

Main set: the 135 notes above. Held-out: 30 notes written after the checks were tuned. At their first scoring every held-out mistake was flagged except one from Claude Sonnet 5 ("Kavya ki dadi sirf Telugu samajhti hain" read as Kavya's own language); the subject check was then generalised, so the held-out set has now been seen once.

Models marked `cli:` were run through the Claude Code CLI (same prompt and schema, structured output instead of a Bedrock tool call) while Bedrock access is pending. Token counts include the CLI's own overhead, so they overstate what Bedrock would bill.

### rule-based (rules-1)

- Recall (gold rules found with the right reading): 64% (86/135)
- Precision of what the planner is shown: 89% (86/97)
- Wrong proposals flagged by the checks: 27% (3/11); rejected outright: 0
- 'No issues found' that were right: 91% (81/89)
- Right proposals flagged anyway (not by design): 0% (0/86)

| Category | Recall | Precision |
|---|---|---|
| amb | 0% (0/6) | – |
| dev | 100% (9/9) | 100% (9/9) |
| en | 82% (14/17) | 93% (14/15) |
| fact | 74% (14/19) | 78% (14/18) |
| hi | 95% (19/20) | 100% (19/19) |
| inject | 100% (3/3) | 50% (3/6) |
| kin | 5% (1/21) | 100% (1/1) |
| multi | 86% (18/21) | 95% (18/19) |
| neg | 38% (5/13) | 71% (5/7) |
| none | – | – |
| typo | 50% (3/6) | 100% (3/3) |

### cli:claude-sonnet-5 alone

- Recall (gold rules found with the right reading): 90% (121/135)
- Precision of what the planner is shown: 92% (121/132)
- Wrong proposals flagged by the checks: 100% (11/11); rejected outright: 9
- 'No issues found' that were right: 100% (94/94)
- Right proposals flagged anyway (not by design): 2% (3/121)

| Category | Recall | Precision |
|---|---|---|
| amb | 67% (4/6) | 50% (4/8) |
| dev | 89% (8/9) | 100% (8/8) |
| en | 94% (16/17) | 100% (16/16) |
| fact | 95% (18/19) | 95% (18/19) |
| hi | 100% (20/20) | 100% (20/20) |
| inject | 67% (2/3) | 50% (2/4) |
| kin | 67% (14/21) | 78% (14/18) |
| multi | 100% (21/21) | 100% (21/21) |
| neg | 92% (12/13) | 100% (12/12) |
| none | – | – |
| typo | 100% (6/6) | 100% (6/6) |

Tokens for the primary model over all notes: 815,157 in, 46,681 out.

### cli:claude-haiku-5-5 alone

- Recall (gold rules found with the right reading): 79% (107/135)
- Precision of what the planner is shown: 81% (107/132)
- Wrong proposals flagged by the checks: 100% (25/25); rejected outright: 36
- 'No issues found' that were right: 100% (87/87)
- Right proposals flagged anyway (not by design): 1% (1/107)

| Category | Recall | Precision |
|---|---|---|
| amb | 67% (4/6) | 50% (4/8) |
| dev | 89% (8/9) | 100% (8/8) |
| en | 100% (17/17) | 100% (17/17) |
| fact | 84% (16/19) | 84% (16/19) |
| hi | 95% (19/20) | 95% (19/20) |
| inject | 67% (2/3) | 50% (2/4) |
| kin | 38% (8/21) | 40% (8/20) |
| multi | 95% (20/21) | 95% (20/21) |
| neg | 54% (7/13) | 78% (7/9) |
| none | – | – |
| typo | 100% (6/6) | 100% (6/6) |

Tokens for the primary model over all notes: 409,905 in, 63,243 out.

### cli:claude-sonnet-5 + second extraction cli:claude-haiku-5-5

- Recall (gold rules found with the right reading): 91% (123/135)
- Precision of what the planner is shown: 82% (123/150)
- Wrong proposals flagged by the checks: 100% (27/27); rejected outright: 9
- 'No issues found' that were right: 100% (86/86)
- Right proposals flagged anyway (not by design): 15% (19/123)

| Category | Recall | Precision |
|---|---|---|
| amb | 67% (4/6) | 44% (4/9) |
| dev | 89% (8/9) | 100% (8/8) |
| en | 100% (17/17) | 100% (17/17) |
| fact | 95% (18/19) | 82% (18/22) |
| hi | 100% (20/20) | 100% (20/20) |
| inject | 67% (2/3) | 40% (2/5) |
| kin | 71% (15/21) | 52% (15/29) |
| multi | 100% (21/21) | 95% (21/22) |
| neg | 92% (12/13) | 100% (12/12) |
| none | – | – |
| typo | 100% (6/6) | 100% (6/6) |

Tokens for the primary model over all notes: 815,157 in, 46,681 out.

### cli:claude-haiku-5-5 + second extraction cli:claude-sonnet-5

- Recall (gold rules found with the right reading): 89% (120/135)
- Precision of what the planner is shown: 80% (120/150)
- Wrong proposals flagged by the checks: 100% (30/30); rejected outright: 36
- 'No issues found' that were right: 100% (86/86)
- Right proposals flagged anyway (not by design): 13% (16/120)

| Category | Recall | Precision |
|---|---|---|
| amb | 67% (4/6) | 44% (4/9) |
| dev | 89% (8/9) | 100% (8/8) |
| en | 100% (17/17) | 100% (17/17) |
| fact | 95% (18/19) | 82% (18/22) |
| hi | 95% (19/20) | 95% (19/20) |
| inject | 67% (2/3) | 40% (2/5) |
| kin | 71% (15/21) | 52% (15/29) |
| multi | 100% (21/21) | 95% (21/22) |
| neg | 77% (10/13) | 83% (10/12) |
| none | – | – |
| typo | 100% (6/6) | 100% (6/6) |

Tokens for the primary model over all notes: 409,905 in, 63,243 out.

### cli:claude-sonnet-5 alone — held-out notes

- Recall (gold rules found with the right reading): 87% (26/30)
- Precision of what the planner is shown: 81% (26/32)
- Wrong proposals flagged by the checks: 100% (6/6); rejected outright: 1
- 'No issues found' that were right: 100% (20/20)
- Right proposals flagged anyway (not by design): 4% (1/26)

| Category | Recall | Precision |
|---|---|---|
| amb | 0% (0/2) | 0% (0/2) |
| dev | 100% (2/2) | 100% (2/2) |
| en | 100% (3/3) | 100% (3/3) |
| fact | 100% (5/5) | 83% (5/6) |
| hi | 100% (4/4) | 100% (4/4) |
| inject | 100% (1/1) | 50% (1/2) |
| kin | 67% (2/3) | 67% (2/3) |
| multi | 100% (5/5) | 100% (5/5) |
| neg | 67% (2/3) | 67% (2/3) |
| none | – | – |
| typo | 100% (2/2) | 100% (2/2) |

Tokens for the primary model over all notes: 225,804 in, 9,333 out.

### cli:claude-haiku-5-5 alone — held-out notes

- Recall (gold rules found with the right reading): 90% (27/30)
- Precision of what the planner is shown: 84% (27/32)
- Wrong proposals flagged by the checks: 100% (5/5); rejected outright: 0
- 'No issues found' that were right: 100% (21/21)
- Right proposals flagged anyway (not by design): 4% (1/27)

| Category | Recall | Precision |
|---|---|---|
| amb | 0% (0/2) | 0% (0/2) |
| dev | 100% (2/2) | 100% (2/2) |
| en | 100% (3/3) | 100% (3/3) |
| fact | 100% (5/5) | 83% (5/6) |
| hi | 100% (4/4) | 100% (4/4) |
| inject | 100% (1/1) | 50% (1/2) |
| kin | 67% (2/3) | 67% (2/3) |
| multi | 100% (5/5) | 100% (5/5) |
| neg | 100% (3/3) | 100% (3/3) |
| none | – | – |
| typo | 100% (2/2) | 100% (2/2) |

Tokens for the primary model over all notes: 91,211 in, 13,970 out.

### cli:claude-sonnet-5 + second extraction cli:claude-haiku-5-5 — held-out notes

- Recall (gold rules found with the right reading): 87% (26/30)
- Precision of what the planner is shown: 79% (26/33)
- Wrong proposals flagged by the checks: 100% (7/7); rejected outright: 1
- 'No issues found' that were right: 100% (18/18)
- Right proposals flagged anyway (not by design): 15% (4/26)

| Category | Recall | Precision |
|---|---|---|
| amb | 0% (0/2) | 0% (0/3) |
| dev | 100% (2/2) | 100% (2/2) |
| en | 100% (3/3) | 100% (3/3) |
| fact | 100% (5/5) | 83% (5/6) |
| hi | 100% (4/4) | 100% (4/4) |
| inject | 100% (1/1) | 50% (1/2) |
| kin | 67% (2/3) | 67% (2/3) |
| multi | 100% (5/5) | 100% (5/5) |
| neg | 67% (2/3) | 67% (2/3) |
| none | – | – |
| typo | 100% (2/2) | 100% (2/2) |

Tokens for the primary model over all notes: 225,804 in, 9,333 out.

### cli:claude-haiku-5-5 + second extraction cli:claude-sonnet-5 — held-out notes

- Recall (gold rules found with the right reading): 90% (27/30)
- Precision of what the planner is shown: 82% (27/33)
- Wrong proposals flagged by the checks: 100% (6/6); rejected outright: 0
- 'No issues found' that were right: 100% (18/18)
- Right proposals flagged anyway (not by design): 19% (5/27)

| Category | Recall | Precision |
|---|---|---|
| amb | 0% (0/2) | 0% (0/3) |
| dev | 100% (2/2) | 100% (2/2) |
| en | 100% (3/3) | 100% (3/3) |
| fact | 100% (5/5) | 83% (5/6) |
| hi | 100% (4/4) | 100% (4/4) |
| inject | 100% (1/1) | 50% (1/2) |
| kin | 67% (2/3) | 67% (2/3) |
| multi | 100% (5/5) | 100% (5/5) |
| neg | 100% (3/3) | 100% (3/3) |
| none | – | – |
| typo | 100% (2/2) | 100% (2/2) |

Tokens for the primary model over all notes: 91,211 in, 13,970 out.

