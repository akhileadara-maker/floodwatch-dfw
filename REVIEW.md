# FloodWatch DFW: Review

Everything in this project, explained so you can defend it to a judge. Every number here
came from code that was actually run; the file it came from is named next to it.

---

## 1. Overview

FloodWatch DFW forecasts which creeks next to low-water road crossings in Dallas-Fort Worth
are about to reach high water, minutes to a few hours ahead. It reads 15-minute water levels
from 39 USGS stream gauges and hourly rain from 10 airport weather stations. A gradient
boosting model, trained on 10 years of history and stepping every 15 minutes, predicts how
much each creek will rise in the next 1, 2 and 3 hours. If a creek is forecast to pass its
high-water threshold, the crossings tied to that creek are flagged. Crossings themselves are
not measured.

**Headline model (chosen in Round 2 on 2024-25 validation only):** 15-minute steps,
warning sensitivity f = -0.05 (`outputs/p15_headline.json`).
- **August 21-22, 2022 Dallas storm** (never seen in training, replayed with only the data
  that existed at each moment): **13 of the 19 gauges that flooded were warned before at
  least one of their floods; 18 of 24 flood onsets were warned in advance**, median lead
  30 minutes, 11 false alarms. Misses are the slow big rivers (Trinity at Dallas and below
  Dallas, West Fork at Grand Prairie, East Fork near Crandall, Mountain Creek) and Turtle
  Creek.
- **2024-25 validation:** 253 of 321 onsets warned, 3.09 false alarms per gauge per year.
- **Nationwide, unchanged DFW model:** Kerr County TX flood of July 4, 2025: 2 of 4
  flooded gauges warned (Guadalupe at Hunt 45 min before flood stage); Kerrville's gauge
  sent no readings in the hours before its flood. Milwaukee, Aug 2025: 6 of 8 flooded
  gauges warned.
- **Real data delays** cut this hard: live USGS data is a median 41 minutes old, and with
  that delay only 8 of 24 Aug 2022 onsets are still warned in time (Round 2 item 5).
  Re-tuning the warnings for the delay on 2024-25 data doesn't change that (Round 3
  item 4).

The web app (English and Spanish) shows a live map, a 15-minute replay of the 2022 storm,
official NWS warnings, per-crossing forecast charts, opt-in email/SMS alerts and a route
guide that avoids flagged crossings. It never calls a crossing or route "safe".

**Two scoring methods appear in this file.** Round 1 scored on hourly values (23 onsets in
the 2022 storm). Round 2 scores minute-precisely on the 15-minute readings
(`pipeline/scoring15.py`), which finds 24 onsets (one brief crossing happened between
hours) and measures lead in minutes. Comparisons always use the same method on both sides.

---

## Round 2 changes

The rule for every experiment: the August 2022 storm is the final exam. Every setting
(threshold, features, model type, time step, warning sensitivity) was chosen on the
2024-25 validation years only. A change became the headline only if it won on validation,
by CSI = hits / (hits + misses + false alarms), which rewards catches and punishes both
misses and false alarms. Test-storm numbers are reported for every experiment but never
used to choose.

### Item 1: Nationwide test (`pipeline/p8_nationwide.py`, `pipeline/nws_stages.py`)
- The region is now a setting (`config.REGIONS`: bounding box, airport network, time zone,
  event window). Only the event plus the 8 days before it is downloaded (the model needs a
  7-day low).
- The DFW-trained model runs unchanged. Thresholds are the **official NWS flood stages**
  (NWS National Water Prediction Service API), because a new region has no 10-year history
  for a 99.5th-percentile threshold.
- **Datum check:** NWS crests vs USGS peaks agree within 0.03 ft wherever both have data
  (`outputs/p8_*_datum_check.csv`). The exceptions are explained by missing USGS data:
  Kerrville -3.22 ft (USGS gap at the peak), Comfort -0.88 ft.
- **Kerr County / Guadalupe River, TX, July 2-8, 2025** (`outputs/p8_kerr_summary.json`,
  `outputs/p8_kerr_hydrographs.png`):
  - 30 stream gauges; 9 have an NWS flood stage. 25 kept reporting, 4 had gaps during the
    flood, 1 sent nothing.
  - Headline model: **5 onsets at 4 gauges; 3 warned, 2 missed, 2 false alarms**, median
    lead 60 min. Guadalupe at Hunt was warned 45 min before flood stage (08:00 UTC Jul 4).
    Medina at Bandera: 60 min. Guadalupe at Kerrville: missed. **Its gauge sent 0
    readings in the 3 h to 1 h before its flood**, so no model could have warned from it.
    Comfort: missed.
  - Round 1 hourly model, same scoring: 2 of 5.
- **Milwaukee, WI, Aug 8-13, 2025** (outside Texas; `outputs/p8_milwaukee_summary.json`):
  - 21 stream gauges, 9 with an NWS flood stage.
  - Headline: **10 onsets at 8 gauges; 8 warned (6 of 8 gauges), 2 missed, 6 false
    alarms**, median lead 32.5 min. Round 1 hourly model: 9 of 10, 3 false alarms.
- What it shows: a model trained only on DFW creeks transfers to the Texas Hill Country and
  to Wisconsin without retraining. The biggest failure in Kerr County was gauges going
  dark, not the model.

### Item 2: Safety (see the next section for the full list)
Green removed ("No forecast warning" in neutral gray), an always-visible "Never drive into
water. Turn Around, Don't Drown." banner, "not measured directly" in every popup and
alert, unknown instead of calm when data is missing or stale.

### Item 3: Strict-check leak closed (`pipeline/p3_build_dataset.py`)
- The strict model now has its own dataset. Stuck-sensor statistics, gauge-drop
  decisions, rain-station checks and **high-water thresholds all come only from data
  before Aug 10, 2022** (`outputs/p3_thresholds_main_vs_strict.csv`,
  `outputs/p3_stuck_sensor_qc_strict.csv`). A gauge needs at least 6 months of training
  hours to get a threshold.
- Quality checks removed 0 hours inside the test storm in both datasets.
- Hourly strict model (`outputs/p5_backtest_summary.json`): Aug 2022: **19 of 22 onsets
  warned, 3 missed, 8 false alarms** (22 onsets because its thresholds differ). 2024-25
  validation: 149 of 268, 2.14 false alarms per gauge-year.
- 15-minute strict model (`outputs/p15_headline.json`): validation CSI 0.464 (headline
  0.467); Aug 2022: 14 of 23, 7 false alarms.

### Item 4: Flood stages, consecutive hours, trade-off curves, other storms
(`pipeline/p9_warning_rules.py`, `pipeline/p10_storm_holdout.py`)
- **NWS flood stage vs 99.5th percentile**, on the 14 DFW gauges that have one (13 from
  NWS, 1 from USGS): with the NWS stage, the hourly model's validation CSI is 0.636 vs
  0.383 (13 vs 52 false alarms). Headline model: 0.671 vs 0.369
  (`outputs/p9_nws_vs_p995.csv`, `outputs/p15_headline.json`). **Not adopted**, because
  crossings flood well below the official river flood stage, and only 14 of 39 gauges
  have one.
