# Design brief: three directions for Shaadi Seating

Each direction is a full redesign of the planner screen, with a landing hero below it, in `docs/design/tiles/direction-{a,b,c}.html` (open in a browser; fonts load from Google Fonts). All three use the real demo data: Sharma × Verma, 146 guests, 18 tables on a 36 m x 28 m lawn, two heaters, Table 3 selected.

## What all three share

These come from the audit and apply whichever direction is picked.

- **The map is the largest thing on screen.** At 1440 x 900 the room is drawn 740 to 900 px wide (now 680); at 1024 x 768 it is 580 to 630 px (now 390). No card inside a panel.
- **Warmth is a 0 to 3 scale, not warm/unheated.** Lightness changes at every step, so it reads in greyscale and with colour-blindness, and the table number on each step passes WCAG AA (4.5:1 or better, measured below). Every direction adds a second cue that doesn't depend on colour (pips, contour numbers, or a printed legend).
- **Need is shown by shape, not colour.** Each chair is one guest: a diamond or square for tier 1 (80+, baby, unwell, pregnant), a large filled dot for tier 2 (65+ or a walking aid), a small dot for everyone else, a dashed or crossed mark for an empty chair.
- **One colour, one meaning.** Separate colours for warmth, met/unmet, bride/groom, and selection. None is reused. Bride/groom colour appears only in the "Side" lens and on side tags.
- **Labels never go below about 11 px on screen.** Seat counts like `10/10` are removed from the map (the chairs show occupancy) and live in the inspector.
- **The other tables dim when one is selected.** Keep-apart rules are drawn on the map as a dashed line from one guest to the other.
- **The decision log is readable.** Table names, not zone IDs. A kind label (LAYOUT, HEAT, STAGE, MOVE, VERIFY). The objective vector sits behind "Details".
- **Stage results are worded so the numbers agree.** "Families" reports its own score (725); "143 of 144 know someone" belongs to the Comfort stage, which is where it reached its final value. That removes the 139 vs 143 conflict from the audit.
- **A slot for "Venue" mode** next to Plan and Tables in the top bar, for the coming venue editor.
- **Motion only when something changed:** a guest moves (their chair slides along the path, 400 ms, with a reason tag for 2 s), a stage locks (its chip fills once), a heater fails (its light fades over 800 ms and the tables around it step down a warmth level). Nothing moves on load except the replay. `prefers-reduced-motion` swaps movement for instant changes.

Contrast figures below were computed with the WCAG 2.1 formula. In every direction ink-3 sits between 4.3:1 and 4.9:1, so it is for hints and timestamps only, never for text a user must read.

---

## Direction A: Night lawn

**Mood.** The lawn at 1:10 AM during the pheras. The ground is dark blue-green, and the heaters are the only light on the map, so warmth is literally the bright part of the picture. Calm, exact, a little cinematic. It opens the demo video on the problem (cold night, scarce heat) before a word is said.

**Layout.** The map runs full bleed behind everything. A thin top bar holds the event, the mode switch (Plan / Venue / Tables), "Colour by" (Warmth / Side / Family) and layers. The right column holds the inspector over the decision log. The four stage chips sit in one strip under the map.

**Palette.**

| Role | Hex | Notes |
|---|---|---|
| Ground (page, map) | `#15232B` | the lawn |
| Floor inside walls | `#1A2A33` | |
| Panel | `#1C2D36`, raised `#243843` | |
| Line | `#34505E` | |
| Ink / ink-2 / ink-3 | `#EEF2F1` / `#A8B9BE` / `#7D9197` | 14.2:1, 7.9:1 on ground |
| Warmth 0 | `#2B3E48`, label `#EEF2F1` | 9.9:1 |
| Warmth 1 | `#6B5A33`, label `#F7EBD0` | 5.7:1 |
| Warmth 2 | `#C7862A`, label `#1A1408` | 6.0:1 |
| Warmth 3 | `#F6C66A`, label `#1A1408` | 11.5:1 |
| Heater light (reach only) | `#FFB547` | radial, 6 m |
| Met / unmet | `#7BD389` / `#FF8A76` | 7.8:1 and 6.2:1 on panel |
| Bride / groom | `#E58BC8` / `#69B7E0` | 6.0:1 and 6.4:1 on panel |
| Selection | `#FFFFFF` ring | |

