# FloodWatch DFW: Review

Everything in this project, explained so you can defend it to a judge. Every number here
came from code that was actually run; the file it came from is named next to it.

---

## 1. Overview

FloodWatch DFW predicts which low-water road crossings in Dallas-Fort Worth are about to
flood, 1 to 3 hours before they do. It reads 15-minute water levels from 39 USGS stream
gauges and hourly rain from 10 airport weather stations. A gradient boosting model, trained
on 10 years of history (3.7 million gauge-hours), predicts how much each creek will rise in
the next 1, 2 and 3 hours. If a creek is predicted to pass its high-water threshold, every
crossing tied to that creek gets a warning. To test it honestly, we replayed the August
21-22, 2022 Dallas flash flood hour by hour. The model had never seen that storm, and it
only got the data that existed at each moment. It warned ahead of 19 of the 23 times a
gauge crossed its threshold, usually about 1 hour ahead, with 9 false alarms. The web app
shows a live risk map, a replay of the 2022 storm, current NWS warnings and an alert
sign-up (the text messages themselves are a stub).

---

## 2. Each phase

### Phase 1: Find the gauges and look at the 2022 storm

**What it does:** asks the USGS Water Data API for every gage-height sensor (parameter
`00065`) inside the DFW box (longitude -97.6 to -96.4, latitude 32.5 to 33.2), keeps the
stream gauges, downloads August 20-25, 2022 for each one, and plots them together.

**Files:** `pipeline/config.py` (all settings), `pipeline/usgs.py` (API client with a disk
cache), `pipeline/p1_gauges.py`. Output: `data/processed/gauges.csv`,
`outputs/p1_event_all_gauges.png`.

**How it works:**
- The new USGS API (`api.waterdata.usgs.gov/ogcapi/v1`) has "collections." We use
  `time-series-metadata` to find which sensors exist, `monitoring-locations` for names and
  locations, and `continuous` for the 15-minute readings.
- The parameter names were checked in the API's own OpenAPI document before writing code:
  `bbox`, `parameter_code`, `monitoring_location_id`, `time`, `limit` (max 10,000),
  `properties` and `skipGeometry`. Long answers come in pages, linked by a `next` link.
- Every response is saved to `data/raw/http_cache/`, named by a fingerprint (SHA-1 hash) of
  the URL. Asking again reads the file instead of the internet.
- The chart plots each gauge's rise above its own normal level (its median on Aug 20), so
  a creek at 2 ft and a river at 70 ft fit on one chart.

**Results:** 50 gage-height series in the box → 48 stream gauges → 40 recorded the storm.
Biggest rises: West Fork Trinity at Greenbelt Rd 29.9 ft, Trinity River at Dallas 26.3 ft,
Trinity below Dallas 26.0 ft. Only 13 of the 48 gauges have an official NWS flood stage.

**What to tell a judge:** "I used the new USGS API, not the old one that's being shut
down. In August 2022, DFW creeks rose up to 30 feet in about a day."

### Phase 2: Rainfall, crossings, and matching each crossing to a gauge

**What it does:** downloads radar rainfall for the storm, gets every low-water crossing,
and decides which gauge "speaks for" each crossing.

**Files:** `pipeline/p2_rain_crossings.py`, `pipeline/rain_asos.py`. Outputs:
`data/processed/crossings.csv`, `data/processed/mrms_event.npz`,
`outputs/p2_event_rain_map.png`, `outputs/p2_radar_vs_raingauge.csv`.

**How it works:**
- **Crossings:** the Texas Geographic Information Office keeps a statewide inventory of
  low-water crossings. Inside the DFW box there are **937**: 562 "Bridge Class," 365
  vented fords, 6 pedestrian crossings and 4 unvented fords.
- **Radar rain:** NOAA MRMS is a 1-km grid of hourly rain made from radar and rain gauges,
  stored free on Amazon's cloud. We downloaded 143 hourly grids for Aug 20-25, 2022 (one
  hour, Aug 25 22:00 UTC, is missing). The biggest 6-day total in the box was
  **15.30 inches**.
- **Airport rain:** hourly rain from 14 airport weather stations (ASOS). FTW (Meacham) had
  the most: 9.69 inches. Radar and the airport gauges agreed only moderately, with a
  correlation of 0.64. Some airport gauges clearly failed. Alliance (AFW) read 0.00 inches
  while radar showed 4.02.
