"""Phase 3 (part A): download years of 15-minute history for every DFW
stream gauge (gage height) and every USGS rain gauge (precipitation),
then shrink it to hourly tables.

This is the slow step (thousands of API pages). Every page is cached on
disk, so if it is interrupted just run it again and it resumes.

Run:  .venv/bin/python pipeline/p3_download_history.py
Outputs:
  data/processed/rain_gauges.csv
  data/processed/stage_hourly.parquet   hourly gage height (ft), one column per gauge
  data/processed/rain_hourly.parquet    hourly rain (inches), one column per rain gauge
"""
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

import usgs
from config import BBOX, HISTORY_END, HISTORY_START, P_PRECIP, P_STAGE, PROCESSED


def clip_window(begin, end):
    s = max(pd.Timestamp(HISTORY_START), pd.Timestamp(begin).floor("D"))
    e = min(pd.Timestamp(HISTORY_END), pd.Timestamp(end) if end else pd.Timestamp(HISTORY_END))
    return s, e


def to_hourly_stage(s):
    # Gage height: take the LAST reading in each hour, labeled by the END of the hour.
    # e.g. the value labeled 14:00 is the reading at (or just before) 14:00.
    # Using the end-of-hour label matters: it means "what we knew at 14:00".
    return s.resample("1h", label="right", closed="right").last()


def to_hourly_rain(s):
    # Rain: SUM the 15-minute amounts in each hour, labeled by the end of the hour,
    # so the value at 14:00 = rain that fell from 13:00 to 14:00.
    # min_count=1 keeps hours with no readings as missing instead of a fake 0.
    return s.resample("1h", label="right", closed="right").sum(min_count=1)


def download(row, param):
    s0, e0 = clip_window(row["begin"], row["end"])
    if s0 >= e0:
        return row["site_id"], None
    s = usgs.continuous(row["site_id"], param, f"{s0:%Y-%m-%dT%H:%M:%SZ}", f"{e0:%Y-%m-%dT%H:%M:%SZ}")
    print(f"  {row['site_id']} {param}: {len(s):,} readings", flush=True)
    return row["site_id"], s


def main():
    gauges = pd.read_csv(PROCESSED / "gauges.csv")

    # Rain gauges: instantaneous precipitation series in the same bounding box
    rain_series = usgs.find_series(P_PRECIP, BBOX)
    rain = pd.DataFrame([{"site_id": r["monitoring_location_id"], "begin": r["begin"],
                          "end": r["end"], "primary": r["primary"]} for r in rain_series])
    rain = rain.sort_values("primary", key=lambda c: c != "Primary").drop_duplicates("site_id")
    rain = rain.merge(usgs.monitoring_locations(rain["site_id"].tolist()), on="site_id")
    rain.to_csv(PROCESSED / "rain_gauges.csv", index=False)
    print(f"Stream gauges: {len(gauges)}   Rain gauges: {len(rain)}")

    # 3 parallel workers: fast enough, still gentle on the API.
    with ThreadPoolExecutor(3) as pool:
        stage = dict(pool.map(lambda r: download(r, P_STAGE), [r for _, r in gauges.iterrows()]))
        precip = dict(pool.map(lambda r: download(r, P_PRECIP), [r for _, r in rain.iterrows()]))

    stage_h = pd.DataFrame({k: to_hourly_stage(v) for k, v in stage.items() if v is not None and len(v)})
    rain_h = pd.DataFrame({k: to_hourly_rain(v) for k, v in precip.items() if v is not None and len(v)})
    stage_h.to_parquet(PROCESSED / "stage_hourly.parquet")
    rain_h.to_parquet(PROCESSED / "rain_hourly.parquet")
    print("stage_hourly:", stage_h.shape, " rain_hourly:", rain_h.shape)


if __name__ == "__main__":
    main()
