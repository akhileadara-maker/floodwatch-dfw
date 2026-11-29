"""Live mode: download the latest readings, run the model, publish risk states.

Run this on a schedule (e.g. every 15-30 minutes with cron or a GitHub Action):
    .venv/bin/python pipeline/p7_live.py

It always writes app/public/data/live.json. If SUPABASE_URL and
SUPABASE_SERVICE_ROLE_KEY are set, it also upserts rows into the Supabase
table `live_predictions`, which the deployed app reads.

Uses ~40 USGS requests per run (one per stream gauge) plus 14 IEM requests,
well under USGS's 1,000/hour limit if run every 15+ minutes.
"""
import json
import os

import joblib
import numpy as np
import pandas as pd
import requests

import rain_asos
import usgs
from config import APP_DATA, HORIZONS, P_STAGE, PROCESSED
from features import FEATURES, build_features
from p3_download_history import to_hourly_stage

LOOKBACK_DAYS = 8   # features need 7 days of history (7-day minimum) + margin


def main():
    usgs.USE_CACHE = False   # never serve "live" data from an old cache
    gauges = pd.read_csv(PROCESSED / "gauges.csv")
    gauges = gauges[gauges.has_event_data].reset_index(drop=True)
    rain_gauges = pd.read_csv(PROCESSED / "rain_gauges.csv")
    ups = json.loads((PROCESSED / "upstream.json").read_text())
    thr = pd.read_csv(PROCESSED / "thresholds.csv").set_index("site_id")["threshold_ft"]
    models = joblib.load(PROCESSED / "models.joblib")

    now = pd.Timestamp.now(tz="UTC").floor("15min")
    start = now - pd.Timedelta(days=LOOKBACK_DAYS)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    stage = {}
    for sid in gauges.site_id:
        s = usgs.continuous(sid, P_STAGE, start.strftime(fmt), now.strftime(fmt), chunk_days=LOOKBACK_DAYS + 1)
        if len(s):
            stage[sid] = to_hourly_stage(s)
    # Rain from ASOS airport stations (same source the model was trained on)
    rain = {sid: rain_asos.hourly(sid, start, now, use_cache=False) for sid in rain_gauges.site_id}
    stage, rain = pd.DataFrame(stage), pd.DataFrame(rain)
    idx = pd.date_range(stage.index.min(), stage.index.max(), freq="1h")
    stage, rain = stage.reindex(idx), rain.reindex(idx).where(lambda r: r <= 4.0)

    feats = build_features(stage, rain, gauges, rain_gauges, ups, with_targets=False)
    # Latest hour that has a real reading, per gauge (sensors report with some delay)
    feats = feats.dropna(subset=["stage"]).sort_values("time").groupby("site_id").tail(1)
    preds = np.column_stack([feats["stage"].values + models[k]["gbm"].predict(feats[FEATURES])
                             for k in HORIZONS])
    rows = []
    for (_, f), p in zip(feats.iterrows(), preds):
        t = thr.get(f.site_id)
        if pd.isna(t):
            continue
        base = f.stage - f.stage_above_7d_min
        state = 3 if f.stage >= t else 2 if p.max() >= t else 1 if max(p.max(), f.stage) >= base + 0.5 * (t - base) else 0
        rows.append({"site_id": f.site_id, "obs_time": f.time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "stage_ft": round(float(f.stage), 2),
                     **{f"pred_{k}h_ft": round(float(p[i]), 2) for i, k in enumerate(HORIZONS)},
                     "threshold_ft": round(float(t), 2), "state": int(state),
                     "updated_at": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ")})
    (APP_DATA / "live.json").write_text(json.dumps({"generated_at": rows[0]["updated_at"] if rows else None,
                                                     "gauges": rows}, indent=1))
    print(f"Live predictions for {len(rows)} gauges; states: "
          f"{pd.Series([r['state'] for r in rows]).value_counts().sort_index().to_dict()}")

    url, key = os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if url and key:
        r = requests.post(f"{url}/rest/v1/live_predictions", json=rows, timeout=30, headers={
            "apikey": key, "Authorization": f"Bearer {key}",
            "Prefer": "resolution=merge-duplicates"})   # upsert on primary key site_id
        r.raise_for_status()
        print("Upserted to Supabase.")


if __name__ == "__main__":
    main()
