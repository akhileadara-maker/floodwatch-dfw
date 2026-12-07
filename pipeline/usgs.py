"""Small client for the USGS Water Data OGC API with a disk cache.

Every HTTP response is saved under data/raw/http_cache/ keyed by a hash of the URL,
so re-running any step never re-downloads. Delete that folder to force fresh data.

Query parameter names were confirmed from the API's own OpenAPI document
(https://api.waterdata.usgs.gov/ogcapi/v1/openapi?f=json):
  bbox, parameter_code, monitoring_location_id, time, limit (max 10000),
  skipGeometry, properties, and the `next` link for paging.
"""
import hashlib
import json
import os
import time

import pandas as pd
import requests

from config import RAW, SERIES_PIN, USGS_API, USER_AGENT

CACHE = RAW / "http_cache"
CACHE.mkdir(parents=True, exist_ok=True)

SESSION = requests.Session()
SESSION.headers["User-Agent"] = USER_AGENT
# Optional: a free api.data.gov key raises the rate limit. Not required.
if os.environ.get("USGS_API_KEY"):
    SESSION.headers["X-Api-Key"] = os.environ["USGS_API_KEY"]


# Live prediction turns this off: "latest data" must never come from an old cache.
USE_CACHE = True
# Seconds to wait after every real (non-cached) request. Raised for slow, gentle downloads.
POLITE_DELAY = 0.25
# Retry limits. Bulk downloads can wait out long outages; the live run (p7_live.py)
# lowers these so one slow request can't use up the GitHub Action's time limit.
MAX_ATTEMPTS = 40
MAX_WAIT = 900       # seconds, longest single wait between attempts
TIMEOUT = 120        # seconds per HTTP request


def get_json(url, params=None, polite_delay=None):
    """GET a URL and return parsed JSON, using the disk cache when possible."""
    req = requests.Request("GET", url, params=params).prepare()
    key = hashlib.sha1(req.url.encode()).hexdigest()
    path = CACHE / f"{key}.json"
    if USE_CACHE and path.exists():
        return json.loads(path.read_text())

    for attempt in range(MAX_ATTEMPTS):
        try:
            r = SESSION.get(req.url, timeout=TIMEOUT)
        except requests.RequestException as e:
            # Back off longer each time, so a blocked or overloaded server isn't hammered
            wait = min(60 * (attempt + 1), MAX_WAIT)
            print(f"  network error {type(e).__name__}, retrying in {wait}s", flush=True)
            time.sleep(wait)
            continue
        if r.status_code == 429:
            # Without an API key, USGS allows 1,000 requests per hour (shared by
            # the OGC API and NLDI). The server tells us how long to wait.
            wait = min(int(r.headers.get("Retry-After", 300)) + 5, MAX_WAIT)
            print(f"  rate limited; waiting {wait}s (cached so far: "
                  f"{len(list(CACHE.glob('*.json')))} pages)", flush=True)
            time.sleep(wait)
            continue
        if r.status_code >= 500:
            wait = min(2 ** attempt * 5, 300, MAX_WAIT)
            print(f"  HTTP {r.status_code}, waiting {wait}s ...", flush=True)
            time.sleep(wait)
            continue
        r.raise_for_status()
        data = r.json()
        if USE_CACHE:
            path.write_text(json.dumps(data))
        time.sleep(POLITE_DELAY if polite_delay is None else polite_delay)  # be polite to a free public API
        return data
    raise RuntimeError(f"Failed after retries: {req.url}")


def get_all_features(url, params):
    """Follow the API's `next` links until every page is collected."""
    feats = []
    data = get_json(url, params)
    while True:
        feats.extend(data.get("features", []))
        nxt = [l["href"] for l in data.get("links", []) if l.get("rel") == "next"]
        if not nxt:
            return feats
        data = get_json(nxt[0])


