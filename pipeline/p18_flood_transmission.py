"""Round 3, item 2: do USGS gauges report faster DURING high water?

USGS documents say many gauges switch from 1-4 hour satellite transmissions to every
15 minutes when a stage threshold (often the NWS flood stage) or a rate-of-rise
trigger is exceeded (sources in REVIEW.md). Our latency probe (p11) ran on a dry DFW
night, so it could not see this. This script measures it directly on gauges that are
in flood somewhere in the U.S. right now:

  find            NWS NWPS gauge list (12 regional boxes, 3 s apart), keep gauges whose
                  observed flood category is action/minor/moderate/major, look up each
                  one's USGS site number (gauge detail, 3 s apart)
  probe H M       poll USGS latest-continuous for all of them in ONE request every M
                  minutes for H hours (gage height 00065)
  report          data age (poll time - newest reading) and how far the newest reading
                  advances between polls (60 min steps = hourly transmission,
                  15 min steps = flood-mode transmission)

Run:  .venv/bin/python pipeline/p18_flood_transmission.py find | probe 1.5 10 | report
Outputs: data/raw/flood_transmission/*, outputs/p18_flood_transmission.json
"""
import json
import sys
import time

import pandas as pd
import requests

import usgs
from config import OUTPUTS, RAW, USER_AGENT, USGS_API

NWPS = "https://api.water.noaa.gov/nwps/v1"
DIR = RAW / "flood_transmission"
DIR.mkdir(parents=True, exist_ok=True)
H = {"User-Agent": USER_AGENT}
FLOOD = ("action", "minor", "moderate", "major")


def find():
    gauges = []
    for x in (-125, -110, -95, -80):
        for y in (24, 34, 42):
            box = {"bbox.xmin": x, "bbox.ymin": y, "bbox.xmax": -66 if x == -80 else x + 15,
                   "bbox.ymax": 50 if y == 42 else y + 10, "srid": "EPSG_4326"}
            r = requests.get(f"{NWPS}/gauges", params=box, headers=H, timeout=120)
            if r.ok:
                gauges += r.json().get("gauges", [])
            else:
                print("box", box, "HTTP", r.status_code)        # reported, not retried
            time.sleep(3)
    fl = [g for g in gauges if ((g.get("status") or {}).get("observed") or {}).get("floodCategory") in FLOOD]
    rows = []
    for g in fl:
        d = requests.get(f"{NWPS}/gauges/{g['lid']}", headers=H, timeout=60).json()
        rows.append({"lid": g["lid"], "state": g["state"]["abbreviation"], "name": g["name"],
                     "flood_category": g["status"]["observed"]["floodCategory"],
                     "nws_valid_time": g["status"]["observed"]["validTime"], "usgs_id": d.get("usgsId")})
        time.sleep(3)
    out = {"found_utc": str(pd.Timestamp.now(tz="UTC")), "nws_gauges_listed": len(gauges),
           "in_flood_category": len(fl), "gauges": rows}
    (DIR / "flood_gauges.json").write_text(json.dumps(out, indent=1))
    print(len(gauges), "listed;", len(fl), "at action or above;", sum(1 for r in rows if r["usgs_id"]), "USGS")


def probe(hours, every_min):
    usgs.USE_CACHE = False
    ids = [g["usgs_id"] for g in json.loads((DIR / "flood_gauges.json").read_text())["gauges"] if g["usgs_id"]]
    path = DIR / "polls.csv"
    end = time.time() + hours * 3600
    while time.time() < end:
        t0 = pd.Timestamp.now(tz="UTC")
        try:
            r = usgs.get_json(f"{USGS_API}/collections/latest-continuous/items", {
                "f": "json", "monitoring_location_id": ",".join(f"USGS-{i}" for i in ids),
                "parameter_code": "00065", "limit": 1000, "skipGeometry": "true",
                "properties": "monitoring_location_id,time,last_modified,value"})
            df = pd.DataFrame([f["properties"] for f in r.get("features", [])]).assign(poll_time=t0)
            df.to_csv(path, mode="a", header=not path.exists(), index=False)
            print(f"{t0:%Y-%m-%dT%H:%M:%SZ} ok {len(df)} rows", flush=True)
        except Exception as e:
            print(f"{t0:%Y-%m-%dT%H:%M:%SZ} fail {type(e).__name__}", flush=True)
        time.sleep(every_min * 60)


def report():
    meta = json.loads((DIR / "flood_gauges.json").read_text())
    cat = {f"USGS-{g['usgs_id']}": g["flood_category"] for g in meta["gauges"] if g["usgs_id"]}
    p = pd.read_csv(DIR / "polls.csv")
    for c in ("poll_time", "time", "last_modified"):
        p[c] = pd.to_datetime(p[c], utc=True, format="ISO8601")
    # A few sites carry two gage-height series; keep the freshest reading per site per poll
    p = p.sort_values("time").groupby(["monitoring_location_id", "poll_time"]).tail(1)
    p["age_min"] = (p.poll_time - p.time).dt.total_seconds() / 60
    p["category"] = p.monitoring_location_id.map(cat)
    first = p.drop_duplicates(["monitoring_location_id", "time"])
    ingest = (first.last_modified - first.time).dt.total_seconds() / 60
    # How far the newest reading jumps when it changes = readings delivered per transmission
    steps = []
    for sid, g in p.sort_values("poll_time").groupby("monitoring_location_id"):
        t = g.time.drop_duplicates()
        steps += [{"site": sid, "category": cat.get(sid), "step_min": s}
                  for s in (t.diff().dt.total_seconds() / 60).dropna()]
    st = pd.DataFrame(steps)
    q = lambda v: {"median": round(float(v.median()), 1), "p90": round(float(v.quantile(0.9)), 1), "n": int(v.size)}
    dfw = json.loads((OUTPUTS / "p11_latency.json").read_text())["measured"]["data_age_min"]
    res = {
        "polls": {"first": str(p.poll_time.min()), "last": str(p.poll_time.max()),
                  "n": int(p.poll_time.nunique())},
        "gauges_probed": int(p.monitoring_location_id.nunique()),
        "by_flood_category": {c: int(n) for c, n in p.drop_duplicates("monitoring_location_id").category.value_counts().items()},
        "data_age_min_all": q(p.age_min),
        "data_age_min_minor_or_worse": q(p[p.category.isin(["minor", "moderate", "major"])].age_min),
        "data_age_min_action": q(p[p.category == "action"].age_min),
        "ingest_delay_min": q(ingest.dropna()),
        "newest_reading_step_min_counts": {str(int(k)): int(v) for k, v in st.step_min.value_counts().sort_index().items()} if len(st) else {},
        "gauges_with_any_15min_step": sorted(st[st.step_min <= 15].site.unique().tolist()) if len(st) else [],
        "dfw_dry_night_data_age_min_for_comparison": dfw,
        "nws_source": f"{NWPS}/gauges (observed floodCategory at {meta['found_utc']})",
        "caveat": ("Gauges at 'action' are below NWS flood stage, where a flood-stage trigger would "
                   "not fire yet; slow big rivers rarely trip rate-of-rise triggers. A gauge "
                   "reporting hourly here may still switch to 15 minutes in a flash flood."),
    }
    (OUTPUTS / "p18_flood_transmission.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    {"find": find, "report": report}.get(sys.argv[1], lambda: probe(float(sys.argv[2]), float(sys.argv[3])))()
