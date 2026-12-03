"""Round 2, item 6: USGS rain gauges in the DFW box, 2023 onward.

In Round 1 these were skipped because the new USGS API has no DFW rain data
before 2023 (so they can't cover the Aug 2022 test storm or most training years).
Here we download what exists (2023-01-01 to 2025-11-01) to test whether a much
denser rain network helps, using a model trained on 2023 only.

Run:  .venv/bin/python pipeline/usgs_rain_download.py
Outputs: data/processed/usgs_rain_gauges.csv, data/processed/usgs_rain_hourly.parquet
"""
import numpy as np
import pandas as pd

import usgs
from config import BBOX, P_PRECIP, PROCESSED

START, END = "2023-01-01T00:00:00Z", "2025-11-01T00:00:00Z"


def to_hourly_rain(s):
    """Interval rain totals -> rain in the hour ENDING at each label.
    Hours missing more than a quarter of their readings are left blank (NaN)
    instead of being counted as dry."""
    if s.empty:
        return s
    step = pd.Series(s.index).diff().median()
    per_hour = max(1, int(round(pd.Timedelta(hours=1) / step)))
    r = s.resample("1h", label="right", closed="right")
    total, count = r.sum(min_count=1), r.count()
    return total.where(count >= 0.75 * per_hour)


def main():
    # Be gentle: an earlier fast download got this computer temporarily blocked by
    # USGS's firewall. One request per minute keeps us far below the limit.
    usgs.POLITE_DELAY = 60
    series = usgs.find_series(P_PRECIP, BBOX)
    meta = pd.DataFrame([{"site_id": s["monitoring_location_id"], "begin": s["begin"], "end": s["end"],
                          "primary": s["primary"]} for s in series])
    meta = meta.sort_values("primary", key=lambda c: c != "Primary").drop_duplicates("site_id")
    meta = meta[pd.to_datetime(meta.end, utc=True, format="ISO8601") > pd.Timestamp(START)]
    locs = usgs.monitoring_locations(meta.site_id.tolist())
    g = meta.merge(locs, on="site_id")
    g.to_csv(PROCESSED / "usgs_rain_gauges.csv", index=False)
    print(f"USGS rain gauges (00045) in the DFW box active since 2023: {len(g)}", flush=True)
    hourly = {}
    for i, r in enumerate(g.itertuples(), 1):
        s = usgs.continuous(r.site_id, P_PRECIP, START, END)
        h = to_hourly_rain(s)
        if len(h):
            hourly[r.site_id] = h
        print(f"  [{i}/{len(g)}] {r.site_id}: {len(s):,} readings, {h.notna().sum():,} hours", flush=True)
    df = pd.DataFrame(hourly)
    df = df.where(df <= 4.0)   # same sensor-error rule as the airport gauges
    df.to_parquet(PROCESSED / "usgs_rain_hourly.parquet")
    print("usgs_rain_hourly:", df.shape)


if __name__ == "__main__":
    main()
