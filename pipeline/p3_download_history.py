"""Phase 3 (part A): download years of 15-minute history for every DFW
stream gauge (gage height) from USGS, plus hourly rain from the 14 ASOS
airport weather stations in the box, and save hourly tables.

(USGS rain gauges were the first plan, but in the new USGS API they only have
data from 2023 on, so they can't cover the training years or Aug 2022.)

This is the slow step (thousands of API pages). Every page is cached on
disk, so if it is interrupted just run it again and it resumes.

Run:  .venv/bin/python pipeline/p3_download_history.py
Outputs:
  data/processed/rain_gauges.csv       the ASOS stations used as rain gauges
  data/processed/stage_hourly.parquet   hourly gage height (ft), one column per gauge
  data/processed/rain_hourly.parquet    hourly rain (inches), one column per rain gauge
"""
import pandas as pd

import rain_asos
import usgs
from config import HISTORY_END, HISTORY_START, P_STAGE, PROCESSED


def clip_window(begin, end):
    s = max(pd.Timestamp(HISTORY_START), pd.Timestamp(begin).floor("D"))
    e = min(pd.Timestamp(HISTORY_END), pd.Timestamp(end) if end else pd.Timestamp(HISTORY_END))
    return s, e


def to_hourly_stage(s):
    # Gage height: take the LAST reading in each hour, labeled by the END of the hour.
    # e.g. the value labeled 14:00 is the reading at (or just before) 14:00.
    # Using the end-of-hour label matters: it means "what we knew at 14:00".
    return s.resample("1h", label="right", closed="right").last()


HOURLY = PROCESSED / "hourly"
HOURLY.mkdir(exist_ok=True)


def download(row, param):
    """Download one site and save its HOURLY series right away, so partial
    progress is usable and a restart skips finished sites."""
    out = HOURLY / f"{param}_{row['site_id']}.parquet"
    if out.exists():
        return
    s0, e0 = clip_window(row["begin"], row["end"])
    if s0 >= e0:
        return
    s = usgs.continuous(row["site_id"], param, f"{s0:%Y-%m-%dT%H:%M:%SZ}", f"{e0:%Y-%m-%dT%H:%M:%SZ}")
    print(f"  {row['site_id']} {param}: {len(s):,} readings", flush=True)
    if len(s):
        to_hourly_stage(s).to_frame(row["site_id"]).to_parquet(out)


def combine(param):
    frames = [pd.read_parquet(f) for f in sorted(HOURLY.glob(f"{param}_*.parquet"))]
    return pd.concat(frames, axis=1) if frames else pd.DataFrame()


def main():
    gauges = pd.read_csv(PROCESSED / "gauges.csv")

    rain = rain_asos.stations()
    rain.to_csv(PROCESSED / "rain_gauges.csv", index=False)
    print(f"Stream gauges: {len(gauges)}   Rain stations (ASOS): {len(rain)}")

    # One request at a time. The API advertises 1,000 requests/hour without a
    # key, but in practice it let through only ~100/hour, so parallel downloads
    # would not finish any sooner.
    # Only gauges that recorded the 2022 event: the model and backtest use only
    # these, so downloading the other 8 would cost hours for nothing.
    gauges = gauges[gauges.has_event_data]
    rain_h = pd.DataFrame({sid: rain_asos.hourly(sid, HISTORY_START, HISTORY_END) for sid in rain.site_id})
    rain_h.to_parquet(PROCESSED / "rain_hourly.parquet")
    print("ASOS rain downloaded:", rain_h.shape, flush=True)
    for _, r in gauges.iterrows():
        download(r, P_STAGE)

    stage_h = combine(P_STAGE)
    stage_h.to_parquet(PROCESSED / "stage_hourly.parquet")
    print("stage_hourly:", stage_h.shape, " rain_hourly:", rain_h.shape)


if __name__ == "__main__":
    main()
