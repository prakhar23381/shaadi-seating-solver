# Recommendation

## Pick Direction A, Night lawn, and take two things from C

Pick A. The product's main idea is that warm seats are scarce and go by need. In A, warmth is the only light on the map, so a viewer understands the problem from the first frame of the video without reading anything, and the two big moments in the demo script become visible: when a heater fails, its light goes out and the tables around it change colour. It also gives the map the most room of the three (about 900 px wide at 1440, 630 px at 1024) and moves away from the admin-template look completely. Anek Devanagari is one variable family that covers display, UI, condensed map labels and Hindi, which keeps the font setup simple.

From Direction C, take:
1. **The run bars**: each stage as a bar on a 0 to 27 s axis, with proven-best in the "met" colour. It shows "watch the machine think" in one glance and fits in the stage strip.
2. **The plan hash on the map** (a small title-block corner: scale and hash). It makes "same inputs, same plan" visible in every frame and sets up the Reproduce beat.

From B, nothing is needed for the planner; its bilingual landmark labels are worth reusing on the guest page.

Risks to manage: keep inspector text short on the dark ground; printed exports, place cards and the caterer lists need a light variant (C's palette works well for print).

## Tokens (CSS variables, to replace the `:root` block in `web/src/index.css`)

`web/` uses plain CSS with variables, no Tailwind, so the tokens are a variables block. Names keep the current ones where the meaning is the same (`--bg`, `--surface`, `--ink`, `--ink-2`, `--ink-3`, `--line`, `--radius`) so most existing rules keep working.

```css
/* Shaadi Seating, Direction A: Night lawn.
   One colour, one meaning: warmth scale, heater light, met/unmet, bride/groom, selection. */
:root {
  /* surfaces */
  --bg: #15232B;            /* the lawn: page and map ground */
  --floor: #1A2A33;         /* inside the venue walls */
  --surface: #1C2D36;       /* panels */
  --surface-2: #243843;     /* raised control, pressed tab */
  --line: #34505E;
  --line-2: #4B6672;        /* landmark outlines */
  --wall: #5E7A86;
  --grid: #20343E;
  --grid-major: #2A414C;

  /* text */
  --ink: #EEF2F1;           /* 14.2:1 on --bg */
  --ink-2: #A8B9BE;         /* 7.9:1 */
  --ink-3: #7D9197;         /* 4.9:1 on --bg, 4.3:1 on --surface: hints and timestamps only, never essential text */

  /* warmth 0-3 (table tops); label colours pass AA on each step */
  --w0: #2B3E48; --w0-ink: #EEF2F1;   /* 9.9:1 */
  --w1: #6B5A33; --w1-ink: #F7EBD0;   /* 5.7:1 */
  --w2: #C7862A; --w2-ink: #1A1408;   /* 6.0:1 */
  --w3: #F6C66A; --w3-ink: #1A1408;   /* 11.5:1 */
  --heat: #FFB547;          /* heater light and reach, nothing else */

  /* status, never reused */
  --met: #7BD389;
  --unmet: #FF8A76;

  /* side, only in the Side lens and side tags */
  --bride: #E58BC8;
  --groom: #69B7E0;

  /* need tiers are shapes, not colours */
  --chair-need: #FFFFFF;    /* diamond = tier 1, large dot = tier 2 */
  --chair: #8FA3AA;         /* small dot = everyone else */
  --select: #FFFFFF;

  /* type: one variable family with Devanagari */
  --font: "Anek Devanagari Variable", "Anek Devanagari", "Noto Sans Devanagari", system-ui, sans-serif;
  --fs-display: 50px;  --lh-display: 52px;   /* landing only */
  --fs-title: 26px;    --lh-title: 29px;
  --fs-body: 15px;     --lh-body: 22px;
  --fs-small: 13px;    --lh-small: 18px;
  --fs-kind: 11px;                            /* LAYOUT / STAGE / MOVE / VERIFY */
  --fw-regular: 400; --fw-label: 600; --fw-strong: 700;
  --wdth-display: 108%; --wdth-map: 90%; --wdth-kind: 85%;

  /* shape: no borders on panels, no shadows anywhere */
  --radius: 6px;            /* controls */
  --radius-panel: 10px;
  --radius-tag: 3px;
  --space: 8px;

  /* motion: only when something changed */
  --move-ms: 400ms;         /* a guest's chair slides to the new table */
  --tag-ms: 2000ms;         /* reason tag stays this long */
  --heater-ms: 800ms;       /* heater light fades out on failure */
  --ease: cubic-bezier(0.2, 0, 0, 1);

  font-family: var(--font);
  font-size: var(--fs-body);
  line-height: var(--lh-body);
  color: var(--ink);
  background: var(--bg);
  -webkit-font-smoothing: antialiased;
}
@media (prefers-reduced-motion: reduce) {
  :root { --move-ms: 0ms; --heater-ms: 0ms; }
}
```

Font package: `@fontsource-variable/anek-devanagari` (5.3.1 on npm; includes the Devanagari subset). Import it in `main.tsx` in place of the Mukta and Rozha One imports.

## The five changes that most improve the demo for the least work

In order. Each is a contained change to existing files; none needs new data.

1. **Make the map the screen** (`Planner.tsx`, `index.css`). Drop the white card and grey gutter; the canvas fills the area between the top bar and the right column. The guest tree becomes a search box in the top bar plus an overlay list that opens on demand. Move "Floor plan / Tables" and the layer toggles into the top bar with "Venue" next to them. This alone takes the room from 11% to about 45% of the screen at 1024 px.

2. **Night palette and the 0 to 3 warmth scale** (`index.css`, `Venue.tsx`). Swap the tokens above. Fill each table top with `--w0`..`--w3` from `model.warmth` (already computed, currently collapsed to yes/no). Draw heater reach as the real 2/4/6 m bands with a radial light. Stage, DJ, counters and washrooms become outlines. The stage stops being the heaviest object.

3. **Turn the solver log into the decision timeline** (`SolveStory.tsx`, plus a small formatter in `lib/replay.ts`). Always visible in the right column, last 6 to 8 events, each with a kind label and time; replace `Z07` with "Table 7" when rendering; show LAYOUT and HEAT events (the best story) instead of filtering by phase; hide the objective vector behind "Details". Reword the stage chips: Families shows its score (725), Comfort shows "143 of 144 know someone". Add duration bars per stage (from Direction C).

4. **New table glyph** (`Venue.tsx`). Chairs by need tier as shapes (diamond, large dot, small dot, dashed empty), baby as a small dot beside a lap; remove the 4 px `10/10` count; table number at least 11 px on screen; dim other tables when one is selected or searched; "spare" under the empty table; keep-apart drawn as a dashed `--unmet` line between the two guests' chairs.

5. **Table inspector: who sits here and why** (`Inspector.tsx`, a helper in `lib/plan.ts`). Group guests by household, sorted by need; show need marks and ages; list must-together and kept-apart ties (`model.links` already has them); add "Why not another warm table": for each other warm table, say whether it is full and how many guests there need warmth, and for warmth-1 tables say they are too cold for tier 1. Lead with one line: "Warm seats went by need: 7 of the 10 here are 65+, unwell or 80+."

Next after these (not in the five): the landing hero from the tile (full-bleed night map, the headline over it, the stats as three lines), and a light print variant for exports.
