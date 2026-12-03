"""Round 2, item 6: rebuild the raw 15-minute gage-height series from the
download cache (no new downloads: same URLs as p3_download_history.py, so every
page is already in data/raw/http_cache/).

Output: data/processed/stage15/<site>.parquet  (one column, 15-minute readings)
"""
import pandas as pd

import usgs
from config import P_STAGE, PROCESSED
from p3_download_history import clip_window

OUT = PROCESSED / "stage15"
OUT.mkdir(exist_ok=True)


def main():
    g = pd.read_csv(PROCESSED / "gauges.csv")
    for r in g[g.has_event_data].itertuples():
        out = OUT / f"{r.site_id}.parquet"
        if out.exists():
            continue
        s0, e0 = clip_window(r.begin, r.end)
        s = usgs.continuous(r.site_id, P_STAGE, f"{s0:%Y-%m-%dT%H:%M:%SZ}", f"{e0:%Y-%m-%dT%H:%M:%SZ}")
        s.astype("float32").to_frame(r.site_id).to_parquet(out)
        print(r.site_id, len(s), flush=True)


if __name__ == "__main__":
    main()
