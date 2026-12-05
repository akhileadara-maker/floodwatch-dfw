"""Round 3, item 3: City of Dallas Flood Roadway Warning System (FRWS) as a data source.

What it is: the City of Dallas Stormwater "SDM Flood Roadway Warning System Status" page
(http://fc.dallascityhall.com/html/frws/frwsmap.html, linked from the City's Floodplain and
Drainage Management page) reads a public XML file from the city's SCADA system,
http://fc.dallascityhall.com/scada/points.xml, every few seconds. For each of 41 FRWS
sites it holds a water-level reading ("NNN-PT-0", pressure transducer) and a warning
state ("NNN-STATE-0": GREEN / YELLOW / RED). The file has ONE timestamp (local time) for
the whole snapshot, no per-reading times, no coordinates and no history.

This script (gently: one request per poll, every 5 minutes):
  sites     site numbers + names from the status page; geocode the street addresses with
            the U.S. Census Bureau geocoder (public, no key); intersections ("A @ B")
            can't be geocoded that way and are reported as such
  probe H M poll points.xml for H hours every M minutes; record feed time vs fetch time
  report    match sites to inventory crossings (<= 250 m), summarize freshness vs USGS

Run:   .venv/bin/python pipeline/p16_dallas_frws.py sites|probe 2 5|report
Output: data/raw/dallas_frws/*, outputs/p16_dallas_frws.json / .csv
"""
import json
import re
import sys
import time
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
import requests

from config import OUTPUTS, PROCESSED, RAW, USER_AGENT

PAGE = "http://fc.dallascityhall.com/html/frws/frwsmap.html"
FEED = "http://fc.dallascityhall.com/scada/points.xml"
CENSUS = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
DIR = RAW / "dallas_frws"
DIR.mkdir(parents=True, exist_ok=True)
H = {"User-Agent": USER_AGENT}
MATCH_M = 250


def sites():
    html = requests.get(PAGE, headers=H, timeout=60).text
    rows = []
    for num, name in re.findall(r'title="FRWS Site (\d+) - ([^"]+)"', html):
        name = " ".join(name.split())
        rec = {"site": int(num), "name": name, "lon": None, "lat": None, "geocode": ""}
        addr = re.sub(r"^(SBX|SLX|SSX|SFCX)\s+", "", name)          # strip internal prefixes
        if "@" in addr or not re.match(r"^\d", addr):
            rec["geocode"] = "intersection or landmark: not geocodable by address"
        else:
            r = requests.get(CENSUS, headers=H, timeout=60, params={
                "address": f"{addr}, Dallas, TX", "benchmark": "Public_AR_Current", "format": "json"})
            m = r.json().get("result", {}).get("addressMatches", [])
            if m:
                rec.update(lon=m[0]["coordinates"]["x"], lat=m[0]["coordinates"]["y"],
                           geocode=f"Census: {m[0]['matchedAddress']}")
            else:
                rec["geocode"] = "Census: no match"
            time.sleep(1)
        rows.append(rec)
    df = pd.DataFrame(rows)
    df.to_csv(DIR / "sites.csv", index=False)
    print(df.to_string())


def snapshot():
    t0 = pd.Timestamp.now(tz="UTC")
    r = requests.get(FEED, headers=H, timeout=60)
    r.raise_for_status()
    root = ET.fromstring(r.content)
    feed = pd.Timestamp(pd.to_datetime(root.get("date"), format="%d-%b-%Y-%H:%M:%S")).tz_localize("America/Chicago")
    vals = {p.get("acronym"): (p.text or "").strip() for p in root.iter("point")}
    out = []
    for k, v in vals.items():
        m = re.match(r"^(\d{3})-(PT|STATE)-0$", k)
        if m:
            out.append({"fetch_utc": t0, "feed_time": feed.tz_convert("UTC"), "site": int(m.group(1)),
                        "kind": m.group(2), "value": v})
    return t0, feed, pd.DataFrame(out)