- **Matching a crossing to a gauge** uses the USGS NLDI river-network service. For each
  gauge we download the river lines going downstream (60 km) and upstream (30 km). A
  crossing within 150 m of one of those lines is "on that gauge's river network":
  - `gauge_upstream`: the crossing is downstream of the gauge, so the gauge sees the water
    first (best case).
  - `gauge_downstream`: the crossing is upstream of the gauge, on a tributary.
  - `nearby_other_stream`: not on the same network; we use the closest gauge within 15 km.
  - `none`: nothing close.
- **Match quality:** "good" = same river network and same stream name; "fair" = same
  network, different name; "weak" = not on the same network.

**Results:** match types: 627 nearby_other_stream, 252 gauge_downstream, 29 gauge_upstream,
29 none. Quality: **47 good, 234 fair, 656 weak.**

**What to tell a judge:** "Crossings don't have sensors, so I used the river network to
find which gauge is on the same water. Only 281 crossings have a good or fair match, and I
report results separately for those."

### Phase 3: Ten years of history, features and targets

**What it does:** downloads hourly history from 2015-01-01 to 2025-11-01 and turns it into
a table where each row is one gauge at one hour.

**Files:** `pipeline/p3_download_history.py` (downloads), `pipeline/features.py` (feature
math), `pipeline/p3_build_dataset.py` (cleaning, splits, thresholds). Outputs:
`data/processed/dataset.parquet`, `data/processed/thresholds.csv`,
`outputs/p3_dataset_summary.txt`, `outputs/p3_rain_station_qc.csv`,
`outputs/p3_stuck_sensor_qc.csv`.

**How it works:**
- 15-minute readings become hourly: the value labeled 14:00 is the last reading at or
  before 14:00. Rain labeled 14:00 is the rain that fell from 13:00 to 14:00.
- **Cleaning:**
  - Rain stations whose average yearly rain is under 70% of the typical station are
    dropped. That removed ADS (7.6 in/yr), GPM (4.9), HQZ (0.0) and FWS (no data). Most
    healthy DFW stations get about 32-41 in/yr.
  - Stuck stream sensors: a stretch that doesn't move for 30 days, or stays high and flat
    for 72 hours, is removed. A gauge stuck for more than 25% of its record is dropped.
    Village Creek at Burleson was stuck at about 12.92 ft for 58% of its record, so it
    was dropped, leaving **39 gauges**.
- **Features** (inputs the model gets), all computed using only the past:

| Feature | Meaning |
|---|---|
| `stage_above_7d_min` | How far the water is above its lowest level in the last 7 days |
| `rise_1h`, `rise_3h`, `rise_6h` | How much the level changed in the last 1, 3, 6 hours (rate of rise) |
| `rain_1h` … `rain_72h` | Rain in the last 1, 3, 6, 24, 72 hours, averaged from the 3 nearest airport gauges, closer ones counting more |
| `rain_max_1h_nearby` | The heaviest last-hour rain at any of those 3 gauges |
| `up_rise_1h`, `up_rise_3h` | The biggest rise at any gauge upstream on the same river |
| `has_upstream` | 1 if the gauge has an upstream gauge (14 do) |
| `log_drainage_area` | Size of the area that drains to the gauge (big rivers rise slowly) |
| `hour_sin`, `hour_cos`, `month_sin`, `month_cos` | Time of day and season |

- **Targets** (what the model predicts): how much the level will *change* over the next
  1, 2 and 3 hours. It predicts change, not the level itself, because gauges sit at very
  different heights (White Rock Creek reads about 70 ft, Turtle Creek about 2 ft). "Rise
  of 3 ft" means the same thing everywhere.
- **No leakage.** Leakage means the model accidentally gets to peek at the future, which
  makes test scores look better than real life. We prevent it four ways:
  1. Every feature uses only time *t* and earlier (backward rolling windows, and gaps
     filled only with *older* values).
  2. The target is the only thing that looks forward, and it is never an input.
  3. The whole month around the test storm (Aug 10 – Sep 10, 2022) is removed from
     training and validation.
  4. A second model is trained only on data from *before* Aug 10, 2022 ("strict"), to
     show the main model didn't gain anything from training on later years.
