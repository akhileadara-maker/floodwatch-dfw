"""Round 2, item 5: measure how late live USGS readings arrive.

Polls the USGS `latest-continuous` collection (the newest reading of every
gage-height sensor in the DFW box, in ONE request) every few minutes and logs:
  poll_time      when we asked (UTC)
  site_id        gauge
  obs_time       when the newest available reading was measured
  last_modified  when USGS says that reading landed in its database

"Data age" at a poll = poll_time - obs_time. That's exactly what a live
forecaster has to live with: at time t, the newest reading it can see is
`age` minutes old. p13_latency.py analyzes the log.

Run:  .venv/bin/python pipeline/latency_probe.py [hours] [interval_minutes]
"""
import csv
import sys
import time
from datetime import datetime, timezone

import requests

from config import BBOX, P_STAGE, RAW, USER_AGENT, USGS_API

OUT = RAW / "latency"
OUT.mkdir(parents=True, exist_ok=True)
LOG = OUT / "polls.csv"


def poll(session):
    params = {"f": "json", "bbox": ",".join(map(str, BBOX)), "parameter_code": P_STAGE,
              "limit": 1000, "skipGeometry": "true"}
    r = session.get(f"{USGS_API}/collections/latest-continuous/items", params=params, timeout=60)
    r.raise_for_status()
    return r.json()["features"]


def main():
    hours = float(sys.argv[1]) if len(sys.argv) > 1 else 12
    every = float(sys.argv[2]) if len(sys.argv) > 2 else 3
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    new = not LOG.exists()
    end = time.time() + hours * 3600
    with LOG.open("a", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["poll_time", "site_id", "obs_time", "last_modified", "value"])
        while time.time() < end:
            t0 = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            try:
                for f in poll(s):
                    p = f["properties"]
                    w.writerow([t0, p["monitoring_location_id"], p["time"], p.get("last_modified"), p["value"]])
                fh.flush()
                print(t0, "ok", flush=True)
            except Exception as e:   # a failed poll is just skipped (logged), never faked
                print(t0, "poll failed:", repr(e)[:200], flush=True)
            time.sleep(every * 60)


if __name__ == "__main__":
    main()
