"""Official NWS flood categories for USGS gauges, from the NWS National Water
Prediction Service (NWPS) API: https://api.water.noaa.gov/nwps/v1

For each NWS forecast point the API gives the USGS site it uses and four stage
levels (feet, same gage datum as USGS gage height):
  action    "get ready" level
  minor     = the official FLOOD STAGE
  moderate, major

We also keep NWPS's list of recorded crests, so we can CHECK that NWS and USGS
use the same zero (datum): a crest NWS recorded should match the USGS peak at
the same time.

Every response is cached under data/raw/nwps/.
"""
import json
import time

import pandas as pd
import requests

from config import RAW, USER_AGENT

API = "https://api.water.noaa.gov/nwps/v1"
CACHE = RAW / "nwps"
CACHE.mkdir(parents=True, exist_ok=True)


def _get(url, params, name):
    path = CACHE / f"{name}.json"
    if path.exists():
        return json.loads(path.read_text())
    for attempt in range(5):
        r = requests.get(url, params=params, timeout=60, headers={"User-Agent": USER_AGENT})
        if r.status_code == 200:
            path.write_text(r.text)
            time.sleep(0.3)
            return r.json()
        time.sleep(5 * (attempt + 1))
    r.raise_for_status()


def _stage(cats, key):
    v = (cats.get(key) or {}).get("stage")
    return None if v is None or v < -900 else float(v)   # -9999 = not defined


def flood_stages(bbox):
    """One row per USGS site with an NWS forecast point inside bbox."""
    lst = _get(f"{API}/gauges", {"bbox.xmin": bbox[0], "bbox.ymin": bbox[1], "bbox.xmax": bbox[2],
                                 "bbox.ymax": bbox[3], "srid": "EPSG_4326"},
               "list_" + "_".join(str(x) for x in bbox))
    rows = []
    for g in lst.get("gauges", []):
        d = _get(f"{API}/gauges/{g['lid']}", None, g["lid"])
        if not d.get("usgsId"):
            continue
        cats = (d.get("flood") or {}).get("categories") or {}
        crests = (d.get("flood") or {}).get("crests") or {}
        rows.append({"site_id": f"USGS-{d['usgsId']}", "nws_lid": d["lid"], "nws_name": d["name"],
                     "action_ft": _stage(cats, "action"), "flood_stage_ft": _stage(cats, "minor"),
                     "moderate_ft": _stage(cats, "moderate"), "major_ft": _stage(cats, "major"),
                     "crests": json.dumps((crests.get("historic") or []) + (crests.get("recent") or []))})
    return pd.DataFrame(rows).drop_duplicates("site_id") if rows else pd.DataFrame(
        columns=["site_id", "nws_lid", "nws_name", "action_ft", "flood_stage_ft", "moderate_ft", "major_ft", "crests"])


def datum_check(stages, s15_by_site, start, end):
    """For crests NWS recorded inside [start, end): NWS crest vs USGS peak within +-3 h.
    A difference near 0 means NWS stages and USGS gage height share the same zero."""
    out = []
    for r in stages.itertuples():
        s = s15_by_site.get(r.site_id)
        if s is None or not len(s):
            continue
        for c in json.loads(r.crests):
            t = pd.Timestamp(c["occurredTime"])
            if not (pd.Timestamp(start) <= t < pd.Timestamp(end)):
                continue
            w = s[(s.index >= t - pd.Timedelta(hours=3)) & (s.index <= t + pd.Timedelta(hours=3))]
            ev = s[(s.index >= pd.Timestamp(start)) & (s.index < pd.Timestamp(end))]
            if len(w):
                # Some NWS crests carry only a date (time 00:00), so also compare with
                # the USGS peak over the whole event window.
                out.append({"site_id": r.site_id, "crest_time": str(t), "nws_crest_ft": c["stage"],
                            "usgs_peak_within_3h_ft": float(w.max()),
                            "difference_within_3h_ft": round(float(w.max()) - c["stage"], 2),
                            "usgs_event_peak_ft": float(ev.max()),
                            "difference_event_peak_ft": round(float(ev.max()) - c["stage"], 2)})
    return pd.DataFrame(out).drop_duplicates(["site_id", "crest_time"]) if out else pd.DataFrame()