- **Splits:** train = 2015 – 2023 (minus the held-out month), validation = 2024 – Oct 2025,
  test = Aug 20-26, 2022.
- **High-water threshold:** for each gauge, the level it was below 99.5% of the time in
  the training years. That's about 44 hours a year above it. We use this instead of the
  official flood stage because only 13 gauges have one.

**Results:** 3,703,791 gauge-hours. Rows with a 1-hour target: 2,816,037 train, 613,986
validation, 22,782 held out, 5,446 test. The biggest rain day in the 10 years (average of
the airport gauges) was **Aug 22, 2022: 5.46 in**. Next were Nov 27, 2015 (4.27) and
Oct 23, 2015 (4.26).

**What to tell a judge:** "I made sure the model could never see the future. The test
storm and the whole month around it were locked away, and I trained a second model only on
earlier years to prove it."

**ML math, simply:**
- *Percentile:* sort all of a gauge's hourly levels. The 99.5th percentile is the value
  that 99.5% of them fall below.
- *Inverse-distance weighting:* each rain gauge's weight is 1 ÷ (distance in km), so a
  gauge 5 km away counts 4× as much as one 20 km away. Weighted average = Σ(wᵢ·rainᵢ) ÷ Σwᵢ.
- *Why sin/cos for time:* hour 23 and hour 0 are one hour apart, but as plain numbers
  they look 23 apart. Putting the hour on a circle, (sin(2π·h/24), cos(2π·h/24)), makes
  11 PM and midnight close together.

### Phase 4: Baselines vs gradient boosting

**What it does:** trains and compares models on the same data.

**Files:** `pipeline/p4_model.py`. Outputs: `outputs/p4_model_comparison.md` and `.png`,
`outputs/p4_metrics.json`, `outputs/p4_feature_importance.png` and `.csv`,
`data/processed/models.joblib`.

**The models:**
1. **Persistence:** "the level in 3 hours = the level now." It needs no training. Every
   real forecast has to beat it.
2. **Linear (ridge regression):** predicted change = w₁·x₁ + w₂·x₂ + … + b. Training picks
   the weights w that minimize Σ(prediction − actual)² + α·Σw². The second part (α = 1.0)
   is a penalty that keeps the weights small, so the model doesn't overreact to noise.
   Features are rescaled to the same size first, so the penalty is fair to all of them.
3. **Gradient boosting** (scikit-learn `HistGradientBoostingRegressor`): a team of 400
   small decision trees. Tree 1 makes a guess. Tree 2 is trained to predict tree 1's
   *errors* (the residuals). Tree 3 predicts what's still wrong, and so on.
   Prediction = sum of (0.08 × each tree's output). The 0.08 "learning rate" means each
   tree only fixes a little, which makes the model less likely to memorize. Each tree has
   at most 31 leaves. Trees can learn "if the creek rose 2 ft last hour AND it's raining
   hard, expect a big rise." A straight line can't express that kind of if-then rule.
4. **Gradient boosting, strict:** the same model, trained only on data before Aug 10, 2022.

All gauges share one model (a "pooled" model). Small creeks learn from big rivers through
features like drainage area.

**How they're scored:** RMSE (root mean squared error): √(average of (predicted −
actual)²), in feet. Squaring makes big misses count much more than small ones. We report
it over all hours and over just the high-water hours, because those are the ones that
matter.

**Feature importance** (permutation importance): shuffle one feature's column so it
becomes random noise, and see how much worse the predictions get. The bigger the damage,
the more the model relied on it. Top 5 for the 1-hour model: `rise_1h` (0.250),
`log_drainage_area` (0.130), `stage_above_7d_min` (0.065), `rain_max_1h_nearby` (0.050),
`rain_1h` (0.039). Time of day mattered least (`hour_sin` 0.0001).

**What to tell a judge:** "Gradient boosting has the lowest error at every horizon, both
on the 2024-25 validation years and on the 2022 storm. The model trained only on older
data does almost as well, so it isn't cheating by having seen later years."

### Phase 5: The backtest (replaying August 2022)

**What it does:** walks through the storm one hour at a time. Each hour, every model
predicts the next 3 hours for every gauge using only the data available then, and the
predictions are compared with what really happened.

