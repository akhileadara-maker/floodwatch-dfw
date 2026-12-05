"""Round 2, item 6: build an hourly MRMS radar-rain archive for every gauge's basin.

WHY: in Round 1 the model's rain came from ~10 airport gauges. Radar (NOAA MRMS,
1 km, hourly) sees rain everywhere, including over a gauge's whole upstream
drainage basin, which is where flood water actually comes from.

SPAN: MRMS "MultiSensor QPE 01H Pass2" on NOAA's public AWS bucket starts on
2020-10-14. So the practical span is 2020-10-14 to 2025-11-01 (~44,000 hourly
files, ~0.5 MB each). Each file is downloaded, decoded, cropped and reduced to a
few numbers per gauge, then thrown away; only the small results are kept.

For each gauge and hour (rain in mm for the hour ENDING at that time):
  basin_mean   average rain over the gauge's upstream drainage basin (NLDI polygon)
  basin_max    heaviest 1-km cell anywhere in that basin
  local_mean   average rain within 10 km of the gauge
Cropped grids are also saved (tenths of mm, monthly files) in case they're needed.

Run:  .venv/bin/python pipeline/mrms_archive.py [workers]
Resumable: finished months are skipped.
Outputs: data/processed/basins.json, data/raw/mrms_archive/YYYY-MM.npz,
         data/processed/mrms_gauge_hourly.parquet (built at the end)
"""
import gzip
import json
import sys
from concurrent.futures import ProcessPoolExecutor

import eccodes
import numpy as np
import pandas as pd
import requests
from matplotlib.path import Path as MplPath

import usgs
from config import NLDI_API, PROCESSED, RAW

URL = ("https://noaa-mrms-pds.s3.amazonaws.com/CONUS/MultiSensor_QPE_01H_Pass2_00.00/"
       "{t:%Y%m%d}/MRMS_MultiSensor_QPE_01H_Pass2_00.00_{t:%Y%m%d-%H%M%S}.grib2.gz")
START = pd.Timestamp("2020-10-14T21:00:00Z")   # first full hour in the bucket
END = pd.Timestamp("2025-11-01T00:00:00Z")
OUT = RAW / "mrms_archive"
OUT.mkdir(parents=True, exist_ok=True)
# MRMS CONUS grid: 7000 x 3500 cells of 0.01 deg, first row at 54.995 N, first col at 230.005 E
LAT0, LON0, D = 54.995, 230.005 - 360, 0.01
LOCAL_KM = 10


def basins(gauge_ids):
    path = PROCESSED / "basins.json"
    have = json.loads(path.read_text()) if path.exists() else {}
    loc = pd.read_csv(PROCESSED / "gauges.csv").set_index("site_id")
    for sid in gauge_ids:
        if sid in have:
            continue
        try:
            d = usgs.get_json(f"{NLDI_API}/linked-data/nwissite/{sid}/basin", {"f": "json"})
        except requests.HTTPError:
            # Gauge not indexed by NLDI: use the river segment (NHDPlus COMID) at its location
            lon, lat = loc.loc[sid, "lon"], loc.loc[sid, "lat"]
            c = usgs.get_json(f"{NLDI_API}/linked-data/comid/position", {"coords": f"POINT({lon} {lat})", "f": "json"})
            comid = c["features"][0]["properties"]["identifier"]
            d = usgs.get_json(f"{NLDI_API}/linked-data/comid/{comid}/basin", {"f": "json"})
            print(f"  {sid}: basin from river segment {comid} (gauge not in NLDI)", flush=True)
        have[sid] = d["features"][0]["geometry"]
        path.write_text(json.dumps(have))   # only written when something new was fetched
    return have


def polygons(geom):
    if geom["type"] == "Polygon":
        return [np.array(geom["coordinates"][0])[:, :2]]
    return [np.array(p[0])[:, :2] for p in geom["coordinates"]]


def setup():
    g = pd.read_csv(PROCESSED / "thresholds.csv")          # the 39 modeled gauges
    loc = pd.read_csv(PROCESSED / "gauges.csv").set_index("site_id")
    ids = g.site_id.tolist()
    geoms = basins(ids)
    allpts = np.vstack([p for sid in ids for p in polygons(geoms[sid])])
    west, south = allpts[:, 0].min() - 0.05, allpts[:, 1].min() - 0.05
    east, north = allpts[:, 0].max() + 0.05, allpts[:, 1].max() + 0.05
    r0, r1 = int((LAT0 - north) / D), int((LAT0 - south) / D) + 1
    c0, c1 = int((west - LON0) / D), int((east - LON0) / D) + 1
    lats = LAT0 - D * np.arange(r0, r1)
    lons = LON0 + D * np.arange(c0, c1)
    LON, LAT = np.meshgrid(lons, lats)
    pts = np.column_stack([LON.ravel(), LAT.ravel()])
    masks = {}
    for sid in ids:
        m = np.zeros(len(pts), bool)
        for poly in polygons(geoms[sid]):
            m |= MplPath(poly).contains_points(pts)
        lon, lat = loc.loc[sid, "lon"], loc.loc[sid, "lat"]
        dkm = np.hypot((LON - lon) * 111 * np.cos(np.radians(lat)), (LAT - lat) * 111).ravel()
        masks[sid] = (m, dkm <= LOCAL_KM)
    return {"ids": ids, "rows": (r0, r1), "cols": (c0, c1), "lats": lats, "lons": lons, "masks": masks}


