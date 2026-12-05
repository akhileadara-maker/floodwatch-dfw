# Demo video: outline + key numbers (at most 4:00, aim for 3:40)

This is an outline, not a script to read word for word. Put it in your own words.
Every number below comes from a file in `outputs/` (named in the table at the end).
**One unit for every headline number: floods.** A "flood" here means one time a gauge's
water rose past its high-water line (the scored "onset"). Say it once at the start and use
it everywhere. Lead with these, not crossings: gauges are what was actually measured.

## Outline (3:40)

**0:00–0:20 — The problem**
- Show: a photo or clip of a flooded low-water crossing (one you're allowed to use).
- Say: most Texas flood deaths happen in vehicles, often at creek crossings. The sign
  says "Turn Around, Don't Drown," but nothing tells drivers *which* crossing is about to
  go under, or *when*.

**0:20–0:45 — The idea**
- Show: the Live map with the red "Never drive into water" banner visible.
- Say: USGS gauges measure creek levels every 15 minutes. If a model can see a creek is
  about to hit high water, every low-water crossing on that creek can be flagged before
  the water gets there.

**0:45–1:10 — How it works (keep it short)**
- Show: `outputs/p4_feature_importance.png` for a few seconds.
- Say: 10 years of DFW data, 39 gauges, a gradient boosting model that steps every 15
  minutes and forecasts 1, 2 and 3 hours ahead. (The chart is from the first, hourly
  version: its strongest signal was how fast the creek rose in the last hour.)
- Say the rule: *every setting was chosen on 2024–25 data; the 2022 storm was the final
  exam, never used to choose.*

**1:10–2:05 — The proof: August 2022, replayed (the core)**
- Show: the app on **Replay**, press Play. The rain (blue) arrives and crossings turn
  yellow, orange, red.
- Say: the model never saw this storm, and at each step it only knew what had happened
  so far.
- Say the headline: **it warned before 18 of the 24 floods, usually about 30 minutes
  ahead**, with 11 false alarms.
- Show: `outputs/p15_hydrographs.png`, one small-creek panel; point to the warning
  shading starting before the line crosses the threshold.

**2:05–2:40 — Does it work outside DFW? (nationwide test)**
- Show: `outputs/p8_kerr_hydrographs.png`.
- Say: the same model, not retrained, on the July 4, 2025 Guadalupe River flood in Kerr
  County: **it warned before 3 of the 5 floods, including Hunt, 45 minutes before flood
  stage.** The Kerrville gauge stopped sending data before its flood, so no model could
  have warned from it.
- Say: in Milwaukee, Wisconsin (Aug 2025): **8 of 10 floods warned.**

**2:40–3:15 — Honest limits**
- Show: `outputs/p11_latency.png`.
- Say: live USGS data is usually about 40 minutes old by the time anyone can use it.
  **Replaying 2022 with that delay, only 8 of the 24 floods are still warned in time.**
  Re-tuning the warnings for the delay (on 2024–25 data) didn't win any back: it's still
  8 of 24. This is the biggest limit, and the fix is faster data, not a fancier model.
- Say: USGS says many gauges speed up to every 15 minutes during floods. We watched 25
  gauges that were in flood across the U.S.: every one still sent its data once an hour,
  so we kept the 41-minute delay.
- Say: it misses slow big rivers (the Trinity), and crossings aren't measured, only the
  gauge on their creek.
- Optional, one sentence: the model chosen on 2024–25 actually did a bit worse on the
  2022 storm than the first version (18 vs 20 of 24), and we kept it anyway because the
  test storm isn't allowed to choose.

**3:15–3:40 — Built for safety, in English and Spanish**
- Show: click a crossing → popup with the forecast chart and "not measured directly";
  switch to Español; show the route guide avoiding a flagged crossing.
- Say: no green "safe" color anywhere; unknown means unknown; the route is a guide, never
  a safe route. End on the banner: **Never drive into water. Turn Around, Don't Drown.**

## Key numbers

| What | Number | Source file |
|---|---|---|
| **Aug 2022: floods warned in advance** | **18 of 24** (6 missed) | `outputs/p15_headline.json` (`event`) |
| Aug 2022: median warning time | 30 min (mean 44 min when warned) | same |
| Aug 2022: false alarms | 11 | same |
| Aug 2022: gauges with missed floods | Trinity at Dallas, Trinity below Dallas, W Fk Grand Prairie, E Fk Crandall, Mountain Ck, Turtle Ck | same |
| First model (Round 1, hourly), same scoring | 20 of 24, 8 false alarms | same (`round1_hourly_model_same_scoring`) |
| 2024–25 validation | 253 of 321 floods warned; 3.09 false alarms per gauge per year | same (`validation`) |
| Validation score (CSI) that chose the model | 0.467 vs 0.393 for the first model | `outputs/p12_experiments.md` |
| **Kerr County, Jul 2025: floods warned** | **3 of 5** (2 false alarms) | `outputs/p8_kerr_summary.json` |
| Guadalupe at Hunt | warned 45 min before flood stage | same |
| Kerr gauges that kept reporting during the flood | 25 of 30 (4 gaps, 1 no data) | same |
| **Milwaukee, Aug 2025: floods warned** | **8 of 10** (6 false alarms) | `outputs/p8_milwaukee_summary.json` |
| Live USGS data age (median / 90th percentile) | 41 min / 66 min (15.5 h of polling, 36 gauges) | `outputs/p11_latency.json` |
| **Aug 2022 with that delay** | **8 of 24 floods** warned in time at 41 min; 4 of 24 at 66 min | same |
| Warning sensitivity re-tuned for the delay (on 2024–25 only) | same setting wins; Aug 2022 still 8 of 24, 11 false alarms | `outputs/p17_delay_tuning.json` |
| Gauges watched while in flood (Dec 5, 2026) | 25 (8 in major flood); all sent data hourly, none every 15 min; data age median 46 min | `outputs/p18_flood_transmission.json` |
| City of Dallas crossing-sensor feed age | median 9 min (refreshes every 15 min); no history kept | `outputs/p16_dallas_frws.json` |
| Low-water crossings in the DFW box | 937 | `data/processed/crossings.csv` |
| Trusted crossings whose gauge flooded / warned first | 166 / 80 | `outputs/p15_headline.json` (`crossings`) |
| Strict check (all data, cleaning and thresholds from before Aug 10, 2022) | validation CSI 0.464 vs 0.467 | `outputs/p15_headline.json` (`strict_check`) |
| Six other big storms, each left out of training | 70 of 97 floods warned | `outputs/p10_storm_holdout.json` |
| Training data | 2015–2025, 3,703,791 gauge-hours | `outputs/p3_dataset_summary.txt` |
| Biggest creek rise in the 2022 storm | W Fk Trinity at Greenbelt Rd: 29.9 ft | Phase 1 output (`p1_gauges.py`) |

## Things to have open before recording

1. The app running (`npm run build && npm run start` in `app/`, or the Vercel link), on
   the Replay tab at the start of the timeline. A second tab with `/?lang=es`.
2. A route already tried once in the route guide (the free routing server can be slow on
   the first request).
3. `outputs/p15_hydrographs.png`, `outputs/p8_kerr_hydrographs.png`,
   `outputs/p11_latency.png`, `outputs/p4_feature_importance.png`.
4. `outputs/p5_event_animation.gif` as a backup if the app misbehaves while recording
   (it shows the first, hourly model).
