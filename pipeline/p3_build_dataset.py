"""Phase 3 (part B): build the training table from the downloaded history.

Run (after p3_download_history.py):  .venv/bin/python pipeline/p3_build_dataset.py
Outputs:
  data/processed/dataset.parquet     one row per (gauge, hour) with features + targets + split
  data/processed/thresholds.csv      per-gauge "high water" threshold
  data/processed/upstream.json       which gauges are upstream of which
  outputs/p3_dataset_summary.txt     row counts, storms in the data
"""
import json

import numpy as np
import pandas as pd

from config import (EVENT_END, EVENT_START, HOLDOUT_END, HOLDOUT_START, OUTPUTS, PROCESSED)
from features import build_features
from p2_rain_crossings import SNAP_M, gauge_network, min_dist_m

VAL_START = pd.Timestamp("2024-01-01T00:00:00Z")
STRICT_END = pd.Timestamp(HOLDOUT_START)   # for the "train only on the past" check
THRESHOLD_PCTL = 99.5


def upstream_map(gauges):
    """Gauge B is upstream of gauge A if B sits on A's upstream river network.
    Reuses the NLDI flowlines already cached by Phase 2 (no new downloads)."""
    nets = {sid: gauge_network(sid) for sid in gauges.site_id}
    ups = {}
    for a in gauges.itertuples():
        ups[a.site_id] = [b.site_id for b in gauges.itertuples()
                          if b.site_id != a.site_id
                          and min_dist_m(b.lon, b.lat, nets[a.site_id]["UT"]) <= SNAP_M]
    return ups


STUCK_HOURS = 72
LONG_STUCK_HOURS = 24 * 30   # flat for a whole month = broken, at any level
MAX_STUCK_FRACTION = 0.25
MIN_THRESHOLD_HOURS = 24 * 183   # a threshold needs at least ~6 months of training hours