**Files:** `pipeline/p5_backtest.py`. Outputs: `outputs/p5_backtest_summary.json`,
`outputs/p5_gauge_table.csv`, `outputs/p5_gauge_results.csv`,
`outputs/p5_crossing_results.csv`, `outputs/p5_lead_times.png`,
`outputs/p5_backtest_hydrographs.png`, `outputs/p5_event_animation.gif`,
`data/processed/event_states.parquet`.

**Definitions** (written down before looking at results):
- **Warning:** the water is below the threshold now, and the model predicts it will be at
  or above it at some point in the next 3 hours.
- **Flood onset:** the real level crosses up through the threshold. A new onset needs at
  least 6 hours since the level was last above the threshold, so one wobble isn't counted
  twice.
- **Lead time:** how many hours before the onset the warning began, capped at 3 because
  the model only claims "within 3 hours."
- **Miss:** no warning in the 3 hours before an onset.
- **False alarm:** a stretch of warning hours where the water never reached the threshold
  within 3 hours of any of them.
- **Risk colors** (map): green = normal; yellow = elevated (the level now, or the
  predicted level, is past halfway from the 7-day low to the threshold); orange = warning;
  red = at or above the threshold now.

**Results:** see section 3.

**What to tell a judge:** "The model never saw this storm. At each hour it only knew what
had already happened, the same as if it had been running live in 2022."

### Phase 6: The web app

**What it does:** a Next.js website with a map of all 937 crossings, colored by risk.

**Files:** `app/` (Next.js 16, React 19, Leaflet maps), `pipeline/p6_export_app.py` (writes
`app/public/data/*.json`), `pipeline/p7_live.py` (live predictions), `supabase/schema.sql`.

**How it works:**
- **Replay tab:** plays Aug 21 noon → Aug 23 midnight (local time), hour by hour, using
  the backtest's risk states and the radar rain (blue).
- **Live tab:** shows the latest predictions from `p7_live.py` and active National
  Weather Service alerts for the 9 DFW counties (from `api.weather.gov`, refreshed every
  2 minutes).
  - `p7_live.py` downloads the last 8 days for each gauge and airport, builds the same
    features, and runs the model.
  - It writes `live.json`, and also writes to Supabase if keys are set. Run it on a
    schedule.
  - Last test run (Nov 30, 2026, 1 AM): 36 gauges predicted, all normal.
- **Alerts:** click a crossing → "Watch this crossing" → enter a phone number or email.
  - Sign-ups go to Supabase if it's configured, otherwise to `app/data/signups.json`.
  - `POST /api/notify` checks the latest predictions against sign-ups and "sends" a text
    message for any watched crossing at warning level or higher.
  - Texting is a stub: it prints the message to the server log.
- **Security:** in Supabase, the public can read predictions and add a sign-up, but can
  never read anyone's phone number or email (row-level security).
- **Tested:** lint, production build, and every API route against a running server.

**Safe routing (stretch goal): not built.** The core pieces work, but routing would need a
road network with travel times. It would also show routes based on a model whose
crossing-level accuracy can't be verified (see section 6). We decided a half-finished
routing feature would weaken the project more than it helps.

### Phase 7: Demo prep

`DEMO.md` has a 3-minute video outline and a table of key numbers, each with its source
file. It is not a project summary; that's yours to write.

---

## 3. Results

### Gauges
- 48 stream gauges with gage height in the DFW box; 40 recorded the Aug 2022 storm.
- **39 used** after dropping one stuck sensor; 38 had a threshold and enough data to score
  in the backtest.
- 937 low-water crossings; 281 with a good or fair gauge match.

### Model comparison (RMSE in feet, lower is better)

From `outputs/p4_model_comparison.md`:

