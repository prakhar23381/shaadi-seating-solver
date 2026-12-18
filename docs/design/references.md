# References: one thing to take from each

Each entry gives the URL, a screenshot if one could be taken without signing in (in `docs/design/refs/`), the one thing to take, and the audit item it fixes (numbers refer to `audit.md`). Several sites block headless browsers (Lichess and F1 returned bot or cookie walls) or need a login (Felt maps, Mapbox Studio, Social Tables, Prismm, Kite); for those the entry is from the public docs and product knowledge, and says so.

## 1. Canvas first, where the map is the product

| Reference | Screenshot | Take this | Fixes |
|---|---|---|---|
| Felt, https://felt.com and https://help.felt.com/getting-started/tour-the-interface | `refs/felt.png` (marketing page) | The map runs edge to edge and every control floats on it in small panels; a full-screen mode hides the interface. Their landing page also has a thin instrument strip (`LAT 37.8085 N  ZOOM 11.0  3 km` scale) above the nav: a cheap way to say "this is a measured drawing". | 2, 8, 11 |
| tldraw, https://www.tldraw.com | `refs/tldraw.png` | One compact tool bar at the bottom centre, style panel only when something is selected, nothing else on screen. The canvas owns the window. | 2, 8 |
| Figma (desktop app, no screenshot) | none | The right panel shows properties of the selection only, and is empty when nothing is selected. Mode switch (Design / Prototype / Dev) lives in the top bar, which is where our "Plan / Venue / Tables" switch should go. | 7, 8 |
| Google Maps / Mapbox (no screenshot, logged in) | none | Level of detail by zoom: at room scale show table numbers and warmth; zoom in and names appear on chairs. Labels never shrink below about 11 px; they disappear instead. | 2 |
| Prismm (formerly AllSeated, Cvent since 2025), https://prismm.com/events/event-floor-plan-software ; Social Tables (Cvent) | none (demo behind a form) | Colour-coded tables by assignment and a background floor-plan image under the drawing. Confirms the coming venue editor (image upload, drag landmarks) matches industry practice. What to avoid: their maps are dense icon clip-art; ours should stay a drawing. | 8 (venue mode) |

## 2. Glyphs and maps for dense spatial data

| Reference | Screenshot | Take this | Fixes |
|---|---|---|---|
| Ticketmaster interactive seat map, https://blog.ticketmaster.com/interactive-seating-chart/ ; SeatGeek, https://seatgeek.com/blog/understanding-seatgeeks-interactive-seat-maps-features-you-might-be-missing | none | Sections first, seats on zoom; the hovered section stays full colour and everything else dims. Apply to search and selection: dim the other 17 tables, don't just outline the chosen one. | 2, 7 |
| seatmap.pro guidance, https://seatmap.pro/blog/top-5-mistakes-in-mobile-app-design-in-seating-charts/ | none | Don't print a label on every seat; show row or section labels and reveal seat labels on zoom. | 2 |
| Airline seat maps (IndiGo, Air India web check-in) | none | Seat state by shape and fill, not only colour (taken = filled, free = outline, extra-legroom = wider). Use shape for need tier on each chair. | 3, 5 |
| Cividis colour map (Nuñez, Anderton and Renslow, PLOS ONE 2018), https://pmc.ncbi.nlm.nih.gov/articles/PMC6070163 | none | A sequential scale whose lightness rises steadily is readable with colour-vision deficiency. The 0 to 3 warmth scale should rise in lightness (or fall, on a dark ground) at every step, so it still works in greyscale. | 3, 5 |
| Observable Plot small multiples / Flourish | none | Same glyph repeated at the same scale invites comparison. The "Tables" tab should be 18 small table glyphs in a grid, not a text table. | 7 |

## 3. Watching the machine think

| Reference | Screenshot | Take this | Fixes |
|---|---|---|---|
| Lichess analysis board, https://lichess.org/analysis (blocked headless; described from use) | none | The eval bar beside the board plus the evaluation graph under the move list: one number over time, and you can click any point to jump the board there. For us: a small "score over time" strip per stage, clickable to scrub the map. | 1 |
| AWS Step Functions graph view (console) | none | Each state lights up as it runs: grey, then blue with a spinner, then green. Use this exact progression for the four stage chips (waiting, working, locked, checked). | 1 |
| GitHub checks / Bitrise grouped logs, https://discuss.bitrise.io/t/build-log-grouping/22223 | none | Logs grouped by step, finished steps collapsed to one summary line with a duration; expand for detail. Our log: one group per stage, the lock line as the group summary. | 1 |
| Vercel build logs, https://vercel.com/docs/deployments/logs | none | Each step shows its own duration; the total is the sum. Show "Warm seats: 0.1 s, proven best", "Families: 14 s, best in time budget". | 1, 6 |
| F1 live timing (blocked by a cookie wall) | none | The timing tower: a fixed-order list where each row changes in place and the change flashes once. Use for the three goal rows: the number updates in place, flashes on improvement. | 1 |

## 4. "Why" panels