CFG = None


def _init():
    global CFG
    CFG = setup()


def one_hour(t):
    """Download + decode + crop one hourly file. Returns (t, grid in tenths mm or None)."""
    for attempt in range(4):
        try:
            r = requests.get(URL.format(t=t.tz_convert(None)), timeout=60)
            if r.status_code == 404:
                return t, None
            r.raise_for_status()
            h = eccodes.codes_new_from_message(gzip.decompress(r.content))
            v = eccodes.codes_get_values(h).reshape(eccodes.codes_get(h, "Nj"), eccodes.codes_get(h, "Ni"))
            eccodes.codes_release(h)
            (r0, r1), (c0, c1) = CFG["rows"], CFG["cols"]
            sub = v[r0:r1, c0:c1].astype(np.float32)
            sub[sub < 0] = np.nan                     # -3 = no radar coverage
            return t, sub
        except Exception:
            if attempt == 3:
                return t, None


def one_hour_retry(t):
    """Retry one hour in this process (used when a worker failed or timed out)."""
    global CFG
    if CFG is None:
        CFG = setup()
    try:
        return one_hour(t)
    except Exception:
        return t, None


def month(m, workers):
    path = OUT / f"{m:%Y-%m}.npz"
    if path.exists():
        return
    hours = pd.date_range(max(m, START), min(m + pd.offsets.MonthBegin(1), END), freq="1h", inclusive="left")
    # ProcessPoolExecutor (not Pool.map): if a worker dies, Pool.map can hang forever.
    # Here every hour has a timeout; an hour that fails twice is recorded as missing.
    res = []
    with ProcessPoolExecutor(workers, initializer=_init) as ex:
        futs = {ex.submit(one_hour, h): h for h in hours}
        for f, h in futs.items():
            try:
                res.append(f.result(timeout=600))
            except Exception:
                res.append(one_hour_retry(h))
    res.sort(key=lambda x: x[0])
    cfg = CFG or setup()
    ids = cfg["ids"]
    stats = np.full((len(hours), len(ids), 3), np.nan, np.float32)
    shape = (len(cfg["lats"]), len(cfg["lons"]))
    grids = np.full((len(hours),) + shape, 65535, np.uint16)      # 65535 = missing
    for i, (t, sub) in enumerate(res):
        if sub is None:
            continue
        flat = sub.ravel()
        for j, sid in enumerate(ids):
            bm, lm = cfg["masks"][sid]
            stats[i, j] = (np.nanmean(flat[bm]), np.nanmax(flat[bm]), np.nanmean(flat[lm]))
        grids[i] = np.where(np.isnan(sub), 65535, np.clip(np.round(sub * 10), 0, 65534)).astype(np.uint16)
    np.savez_compressed(path, hours=hours.strftime("%Y-%m-%dT%H:%M:%SZ").values, ids=np.array(ids),
                        stats=stats, grids=grids, lats=cfg["lats"], lons=cfg["lons"])
    missing = sum(1 for _, s in res if s is None)
    print(f"{m:%Y-%m}: {len(hours)} hours, {missing} missing", flush=True)


def combine():
    """One long table: time, site_id, basin_mean_mm, basin_max_mm, local_mean_mm."""
    frames = []
    for p in sorted(OUT.glob("*.npz")):
        z = np.load(p, allow_pickle=True)   # our own files; hour labels are an object array
        t = pd.to_datetime(z["hours"], utc=True)
        for j, sid in enumerate(z["ids"]):
            frames.append(pd.DataFrame({"time": t, "site_id": sid, "basin_mean_mm": z["stats"][:, j, 0],
                                        "basin_max_mm": z["stats"][:, j, 1], "local_mean_mm": z["stats"][:, j, 2]}))
    df = pd.concat(frames, ignore_index=True)
    df.to_parquet(PROCESSED / "mrms_gauge_hourly.parquet")
    print("mrms_gauge_hourly:", df.shape, "hours with data:", df.dropna().time.nunique())


def main():
    workers = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    global CFG
    CFG = setup()
    print(f"Crop: rows {CFG['rows']}, cols {CFG['cols']} -> {len(CFG['lats'])} x {len(CFG['lons'])} cells; "
          f"lat {CFG['lats'].min():.2f}-{CFG['lats'].max():.2f}, lon {CFG['lons'].min():.2f}-{CFG['lons'].max():.2f}",
          flush=True)
    first_month = pd.Timestamp(f"{START:%Y-%m}-01T00:00:00Z")
    for m in pd.date_range(first_month, END, freq="MS", inclusive="left"):
        month(m, workers)
    combine()


if __name__ == "__main__":
    main()