| Model | Split | 1h all | 1h high water | 2h all | 2h high water | 3h all | 3h high water |
|---|---|---|---|---|---|---|---|
| Persistence (no change) | Validation 2024-25 | 0.211 | 1.723 | 0.372 | 3.160 | 0.503 | 4.266 |
| Linear (ridge) | Validation 2024-25 | 0.173 | 1.569 | 0.324 | 2.957 | 0.452 | 4.014 |
| Gradient boosting | Validation 2024-25 | **0.150** | **1.287** | **0.273** | **2.518** | **0.378** | **3.547** |
| Gradient boosting, pre-2022 data only | Validation 2024-25 | 0.150 | 1.293 | 0.276 | 2.537 | 0.380 | 3.567 |
| Persistence (no change) | Test: Aug 2022 event | 0.533 | 1.503 | 0.972 | 2.874 | 1.325 | 3.994 |
| Linear (ridge) | Test: Aug 2022 event | 0.392 | 1.113 | 0.818 | 2.294 | 1.193 | 3.318 |
| Gradient boosting | Test: Aug 2022 event | **0.350** | **0.966** | **0.695** | **2.005** | **0.962** | **3.021** |
| Gradient boosting, pre-2022 data only | Test: Aug 2022 event | 0.361 | 1.048 | 0.703 | 2.082 | 0.970 | 3.038 |

Validation: 613,986 rows per horizon, 2,055 high-water rows. Test: 5,446 rows, 221
high-water rows.

What this means:
- On the storm, at high water, gradient boosting's 1-hour error is 36% lower than "no
  change" (0.966 vs 1.503 ft) and 13% lower than linear (vs 1.113 ft).
- At 3 hours its error is 24% lower than "no change" (3.021 vs 3.994) and 9% lower than
  linear (vs 3.318).
- A 3-ft error 3 hours ahead is large. Flash floods are hard to predict that far out.

### Backtest: August 2022 storm (gauge level)

From `outputs/p5_backtest_summary.json`:

| Model | Flood onsets | Warned in advance | Missed | Median lead (when warned) | False alarms |
|---|---|---|---|---|---|
| **Gradient boosting** | 23 | **19** | 4 | 1 h | **9** |
| Gradient boosting, pre-2022 only | 23 | 17 | 6 | 1 h | 7 |
| Linear | 23 | 19 | 4 | 1 h | 12 |
| Persistence | 23 | 0 | 23 | – | 0 |

- **Lead times** (gradient boosting, first onset at each gauge, `outputs/p5_lead_times.png`):
  - Walnut Creek at Reno: 3 h.
  - Trinity River at Dallas and West Fork at Greenbelt Rd: 2 h.
  - Most others: 1 h.
- **Misses (4):** Clear Fork Trinity at Fort Worth (both of its onsets), Hutton Branch at
  Carrollton (its first onset) and Turtle Creek at Dallas. Turtle Creek is a small urban
  creek that jumped over its threshold within one hour.
- **False alarms (9):** Hutton Branch 3, Timber Creek 2, and 1 each at Walnut Creek at
  Reno, Marys Creek, West Fork at Fort Worth and East Fork near Forney.
- **Persistence never warns, by design.** It predicts "no change," so it can never
  predict a crossing. That's why the fair comparison is gradient boosting vs linear: same
  catches, 25% fewer false alarms (9 vs 12).

### Backtest: crossing level (gradient boosting)
- Of the 281 crossings with a good or fair match, **166** had their gauge flood during
  the storm. **157 of those 166** got a warning first: 122 with 1 hour of lead, 34 with
  2 hours and 1 with 3 hours; 9 got no warning. The linear model warned 125.
- Many crossings share one gauge, so these 166 crossings are not 166 independent tests.
  The 23 gauge onsets are the honest sample size.

### Backtest: 2024–25 validation years (how often does it cry wolf?)

| Model | Flood onsets | Caught | Missed | False alarms | False alarms per gauge per year |
|---|---|---|---|---|---|
| **Gradient boosting** | 307 | 171 | 136 | **146** | **2.04** |
| Gradient boosting, pre-2022 only | 307 | 176 | 131 | 155 | 2.17 |
| Linear | 307 | 175 | 132 | 248 | 3.47 |
| Persistence | 307 | 0 | 307 | 0 | 0.00 |

- Over 1.83 normal years, gradient boosting catches about the same number of onsets as
  linear (171 vs 175) with 41% fewer false alarms (146 vs 248).
- Both miss many small onsets. Most validation onsets are minor bumps just over the
  threshold, not big floods.

