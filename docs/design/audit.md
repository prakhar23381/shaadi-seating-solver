# Frontend audit: why the UI looks generic

Audited 18 Dec 2026 against the running app (http://localhost:5179) and `web/src`. Screenshots are in `docs/design/current/`, named `<state>-<width>.png` for widths 1024, 1440 and 375:

| State | How it was reached |
|---|---|
| `landing` | `#/` (full page) |
| `planner` | `#/plan` |
| `table-z07` | `#/plan?table=Z07` |
| `guest` | `#/plan?guest=g0026` (Vikram Khanna) |
| `tables-tab` | `#/plan`, then a click on "Tables" |
| `solver-log` | `#/plan`, then a click on "Solver log" |
| `sightlines` | `#/plan`, then the "Show sightlines" checkbox |

The router (`App.tsx`) has only two routes: `#/` (landing) and `#/plan` (planner). The guest page (QR), conflicts view, changes feed and Reproduce screen from PLAN.md §5 do not exist yet.

## How the code is built

- Plain CSS in one file, `web/src/index.css` (361 lines), with CSS variables in `:root`. No Tailwind. So the recommended tokens should be a CSS variables block.
- Tokens: `--bg #f6f7f9`, `--surface #fff`, `--ink #1d2330`, three greys, `--marigold #e8912d` (the only accent), `--frost`, `--mehendi #3f6b2e`, `--sindoor #b3122e`, `--navy #1f2a44`, one `--radius: 8px`. Fonts come from `@fontsource` (Rozha One 400 and Mukta 400/600/700).
- Components: `Planner` (three panes plus a bottom strip), `Venue` (the SVG floor plan, now drawn to scale in decimetres), `GuestList`, `Inspector`, `TablesView`, `SolveStory` (steps, scrubber and log), `Landing`.
- The SVG has a good base: it is to scale (36 m x 28 m room, 1 m and 5 m grid, dimension lines, 5 m scale bar), and has walkway, sightlines, heater reach, chairs per seat and keyboard focus on tables. The problems are in emphasis, size and colour, not in the geometry.

## What has changed since the brief was written

- The floor plan is now to scale: walls, a 1 m grid, a 5 m scale bar, a measured 2.4 m walkway from the gate to the stage, real 5 ft and 6 ft round tables (1.5 m and 1.8 m), and a "Show sightlines" toggle. The brief's point about "tiny dot rings" is still true, and the scale makes it worse at 1024 px (see item 2).
- The stage is still a solid navy block, now 12 m x 5 m to scale, so it is even larger relative to the tables.
- The solver log now also contains LAYOUT events ("Tried staggered rows 3.5 m apart ... not enough room", "Picked grid rows 4 m apart ... 18 tables"). That is the best story in the log, and it is hidden.

## Problems, ranked by how much fixing each would improve the demo video

### 1. The centrepiece (§5.1) is a debug console hidden behind a text link
- "Solver log" is an underlined link in the bottom-right corner. When opened it pushes the whole layout up and shows about 7 lines at 1440 x 900 (`solver-log-1440.png`).
- Lines are raw: `Winner: seed 1. Independent checker: 0 violations, objective [7, 14, 17, 728, -1, -16, 0]`, `Re-seated Z02, Z03, Z04, Z08, Z14, Z18: rest +497 (31 guests moved)`, `Comfort locked ... 1 guests without a familiar face`.
- The log uses zone IDs (`Z07`) while every other part of the UI says "Table 7". A viewer cannot connect the two.
- There is no event type label (STAGE, MOVE, VERIFY), no link from a line to the tables it touched, and no grouping by stage. 40 `core.formed` events are filtered out, but nothing replaces them with a summary.
- The replay exists (play button and scrubber) and the floor plan does animate, but nothing on the map says *why* a guest moved. The "reason tag" from §5.1 is missing.
- Fix: a stage timeline that is always visible, with 5 to 8 readable event lines, table names instead of IDs, and the objective vector behind a "Details" toggle.

### 2. The floor plan is small, and smaller still at 1024 px
- At 1440 x 900 the room is drawn about 680 x 530 px, 28% of the screen. At 1024 x 768 it is about 390 x 300 px, **11% of the screen** (`planner-1024.png`). The rest is the guest tree, the inspector, a grey gutter, a white card with its own padding (a card inside a panel), a dimension margin and a two-line legend.
- At 1024 px a chair is about 4 px across, the table number about 6 px and the `10/10` count about 4 px. On a 1080p video these are unreadable.
- Fix: the canvas fills the window behind floating panels; the side panels become overlays that can close. Zoom to fit the room, not the card.

### 3. Warmth, the product's main idea, is drawn faintly and as a yes/no
- The solver scores warmth 0 to 3 per table (falloff 2 m / 4 m / 6 m, minus wind). The UI collapses it to "Warm" or "Unheated". Tables 8 and 11 have warmth 1 (at the edge of a heater) but look the same as Table 1, which has 0.
- Heater reach is a radial gradient that peaks at 30% opacity. The heater icon is about 6 px. Wind (south, strength 1, which lowers the back rows) is not shown at all.
- Fix: a 4-step warmth scale on the table top, with a number or pips as a second cue, and heater reach drawn as the real 2/4/6 m bands.

### 4. The stage is the heaviest thing on screen
- A solid `#1F2A44` 12 m x 5 m block with white text. The eye lands on it first, then on the DJ box, before any guest.
- Fix: draw landmarks as outlines or light fills with small labels; save the strongest ink for tables and guests.

### 5. Colour means several things at once
- Marigold/amber is used for: a warm table outline, a guest who needs warmth, heater reach, the walkway tint, the gate bar, the "Everyone else 17 of 125" bar, the "Sit with someone they know" bar, step-number circles on the landing page, the focus ring and the toggle checkboxes.
- Green appears only when a bar is full ("7 of 7"), so "Everyone else 17 of 125" in amber reads like a failure when it is the intended result.
- Bride's side and groom's side have no colour or mark anywhere on the map.
- Fix: one colour family per meaning (warmth scale, met/unmet, bride/groom, selection), never reused.

### 6. Three different "sit with someone they know" numbers are on screen together
- The bottom strip says "139 sit with someone they know" (the value when the families stage locked). The summary panel says "143 of 144" (the final value, after the comfort stage improved it further). The landing hero shows 135 or 136 mid-animation. All are correct, but together they look like a bug, and judges notice numbers.
- The landing hero header says "Seating the guests" while its counter already says "146 of 146 seated".
- Table 4 shows `10/10 +1` on the map and `11/10` in the Tables tab: the +1 is a baby on a lap, but `11/10` reads as over capacity.
- Fix: show stage-lock values as "at lock" and final values as "final", and write `10/10 + baby`.

### 7. The table inspector is a list of names
- `table-z07-1024.png`: a pill, "Out of reach of the heaters", a sentence like "8 from the Tiwari family, 2 from the Bride's neighbours", then ten names in one style.
- No need tiers, no ages, no relationships (couples, households, keep-apart), no "why not Table 4?". The guest inspector is better: "Kept away from Meena Khanna" and "Warm table. Vikram is 85 years old, so a heated seat came first" are exactly right, but they share one list style with "Table is not marked step-free".
- Fix: group the people at a table by household, mark need tiers with a shape, draw ties between people, and add "why not" lines for nearby warm tables.

### 8. It is a standard admin layout
- Left tree, centre card on grey, right panel, bottom "player" bar. Every pane has the same white background and 1 px border, so nothing leads.
- The guest tree (290 px) is useful for finding someone, but it takes a fifth of the width for content the video doesn't need.
- There is no room in the toolbar for the coming "Venue" mode.

### 9. Wrapping and truncation at 1024 px
- "Floor plan" wraps to "Floor / plan" in the segmented control; "Show sightlines" and "Show heater reach" wrap to two lines; "Bride's college friends", "Bride's neighbours" and "Groom's college friends" wrap; the first step summary is cut off ("21 vulnerable guests warm, pro…"); the legend wraps to two lines.

### 10. Typography has almost no hierarchy
- Rozha One appears in the wordmark and the inspector title only. Everything else is Mukta at 13 to 16 px, mostly weight 400 or 600. Numbers are not consistently tabular. Labels on the map are 3 to 7 px.
- Rozha One is a heavy, high-contrast display face. It reads as "Indian wedding" in Devanagari, but its Latin looks like a generic slab-serif headline. Mukta renders Hindi well and is a fine UI face, but at one size and weight it is flat.

### 11. The landing page is the stock layout
Confirmed: split hero (serif headline left, product card with shadow right, dark pill button), a three-column numbered "How a plan gets made", a five-column "Built on AWS" row with chevrons, and a footer. The copy is good and should stay ("so nobody's nani sits in the cold", the deterministic note). Nothing visual says December night, wedding or solver. The mini floor plan is the best element but sits in a small shadowed card.

### 12. Mobile (375 px)
The three panes stack: the plan is about 340 px wide, the summary sits under it, and the bottom strip covers part of the summary. Workable for the planner (a desktop tool), but the guest page (Hindi + English, phone first) does not exist yet and is in the demo script at 2:35.

### Smaller points
- Table 6 is empty (0 of 8, a spare from the layout solver's 10% slack) and is drawn as a faded ring with no explanation.
- Landmark labels (Veg, Jain, Non-veg, Washrooms, DJ) are about 5 px at 1440.
- The legend explains seven swatches; a better glyph needs fewer.

## What to keep
- The copy on the landing page and the "Why here" sentences in the guest inspector.
- The to-scale geometry, dimension lines and scale bar.
- The live mini floor plan on the landing page.
- The three-stage story (warmth, then families, then comfort, then checked) and the replay scrubber.
- Deep links (`?table=`, `?guest=`): good for the video.
