"""Live mode: download the latest readings, run the HEADLINE model, publish risk states.

Run on a schedule (the GitHub Action .github/workflows/live.yml runs it every 30 min):
    python pipeline/p7_live.py

Model: gradient boosting on 15-minute steps (data/live/model15.joblib), with the
warning sensitivity f chosen on 2024-25 validation (data/live/settings.json).
It uses exactly the same feature code as training (features15.py).

Writes app/public/data/live.json. If SUPABASE_URL and SUPABASE_SECRET_KEY are set
(GitHub Action secrets, never the web app), it also upserts into `live_predictions`.

USGS requests: gauges are fetched about 11 at a time (~5 requests per run). If a batch
fails, its gauges are retried one by one. USGS_API_KEY (free from api.data.gov) is
optional but raises the rate limit.

RELIABILITY (Round 3 follow-up; run #7 died after 14 min because ONE airport's rain
download kept timing out):
  * short timeouts and few retries for every live request (USGS, IEM, Supabase)
  * one gauge or one rain station failing never fails the run: it is skipped, logged,
    and listed in the run summary (a missing rain station is treated as missing, the
    same as in training: each gauge averages its 3 nearest stations that have data)
  * a time budget: once FETCH_BUDGET_MIN has passed, remaining fallbacks are skipped
  * the run fails only if NO gauge could be predicted or Supabase can't be written,
    so a real outage is visible in GitHub
  * --min-gap-min N: exit early if Supabase already has a run newer than N minutes
    (used for GitHub's own schedule, which is a backup to the external 30-min trigger)
"""
import argparse
import json
import os
import sys
import time

import joblib
import numpy as np
import pandas as pd

import rain_asos
import sb
import usgs
from config import APP_DATA, OUTPUTS, P_STAGE, PROCESSED, ROOT, SERIES_PIN
from features15 import FEATURES15, build_features15, to_15min

LOOKBACK_DAYS = 8   # the 7-day-low feature needs a week of history (+ margin)
SETTINGS = json.loads((ROOT / "data" / "live" / "settings.json").read_text())
FETCH_BUDGET_MIN = 10   # the workflow step has a 15-minute limit
BATCH = 11              # gauges per USGS request (8 days x 96 readings x 11 < 10,000 rows)


def gh(kind, msg):
    """Print a GitHub Actions annotation (shows on the run page) and a plain log line."""
    print(f"::{kind}::{msg}" if os.environ.get("GITHUB_ACTIONS") else f"{kind.upper()}: {msg}", flush=True)


def last_run_age_min():
    """Minutes since the newest row in Supabase live_predictions (None if unknown)."""
    try:
        r = sb.call("GET", "live_predictions", attempts=2,
                    params={"select": "updated_at", "order": "updated_at.desc", "limit": 1}).json()
        return (pd.Timestamp.now(tz="UTC") - pd.Timestamp(r[0]["updated_at"])).total_seconds() / 60 if r else None
    except Exception as e:
        print(f"  couldn't read the last run time ({type(e).__name__}); running anyway")
        return None


def fetch_stage(sites, start, end, t0):
    """{site: 15-min Series} for every gauge we could get, plus the gauges that failed."""
    out, failed = {}, []
    over = lambda: time.monotonic() - t0 > FETCH_BUDGET_MIN * 60
    plain = [s for s in sites if s not in SERIES_PIN]
    one_by_one = [s for s in sites if s in SERIES_PIN]
    for i in range(0, len(plain), BATCH):
        b = plain[i:i + BATCH]
        try:
            out.update(usgs.continuous_many(b, P_STAGE, start, end))
        except Exception as e:
            gh("warning", f"USGS batch of {len(b)} gauges failed ({type(e).__name__}); trying them one by one")
            one_by_one += b
    for sid in one_by_one:
        if over():
            failed.append(sid)
            continue
        try:
            s = usgs.continuous(sid, P_STAGE, start, end, chunk_days=LOOKBACK_DAYS + 1)
            if len(s):
                out[sid] = s
        except Exception as e:
            print(f"  {sid}: {type(e).__name__}", flush=True)
            failed.append(sid)
    if failed:
        gh("warning", f"USGS: no data for {len(failed)} gauge(s) this run (skipped): {', '.join(failed)}")
    return out, failed