def find_series(parameter_code, bbox):
    """Instantaneous ("Points") time series for one parameter inside a bbox."""
    feats = get_all_features(
        f"{USGS_API}/collections/time-series-metadata/items",
        {"f": "json", "bbox": ",".join(map(str, bbox)),
         "parameter_code": parameter_code, "limit": 1000},
    )
    rows = []
    for f in feats:
        p = f["properties"]
        if p["computation_period_identifier"] != "Points":
            continue  # skip daily/annual summary series; we want raw 15-min data
        rows.append(p)
    return rows


def monitoring_locations(ids):
    """Name, coordinates, site type and drainage area for a list of site IDs."""
    rows = []
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        feats = get_all_features(
            f"{USGS_API}/collections/monitoring-locations/items",
            {"f": "json", "id": ",".join(chunk), "limit": 1000},
        )
        for f in feats:
            p = f["properties"]
            lon, lat = f["geometry"]["coordinates"][:2]
            rows.append({
                "site_id": f["id"],
                "name": p.get("monitoring_location_name"),
                "site_type": p.get("site_type"),
                "drainage_area_sqmi": p.get("drainage_area"),
                "lon": lon, "lat": lat,
            })
    return pd.DataFrame(rows)


def continuous(site_id, parameter_code, start, end, chunk_days=100):
    """15-minute readings for one site between start and end (UTC strings).

    A 10,000-row page holds ~104 days of 15-minute data, so we request
    100-day chunks. Each chunk is cached separately, so an interrupted
    download resumes where it left off.
    """
    starts = pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq=f"{chunk_days}D")
    frames = []
    for s in starts:
        e = min(s + pd.Timedelta(days=chunk_days), pd.Timestamp(end))
        if s >= e:
            continue
        feats = get_all_features(
            f"{USGS_API}/collections/continuous/items",
            {"f": "json", "monitoring_location_id": site_id,
             "parameter_code": parameter_code,
             "time": f"{s:%Y-%m-%dT%H:%M:%SZ}/{e:%Y-%m-%dT%H:%M:%SZ}",
             "limit": 10000, "skipGeometry": "true",
             "properties": "time,value,qualifier",
             **({"time_series_id": SERIES_PIN[site_id]} if site_id in SERIES_PIN else {})},
        )
        if feats:
            frames.append(pd.DataFrame([f["properties"] for f in feats]))
    if not frames:
        return pd.Series(dtype=float, name=site_id)
    df = pd.concat(frames)
    df["time"] = pd.to_datetime(df["time"], utc=True, format="ISO8601")  # some readings carry fractional seconds
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    s = df.drop_duplicates("time").set_index("time")["value"].sort_index()
    # Intervals are half-open on our side, so drop anything outside the window
    s = s[(s.index >= pd.Timestamp(start)) & (s.index < pd.Timestamp(end))]
    s.name = site_id
    return s


def continuous_many(site_ids, parameter_code, start, end):
    """15-minute readings for SEVERAL sites in one request (the live run uses this:
    ~4 requests for all gauges instead of one per gauge). The window must be short
    enough that a batch fits in a few pages; `next` links are still followed.
    Pinned sites (config.SERIES_PIN) must be fetched with continuous() instead.
    Returns {site_id: Series}; sites with no readings are absent."""
    assert not set(site_ids) & set(SERIES_PIN), "pinned sites need continuous()"
    feats = get_all_features(
        f"{USGS_API}/collections/continuous/items",
        {"f": "json", "monitoring_location_id": ",".join(site_ids),
         "parameter_code": parameter_code, "time": f"{start}/{end}",
         "limit": 10000, "skipGeometry": "true",
         "properties": "monitoring_location_id,time,value"})
    if not feats:
        return {}
    df = pd.DataFrame([f["properties"] for f in feats])
    df["time"] = pd.to_datetime(df["time"], utc=True, format="ISO8601")
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df[(df.time >= pd.Timestamp(start)) & (df.time < pd.Timestamp(end))]
    out = {}
    for sid, g in df.groupby("monitoring_location_id"):
        s = g.drop_duplicates("time").set_index("time")["value"].sort_index()
        s.name = sid
        out[sid] = s
    return out