- **Consecutive warning hours:** requiring 2 in a row catches only 53 of 307 validation
  onsets (vs 171). Flash floods rise too fast. Not adopted.
- **Misses vs false-alarm curve:** `outputs/p9_tradeoff.png` / `.csv` sweep the warning
  sensitivity f (warn if forecast max >= threshold - f x (threshold - 7-day low)). For the
  hourly model, validation CSI peaks at f = 0 (Round 1 rule kept). For the 15-minute model
  it peaks at f = -0.05 (`outputs/p12_tune15.json`).
- **Leave-one-storm-out** on the 6 biggest other storms, each retrained without a 31-day
  window around it (`outputs/p10_storm_holdout.csv` / `.png`): gradient boosting 70 of 97
  onsets, 49 false alarms (CSI 0.48); linear 65 of 97, 35 false alarms (CSI 0.49). The
  two are about even on CSI; boosting catches more, linear raises fewer alarms.

### Item 5: Real data delay (`pipeline/latency_probe.py`, `pipeline/p11_latency.py`)
- **Measured** (`outputs/p11_latency.json`, `outputs/p11_latency.png`): the DFW gauges
  on USGS's `latest-continuous` service were polled every 5 minutes. 191 successful polls
  covered **15.5 hours** (Dec 3-5, 2026). There were two gaps: 1.4 h, and 22.2 h when the
  computer restarted. Both are listed in the output file.
  - **Data age** (how old the newest available reading is at a random moment, 36 working
    gauges): **median 41 min, 90th percentile 66 min**, max 82 min.
  - **Ingest delay** (reading time to when it entered the USGS database): median 12.5
    min, 90th percentile 20 min. The rest of the age is consistent with gauges sending readings in
    batches about once an hour (the probe sees only the newest reading, so this is inferred).
  - 3 gauges were offline for over a day (08053025, 08053090, 08061750); they show as
    Unknown in the app.
  - The live job agrees: in the Dec 5 test the newest readings were 22-67 min old.
- **Delayed backtest:** every warning's issue time is shifted by the measured delay
  (minute-precise scoring):

| Delay | Model | Aug 2022 warned | False alarms | 2024-25 validation warned | Validation CSI |
|---|---|---|---|---|---|
| none | headline 15-min | 18 of 24 | 11 | 253 of 321 | 0.467 |
| none | Round 1 hourly | 20 of 24 | 8 | 179 of 321 | 0.393 |
| 41 min (median) | headline 15-min | **8 of 24** | 11 | 135 of 321 | 0.249 |
| 41 min (median) | Round 1 hourly | 8 of 24 | 9 | 110 of 321 | 0.241 |
| 66 min (90th pct.) | headline 15-min | 4 of 24 | 12 | 80 of 321 | 0.144 |
| 66 min (90th pct.) | Round 1 hourly | 5 of 24 | 10 | 67 of 321 | 0.144 |

- **What it means:** this is the project's biggest real-world limit. The forecasts
  typically lead floods by 30-45 minutes, and live data is already about 41 minutes old
  when it arrives, so **at the median delay, more than half the Aug 2022 warnings would
  have come too late** (8 of 24 still in time). The headline stays ahead of the hourly model on
  validation with delay (0.249 vs 0.241). The fix isn't a better model of the same data:
  it is fresher data (gauges that report every few minutes, city crossing sensors) or
  inputs that see further ahead (radar nowcasts). An untested idea: re-tune the warning
  sensitivity on validation *with* the delay applied, trading more false alarms for
  earlier warnings.

### Item 6: Lead-time experiments (`pipeline/p12_experiments.py`)
Full table: `outputs/p12_experiments.md`, chart `outputs/p12_experiments.png`. Validation
CSI decides:

| Experiment | Validation CSI | Decision |
|---|---|---|
| Round 1 hourly model (precise scoring) | 0.393 | reference |
| **15-minute steps, f tuned to -0.05** | **0.467** | **new headline** |
| 15-minute steps, f = 0 | 0.423 | beaten by the tuned version |
| 1-6 hour horizons | 0.367 | not adopted |
| One model per gauge, 6 biggest rivers (4 validation onsets) | 0.571 vs pooled 0.667 | not adopted (lower error, but fewer catches) |
| MRMS radar, hourly, radar years only | 0.380 vs 0.346 without | helps on equal data |
| MRMS radar, 15-min, radar years only | 0.420 vs 0.403 without | helps on equal data |
| MRMS radar, 15-min, all years (radar blank before Oct 2020) | 0.463 vs 0.467 headline | not adopted |
| USGS rain gauges, 2023 only | 0.261 vs 0.238 without | helps on equal data; too little history |

- **15-minute steps** win because warnings can start between hours and short urban
  creeks are tracked more closely. Aug 2022 for the new headline: 18 of 24 warned, 11
  false alarms, median lead 30 min. **On the test storm the Round 1 hourly model did
  better (20 of 24, 8 false alarms, CSI 0.625 vs 0.514).** We keep the validation winner
  anyway, because choosing by the test storm would break the rule. The headline misses the
  slow big rivers, which had no floods in 2024-25 for validation to reward.