def fetch_rain(stations, start, end, t0):
    out, failed = {}, []
    for sid in stations:
        if time.monotonic() - t0 > FETCH_BUDGET_MIN * 60:
            failed.append(sid)
            continue
        try:
            out[sid] = rain_asos.hourly(sid, start, end, use_cache=False, attempts=2, timeout=45)
        except Exception as e:
            print(f"  rain {sid}: {type(e).__name__}", flush=True)
            failed.append(sid)
    if failed:
        gh("warning", f"Airport rain missing for {len(failed)} of {len(stations)} station(s) (treated as "
                      f"missing; nearby stations fill in): {', '.join(failed)}")
    return out, failed


def summary(lines):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a") as f:
            f.write("\n".join(lines) + "\n")


def main(min_gap_min=None):
    t0 = time.monotonic()
    if min_gap_min and sb.configured():
        age = last_run_age_min()
        if age is not None and age < min_gap_min:
            print(f"Last run was {age:.0f} min ago (< {min_gap_min}); skipping this scheduled run.")
            summary([f"Skipped: last run was {age:.0f} min ago."])
            if os.environ.get("GITHUB_OUTPUT"):
                with open(os.environ["GITHUB_OUTPUT"], "a") as f:
                    f.write("skipped=true\n")
            return

    usgs.USE_CACHE = False   # never serve "live" data from an old cache
    usgs.MAX_ATTEMPTS, usgs.MAX_WAIT, usgs.TIMEOUT = 3, 30, 45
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
    raw, usgs_failed = fetch_stage(list(gauges.site_id), start.strftime(fmt), now.strftime(fmt), t0)
    stage = pd.DataFrame({sid: to_15min(s).reindex(idx) for sid, s in raw.items()}, index=idx)
    rain, rain_failed = fetch_rain(list(rain_gauges.site_id), start, now, t0)
    # Same table as before when any station answered; an empty hourly table if none did
    rain = pd.DataFrame(rain) if rain else pd.DataFrame(index=pd.date_range(start.ceil("1h"), now.floor("1h"), freq="1h"))
    rain = rain.where(rain <= 4.0)
    if len(rain_failed) == len(rain_gauges):
        gh("error", "No airport rain at all this run: forecasts use creek levels only and will be late in rain.")

    if not raw:
        summary(["### Live forecast run", "- **USGS returned no gauge data; nothing published.**"])
        gh("error", "USGS returned no gauge data (outage or blocked?). Nothing was published.")
        sys.exit(1)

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
    states = pd.Series([r["state"] for r in rows]).value_counts().sort_index().to_dict()
    print(f"Live predictions for {len(rows)} gauges at {stamp}; states: {states}")
    lines = ["### Live forecast run", f"- Model run: {stamp}",
             f"- Gauges predicted: {len(rows)} of {len(gauges)}"
             + (f" (no data: {', '.join(usgs_failed)})" if usgs_failed else ""),
             f"- Airport rain stations: {len(rain_gauges) - len(rain_failed)} of {len(rain_gauges)}"
             + (f" (missing: {', '.join(rain_failed)})" if rain_failed else ""),
             f"- States: {states}", f"- Time: {time.monotonic() - t0:.0f} s"]
    if not rows:
        summary(lines + ["- **No gauge could be predicted; nothing published.**"])
        gh("error", "No gauge could be predicted (USGS unreachable?). Nothing was published.")
        sys.exit(1)

    if sb.configured():
        # Upsert on primary key site_id. Gauges missing this run keep their old row; the
        # app marks a gauge unknown once its reading is over 3 hours old.
        sb.call("POST", "live_predictions", json=rows, extra_headers={"Prefer": "resolution=merge-duplicates"})
        print("Upserted to Supabase.")
        lines.append("- Published to Supabase.")
    summary(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-gap-min", type=float, default=None,
                    help="skip if Supabase already has a run newer than this many minutes")
    main(ap.parse_args().min_gap_min)
