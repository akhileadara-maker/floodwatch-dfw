# FloodWatch DFW

Predicts which low-water road crossings in Dallas-Fort Worth will flood **1 to 3 hours
before they do**, shows them on a live map, and lets people sign up for alerts.
Built for the 2027 Presidential SI Challenge (Trailblazer track).

Most flood deaths in Texas happen when people drive into flooded roads. FloodWatch DFW
watches USGS stream gauges and airport rain gauges, uses a machine-learning model to forecast
water levels 1, 2 and 3 hours ahead, and flags every low-water crossing whose creek is
expected to rise past a high-water threshold.

The proof is a **backtest**: we replay the August 21-22, 2022 Dallas flash flood hour by
hour, giving the model only the data it would have had at each moment, and measure
how much warning it gives and how many false alarms it raises. The model never saw
that storm during training.

## Data sources

| What | Source | Notes |
|---|---|---|
| Stream water levels (gage height, 00065) | [USGS Water Data OGC API](https://api.waterdata.usgs.gov/ogcapi/v1) `continuous` + `time-series-metadata` + `monitoring-locations` | 15-minute data. The old waterservices.usgs.gov API is not used. |
| Rain gauges (model input) | [NOAA ASOS airport weather stations](https://mesonet.agron.iastate.edu/request/download.phtml) via the Iowa Environmental Mesonet archive | Hourly rain at 14 DFW airport stations; 10 pass quality checks. USGS rain gauges were tried first, but the new USGS API has no DFW rain data before 2023. |
| Radar rainfall grid | [NOAA MRMS](https://registry.opendata.aws/noaa-mrms-pds/) MultiSensor QPE 01H Pass2, public AWS bucket | ~1 km hourly grid; used for the event map, animation and app replay |
| River network / upstream gauges | [USGS NLDI](https://api.water.usgs.gov/nldi) | Which gauges are upstream/downstream of each crossing |
| Low-water crossings | [Texas Geographic Information Office statewide low-water crossing inventory](https://feature.geographic.texas.gov/arcgis/rest/services/Basemap/Low_Water_Crossing/MapServer) | 937 crossings inside the DFW box |
| Live warnings | [NWS API](https://api.weather.gov) `alerts/active` | Shown in the app's Live tab |

Without an API key the USGS APIs allow **1,000 requests per hour** (shared by the OGC API
and NLDI). Every response is cached in `data/raw/http_cache/`, so nothing downloads twice.
A free key from https://api.data.gov/signup/ set as `USGS_API_KEY` raises the limit.

## Project layout

```
pipeline/            Python: data, features, models, backtest
  config.py          every setting (bounding box, dates, horizons)
  usgs.py            cached USGS API client
  p1_gauges.py       Phase 1: find gauges, pull Aug 2022, chart
  p2_rain_crossings.py   Phase 2: rainfall, crossings, crossing->gauge matching
  p3_download_history.py Phase 3a: years of hourly history (slow: rate limit)
  features.py        feature engineering, shared by training/backtest/live
  p3_build_dataset.py    Phase 3b: features + targets + train/val/test split
  p4_model.py        Phase 4: persistence vs linear vs gradient boosting
  p5_backtest.py     Phase 5: hour-by-hour replay of Aug 2022, charts, animation
  p6_export_app.py   Phase 6: JSON files for the web app
  p7_live.py         live predictions (run on a schedule)
app/                 Next.js web app (map, replay, alerts sign-up)
supabase/schema.sql  database tables + security rules
outputs/             charts, metrics, animation
data/processed/      cleaned tables (data/raw/ is the download cache, not in git)
REVIEW.md            plain-language walkthrough of everything
DEMO.md              video outline + key numbers
```

## How to run

See **REVIEW.md, section 7** for the step-by-step version. Short form:

```bash
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
cd pipeline
../.venv/bin/python p1_gauges.py            # Phase 1: find gauges, pull Aug 2022
cd .. && ./run_downloads.sh && cd pipeline  # Phases 2-3a downloads (about 14 hours without an API key)
../.venv/bin/python p3_build_dataset.py
../.venv/bin/python p4_model.py
../.venv/bin/python p5_backtest.py
../.venv/bin/python p6_export_app.py
../.venv/bin/python p7_live.py              # optional: live predictions
cd ../app && npm install && npm run dev     # http://localhost:3000 (needs Node 20+)
```

## Limits

This is a student research project, **not an official warning system**. A crossing's risk
comes from the nearest connected USGS gauge, not from a sensor at the crossing itself.
See REVIEW.md section 6 for the weak spots.