- **Radar (MRMS):** the practical span is **Oct 14, 2020 to Oct 2025**. The NOAA AWS
  archive of the MultiSensor QPE Pass2 product starts in Oct 2020. A 10-year radar
  history would be terabytes, so each hourly grid is averaged over each gauge's drainage
  basin (from USGS NLDI) and only those averages are kept (`mrms_archive.py`, 44,235 hours,
  83 missing). Radar is fed to the model **1 hour late**, because NOAA publishes Pass2
  about 57 minutes after each hour (measured from the archive's file times). Radar helps
  whenever training years are equal, but 5 years of radar can't beat 9 years of training
  without it.
- **USGS rain gauges** exist only from 2023 in the new API (`usgs_rain_download.py`, 38
  gauges, downloaded at 1 request per minute). They help (+0.023 CSI) when both models
  train on 2023 only, but one training year is far too little. No Aug 2022 test is
  possible. Worth revisiting in a few years.

### Item 7: Road elevation at crossings (`pipeline/p13_crossing_elevation.py`)
- A crossing gets a road-height threshold only where that is physically valid:
  1. it is a ford, so bare-earth lidar includes the road (for bridges the deck is
     removed);
  2. its gauge is on the same creek;
  3. it is within 3 km of the gauge;
  4. the gauge's datum is published.
- Funnel: 937 crossings → 350 fords with a modeled gauge → 10 on the same creek → **3
  within 3 km**.
- Road height from USGS 3DEP 1 m lidar, gauge zero from USGS (NAVD88). The creek drop
  between the gauge and the crossing is also from lidar.
- Two automatic physical checks: the road must normally be dry, and the creek slope must
  be 0-2%. They reject Hall St (slope 6%) and Turtle Creek Dr (the creek would have to
  rise going downstream). In both cases the lidar points missed the channel.
- **Only Oak Grove Rd over Deer Creek passes:** water reaches the road at about 14.3 ft on
  the Deer Creek at IH-35W gauge (gauge zero 647.49 ft NAVD88, ±0.27 ft). In 2024-25
  that happened 5 times. The headline model warned before 4 of them (leads 15-75 min) with
  no false alarms (`outputs/p13_crossing_elevation.png`). That gauge didn't exist in 2022.
- Limits: one crossing is an example, not a validation. The lidar date may not match the
  current road. Water-surface slope during a flood differs from the bed slope. Culverts
  can clog. **Found in Round 3:** this gauge publishes two "Primary" gage-height series
  about 1.6-1.8 ft apart. The estimate uses the series USGS approved for 2025 (the same one
  the model was trained on), but which series the published gauge datum belongs to isn't
  stated, so treat 14.3 ft as uncertain by up to about 1.8 ft.

### Item 8: App infrastructure
- **Supabase:** `supabase/schema.sql` holds live predictions, sign-ups (with language and
  unsubscribe token) and an alert log. Row Level Security: the public key can only read
  predictions, add a sign-up and call `unsubscribe(token)`. The secret key is used only by
  the GitHub Action, never by the web app.
- **GitHub Action** `.github/workflows/live.yml`: every 30 minutes runs `p7_live.py`
  (forecasts → Supabase) then `p14_notify.py` (alerts).
- **Alerts** (`p14_notify.py`): Brevo email (free tier) and Twilio SMS when keys exist, a
  logged stub otherwise. No repeat within 6 h unless the state gets worse. Never an "all
  clear". Contacts are masked in logs. Tested end to end with fake example.com / 555
  contacts.
- **Popup forecast chart** (level now and +1/+2/+3 h with the threshold line), **Spanish
  version** (`?lang=es`, remembered per browser; slogan "Voltéese, no se ahogue" as used
  by the NWS), **Vercel-ready** (file tracing for the API routes; env example).
- **Live-forecast test** (Dec 5, 2026, 03:36 UTC): 36 gauges forecast from real USGS and
  airport data, all "no forecast warning" on a dry night. That test found and fixed a bug.
  pandas 3 keeps empty cells in `stack()`, so live.json labeled the newest reading with the
  current time even when it was an hour old, which would have hidden stale data. After the
  fix the newest readings were 22-67 min old (median 37).
- Not done (needs your keys): connecting Supabase, Brevo, Twilio and Vercel. See "Keys"
  in How to run.

### Item 9: Route guide (`app/src/app/api/route/route.ts`)
- Uses the free FOSSGIS Valhalla server (OpenStreetMap data). It asks for a route that
  avoids small squares (±30 m) around every crossing currently orange or red, re-checks
  the result, and repeats up to 5 rounds.
- The app says how many flagged crossings were avoided, any it **could not** avoid ("Do
  not use this route"), and how many unflagged low-water crossings the route still
  passes. It is labeled a guide, never a "safe route", with Turn Around, Don't Drown.
- Tested: with Hall St over Turtle Creek flagged, the route detours (closest approach
  28 m → 42 m). At the replay's peak (474 flagged crossings), an Arlington → Grand Prairie
  route avoids the 1 flagged crossing on its path.
- Limits: a free public server (no uptime promise, 45 s timeout), and it only knows the
  crossings this model flags, not other flooded roads or closures.

### Item 10: DEMO.md
Reworked for a video of at most 4 minutes (aim 3:40), leading with gauge-level numbers
and including the nationwide test. It is an outline, not a script, and not a project
summary.

---

## Round 3 changes

Same rule as Round 2: settings chosen on 2024-25 validation only; the Aug 2022 storm is
reported, never used to choose.

### Item 1: Repository ready to publish
- **History rewritten** with `git-filter-repo` to remove `data/processed/stage15/` (111 MB
  of 15-minute data committed by mistake in Round 2). The whole repository is now 9.3 MB
  packed. All 21 commits kept; local data files untouched.
- **.gitignore** now covers every `.env` variant (except the template), keys (`*.pem`,
  `*.key`), `app/data/` (sign-ups), the alert log, logs, models, parquet and npz files.
- **Found and fixed:** `app/.env.example` had never been committed, because the app's own
  `.gitignore` ignores `.env*`. The docs told you to copy a file that wasn't in the repo.
  It's now included (placeholders only).
- **Scan of every commit in history:** no API keys or tokens (Supabase, Brevo, Twilio,
  AWS, GitHub, JWTs, private keys), no email addresses, phone numbers, personal names or
  local file paths in any committed file. The only personal detail is the **commit author
  email** in git metadata (see "Before you push" in How to run).

### Item 2: Do gauges report faster during floods? (`pipeline/p18_flood_transmission.py`)
**What USGS documents say** (quotes checked in the original documents):
- USGS Fact Sheet 2007-3043, *From the River to You: USGS Real-Time Streamflow
  Information* (June 2007), p. 1: "On a preset schedule, typically every 1 to 4 hours, the
  streamgage transmits all the stage information recorded since the last transmission to
  a Geostationary Operational Environmental Satellite (GOES). Many streamgages have
  predetermined stage thresholds. When these thresholds are exceeded, the time between
  transmissions to the satellite will decrease from 1 to 4 hours to every 15 minutes to
  provide more timely data during flooding or other emergency situations."
  https://pubs.usgs.gov/fs/2007/3043/FS2007-3043.pdf
- USGS Techniques and Methods 3-A7, *Stage Measurement at Gaging Stations* (2010), p. 45:
  "Emergency transmissions are random and usually triggered either by the stage reaching
  a predefined trigger, such as a NOAA National Weather Service flood stage, or a rate of
  change of stage, usually at flashy streams." https://pubs.usgs.gov/tm/tm3-a7/tm3a7.pdf
- USGS *Streamgaging Basics* (2019): "Data are transmitted by satellite to USGS servers
  every 1 to 4 hours." and "During periods of high water or emergency situations,
  transmission frequency increases to every 15 minutes".
  https://www.usgs.gov/mission-areas/water-resources/science/streamgaging-basics
- USGS FAQ *How often are real-time streamflow data updated?*: data are "transmitted to
  USGS offices once every hour, depending on the data relay technique used" and
  "Recording and transmission times might be more frequent during critical events
  (floods, for example)." https://www.usgs.gov/faqs/how-often-are-real-time-streamflow-data-updated

**What they don't say:** that every gauge does this ("many streamgages"), or which DFW
gauges have triggers, or at what level. The typical trigger named is the NWS flood stage,
which for most DFW gauges is *above* our high-water threshold. Our warnings are meant to
fire before that, so a flood-stage trigger would often switch on after the warning
already had to go out. Past arrival times can't be recovered either. The API's
`last_modified` field is overwritten when data are reprocessed (Deer Creek's Apr 30, 2025
flood readings all show Aug-Sep 2025 dates).

**What we measured:** On Dec 5, 2026, the NWS gauge list
(https://api.water.noaa.gov/nwps/v1/gauges, 12 regional boxes; the Northeast box returned
HTTP 429 and was not retried) had 40 gauges at "action" stage or above, 26 of them with a
USGS site number. We polled USGS `latest-continuous` for all of them in one request every
10 minutes for 1.3 hours (9 polls, 16:31-17:51 UTC). 25 returned gage height: 17 at
action stage, 8 in major flood.
- **Every time a gauge's newest reading moved forward, it moved by 60 minutes** (36 of 36
  steps). None of the 25 gauges sent a 15-minute update, including all 8 in major flood.
- **Data age:** median 46 min, 90th percentile 71 min (225 readings). Major-flood gauges:
  median 48.5 min. For comparison, our DFW measurement (dry night) was 41.1 / 66.2 min.
- **Reading to USGS database** (`last_modified` minus reading time, 61 new readings):
  median 16.3 min, 90th percentile 18.4. So most of the age is waiting for the next
  hourly transmission, not USGS processing.
- **Limits:** all 8 major-flood gauges are lakes or slow rivers (5 on Florida's St. Johns
  River, Devils Lake and Stump Lake in North Dakota, Black Cypress Bayou in Texas). These
  rise slowly and rarely trip a rate-of-rise trigger, and whether they have a flood-stage
  trigger isn't public. No flashy creek was in flood during the window. So this doesn't
  rule out 15-minute reporting from a DFW creek in a flash flood. It only means we found
  no evidence of it. Output: `outputs/p18_flood_transmission.json`.

**Decision:** 41 minutes stays the measured delay used everywhere. The documents show
faster reporting is possible for some gauges in floods, but we couldn't confirm it for
DFW gauges, and the gauges we watched in flood today didn't show it.

### Item 3: City crossing sensors (`pipeline/p16_dallas_frws.py`)
**What exists in DFW:**
- **City of Fort Worth High Water Warning System:** water-level sensors at about 55
  low-water crossings. Its public site is OneRain Contrail (https://cs-029.onerain.com/),
  whose terms forbid automated access, and its robots.txt disallows everything. **Not
  used.**
- **Flood Data North Texas** (NCTCOG, https://www.flooddatantx.com/): blocks automated
  requests. **Not used.**
- **City of Dallas Flood Roadway Warning System (FRWS):** public, with no key and no
  stated restrictions. **Used.** Its status page
  (http://fc.dallascityhall.com/html/frws/frwsmap.html, linked from the city's
  Floodplain and Drainage Management page) reads a public XML file,
  http://fc.dallascityhall.com/scada/points.xml. For each site the file gives a water
  reading (`NNN-PT-0`) and a warning state (`NNN-STATE-0`: GREEN / YELLOW / RED, or
  OFF). We poll it at most once every 5 minutes.

**What we measured** (24 polls, 5 minutes apart, Dec 5, 2026, 16:15-18:10 UTC):
- The weather was dry: the median reading was 0.01, and only 1 site changed by more than
  0.1.
- **The city's snapshot refreshed exactly every 15 minutes** (9 snapshots, all 15.0 min
  apart).
- **Snapshot age when fetched:** median 9.4 min, 90th percentile 16.8, max 17.0. **USGS:
  median 41.1, 90th percentile 66.2.** At the median, the city feed was about 4 times
  fresher.
- The feed has one timestamp per snapshot, not one per sensor. So this is the age of the
  snapshot; a sensor that had stopped updating wouldn't show up in it.
- The status page lists 41 sites, but the feed carries readings for 51.
- The Census geocoder placed 22 of the 41 listed sites by street address. The other 19
  are intersections or landmarks, or got no match.
- **5 geocoded sites are within 250 m of a crossing in our inventory** (all "Bridge
  Class"). The link from each of those crossings to its USGS gauge is weak (4) or fair
  (1):

| FRWS site | Crossing | Distance | Stream | Our gauge (distance) |
|---|---|---|---|---|
| 109, 11951 Ravenview | LWC-4910 Ravenview Rd | 29 m | Hickory Creek | 08057410 (11.3 km, weak) |
| 201, 1200 South Beckley | LWC-4811 Beckley Ave | 97 m | Cedar Creek | 08057410 (8.6 km, fair) |
| 118, 5000 Lawnview | LWC-696 Lawnview Ave | 147 m | White Rock Creek trib. | 08057300 (1.9 km, weak) |
| 409, 9200 White Rock Trail | LWC-4968 White Rock Trl | 161 m | McCree Branch | 08057200 (3.3 km, weak) |
| 110, SSX 5400 2nd Ave | LWC-623 S Second Ave | 241 m | White Rock Creek trib. | 08057410 (4.6 km, weak) |

- **The warning states can't be read as "flooded / not flooded."** In the last snapshot,
  23 sites were RED with water readings near zero (median 0.02), in dry weather, and no
  site changed state in 2 hours. The page doesn't say what RED means; it might be an
  equipment or gate status. The units of the water readings aren't documented either.

**Verdict:**
- **Fresher than USGS, so it's added as a pipeline data source:** `p16_dallas_frws.py
  probe` collects it.
- **It can't check our crossing-level results yet.** It keeps no history, so it can't be
  compared against Aug 2022 or 2024-25, and only 5 of its sites line up with our
  crossings.
- **It isn't shown in the app:** with 23 RED sites in dry weather, showing those states
  could mislead drivers.

Output: `outputs/p16_dallas_frws.json`, `.csv`. Next steps are at the end of this file.

### Item 4: Delay-aware warning sensitivity (`pipeline/p17_delay_tuning.py`)
- With every warning shifted by the measured 41.1-minute delay, the sensitivity f was
  swept from -0.3 to +0.8 on 2024-25 validation (`outputs/p17_delay_tuning.png`, `.csv`,
  `.json`).
- **Headline 15-minute model: the best f stays -0.05** (validation CSI 0.249: 135 of 321
  floods warned in time, 186 missed, 222 false alarms = 3.11 per gauge per year, median
  lead 19 min after the delay).
- **Aug 2022 at that setting: 8 of 24 floods warned in time, 11 false alarms** (CSI
  0.229). Same as without re-tuning.
- **Trade-off with the delay** (headline, validation):

| f | Warned | Missed | False alarms | Per gauge-year | CSI |
|---|---|---|---|---|---|
| -0.10 | 93 | 228 | 161 | 2.26 | 0.193 |
| **-0.05 (chosen)** | **135** | **186** | **222** | **3.11** | **0.249** |
| 0.00 | 159 | 162 | 331 | 4.64 | 0.244 |
| 0.10 | 184 | 137 | 725 | 10.16 | 0.176 |
| 0.30 | 223 | 98 | 1,442 | 20.20 | 0.127 |
| 0.60 | 260 | 61 | 3,055 | 42.81 | 0.077 |

  Warning earlier can buy back catches, but only at a steep price: cutting misses below
  100 costs about 20 false alarms per gauge per year, which no one would keep trusting.
- **The hourly Round 1 model**, re-tuned the same way, moves to f = +0.05 and scores
  validation CSI 0.250 vs the headline's 0.249. A bootstrap over the 39 gauges
  (2,000 resamples, validation only) puts the difference at +0.001 with a 95% interval of
  -0.046 to +0.042; the hourly model is ahead in 50.3% of resamples. **That is a tie, so
  the headline was not changed.** For completeness (reported, not used to choose): on Aug
  2022 that hourly setting warns 13 of 24 with 16 false alarms. Switching now, after
  seeing that, would be choosing by the test storm.

---

## Safety design choices

Every choice below is in the code; file names given for checking.

1. **No green, ever.** The calm state is "No forecast warning" in neutral slate gray,
   because green reads as "safe to drive" (`app/src/lib/types.ts` STATE_COLORS,
   `lib/i18n.ts` states).
2. **Always-visible banner:** "Never drive into water. Turn Around, Don't Drown." It is
   also in Spanish, with the NWS wording, and cannot be dismissed (`FloodApp.tsx`).
3. **"Not an official warning"** line under the banner: student research forecast;
   follow official warnings and road closures.
4. **Every popup says the crossing is not measured directly**, names the gauge it relies
   on, how it is matched (same creek / same network / different creek) and the distance.
5. **Unknown, never calm, when we don't know** (`lib/risk.ts`):
   - no gauge data, or live data older than 3 hours → Unknown (dashed outline);
   - weak matches (no gauge on the crossing's own creek) never show "no warning" or
     "rising", only orange/red when the nearby gauge is flagged.
6. **Whole-map stale check:** if the live forecast itself is over 3 hours old, every
   crossing shows Unknown with a banner.
7. **Official NWS warnings come first:** any active NWS flood warning for the 9 counties
   shows as a red banner above our own forecast.
8. **Replay is labeled** "historical replay, not current conditions" so a screenshot
   can't be mistaken for live data.
9. **Alerts never say "all clear"** or "the water has gone down", because a missing alert
   must never read as permission (`p14_notify.py`). Sign-up consent text says alerts
   can be late or wrong.
10. **Alert texts include** the crossing, the gauge, "not measured directly", "Turn
    Around, Don't Drown", and for weak matches a note that the gauge is on a different
    creek.
11. **No alert spam:** at most one alert per crossing per 6 hours unless the state gets
    worse, so people don't learn to ignore them.
12. **Route guide is never "safe":** it is labeled a guide, lists flagged crossings it
    could not avoid ("Do not use this route") and counts unflagged crossings still on the
    route.
13. **Privacy:** phone numbers and emails can't be read with the public key (Row Level
    Security), are masked in logs, and every message has a one-click unsubscribe (email)
    or STOP (SMS).
14. **The secret database key never goes in the web app**, only in GitHub Actions
    secrets.
15. **Honest limits are on screen:** "Crossings are not measured directly"; the live
    data delay is shown via each gauge's reading time in the popup.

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
- **Risk colors** (map; renamed in Round 2 for safety): gray = no forecast warning (never
  green); yellow = water rising (the level now, or the predicted level, is past halfway
  from the 7-day low to the threshold); orange = flood forecast within 3 h; red = gauge at
  flood level now.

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
  - Since Round 2 it uses the 15-minute headline model (`data/live/model15.joblib`,
    settings in `data/live/settings.json`). Last test: Dec 5, 2026 (Round 2 item 8).
- **Alerts:** click a crossing → "Watch this crossing" → enter a phone number or email.
  - Sign-ups go to Supabase if it's configured, otherwise to `app/data/signups.json`.
  - Round 2: alerts are sent by `pipeline/p14_notify.py` from the GitHub Action (the
    old `/api/notify` route was removed), by real email/SMS when keys exist.
- **Security:** in Supabase, the public can read predictions and add a sign-up, but can
  never read anyone's phone number or email (row-level security).
- **Tested:** lint, production build, and every API route against a running server.

**Safe routing:** skipped in Round 1. Built in Round 2 as a route *guide* only (Round 2
item 9).

### Phase 7: Demo prep

`DEMO.md` has the video outline (Round 2: at most 4 minutes) and a table of key numbers,
each with its source file. It is not a project summary; that's yours to write.

---

## 3. Results

**This section is the Round 1 hourly model with hourly scoring**, kept for the record and
because the Round 2 experiments compare against it. The current headline (15-minute
model) results are in the Overview and Round 2 item 6. Its full output is
`outputs/p15_headline.json`, with charts `outputs/p15_hydrographs.png` and
`outputs/p15_lead_times.png`.

**Headline crossing results:** of the 166 trusted crossings whose gauge flooded, 80 were
warned first (Round 1 model: 157). Of the 86 not warned, 79 are tied to the five missed
big-river and Mountain Creek gauges (Trinity below Dallas 27, Mountain Creek 22, Trinity at
Dallas 12, West Fork at Grand Prairie 11, East Fork near Crandall 7) and 7 to Turtle Creek
(`outputs/p15_crossing_results.csv`).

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
33. **SMS stub** instead of a real texting service (Round 1; Round 2 adds Twilio and Brevo, with the stub as fallback).
34. **Skip safe routing** (Round 1; Round 2 builds a route *guide*).

**Round 2 decisions**

35. **Choose everything on 2024-25 validation by CSI**; the 2022 storm is only reported.
36. **Minute-precise scoring** (`scoring15.py`) for all Round 2 comparisons, so 15-minute and hourly models are judged the same way.
37. **New headline: 15-minute steps with f = -0.05**, because it won on validation (0.467 vs 0.393), even though the hourly model did better on the test storm.
38. **Keep the 99.5th-percentile threshold**, not NWS flood stage, for DFW: crossings flood below river flood stage, and only 14 of 39 gauges have one. NWS flood stage is used for the nationwide test, where no history exists.
39. **No consecutive-hours rule**: it throws away most catches.
40. **Radar fed 1 hour late** to match NOAA's real publication delay; radar and USGS rain kept as reported experiments only.
41. **Road elevation only where physically valid**, with automatic checks that reject implausible lidar results (1 of 3 candidates kept).
42. **Alerts sent from a GitHub Action in Python**, not from the web app, so the secret database key never touches the website.
43. **Brevo for email** (free tier, simple HTTP API) and **Twilio for SMS**, each falling back to a logged stub when its key is missing.
44. **Valhalla (FOSSGIS) for routing**: free, OpenStreetMap-based, no key, and it supports avoid-areas.
45. **Back off, never work around rate limits**: the USGS rain download ran at 1 request per minute after the API temporarily blocked this computer.

**Round 3 decisions**

46. **Keep 41 minutes as the delay**: faster flood-time reporting is documented for "many" gauges but couldn't be confirmed for DFW, and in-flood gauges we probed didn't show it.
47. **Keep the headline after delay-aware tuning**: the only challenger tied on validation (bootstrap), and switching after seeing the test storm would break the rule.
48. **Respect each data provider's terms**: Fort Worth's OneRain Contrail terms forbid automated access and its robots.txt disallows everything, so it was not used; Flood Data North Texas blocks automated requests, so it was not used either. The City of Dallas feed is public, linked from the city's own page, and has no stated restrictions; it is polled once every 5 minutes at most.
49. **Pin gauges with duplicate series** to the series the model was trained on (Deer Creek).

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
13. **Supabase, email and SMS aren't connected yet** (they need your keys; see How to
    run). Everything falls back to local files and a logged stub until then.
14. **Safe routing** was skipped in Round 1; built as a guide in Round 2.

**Round 2 problems**

15. **The USGS API blocked this computer temporarily** (firewall "Request blocked")
    after heavy downloading. Fallback: stopped all USGS jobs, waited, then resumed at 1
    request per minute with long back-offs.
16. **Kerr County gauges went dark in the flood.** 4 had gaps, and Kerrville sent nothing
    in the hours before its flood. Reported per gauge (`readings_in_3h_to_1h_before_each_onset`).
17. **Milwaukee gauges had no flood stage in USGS metadata.** Fallback: the NWS NWPS API,
    with a datum check against USGS peaks.
18. **The radar download kept stalling** (a worker process died and the pool waited
    forever). Fixed with timeouts and retries per hour. NLDI had no basin for one gauge
    (08061551), so a fallback by river-segment ID was added.
19. **15-minute data files were committed to git by mistake** (about 106 MB). Untracked
    before anything was pushed. They are still in local history; if you want a smaller
    repo before pushing, ask me to rewrite that commit.
20. **Lidar gave impossible road heights** at 2 of 3 candidate crossings. Fixed by adding
    physical checks instead of trusting the numbers.
21. **The routing service ignored "avoid this point"** requests. Fixed by avoiding small
    squares around each flagged crossing instead.
22. **The Mac restarted mid-run** and killed the downloads and the delay probe. All jobs
    resumed from the cache. The probe has a 22-hour gap, which is reported.
23. **Live reading times were wrong** (pandas 3 `stack()` change; Round 2 item 8). Fixed.

**Round 3 problems**

24. **`app/.env.example` was never committed** (the app's `.gitignore` ignores `.env*`).
    Fixed with an explicit exception.
25. **Deer Creek gauge has two "Primary" series** 1.6-1.8 ft apart; the client had kept the
    right one only by luck of ordering. Pinned (`config.SERIES_PIN`).
26. **USGS PDFs refused the web reader (HTTP 403)** but downloaded normally; quotes were
    checked in the PDFs themselves.
27. **The NWS gauge list timed out for the whole country** (HTTP 504); split into 12
    regions. One region (the Northeast) was rate-limited (HTTP 429) and was skipped, not
    retried.
28. **Two city data sites can't be used automatically** (terms / bot protection); see
    Round 3 item 3.
29. **GitHub's 30-minute schedule ran hours apart.** The scheduled runs of "Live forecast
    and alerts" started at 23:25, 04:14, 13:51, 21:43 and 03:13 UTC (Dec 5-7): gaps of 4.8,
    9.6, 7.9 and 5.5 hours instead of 30 minutes. GitHub delays or drops scheduled runs on
    free repositories when it's busy, so this can't be fixed in the workflow file.
    Fallback: a free external cron service (cron-job.org) starts the workflow through
    GitHub's API (`workflow_dispatch`) every 30 minutes, using a fine-grained token that
    can only touch this repository's Actions (setup in "How to run"). GitHub's own
    schedule stays as a backup; a scheduled run exits early if a run finished less than
    25 minutes ago, so the two don't double the requests to USGS.
30. **Run #7 (Dec 6, 3:43 PM CST) failed after 14 min 35 s.** The log shows the cause:
    `RuntimeError: IEM download failed for AFW` (the airport rain for Fort Worth Alliance
    from the Iowa Environmental Mesonet). The rain client tried 5 times with a 300-second
    timeout each, then raised, and that one error ended the whole run. No gauge failed.
    The live run could also have hung on USGS (up to 40 retries with waits up to 15 min).
    Fixes (`pipeline/p7_live.py`, `usgs.py`, `rain_asos.py`, new `sb.py`, workflow):
    - Live requests use short timeouts and few retries: USGS 3 tries of 45 s, IEM 2 tries
      of 45 s, Supabase 3 tries of 30 s. Bulk downloads keep the patient settings.
    - **One gauge or one rain station failing never fails the run.** It is skipped, shown
      as a warning on the run page and listed in the run summary. A missing rain station
      is treated as missing, as in training: each gauge averages its 3 nearest stations
      that have data.
    - USGS gauges are fetched about 11 per request (5 requests per run instead of 39). If
      a batch fails, its gauges are retried one by one, within a 10-minute budget.
    - The run fails (red in GitHub) only if no gauge has data or Supabase can't be
      written, so a real outage is still visible.
    - Step time limits (install 5 min, forecast 15 min, alerts 5 min), pip retries, and
      the Node 24 versions of the checkout and Python actions (the log warned Node 20 is
      deprecated).
    Tests: the new code gave **identical** stage, forecasts and states to the old code on
    the 34 gauges whose latest reading was the same in both runs. With injected failures
    (one USGS batch, one gauge, rain at AFW and DAL) it published 35 gauges in 70 s. With
    everything down it stopped in 1 s with a clear error (exit 1).
31. **The Live tab showed the Dec 4 model run after successful Action runs.** The app's
    `/api/live` reads Supabase first, but when that read failed it **silently** served the
    bundled `app/public/data/live.json`. That file's run time is 2026-12-05 03:36 UTC,
    which is Dec 4, 9:36 PM in Dallas, exactly the run the Live tab showed. The read
    failure was most likely the `SUPABASE_URL` value (a URL ending in `/rest/v1` makes
    supabase-js request `/rest/v1/rest/v1/...`). After you set the bare URL, the
    deployed `/api/live` returned `source: "supabase"` with the Action's latest run.
    Fixes so it can't happen silently again:
    - `SUPABASE_URL` is normalized everywhere: a trailing `/` or `/rest/v1` is stripped
      in the app (`app/src/lib/supabase.ts`) and in the pipeline (`pipeline/sb.py`).
    - If Supabase is configured but the read fails or is empty, `/api/live` says
      `source: "file-fallback"`, writes the error to the Vercel function log, and the Live
      tab shows "Couldn't reach the live database, so this is an older saved forecast"
      (also in Spanish). The old-data warning and grey "unknown" crossings still apply.
    - `/api/live` calls `connection()`, so Next.js always runs it at request time and
      never freezes a build-time copy.
    **Checked after pushing (Dec 7, 2026):**
    - Vercel redeployed on its own after the push. The new "file-fallback" text was in
      the site's JavaScript.
    - Action run #9 ran on the new code (`workflow_dispatch`, commit 6d35cc1), with every
      step green. The forecast step took 1 min 52 s and logged "Live predictions for 36
      gauges at 2026-12-07T06:17:44Z ... Upserted to Supabase", with no warnings.
    - Then https://floodwatch-dfw.vercel.app/api/live (the data the Live tab reads)
      returned `source: "supabase"` and `generated_at: 2026-12-07T06:17:44+00:00`. That
      matches run #9 to the second, and all 36 gauge rows had been updated in that run.
      The Live tab shows this as "Model run" Dec 7, 12:17 AM (Dallas time).

---

## 6. Weak spots a judge might poke at (and how to answer)

1. **"Real data arrives late, so your lead times are too good."** Correct, and measured.
   Live USGS data is a median 41 min old (90th percentile 66 min). With that delay, the
   Aug 2022 storm drops from 18 to 8 of 24 warned in time (Round 2 item 5). Re-tuning the
   warnings for the delay on validation doesn't win any back (Round 3 item 4), and
   gauges we watched while in flood still reported about hourly (Round 3 item 2). *Fix:*
   the delay is mostly USGS's own pipeline (gauges send readings in batches), so it's
   outside our control. City crossing sensors (Dallas's feed refreshes every 15 min and
   was a median 9 min old, Round 3 item 3) or radar nowcasts are the way around it.
2. **"The new headline did worse on the 2022 storm than the old model."** True (18 vs 20
   of 24 warned, 11 vs 8 false alarms). It won on 2024-25 validation, and choosing by the
   test storm would be cheating. Both results are reported.
3. **"It misses the big rivers."** The headline missed Trinity at Dallas, Trinity below
   Dallas, West Fork at Grand Prairie, East Fork near Crandall and Mountain Creek. 2024-25
   had no big-river floods, so validation couldn't reward catching them. *Fix:* per-gauge
   models for big rivers (helped error in item 6, not catches yet), or the NWS river
   forecasts for those few gauges, which already exist.
4. **"Crossings aren't measured, so how do you know a crossing flooded?"** We don't. We
   know its gauge passed a high-water level. Road height could be checked for only 1 of
   937 crossings (item 7). *Fix:* partner with a city that has sensors at crossings.
5. **"Your threshold isn't the official flood stage."** On purpose: crossings flood below
   river flood stage. With the NWS stage the model scores higher (CSI 0.67 vs 0.37 on the
   14 gauges that have one), and that's what the nationwide test uses.
6. **"Did it peek at the future?"** Splits by time, the month around the storm held out,
   and a strict model whose data, cleaning and thresholds are all from before Aug 10, 2022:
   validation CSI 0.464 vs 0.467 for the headline.
7. **"It's one storm."** Also: 321 validation onsets, 6 other big storms left out one at a
   time (70 of 97 warned), and two floods in other states/regions (Kerr County, Milwaukee).
8. **"Too many false alarms."** 3.09 per gauge per year at the chosen setting. The
   trade-off curve (`outputs/p9_tradeoff.png`) shows the cost of fewer: every step down
   in alarms loses catches. Alerts are limited to one per crossing per 6 hours.
9. **"Gauges fail in big floods."** Kerrville went dark before its flood. The app shows
   Unknown, never calm, when data is over 3 hours old.
10. **"Rain data is thin."** 10 airports for the metro. Radar and USGS rain gauges each
    helped on equal data, but have too little history (5 years and 1 year) to beat the
    10-year model yet.
11. **"Does it work for managed rivers?"** Several gauges are below dams. Dam releases
    aren't in the model. *Fix:* add reservoir release data.
12. **"A free routing server isn't reliable."** True. The route guide is a guide, says
    so, and fails visibly ("did not answer").

---

## 7. How to run it, step by step

**You need:** a Mac or PC, Python 3.13, Node.js 20+ (you have it through `nvm`), Git, and
about 4 GB of disk space.

### Reproduce the results
1. **Set up Python** (one time)
   ```bash
   cd ~/floodwatch
   python3.13 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```
2. **Optional but faster:** a free key from https://api.data.gov/signup/, then
   `export USGS_API_KEY=your-key` in the terminal before downloading.
3. **Round 1 pipeline** (downloads are cached; without a key they take many hours)
   ```bash
   cd pipeline
   ../.venv/bin/python p1_gauges.py
   cd .. && ./run_downloads.sh && cd pipeline
   ../.venv/bin/python p3_build_dataset.py
   ../.venv/bin/python p4_model.py
   ../.venv/bin/python p5_backtest.py
   ```
4. **Round 2 pipeline**
   ```bash
   ../.venv/bin/python build_15min.py                 # 15-minute series from the cache
   ../.venv/bin/python p9_warning_rules.py            # item 4
   ../.venv/bin/python p10_storm_holdout.py           # item 4
   for e in baseline step15 tune15 tune_hourly horizon6 pergauge; do ../.venv/bin/python p12_experiments.py $e; done
   ../.venv/bin/python mrms_archive.py                # radar archive (large download)
   ../.venv/bin/python p12_experiments.py mrms && ../.venv/bin/python p12_experiments.py mrms15 && ../.venv/bin/python p12_experiments.py mrms15_full
   ../.venv/bin/python usgs_rain_download.py          # slow on purpose: 1 request/minute
   ../.venv/bin/python p12_experiments.py usgsrain
   ../.venv/bin/python p12_experiments.py report
   ../.venv/bin/python p15_headline.py                # headline backtest + replay states
   ../.venv/bin/python p13_crossing_elevation.py      # item 7
   ../.venv/bin/python p8_nationwide.py kerr && ../.venv/bin/python p8_nationwide.py milwaukee
   ../.venv/bin/python latency_probe.py 12 5          # 12 hours, every 5 minutes
   ../.venv/bin/python p11_latency.py                 # item 5
   ../.venv/bin/python p6_export_app.py               # app data
   ../.venv/bin/python p7_live.py                     # one live forecast now
   ```
5. **Run the app locally**
   ```bash
   cd ../app
   npm install
   npm run dev
   ```
   Open http://localhost:3000 (Spanish: http://localhost:3000/?lang=es). If `npm` isn't
   found, run `nvm use 24` first.

### Before you push (public repository)
1. Nothing secret is committed (Round 3 item 1). Re-check any time with
   `git status --ignored` and by searching for `sb_secret`, `xkeysib`, `AC` + 32 hex
   characters, and your own email in `git grep`.
2. **Commit author email: done.** Every commit's author and committer email was rewritten
   to your GitHub noreply address (name kept), and this repository's `user.email` is set
   to it, so future commits use it too. Check with `git log --format='%an <%ae>' | sort -u`.
3. The repository is about 9.5 MB; the largest file is the live model (1.9 MB).

### Keys: what goes where
Never paste a key into a chat, a commit or the app's code.

| Key | Where to get it | Where it goes |
|---|---|---|
| `SUPABASE_URL` | Supabase → Project Settings → API (Data API). The bare `https://<ref>.supabase.co` (a trailing `/` or `/rest/v1` is stripped automatically) | `app/.env.local`, Vercel env vars, GitHub secret |
| GitHub token for the 30-minute trigger | GitHub → Settings → Developer settings → Fine-grained tokens (steps below) | **cron-job.org only.** Not in GitHub secrets, the app, Vercel or any file |
| `SUPABASE_PUBLISHABLE_KEY` (public) | Supabase → Project Settings → API Keys → Publishable key | `app/.env.local`, Vercel env vars |
| `SUPABASE_SECRET_KEY` (secret) | Supabase → Project Settings → API Keys → Secret key | **GitHub secret only.** Never in the app, `.env.local` or Vercel |
| `BREVO_API_KEY` | Brevo → SMTP & API → API keys | GitHub secret |
| `ALERT_FROM_EMAIL` | an email address you verified as a sender in Brevo | GitHub secret |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` | Twilio Console home page | GitHub secrets |
| `TWILIO_FROM_NUMBER` | the Twilio phone number you buy/get on trial (format +1...) | GitHub secret |
| `USGS_API_KEY` (optional) | https://api.data.gov/signup/ | GitHub secret |
| `APP_URL` | your Vercel site URL, e.g. https://floodwatch-xyz.vercel.app | GitHub **variable** (not secret), for unsubscribe links |

Steps:
1. **Supabase:** SQL Editor → paste `supabase/schema.sql` → Run. Then copy
   `app/.env.example` to `app/.env.local` and fill in the two public values.
2. **GitHub:** create a repository, push this project. Repository → Settings → Secrets and
   variables → Actions: add the secrets above under "Secrets" and `APP_URL` under
   "Variables". Then Actions → "Live forecast and alerts" → Run workflow, to test.
   A public repository gets unlimited Action minutes; a private one gets 2,000 free
   minutes a month, and this job uses roughly 1,400-2,900 (every 30 min, 1-2 min each),
   so a private repo may need the schedule changed to hourly.
3. **Vercel:** sign in with GitHub → Add New → Project → import the repo → set **Root
   Directory = `app`** → add `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` under
   Environment Variables → Deploy. Put the resulting URL in the `APP_URL` variable.
4. **Twilio trial accounts** can only text numbers you've verified in the console, and
   messages start with "Sent from your Twilio trial account". Texting the public needs a
   paid account and US A2P 10DLC registration.

### Reliable 30-minute runs (free external trigger)
GitHub's own schedule ran 5-10 hours apart (Problems, 29). cron-job.org (free) calls
GitHub's API every 30 minutes to start the workflow. The token it uses can only start,
re-run or cancel Actions runs in this one repository; it can't read secrets, change code
or touch other repositories. Never paste it into a chat, an issue, a commit or a file.

**A. Make the token (GitHub)**
1. On github.com, click your profile picture (top right) → **Settings**.
2. Left sidebar, at the bottom → **Developer settings**.
3. **Personal access tokens** → **Fine-grained tokens** → **Generate new token**.
4. **Token name:** `floodwatch-cron`. **Expiration:** the latest date offered that is
   after the competition (GitHub may cap it at a year). Put a calendar reminder a week
   before it expires.
5. **Resource owner:** `akhileadara-maker`.
6. **Repository access:** **Only select repositories** → pick `floodwatch-dfw`.
7. **Permissions** → **Repository permissions** → **Actions** → **Read and write**. Leave
   everything else at "No access" ("Metadata: Read-only" is added automatically and is
   required).
8. **Generate token**. GitHub shows it once (it starts with `github_pat_`). Keep the tab
   open for step B.4 and don't save it anywhere else.

**B. Make the cron job (cron-job.org)**
1. Go to https://cron-job.org → **Sign up** (free) → confirm your email → log in.
2. **Cronjobs** → **Create cronjob**.
3. **Common** tab:
   - **Title:** `FloodWatch live forecast`
   - **URL:** `https://api.github.com/repos/akhileadara-maker/floodwatch-dfw/actions/workflows/live.yml/dispatches`
   - **Enable job:** on
   - **Execution schedule:** every 30 minutes
4. **Advanced** tab:
   - **Request method:** `POST`
   - **Headers** (add one row for each):
     - `Accept` = `application/vnd.github+json`
     - `Authorization` = `Bearer ` followed by the token from A.8 (one space after
       "Bearer")
     - `X-GitHub-Api-Version` = `2022-11-28`
     - `Content-Type` = `application/json`
   - **Request body:** `{"ref":"main"}`
5. **Notifications** tab: turn on the email for failed executions.
6. Click **Test run**. You should see **HTTP 204** (success, no content). Then **Create**
   (or **Save**).
7. Close the GitHub tab with the token.

**C. Check it**
- GitHub → repository → **Actions** → "Live forecast and alerts": a new run with event
  `workflow_dispatch` appears within a minute of the test, and then every 30 minutes.
- Each run's **Summary** lists gauges predicted, rain stations that answered, and anything
  skipped. A yellow warning means something was skipped but the forecast was published;
  red means nothing was published.
- The site: https://floodwatch-dfw.vercel.app → **Live** → "Model run" time should be
  less than about 45 minutes old. Or open https://floodwatch-dfw.vercel.app/api/live:
  `"source": "supabase"` and a recent `generated_at` (UTC).

**If the test run doesn't return 204:** 401 = the token is mistyped or expired (check
the space after "Bearer"); 403 = the token lacks Actions "Read and write"; 404 = a typo
in the URL, or the token wasn't given this repository; 422 = the body isn't exactly
`{"ref":"main"}`. If GitHub says a User-Agent is required, add a header `User-Agent` =
`floodwatch-cron`.

**If the token leaks or expires:** GitHub → Settings → Developer settings → Fine-grained
tokens → `floodwatch-cron` → **Delete** (or **Regenerate**), then put the new one in the
cron-job.org Authorization header. Also note: GitHub turns off a public repository's
*scheduled* workflows after 60 days with no commits; the cron-job.org trigger keeps working.

---

## 8. Status of the "possible changes" list

| # | Change | Status |
|---|---|---|
| 1 | 15-minute steps | Done; new headline (item 6) |
| 2 | 6-hour horizon | Tested; worse on validation (item 6) |
| 3 | NWS flood stage | Compared (item 4); used for the nationwide test |
| 4 | MRMS radar input | Tested 2020-25; helps on equal data, not adopted (item 6) |
| 5 | USGS rain gauges | Tested 2023 on; helps a little, too little history (item 6) |
| 6 | Measured data delay | Done (item 5) |
| 7 | Consecutive warning hours | Tested; hurts badly (item 4) |
| 8 | Trade-off curve | Done (`outputs/p9_tradeoff.png`) |
| 9 | Leave-one-storm-out | Done, 6 storms (item 4) |
| 10 | Per-gauge models | Tested; not adopted (item 6) |
| 11 | Road elevation | Done where valid: 1 crossing (item 7) |
| 12 | Supabase + GitHub Action | Built; needs your keys |
| 13 | Real texting | Built (Twilio + Brevo email); needs your keys |
| 14 | Route guide | Built as a guide (item 9) |
| 15 | Popup forecast chart | Done |
| 16 | Spanish | Done |
| 17 | Vercel deploy | Ready; needs your login |

Ideas not done: reservoir release data for gauges below dams; a radar nowcast (where rain
will be in the next hour).

**Next steps for crossing sensors (Round 3 item 3):**
1. **City of Fort Worth High Water Warning System** (water-level sensors at about 55
   low-water crossings, flashers, rain at 39 crossings): ask the city's Transportation
   and Public Works stormwater group for data access or an export of past storms. Its
   public site (https://cs-029.onerain.com/, OneRain Contrail) forbids automated access,
   and the Contrail API needs an account.
   Source: https://www.fortworthtexas.gov/departments/tpw/stormwater/floodwarning
2. **Flood Data North Texas** (NCTCOG's regional gauge-sharing network, OneRain Contrail):
   https://www.flooddatantx.com/ blocks automated requests; ask NCTCOG about research
   access. It could cover Arlington, Grand Prairie and other member cities.
3. **City of Dallas FRWS**: run `p16_dallas_frws.py probe` during real storms (or add it
   to the GitHub Action, saving snapshots to Supabase). That builds the history needed
   to check crossing-level warnings, and shows whether the city's sensors trip before
   or after our forecasts. Ask the city for site coordinates and past readings, and what
   the PT values mean.