### Charts and files
- `outputs/p1_event_all_gauges.png`: all gauges during the storm
- `outputs/p2_event_rain_map.png`: radar rain totals with crossings
- `outputs/p4_model_comparison.png`, `outputs/p4_feature_importance.png`
- `outputs/p5_backtest_hydrographs.png`: real level vs 1-h and 3-h forecasts, with warning shading
- `outputs/p5_lead_times.png`: lead time per gauge
- `outputs/p5_event_animation.gif`: animated map of rain and crossing risk

---

## 4. Every decision I made, and why

1. **USGS OGC API only**, never `waterservices.usgs.gov` (your instruction; it's being shut down).
2. **Cache every web response to disk** so nothing downloads twice and runs can be repeated.
3. **One request at a time** with waits when the API says "too many requests" (respects the rate limit).
4. **Only gauges with "Primary" 15-minute series at stream sites.** Lakes and wells don't flood crossings.
5. **Only the 40 gauges that recorded the 2022 storm** were downloaded for history. The other 8 can't be tested, and downloading them would have cost about 3 more hours.
6. **History from 2015 through Oct 2025.** Long enough to contain several big storms (2015, 2018, 2019, 2023).
7. **Hourly time steps**, labeled by the end of the hour. 15-minute steps would make the dataset 4× bigger, and airport rain is hourly anyway.
8. **Airport (ASOS) rain for the model, radar (MRMS) only for maps.** USGS rain gauges have no DFW data before 2023 in the new API. Radar history for 10 years would be terabytes. Airport rain is also available live, so training and live use the same source.
9. **3 nearest airports, weighted by 1 ÷ distance**, for each gauge's rain.
10. **Missing rain = 0.** When no nearby airport reported, we assume no rain rather than guessing.
11. **Fill sensor gaps only from the past, at most 3 hours.** Never fill from the future.
12. **Rain station quality check** (drop if under 70% of the typical yearly total).
13. **Stuck-sensor check** (flat for 30 days, or flat and high for 72 hours; drop a gauge if over 25% stuck).
14. **Predict change in level, not level**, so one model works for every gauge.
15. **One pooled model for all gauges** rather than one per gauge. Most gauges have only a few real floods, too few to learn from alone.
16. **Horizons 1, 2, 3 hours** (your spec).
17. **High-water threshold = 99.5th percentile of training levels.** Only 13 of 48 gauges have an official flood stage.
18. **Split by time, not randomly.** Random splits would put hours from the same storm in both train and test, which is a hidden kind of leakage.
19. **Hold out Aug 10 – Sep 10, 2022 entirely**, not just the storm days, so the days just before and after can't leak in.
20. **Train a "strict" model on pre-2022 data only** as a leakage check.
21. **Persistence and ridge regression as baselines.** They're the simplest honest comparisons.
22. **Gradient boosting settings** (400 trees, learning rate 0.08, 31 leaves, L2 1.0, no early stopping). Standard, middle-of-the-road values. Early stopping would hold out a *random* slice of the data, which mixes up time.
23. **Score RMSE on high-water hours too.** Overall RMSE is dominated by calm hours.
24. **Permutation importance** on busy hours plus 20,000 calm hours. It's model-agnostic, so it's fair to compare.
25. **Warning = below threshold now, predicted at or above within 3 h.**
26. **6-hour gap between flood onsets.**
27. **Lead time capped at 3 hours** (found while checking results: a long warning stretch was being credited with more lead than the forecast claims).
28. **Matching crossings with river flowlines, snapping within 150 m**, plus a stream-name check for quality.
29. **Report crossing results only for good or fair matches**, and gauge results as the main numbers.
30. **Four risk levels** (normal / elevated / warning / flooding), so people see "getting worse" before "warning."
31. **Next.js + Leaflet + OpenStreetMap tiles.** Free, no API key. The first choice, CARTO tiles, now requires a key.
32. **App works without Supabase** (reads local files), so the demo never depends on an online database.
33. **SMS stub** instead of a real texting service (allowed by your spec; avoids cost and keys).
34. **Skip safe routing** (stretch goal; reasons in Phase 6).

---

## 5. Problems and fallbacks

1. **The USGS rate limit was much slower than advertised.**
   - The API says 1,000 requests per hour without a key. In practice it allowed about 100
     per hour, then blocked for 25-50 minutes at a time.
   - Fallback: cache everything, wait as long as the server asks, and only download the
     40 gauges that matter.
   - The history download took about 14 hours.
2. **USGS rain gauges have no DFW data before 2023** in the new API (an Aug 2022 query came
   back empty). Fallback: airport (ASOS) rain from the Iowa Environmental Mesonet archive.
3. **Some airport rain gauges are broken.** ADS, GPM, HQZ and FWS were dropped by the
   quality check. AFW passed (its long-term average is normal) but read 0.00 inches during
   the storm while radar showed 4.02. It stays in, because a real-time system would also
   have received that bad reading. Its effect is softened by averaging with 2 other
   airports.
4. **Matching each crossing to the river network one by one would have needed about
   4,700 requests,** more than a day of rate limit. Fallback: download each gauge's river
   lines once (2 requests per gauge, about 100 in all) and do the matching on my own computer.
5. **One MRMS radar hour is missing** (Aug 25, 2022, 22:00 UTC). Left blank. Radar is only
   used for maps, not the model, and it's after the storm.
6. **A stuck sensor:** Village Creek at Burleson read about 12.92 ft, not moving, for most of
   2024-25. At first it produced 183 fake "floods" in validation. Fallback: the
   stuck-sensor check, which dropped the gauge.
7. **The download crashed once** on a timestamp with fractional seconds
   (`2020-08-17T01:38:05.376292`). Fixed the date parser and resumed from the cache.
8. **The app's data file was broken.** Blank cells were written as `NaN`, which browsers
   refuse to read, so no crossings would show. Fixed by writing `null` and making the
   export fail loudly if it ever happens again.
9. **The map tiles needed an API key** (CARTO). Switched to OpenStreetMap.
10. **Lead time was over-credited** at first (a mean of 4.76 h for linear, which is impossible
   with a 3-h forecast). Fixed by capping lead time at 3 h.
11. **No South Mesquite Creek gauge** exists in the USGS list, so that creek has no
    direct gauge.
12. **West Fork Trinity at Grand Prairie has a sensor gap at the storm's peak.**
13. **Supabase and real text messages aren't connected** (no accounts or keys were
    created for you). The app falls back to local files; `supabase/schema.sql` and
    `app/.env.example` are ready for when you set it up.
