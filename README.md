# FloodWatch DFW

Forecasts which creeks next to low-water road crossings in Dallas-Fort Worth are about to
reach high water, **minutes to a few hours ahead**, shows them on a map in English and
Spanish, sends opt-in alerts, and offers a route guide that avoids flagged crossings.
Built for the 2027 Presidential SI Challenge (Trailblazer track).

Most flood deaths in Texas happen when people drive into flooded roads. FloodWatch reads
USGS stream gauges and airport rain gauges, uses a gradient boosting model (trained on 10
years of DFW data, forecasting every 15 minutes) to predict water levels 1, 2 and 3 hours
ahead, and flags the low-water crossings tied to each gauge.

**This is a student research project, not an official warning system.** Crossings are not
measured directly. Never drive into water: Turn Around, Don't Drown.

How we test it:
- **Aug 21-22, 2022 Dallas flash flood**, replayed step by step with only the data that
  existed at each moment. The model never saw it in training. It is the "final exam": every
  setting is chosen on the 2024-25 validation years, never on this storm.
- **Nationwide test**: the DFW-trained model, unchanged, on the July 4, 2025 Guadalupe River
  (Kerr County, TX) flood and the Aug 2025 Milwaukee, WI flood.
- Leave-one-storm-out, a strict leakage check, and a backtest with real measured data delays.

All results, decisions, problems and weak spots: **REVIEW.md**. Demo outline: **DEMO.md**.

## Data sources

| What | Source | Notes |
|---|---|---|
| Stream water levels (gage height) | [USGS Water Data OGC API](https://api.waterdata.usgs.gov/ogcapi/v1) (`continuous`, `latest-continuous`, `time-series-metadata`, `monitoring-locations`) | 15-minute data. The old waterservices.usgs.gov API is not used. |
| Rain (model input) | [NOAA ASOS airport stations](https://mesonet.agron.iastate.edu/request/download.phtml) via the Iowa Environmental Mesonet | Hourly; 10 of 14 DFW stations pass quality checks |
| Radar rain | [NOAA MRMS](https://registry.opendata.aws/noaa-mrms-pds/) MultiSensor QPE 01H Pass2 (AWS) | Event maps/replay, plus a 2020-2025 basin-average archive for an experiment |
| USGS rain gauges | Same USGS API (`00045`) | Only 2023 onward exists; used in an experiment |
| Official flood stages | [NWS National Water Prediction Service API](https://api.water.noaa.gov/nwps/v1) | Flood stage per gauge, with a datum check against USGS peaks |
| River network, basins | [USGS NLDI](https://api.water.usgs.gov/nldi) | Upstream/downstream gauges, drainage-basin outlines |
| Low-water crossings | [TxGIO statewide low-water crossing inventory](https://feature.geographic.texas.gov/arcgis/rest/services/Basemap/Low_Water_Crossing/MapServer) | 937 crossings in the DFW box |
| Road elevation | [USGS 3DEP Elevation Point Query Service](https://epqs.nationalmap.gov/v1/docs) (1 m lidar) | Only for the few crossings where it is physically valid |
| Live warnings | [NWS API](https://api.weather.gov) `alerts/active` | Shown in the app |
| Map and routing | OpenStreetMap tiles; [FOSSGIS Valhalla](https://valhalla1.openstreetmap.de) routing | Free, no key |

USGS rate limit: the API advertises 1,000 requests/hour without a key, but in practice it
allowed about 100/hour and once blocked this computer temporarily after heavy downloading.
Every response is cached in `data/raw/http_cache/`. A free key from https://api.data.gov/signup/
(`USGS_API_KEY`) raises the limit.

## Project layout

```
pipeline/                    Python: data, features, models, backtests
  config.py                  every setting, including REGIONS (any bounding box)
  usgs.py, rain_asos.py      cached data clients;  nws_stages.py  NWS flood stages
  p1 ... p7                  Round 1 phases (gauges, rain + crossings, history, models,
                             hourly backtest, app export, live forecasts)
  features.py / features15.py   feature code (hourly / 15-minute), shared by training and live
  p8_nationwide.py           DFW model on other regions (kerr, milwaukee)
  p9_warning_rules.py        NWS flood stage, consecutive hours, trade-off curves
  p10_storm_holdout.py       leave-one-storm-out
  p11_latency.py             data delay analysis (+ latency_probe.py to collect it)
  p12_experiments.py         lead-time experiments (15-min steps, 6 h, radar, USGS rain, per-gauge)
  p13_crossing_elevation.py  road elevation at valid crossings
  p14_notify.py              sends alerts (email / SMS / stub)
  p15_headline.py            backtest of the headline (15-minute) model + replay states
  mrms_archive.py, usgs_rain_download.py, build_15min.py   data builders
  p16_dallas_frws.py         City of Dallas flood roadway warning sensors (live feed)
  p17_delay_tuning.py        warning sensitivity re-tuned with the measured data delay
  p18_flood_transmission.py  do gauges report faster during floods? (live probe)
app/                         Next.js web app (map, replay, live, alerts, route guide, Spanish)
supabase/schema.sql          database tables + Row Level Security
.github/workflows/live.yml   live forecast + alerts every 30 minutes
data/live/                   the model file the live job uses
outputs/                     charts and result files (every number in REVIEW.md comes from here)
```

## How to run

Step by step (including keys and deployment): **REVIEW.md, "How to run"**. Short form:

```bash
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
cd pipeline
../.venv/bin/python p1_gauges.py && cd .. && ./run_downloads.sh && cd pipeline   # many hours without a USGS key
../.venv/bin/python p3_build_dataset.py && ../.venv/bin/python p4_model.py && ../.venv/bin/python p5_backtest.py
../.venv/bin/python build_15min.py
../.venv/bin/python p12_experiments.py baseline && ../.venv/bin/python p12_experiments.py step15 && ../.venv/bin/python p12_experiments.py tune15
../.venv/bin/python p15_headline.py && ../.venv/bin/python p6_export_app.py
cd ../app && npm install && npm run dev      # http://localhost:3000   (Spanish: /?lang=es)
```