Warmth luminance rises 0.044, 0.107, 0.294, 0.610: each step at least 1.6x the one before.

**Type.** Anek Devanagari (variable width and weight, Devanagari included), one family for everything.
- Display 50/52, weight 700, width 108% (landing headline)
- Title 26/29, 700 (inspector title)
- Body 15/22, 400; small 13/18, 400
- Labels 13/16, 600; log kind labels 11/13, 700, width 85%
- Map labels in SVG units: table number 7 dm (15 px at 1440, 12 px at 1024), width 90%
- Numbers tabular wherever they line up.

**Density.** Medium. 8 px spacing unit. Panels have 14 to 16 px padding.

**Radius, border, shadow.** Panels 10 px, controls 6 px, tags 3 to 4 px. No borders on panels; separation comes from the panel colour against the ground. Rules inside panels are 1 px `#34505E`. No shadows at all.

**Motion.** Heater light is the motion budget: it fades out when a heater fails and back in when it returns. Guest moves slide along the floor. A stage chip's left bar fills once when it locks.

**Anchors.** Felt's canvas UI and full-screen map (https://felt.com); Google Maps / Mapbox night styles for a dark ground with light data; Flightradar24 (live objects on a dark map); the Lichess eval bar for the stage strip; Teenage Engineering for small precise labels.

**Risks.** Long inspector text is harder on dark; keep it short. Printed exports and place cards must use a light variant. The "near-black with one bright accent" look is a common default; it is avoided here because the ground is a blue-green with three panel steps, and the warm colour carries a single meaning (heat), but the risk should be named.

---

## Direction B: Block print

**Mood.** A printed order of ceremonies on white cotton: indigo ink, turmeric for heat, petal-shaped chairs so a full table reads as a flower. Warm and Indian without mandalas or paisley. Feels like something a planner would print and hand to the caterer.

**Layout.** Top bar, then the four stages as a horizontal "programme" with a Replay button, then map (left) and a place card (right, indigo double rule), then the decision log as a band along the bottom in two columns of three.

**Palette.**

| Role | Hex | Notes |
|---|---|---|
| Paper / surface | `#FBFAF8` / `#FFFFFF` | cool white, not cream |
| Line / line-2 | `#E2DED6` / `#CBC5B8` | dashed rules |
| Ink (neel) / ink-2 / ink-3 | `#1F2B57` / `#545B78` / `#6E7390` | 13.1:1, 6.4:1 on paper |
| Warmth 0 | `#F1F4F8`, label `#1F2B57` | 12.3:1 |
| Warmth 1 | `#F5D88A`, label `#1F2B57` | 9.8:1 |
| Warmth 2 | `#E0A030`, label `#1F2B57` | 6.0:1 |
| Warmth 3 | `#9A4F0E`, label `#FFFFFF` | 6.0:1 |
| Heater bands | `#E0A030` at 16 / 22 / 30% | 6 / 4 / 2 m |
| Met / unmet | `#2F6B3A` / `#A8321F` | 6.4:1 and 6.7:1 |
| Bride / groom | `#B02C6E` (rani) / `#136F78` (peacock) | 6.1:1 and 5.9:1 |
| Selection | indigo double ring | |

Warmth luminance falls 0.90, 0.70, 0.41, 0.13.

**Type.** Tiro Devanagari Hindi for titles, table numbers and the landing headline (a book serif with matching Latin and Devanagari); Hind (Indian Type Foundry) for UI and body.
- Display 60/61 Tiro (landing)
- Title 32/32 Tiro; section 17/20 Tiro
- Body 15/22 Hind 400; small 13/18 Hind; labels 14 Hind 600
- Map: table number 7.4 dm Tiro; landmark labels bilingual (Stage मंच, Veg शाकाहारी)

