"""Live mode: download the latest readings, run the HEADLINE model, publish risk states.

Run on a schedule (the GitHub Action .github/workflows/live.yml runs it every 30 min):
    python pipeline/p7_live.py

Model: gradient boosting on 15-minute steps (data/live/model15.joblib), with the
warning sensitivity f chosen on 2024-25 validation (data/live/settings.json).
It uses exactly the same feature code as training (features15.py).

Writes app/public/data/live.json. If SUPABASE_URL and SUPABASE_SECRET_KEY are set
(GitHub Action secrets, never the web app), it also upserts into `live_predictions`.

USGS requests: one per gauge per run (~39). Without an API key USGS allows only
about 100 requests/hour in practice, so set USGS_API_KEY (free from api.data.gov)
for runs every 30 minutes.
"""
import json
import os

import joblib
import numpy as np
import pandas as pd
import requests

import rain_asos
import usgs
from config import APP_DATA, OUTPUTS, P_STAGE, PROCESSED, ROOT
from features15 import FEATURES15, build_features15, to_15min

LOOKBACK_DAYS = 8   # the 7-day-low feature needs a week of history (+ margin)
SETTINGS = json.loads((ROOT / "data" / "live" / "settings.json").read_text())


def main():
    usgs.USE_CACHE = False   # never serve "live" data from an old cache
    thr = pd.read_csv(PROCESSED / "thresholds.csv").set_index("site_id")["threshold_ft"].dropna()
    gauges = pd.read_csv(PROCESSED / "gauges.csv")
    gauges = gauges[gauges.site_id.isin(thr.index)].reset_index(drop=True)
    rain_gauges = pd.read_csv(PROCESSED / "rain_gauges.csv")
    qc = pd.read_csv(OUTPUTS / "p3_rain_station_qc.csv", index_col=0)    # same stations as training
    rain_gauges = rain_gauges[rain_gauges.site_id.isin(qc.index[qc.kept])].reset_index(drop=True)
    ups = json.loads((PROCESSED / "upstream.json").read_text())
    models = joblib.load(ROOT / SETTINGS["model_file"])
    f = SETTINGS["warning_f"]

    now = pd.Timestamp.now(tz="UTC").floor("15min")
    start = now - pd.Timedelta(days=LOOKBACK_DAYS)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    idx = pd.date_range(start + pd.Timedelta(minutes=15), now, freq="15min")
    stage = {}
    for sid in gauges.site_id:
        s = usgs.continuous(sid, P_STAGE, start.strftime(fmt), now.strftime(fmt), chunk_days=LOOKBACK_DAYS + 1)
        if len(s):
            stage[sid] = to_15min(s).reindex(idx)
    stage = pd.DataFrame(stage, index=idx)
    rain = pd.DataFrame({sid: rain_asos.hourly(sid, start, now, use_cache=False) for sid in rain_gauges.site_id})
    rain = rain.where(rain <= 4.0)

    feats = build_features15(stage, rain, gauges, rain_gauges, ups, with_targets=False)
    # Latest 15-minute step that has a real reading, per gauge (sensors report with a delay)
    # (dropna is required: pandas 3's stack() keeps empty cells, which would label a
    # forward-filled old value with the current time and defeat the app's staleness check)
    raw_obs = stage.stack().dropna().rename("obs").reset_index().rename(columns={"level_0": "time", "level_1": "site_id"})
    feats = feats.merge(raw_obs[["time", "site_id"]], on=["time", "site_id"])
    feats = feats.sort_values("time").groupby("site_id").tail(1).reset_index(drop=True)
    preds = np.column_stack([feats.stage.values + models[k].predict(feats[FEATURES15]) for k in (1, 2, 3)])
    rows = []
    stamp = pd.Timestamp.now(tz="UTC").strftime(fmt)
    for (_, r), p in zip(feats.iterrows(), preds):
        t = thr[r.site_id]
        base = r.stage - r.stage_above_7d_min
        trigger = t - f * max(t - base, 0)
        state = (3 if r.stage >= t else 2 if p.max() >= trigger
                 else 1 if max(p.max(), r.stage) >= base + 0.5 * (t - base) else 0)
        rows.append({"site_id": r.site_id, "obs_time": r.time.strftime(fmt), "stage_ft": round(float(r.stage), 2),
                     "pred_1h_ft": round(float(p[0]), 2), "pred_2h_ft": round(float(p[1]), 2),
                     "pred_3h_ft": round(float(p[2]), 2), "threshold_ft": round(float(t), 2),
                     "state": int(state), "updated_at": stamp})
    (APP_DATA / "live.json").write_text(json.dumps({"generated_at": stamp if rows else None,
                                                     "model": SETTINGS["model"], "gauges": rows}, indent=1))
    print(f"Live predictions for {len(rows)} gauges at {stamp}; states: "
          f"{pd.Series([r['state'] for r in rows]).value_counts().sort_index().to_dict()}")

    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_SECRET_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if url and key and rows:
        h = {"apikey": key, "Content-Type": "application/json",
             "Prefer": "resolution=merge-duplicates"}           # upsert on primary key site_id
        if not key.startswith("sb_"):
            h["Authorization"] = f"Bearer {key}"                # legacy JWT keys
        r = requests.post(f"{url}/rest/v1/live_predictions", json=rows, timeout=30, headers=h)
        r.raise_for_status()
        print("Upserted to Supabase.")


if __name__ == "__main__":
    main()