14. **Safe routing was not built** (Phase 6).

---

## 6. Weak spots a judge might poke at (and how to fix them)

1. **"One hour of warning isn't much."** True. The median lead is 1 hour, and only 1
   crossing got 3. Part of this is the hourly time step: the warning can't start
   between hours. *Fix:* use 15-minute steps; add a radar "nowcast" (where rain will be in
   the next hour) as a feature.
2. **"Crossings aren't measured, so how do you know a crossing flooded?"** We don't. We know
   its gauge passed a high-water level. 656 of 937 crossings only have weak matches. *Fix:*
   get each crossing's road height and compare it to the creek level; partner with a city
   that has sensors at crossings to check.
3. **"Your threshold isn't the official flood stage."** Correct, it's a statistical stand-in
   (the level exceeded 0.5% of the time). *Fix:* use NWS flood stages where they exist (13
   gauges) and compare.
4. **"It's one storm."** The test storm has 23 onsets, a small sample. *Answer:* the
   2024-25 validation adds 307 onsets and shows the same pattern. *Fix:* leave out more past
   storms one at a time and test on each.
5. **"Did it peek at the future?"** *Answer:* splits by time, the whole month held out, and a
   strict model trained only on pre-storm data that scores almost the same (17 vs 19 caught;
   RMSE 1.048 vs 0.966 at 1 h high water).
6. **"Rain data is thin."** 10 airports for the whole metro, and one failed during the storm.
   *Fix:* use MRMS radar as a model input (needs a lot of downloading), or the USGS rain
   gauges from 2023 on.
7. **"In real life, data arrives late."** Readings reach the USGS API some time after they're
   measured. The backtest assumed they arrive instantly, which makes lead times look a little
   better than they'd be live. *Fix:* measure the typical delay with `p7_live.py` and re-run
   the backtest with each reading delayed by that much.
8. **"9 false alarms in one storm, 2 per gauge per year."** People stop trusting alarms
   that cry wolf. *Fix:* require two consecutive warning hours, or tune the threshold to
   trade misses for false alarms and show that trade-off as a curve.
