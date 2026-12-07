"""Hourly rain from NOAA ASOS airport weather stations, via the Iowa
Environmental Mesonet (IEM) archive.

WHY THIS SOURCE: the USGS rain gauges in DFW only have data from 2023 onward
in the new USGS API, so they can't supply years of training history or the
Aug 2022 event. ASOS stations have reported hourly rain for decades, and the
same source also works for live use, so training, backtest and live
predictions all use identical rain inputs.

How ASOS rain works: each routine hourly report (at about :53 past the hour)
includes p01i = inches of rain since the previous routine report. We label
that amount with the END of the hour it covers (13:53 report -> 14:00).
"""
import io
import time

import pandas as pd
import requests

from config import BBOX, RAW, USER_AGENT

IEM_NETWORK = "https://mesonet.agron.iastate.edu/geojson/network/{network}.geojson"
IEM_ASOS = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
CACHE = RAW / "asos"
CACHE.mkdir(parents=True, exist_ok=True)


def stations(network="TX_ASOS", bbox=BBOX, cache_name="stations.csv"):
    """ASOS stations inside a box (default: DFW), as a table with site_id/name/lon/lat."""
    path = CACHE / cache_name
    if path.exists():
        return pd.read_csv(path)
    d = requests.get(IEM_NETWORK.format(network=network), timeout=60,
                     headers={"User-Agent": USER_AGENT}).json()
    rows = []
    for f in d["features"]:
        lon, lat = f["geometry"]["coordinates"]
        if bbox[0] <= lon <= bbox[2] and bbox[1] <= lat <= bbox[3]:
            rows.append({"site_id": f["properties"]["sid"], "name": f["properties"]["sname"],
                         "lon": lon, "lat": lat})
    df = pd.DataFrame(rows)
    df.to_csv(path, index=False)
    return df


def _fetch(station, start, end, use_cache=True, attempts=5, timeout=300):
    path = CACHE / f"{station}_{start:%Y%m%d}_{end:%Y%m%d}.csv"
    if use_cache and path.exists():
        return path.read_text()
    params = {"station": station, "data": "p01i", "tz": "Etc/UTC", "format": "onlycomma",
              "latlon": "no", "missing": "M", "trace": "0.0001", "report_type": "3",  # 3 = routine hourly
              "year1": start.year, "month1": start.month, "day1": start.day,
              "year2": end.year, "month2": end.month, "day2": end.day}
    for attempt in range(attempts):
        try:
            r = requests.get(IEM_ASOS, params=params, timeout=timeout, headers={"User-Agent": USER_AGENT})
            if r.status_code == 200:
                if use_cache:
                    path.write_text(r.text)
                time.sleep(1)  # IEM is a free university service; be gentle
                return r.text
        except requests.RequestException:
            pass
        if attempt < attempts - 1:
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"IEM download failed for {station} {start}-{end}")


def hourly(station, start, end, use_cache=True, attempts=5, timeout=300):
    """Hourly rain (inches) for one station, labeled by the end of the hour.
    The live run passes fewer attempts and a shorter timeout (bulk downloads keep the
    patient defaults)."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    texts = []
    # One request per calendar year keeps each response small
    for y in range(start.year, end.year + 1):
        s = max(start, pd.Timestamp(f"{y}-01-01", tz="UTC"))
        e = min(end, pd.Timestamp(f"{y + 1}-01-01", tz="UTC"))
        if s < e:
            texts.append(_fetch(station, s, e, use_cache=use_cache and e < pd.Timestamp.now(tz="UTC"),
                                attempts=attempts, timeout=timeout))
    frames = [pd.read_csv(io.StringIO(t)) for t in texts]
    df = pd.concat(frames)
    df["valid"] = pd.to_datetime(df["valid"], utc=True)
    # METARs only include the rain group when rain fell, so "M" on an existing
    # routine report means no rain (0). Hours with NO report stay missing (NaN).
    df["p01i"] = pd.to_numeric(df["p01i"], errors="coerce").fillna(0.0)
    # A report at 13:53 covers ~12:53-13:53 -> label 14:00 ("hour ending 14:00").
    df["hour"] = df["valid"].dt.ceil("1h")
    s = df.groupby("hour")["p01i"].max()   # max guards against duplicate reports
    s[s < 0.001] = 0.0                     # trace amounts -> 0
    s = s[(s.index > start) & (s.index <= end)]
    s.name = station
    return s