def probe(hours, every_min):
    end = time.time() + hours * 3600
    path = DIR / "polls.csv"
    while time.time() < end:
        try:
            t0, feed, df = snapshot()
            df.to_csv(path, mode="a", header=not path.exists(), index=False)
            print(f"{t0:%Y-%m-%dT%H:%M:%SZ} ok feed={feed.tz_convert('UTC'):%H:%M:%SZ} "
                  f"age={(t0 - feed).total_seconds() / 60:.1f} min", flush=True)
        except Exception as e:                       # keep probing; log the failure
            print(f"{pd.Timestamp.now(tz='UTC'):%Y-%m-%dT%H:%M:%SZ} fail {type(e).__name__}", flush=True)
        time.sleep(every_min * 60)


def haversine_m(lon1, lat1, lon2, lat2):
    lon1, lat1, lon2, lat2 = map(np.radians, (lon1, lat1, lon2, lat2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 6_371_000 * 2 * np.arcsin(np.sqrt(a))


def report():
    s = pd.read_csv(DIR / "sites.csv")
    c = pd.read_csv(PROCESSED / "crossings.csv")
    usgs_lat = json.loads((OUTPUTS / "p11_latency.json").read_text())["measured"]["data_age_min"]
    matches = []
    for r in s.dropna(subset=["lon"]).itertuples():
        d = haversine_m(r.lon, r.lat, c.lon.values, c.lat.values)
        for i in np.where(d <= MATCH_M)[0]:
            x = c.iloc[i]
            matches.append({"frws_site": r.site, "frws_name": r.name, "distance_m": round(float(d[i])),
                            "crossing_id": x.crossing_id, "road": x.road, "stream": x.stream, "type": x.type,
                            "gauge_id": x.gauge_id, "match_quality": x.match_quality,
                            "gauge_dist_km": x.gauge_dist_km})
    m = pd.DataFrame(matches)
    m.to_csv(OUTPUTS / "p16_dallas_frws.csv", index=False)

    p = pd.read_csv(DIR / "polls.csv", parse_dates=["fetch_utc", "feed_time"])
    snap = p.drop_duplicates("fetch_utc")
    age = (snap.fetch_utc - snap.feed_time).dt.total_seconds() / 60
    q = lambda v: {"median": round(float(v.median()), 1), "p90": round(float(v.quantile(0.9)), 1),
                   "max": round(float(v.max()), 1), "n": int(v.size)}
    last = p[p.fetch_utc == p.fetch_utc.max()]
    states = last[last.kind == "STATE"].value.value_counts().to_dict()
    pt = pd.to_numeric(last[last.kind == "PT"].value, errors="coerce")
    res = {
        "source": {"status_page": PAGE, "feed": FEED,
                   "linked_from": "https://dallascityhall.com/departments/waterutilities/stormwater-operations/Pages/FloodplainandDrainageManagement.aspx"},
        "frws_sites": int(len(s)),
        "sites_geocoded": int(s.lon.notna().sum()),
        "sites_not_geocodable": s[s.lon.isna()][["site", "name", "geocode"]].to_dict("records"),
        "match_radius_m": MATCH_M,
        "frws_sites_matching_an_inventory_crossing": int(m.frws_site.nunique()) if len(m) else 0,
        "matched_crossings": m.to_dict("records"),
        "feed_freshness_min": q(age),
        "polls": {"first": str(snap.fetch_utc.min()), "last": str(snap.fetch_utc.max()),
                  "successful": int(len(snap))},
        "usgs_data_age_min_for_comparison": usgs_lat,
        "latest_states": states,
        "latest_water_level_readings": {"sites": int(pt.notna().sum()), "max": float(pt.max()),
                                        "median": float(pt.median())},
        "caveats": [
            "The feed has one timestamp per snapshot (the SCADA poll), not per-sensor reading times, "
            "so freshness here is the snapshot age, a lower bound on reading age.",
            "No history: past storms (Aug 2022, 2024-25) can't be checked against it. Checking "
            "crossing-level results needs readings collected during future storms.",
            "Units and the depth meaning of PT values are not documented on the page.",
        ],
    }
    (OUTPUTS / "p16_dallas_frws.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: v for k, v in res.items() if k != "matched_crossings"}, indent=1, default=str))
    if len(m):
        print(m.to_string())


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "sites":
        sites()
    elif cmd == "probe":
        probe(float(sys.argv[2]), float(sys.argv[3]))
    else:
        report()
