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
    tr = df[df.split == "train"]
    thr = tr.groupby("site_id")["stage"].quantile(THRESHOLD_PCTL / 100).round(2).rename("threshold_ft")
    n_train = tr.groupby("site_id")["stage"].count().rename("train_hours")
    thresholds = pd.concat([thr, n_train], axis=1).reset_index()
    thresholds = thresholds.merge(gauges[["site_id", "name", "nws_flood_stage_ft"]], on="site_id")
    thresholds.to_csv(PROCESSED / "thresholds.csv", index=False)

    df.to_parquet(PROCESSED / "dataset.parquet")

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