9. **"Persistence can't warn at all, so beating it is easy."** True for warnings. That's why
   the main comparison is against linear regression: same catches, 25% fewer false alarms
   in the storm and 41% fewer in validation.
10. **"Does it work for managed rivers?"** Several gauges are below dams (Lake Ray Hubbard,
    Benbrook, Lewisville). Dam releases aren't in the model. *Fix:* add reservoir release
    data.
11. **"Gradient boosting barely beats linear on catches."** True. Its advantage is fewer
    false alarms and lower error at high water, not more catches.

---

## 7. How to run it, step by step

**You need:** a Mac or PC, Python 3.13, Node.js 20+ (you have it through `nvm`), Git, and
about 3.5 GB of disk space (2.5 GB of downloaded data, plus Python and app packages).

1. **Open a terminal in the project folder**
   ```bash
   cd ~/floodwatch
   ```
2. **Set up Python** (one time)
   ```bash
   python3.13 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```
3. **Optional but faster:** get a free API key at https://api.data.gov/signup/ and run
   `export USGS_API_KEY=your-key` before the download steps.
4. **Phase 1:** find gauges and plot the storm
   ```bash
   cd pipeline
   ../.venv/bin/python p1_gauges.py
   ```
5. **Phases 2 and 3a:** downloads (slow without a key: about 14 hours. Safe to stop and
   restart, because everything is cached)
   ```bash
   cd ..
   ./run_downloads.sh
   cd pipeline
   ```
6. **Phase 3b:** build the dataset (a few minutes)
   ```bash
   ../.venv/bin/python p3_build_dataset.py
   ```
7. **Phase 4:** train and compare models (a few minutes)
   ```bash
   ../.venv/bin/python p4_model.py
   ```
8. **Phase 5:** backtest, charts, animation
   ```bash
   ../.venv/bin/python p5_backtest.py
   ```
9. **Phase 6:** export data for the app, and optionally fetch live predictions
   ```bash
   ../.venv/bin/python p6_export_app.py
   ../.venv/bin/python p7_live.py
   ```
10. **Run the app**
    ```bash
    cd ../app
    npm install
    npm run dev
    ```
    Open http://localhost:3000. If `npm` isn't found, run `nvm use 24` first.
11. **Optional, Supabase:**
    - Create a free project at supabase.com.
    - Paste `supabase/schema.sql` into its SQL editor and run it.
    - Copy `app/.env.example` to `app/.env.local` and fill in the URL and anon key.
    - To have `p7_live.py` upload live predictions, set `SUPABASE_URL` and
      `SUPABASE_SERVICE_ROLE_KEY` in your terminal. Never put the service role key in the
      app.
12. **Optional, keep live data fresh:** run `p7_live.py` every 15-30 minutes (cron or a
    GitHub Action), then `POST /api/notify` to check alerts.

---

## 8. Possible changes (tell me "do 3, 5 and 8")

1. Use 15-minute time steps instead of hourly (more lead-time precision; 4× more data).
2. Add a 6-hour horizon to look further ahead.
3. Use the official NWS flood stage as the threshold where one exists, and compare results.
4. Add MRMS radar rain as a model input for the test storm and recent years.
5. Add USGS rain gauges (2023 onward) as extra rain inputs.
6. Measure how late live readings arrive, and re-run the backtest with that delay.
7. Require 2 warning hours in a row before alerting, and report how misses and false alarms change.
8. Draw a "misses vs false alarms" trade-off curve by sweeping the warning threshold.
9. Test on other big storms too (for example Oct 2015, Sep 2018, Oct 2023) using leave-one-storm-out.
10. Train one model per gauge for the biggest rivers and compare to the pooled model.
11. Add road elevation at each crossing so "the creek is high" becomes "the road is under water."
12. Connect Supabase for real and schedule `p7_live.py` with a GitHub Action.
13. Connect a real text-message service (for example Twilio) in place of the stub.
14. Build the safe-routing stretch goal (route around crossings at warning or flooding).
15. Show each crossing's forecast chart (level now + 1/2/3 h) in its map popup.
16. Add a Spanish version of the app.
17. Deploy the app online (for example Vercel) so judges can open a link.