| Reference | Screenshot | Take this | Fixes |
|---|---|---|---|
| Elm, "Compiler errors for humans", https://elm-lang.org/news/compiler-errors-for-humans | `refs/elm-errors.png` | Lead with the specific thing, in a sentence, then show the evidence, then a hint. For a conflict: "Bua and Mausi must be kept apart, but both are pinned to Table 2." then the two pins, then "Unpin one of them". | 7 |
| Rust compiler diagnostics | none | Labelled underlines pointing at the exact spans, with a primary and secondary label. For the inspector: draw a line from the reason to the guest it is about on the map. | 7 |
| Stripe Radar risk insights, https://docs.stripe.com/radar/reviews/risk-insights | none | A short list of signals, each with a small badge showing how much it contributed, and "Show all" for the rest. For "why here": show the 2 or 3 reasons that decided the seat, with the objective term each one moved, and hide the rest behind "All reasons". | 7 |
| Linear issue sidebar, https://linear.app | `refs/linear.png` | Properties as label/value rows in small type, with the title large above them. Good model for the table inspector header (warmth, seats, sides, step-free). | 7, 10 |

## 5. Landing pages for serious tools

| Reference | Screenshot | Take this | Fixes |
|---|---|---|---|
| Linear, https://linear.app | `refs/linear.png` | The product screenshot is the hero, full width under a short headline. No split layout. | 11 |
| Raycast, https://www.raycast.com | `refs/raycast.png` | One centred line and one action; the product does the rest of the talking further down. (We should not copy the dark glow look.) | 11 |
| Notion Calendar, https://www.notion.com/product/calendar | `refs/notion-calendar.png` | The real interface at a readable size, with real-looking data, not an abstract illustration. | 11 |
| Railway, https://railway.com | `refs/railway.png` | The architecture shown as the product's own canvas (services as nodes) instead of a five-column feature row. Our AWS section could reuse the Step Functions-style stage strip. | 11 |
| Stripe Press, https://press.stripe.com | `refs/stripe-press.png` | Typography as the identity: one well-chosen serif at large sizes carries the whole page. | 10, 11 |
| Teenage Engineering, https://teenage.engineering | `refs/teenage-engineering.png` | Small, precise labels and line icons next to large objects; precision as personality. | 10 |

## 6. Indian visual language without clichés

| Reference | Screenshot | Take this | Fixes |
|---|---|---|---|
| Razorpay Blade, https://blade.razorpay.com | `refs/razorpay-blade.png` | A product UI from India that looks like a tool, not a festival: neutral surfaces, one brand colour, strict token naming (`surface.background.gray.subtle`). Take the naming discipline for our tokens. | 5 |
| CRED NeoPOP, https://github.com/CRED-CLUB/neopop-web | none (page 404s headless) | Sharp corners and flat, solid shadows offset in one direction as a signature. Worth taking only the "one confident signature" idea, not the look. | 8 |
| Zerodha Kite, https://zerodha.com/products/kite | `refs/zerodha-kite.png` | Dense numbers, small type, almost no decoration, and still friendly. Proof that an Indian audience trusts a quiet tool. | 10 |
| Sanganeri and Bagru block print (indigo, madder red, turmeric, iron black on undyed cotton) | none | A real, regional palette with fixed meanings in the craft: use indigo as ink, turmeric for heat. Avoid paisley and mandala ornaments. | 5, 11 |
| Indian Type Foundry, https://www.indiantypefoundry.com | `refs/itf.png` | ITF made Hind and the Devanagari in many Google fonts. Hind (UI) is the safest Hindi text face on Google Fonts. | 10 |
| Tiro Devanagari Hindi, https://fonts.google.com/specimen/Tiro+Devanagari+Hindi | `refs/tiro-devanagari.png` | A book serif by John Hudson and Fiona Ross with matching Latin and Devanagari; calmer than Rozha One and reads well at text sizes. | 10 |
| Anek Devanagari (Ek Type), https://fonts.google.com/specimen/Anek+Devanagari | `refs/anek.png` | Variable width and weight with Devanagari: a condensed width fits labels on the map without shrinking them. | 2, 9, 10 |

## Font check for the guest page (Hindi + English)

| Pairing | Hindi quality | Verdict |
|---|---|---|
| Rozha One + Mukta (current) | Both good Devanagari. Rozha is heavy and only one weight. | Fine for Hindi, but Rozha's Latin looks like a generic headline face. |
| Tiro Devanagari Hindi + Hind | Excellent, designed for Hindi text. | Best for a calm, printed feel (direction B). |
| Anek Devanagari alone (variable) | Good, clear at small sizes, many widths. | Best for a dense map UI (direction A); one family covers display and UI. |
| Noto Serif / Sans Devanagari | Very good coverage, neutral. | Safe fallback; little character. |
| IBM Plex Sans Devanagari | Good, engineered feel. | Fits a technical direction (direction C). |
| Yatra One | Decorative, calligraphic. | Only for a single word or the wordmark; not for text. |

Note: the guest page must load the Devanagari subset of whichever face is chosen; `@fontsource` packages include it.