**Density.** Medium-low. More white space, fewer panels.

**Radius, border, shadow.** Zero radius throughout (printed edges). 1 px rules, dashed inside lists, solid indigo to frame the place card (double rule: border plus outline 3 px apart). No shadows.

**Motion.** A stage seal fills when it locks. Moves: the petal slides to its new table. Heater failure: the turmeric band fades.

**Anchors.** Sanganeri and Bagru block print (indigo, madder, turmeric on cotton); Stripe Press (https://press.stripe.com) for type carrying the identity; Indian Type Foundry (https://www.indiantypefoundry.com) and Tiro Devanagari; modern Indian wedding stationery (programme cards, bilingual names).

**Risks.** The map gets less room (about 580 px wide at 1024) because the programme and log bands take height. Light, airy screens look quieter on video. Bilingual labels must be correct Hindi; get them checked.

---

## Direction C: Site drawing

**Mood.** An architect's sheet for the lawn plus a run board for the solver. Hatched stage, dimension strings, heat drawn as contour lines numbered 3, 2, 1 like elevations, a title block with the plan hash. Says "rigorous" before anything else, and makes determinism visible (the hash is on the drawing).

**Layout.** Dark top bar. Left: the drawing sheet with a legend in the margin and a title block (drawing, scale 1:200, plan hash). Right column: the selected table as a numbered schedule (seat numbers match numbers drawn beside the chairs), then the run as a Gantt of the stages over 27 s, then the decision log.

**Palette.**

| Role | Hex | Notes |
|---|---|---|
| Sheet / surface | `#F5F7F6` / `#FFFFFF` | |
| Grid / line | `#DCE3E0` / `#C9D2CF` | |
| Ink / ink-2 / ink-3 | `#17201F` / `#4D5A58` / `#6B7876` | 15.5:1, 6.7:1 |
| Warmth 0 | `#FFFFFF`, label `#17201F` | 16.6:1 |
| Warmth 1 | `#FBE0A0` | 12.9:1 |
| Warmth 2 | `#F2AC45` | 8.5:1 |
| Warmth 3 | `#D46E17` | 4.8:1 |
| Heat contours | `#B5651A` lines, labels `#8A4A0C` | |
| Met / unmet | `#1E7B4F` / `#C0262D` | 5.2:1 and 5.9:1 |
| Bride / groom | `#8E3A8A` / `#2B63B0` | 6.7:1 and 6.0:1 |
| Run bars | `#17201F`; proven-best and checked `#1E7B4F` | |

Warmth luminance falls 1.00, 0.76, 0.49, 0.25.

**Type.** IBM Plex Sans + IBM Plex Sans Devanagari for UI; IBM Plex Sans Condensed for dimensions, seat numbers, times and log kinds.
- Display 46/49, 600 (landing)
- Title 18/22, 600; body 14/20; table rows 13/18
- Condensed labels 11.5 to 12.5, 500 to 600
- Map: table number 6.4 dm condensed 600; seat numbers 3.4 dm (visible only on the selected table)

**Density.** High. Small type, tight rows, lots of information per square inch, like Kite.

**Radius, border, shadow.** Zero radius. 1.5 px ink frame for the sheet and title block, 1 px rules elsewhere. No shadows.

**Motion.** Run bars grow while a stage runs and stop when it locks; log lines insert at the bottom. Guest moves draw a short dashed path. Heater failure: the contour rings for that heater erase.

**Anchors.** Architectural drawing conventions (title block, dimension strings, schedules); AWS Step Functions graph view and Vercel per-step durations for the run board; Zerodha Kite for density; Rust and Elm compiler messages for the one-line keep-apart flag.

**Risks.** Can feel cold for a wedding product. The map is about 580 to 900 px wide, same as A at 1440 but with a white sheet that looks busier on video. The schedule table is less friendly than a grouped list.