def remove_stuck(stage, stats_ok, tag=""):
    """QUALITY CHECK: blank out stretches where a sensor is stuck.

    Example: Village Ck at Burleson reads 12.92 ft, unchanging to 0.01 ft, for
    most of 2024-25 while the creek normally sits near 5.7 ft. Real creeks can
    sit flat at LOW water (a still pool), so we only flag stretches that are
    both flat (moves less than 0.02 ft over 72 hours) AND high (above the
    gauge's 90th percentile). Separately, a gauge that moves less than 0.02 ft
    in 30 days is treated as broken at any level (real creeks always move a
    little over a month). This is cleaning historical data, so it may look
    at the whole window around each hour; it is not a model feature.

    stats_ok: which hours may be used for the STATISTICS (the 90th percentile and
    the "stuck more than 25% of the record" decision). The main dataset uses every
    hour except the held-out month; the strict dataset only hours before Aug 10, 2022.
    """
    test = (stage.index >= pd.Timestamp(EVENT_START)) & (stage.index < pd.Timestamp(EVENT_END))
    out = stage.copy()
    rows = []
    for c in stage.columns:
        s = stage[c]
        # Pass 1: flat for a whole month, at any level
        rng30 = s.rolling(LONG_STUCK_HOURS, min_periods=LONG_STUCK_HOURS // 2).max() - s.rolling(LONG_STUCK_HOURS, min_periods=LONG_STUCK_HOURS // 2).min()
        # mark every hour inside each flagged window, not just the window end
        flat = (rng30 <= 0.02)[::-1].astype(float).rolling(LONG_STUCK_HOURS, min_periods=1).max()[::-1] > 0
        # Pass 2: flat for 72 h AND high. "High" is measured on what is left
        # after pass 1, so a long stuck stretch can't drag the 90th percentile up.
        rng = s.rolling(STUCK_HOURS, min_periods=STUCK_HOURS).max() - s.rolling(STUCK_HOURS, min_periods=STUCK_HOURS).min()
        flat_end = (rng <= 0.02) & (s > s[~flat & stats_ok].quantile(0.90))
        flat |= flat_end[::-1].astype(float).rolling(STUCK_HOURS, min_periods=1).max()[::-1] > 0
        out.loc[flat, c] = np.nan
        rows.append({"site_id": c, "stuck_hours_removed": int((flat & stats_ok).sum()),
                     "hours_with_data": int((s.notna() & stats_ok).sum()),
                     "removed_in_test_storm": int((flat & test & s.notna()).sum())})
    qc = pd.DataFrame(rows)
    # A gauge stuck for more than a quarter of its record can't be trusted at
    # all (its other readings may sit on a floor, too): drop it entirely.
    qc["dropped"] = qc.stuck_hours_removed > MAX_STUCK_FRACTION * qc.hours_with_data
    qc.to_csv(OUTPUTS / f"p3_stuck_sensor_qc{tag}.csv", index=False)
    print(f"Stuck-sensor QC{tag} (gauges with any hours removed):\n" + qc[qc.stuck_hours_removed > 0].to_string(index=False))
    print(f"  hours removed inside the Aug 2022 test window: {int(qc.removed_in_test_storm.sum())}")
    return out.drop(columns=qc.site_id[qc.dropped].tolist())


def make_thresholds(train_rows, gauges):
    """99.5th percentile of training-hour stage per gauge. Gauges with fewer than
    MIN_THRESHOLD_HOURS training hours get no threshold (a percentile of a few
    months of data says little about floods)."""
    thr = train_rows.groupby("site_id")["stage"].quantile(THRESHOLD_PCTL / 100).round(2).rename("threshold_ft")
    n = train_rows.groupby("site_id")["stage"].count().rename("train_hours")
    out = pd.concat([thr, n], axis=1).reset_index()
    out.loc[out.train_hours < MIN_THRESHOLD_HOURS, "threshold_ft"] = np.nan
    return out.merge(gauges[["site_id", "name", "nws_flood_stage_ft"]], on="site_id")


def label_split(t):
    t = pd.DatetimeIndex(t)
    split = np.where(t >= VAL_START, "val", "train").astype(object)
    hold = (t >= pd.Timestamp(HOLDOUT_START)) & (t < pd.Timestamp(HOLDOUT_END))
    split[hold] = "holdout"   # never used for training or validation
    test = (t >= pd.Timestamp(EVENT_START)) & (t < pd.Timestamp(EVENT_END))
    split[test] = "test"      # the Aug 2022 event
    return split


def main():
    gauges = pd.read_csv(PROCESSED / "gauges.csv")
    gauges = gauges[gauges.has_event_data].reset_index(drop=True)
    rain_gauges = pd.read_csv(PROCESSED / "rain_gauges.csv")
    stage = pd.read_parquet(PROCESSED / "stage_hourly.parquet")
    rain = pd.read_parquet(PROCESSED / "rain_hourly.parquet")
    stage = stage[[c for c in gauges.site_id if c in stage.columns]]
    # One shared hourly clock for everything
    idx = pd.date_range(stage.index.min(), stage.index.max(), freq="1h")
    stage, rain = stage.reindex(idx), rain.reindex(idx)
    raw_stage, all_gauges = stage, gauges
    hold = (idx >= pd.Timestamp(HOLDOUT_START)) & (idx < pd.Timestamp(HOLDOUT_END))
    stage = remove_stuck(raw_stage, stats_ok=~hold)
    gauges = all_gauges[all_gauges.site_id.isin(stage.columns)].reset_index(drop=True)
    # Readings over 4 in/hour at a single gauge are far beyond DFW records:
    # treated as sensor errors.
    rain = rain.where(rain <= 4.0)
    # QUALITY CHECK: some airport rain sensors under-report badly (in Phase 2,
    # Alliance airport showed 0.00 in while radar showed 4 in). DFW stations sit
    # close together, so a healthy sensor's long-term average should be close
    # to its neighbors'. Drop any station whose average annual rain in the
    # TRAINING years is below 70% of the median station.
    train_rain = rain[rain.index < pd.Timestamp(HOLDOUT_START)]
    yearly = train_rain.resample("YE").sum(min_count=24 * 200).mean()
    keep = yearly >= 0.7 * yearly.median()
    rain_qc = pd.DataFrame({"mean_annual_in": yearly.round(1), "kept": keep})
    rain_qc.to_csv(OUTPUTS / "p3_rain_station_qc.csv")
    print("Rain station QC (mean annual inches, training years):\n" + rain_qc.to_string())
    rain = rain.loc[:, keep[keep].index]
    rain_gauges = rain_gauges[rain_gauges.site_id.isin(rain.columns)].reset_index(drop=True)

    ups = upstream_map(gauges)
    (PROCESSED / "upstream.json").write_text(json.dumps(ups, indent=1))

    df = build_features(stage, rain, gauges, rain_gauges, ups)
    df["split"] = label_split(df["time"])
    df["strict_train"] = (df["time"] < STRICT_END)   # only data from BEFORE the event

    # High-water threshold per gauge, from TRAINING hours only
    thresholds = make_thresholds(df[df.split == "train"], gauges)
    thresholds.to_csv(PROCESSED / "thresholds.csv", index=False)
    df.to_parquet(PROCESSED / "dataset.parquet")

    # ---- STRICT version (Round 2 fix): every statistic from before Aug 10, 2022 ----
    # The stuck-sensor percentile and drop decision, the rain-station check (already
    # pre-2022 above) and the thresholds all use only hours before HOLDOUT_START.
    pre = idx < pd.Timestamp(HOLDOUT_START)
    stage_s = remove_stuck(raw_stage, stats_ok=pre, tag="_strict")
    gauges_s = all_gauges[all_gauges.site_id.isin(stage_s.columns)].reset_index(drop=True)
    ups_s = {k: [u for u in v if u in set(gauges_s.site_id)] for k, v in upstream_map(gauges_s).items()}
    ds = build_features(stage_s, rain, gauges_s, rain_gauges, ups_s)
    ds["split"] = label_split(ds["time"])
    ds["strict_train"] = ds["time"] < STRICT_END
    thr_s = make_thresholds(ds[ds.strict_train & (ds.split == "train")], gauges_s)
    thr_s.to_csv(PROCESSED / "thresholds_strict.csv", index=False)
    ds.to_parquet(PROCESSED / "dataset_strict.parquet")
    both = thresholds.merge(thr_s[["site_id", "threshold_ft", "train_hours"]], on="site_id", how="outer",
                            suffixes=("_main", "_strict"))
    both.to_csv(OUTPUTS / "p3_thresholds_main_vs_strict.csv", index=False)
    print(f"Strict dataset: {ds.site_id.nunique()} gauges, {thr_s.threshold_ft.notna().sum()} with a strict threshold")
    print(both[["site_id", "name", "threshold_ft_main", "threshold_ft_strict", "train_hours_strict"]].to_string(index=False))

    lines = [f"Rows (gauge-hours): {len(df):,}",
             f"Gauges: {df.site_id.nunique()}   Rain gauges: {rain.shape[1]}",
             f"Time span: {df.time.min()} to {df.time.max()}",
             "Rows with a 1-hour target by split:",
             df.dropna(subset=["target_1h"]).split.value_counts().to_string(),
             f"Gauges with upstream gauges: {sum(1 for v in ups.values() if v)}",
             "",
             "Biggest DFW storms in the data (mean 24-h rain across rain gauges, top days):"]
    daily = rain.resample("1D").sum(min_count=1).mean(axis=1).sort_values(ascending=False)
    lines.append(daily.head(12).round(2).to_string())
    (OUTPUTS / "p3_dataset_summary.txt").write_text("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
