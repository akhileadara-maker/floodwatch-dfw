# Demo video: 3-minute outline + key numbers

This is an outline, not a script to read word for word. Put it in your own words.
Every number below comes from files in `outputs/` (file named next to each one).

## Outline (about 3:00)

**0:00–0:20 — The problem (hook)**
- Show: a photo or news clip of a flooded low-water crossing (find one you're allowed to use).
- Say: most Texas flood deaths happen in vehicles, often at road crossings over creeks.
  Signs say "Turn around, don't drown," but they don't tell you *which* crossing is about
  to flood, or *when*.

**0:20–0:45 — The idea**
- Show: the app's map with all 937 crossings.
- Say: USGS stream gauges measure creek levels every 15 minutes. If a model can predict
  the level 1–3 hours ahead, every crossing near that creek can be warned *before* the water
  gets there.

**0:45–1:15 — How it works (keep it simple)**
- Show: `outputs/p1_event_all_gauges.png`, then `outputs/p4_feature_importance.png`.
- Say: 10 years of hourly data, 39 gauges, 3.7 million gauge-hours. The model looks at how
  fast the creek is rising, recent rain at nearby airports, upstream gauges, and time of
  day and season. It predicts how much the level will change in 1, 2 and 3 hours.
- Point out the top feature: how fast the creek rose in the last hour.

**1:15–2:10 — The proof: replaying August 2022 (the core of the video)**
- Show: the app in **Replay** mode. Press Play. Let viewers see the rain (blue) arrive
  and crossings turn yellow, then orange, then red.
- Say: the model never saw this storm in training. We replay it hour by hour, giving the
  model only what it would have known at each moment.
- Show: `outputs/p5_backtest_hydrographs.png` (White Rock Creek or Mountain Creek panel).
  Point out the orange shading: the warning came on *before* the black line crossed the
  red threshold line.
- Say the headline numbers (below).

**2:10–2:40 — Honest limits**
- Show: `outputs/p5_lead_times.png`.
- Say: the usual warning is about 1 hour, not 3. It missed 4 of 23 floods, including
  Turtle Creek in Dallas, a small urban creek that jumped over its threshold within a
  single hour (it later rose 5.5 feet in two hours). It raised 9 false alarms during the
  storm. Crossings don't have their own sensors, so a crossing's risk comes from the
  nearest gauge on the same river network.

**2:40–3:00 — The app and what's next**
- Show: the **Live** tab (current conditions + NWS warnings), click a crossing, press
  "Watch this crossing", and enter a phone number in the sign-up box.
- Say what you'd do next (pick 1–2 from REVIEW.md section 8).

## Key numbers

| What | Number | Source file |
|---|---|---|
| Stream gauges with gage height in the DFW box | 48 (40 recorded the Aug 2022 storm; 39 used after quality checks) | `data/processed/gauges.csv`, `outputs/p3_stuck_sensor_qc.csv` |
| Low-water crossings in the DFW box | 937 | `data/processed/crossings.csv` |
| Crossings with a good or fair gauge match | 281 | `outputs/p5_backtest_summary.json` |
| Training data | 2015–2025, 3,703,791 gauge-hours | `outputs/p3_dataset_summary.txt` |
| Biggest rain day in the 10 years (average across airport gauges) | Aug 22, 2022: 5.46 in | `outputs/p3_dataset_summary.txt` |
| Most radar rain anywhere in the box, Aug 20–25, 2022 | 15.30 in | Phase 2 output (`p2_rain_crossings.py`) |
| Biggest creek rise during the storm | W Fk Trinity at Greenbelt Rd: 29.9 ft | Phase 1 output (`p1_gauges.py`) |
| 1-hour forecast error at high water, Aug 2022 (lower = better) | Gradient boosting 0.97 ft, linear 1.11 ft, "no change" 1.50 ft | `outputs/p4_model_comparison.md` |
| 3-hour forecast error at high water, Aug 2022 | Gradient boosting 3.02 ft, linear 3.32 ft, "no change" 3.99 ft | `outputs/p4_model_comparison.md` |
| Floods (threshold crossings) during the storm | 23 at 19 gauges | `outputs/p5_backtest_summary.json` |
| Warned in advance / missed | 19 / 4 | same |
| Median warning time | 1 hour (most common), max 3 hours | same |
| False alarms during the storm | 9 (linear model: 12) | same |
| Trusted crossings whose creek flooded, and how many got a warning first | 157 of 166 | same |
| 2024–25 test years: floods caught | 171 of 307 (linear: 175) | same |
| 2024–25 false alarms per gauge per year | 2.04 (linear: 3.47) | same |
| Model trained only on data before the storm | warned 17 of 23, 7 false alarms | same |

## Things to have open before recording

1. The app running (`npm run start` in `app/`), on the Replay tab, at the start of the timeline.
2. `outputs/p5_backtest_hydrographs.png`, `outputs/p5_lead_times.png`, `outputs/p1_event_all_gauges.png`.
3. `outputs/p5_event_animation.gif` as a backup in case the app misbehaves while recording.
