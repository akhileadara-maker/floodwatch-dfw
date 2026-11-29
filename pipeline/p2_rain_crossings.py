"""Phase 2: rainfall for the Aug 2022 event, low-water crossing locations,
and matching every crossing to a stream gauge and a rainfall grid cell.

Run:  .venv/bin/python pipeline/p2_rain_crossings.py
Outputs:
  data/processed/crossings.csv          crossings + matched gauge + rain cell
  data/processed/mrms_event.npz         hourly radar rainfall grid over DFW (mm)
  data/processed/event_rain_asos_hourly.parquet  airport rain gauges, hourly (in)
  outputs/p2_event_rain_map.png         map: 6-day rain total, crossings, gauges
"""
import gzip
import math

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import requests
import xarray as xr

import rain_asos
import usgs
from config import BBOX, EVENT_END, EVENT_START, NLDI_API, OUTPUTS, PROCESSED, RAW

TXGIO_LWC = ("https://feature.geographic.texas.gov/arcgis/rest/services/"
             "Basemap/Low_Water_Crossing/MapServer/0/query")
MRMS_URL = ("https://noaa-mrms-pds.s3.amazonaws.com/CONUS/MultiSensor_QPE_01H_Pass2_00.00/"
            "{d:%Y%m%d}/MRMS_MultiSensor_QPE_01H_Pass2_00.00_{d:%Y%m%d-%H%M%S}.grib2.gz")


# ----------------------------------------------------------------------------
# 1. Low-water crossings
# ----------------------------------------------------------------------------
def load_crossings():
    """Texas Geographic Information Office statewide low-water crossing inventory."""
    env = {"xmin": BBOX[0], "ymin": BBOX[1], "xmax": BBOX[2], "ymax": BBOX[3],
           "spatialReference": {"wkid": 4326}}
    import json
    data = usgs.get_json(TXGIO_LWC, {
        "geometry": json.dumps(env), "geometryType": "esriGeometryEnvelope",
        "inSR": 4326, "outSR": 4326, "spatialRel": "esriSpatialRelIntersects",
        "outFields": "objectid,lwx_type,owner,county,road,flowsource,location_1,source,signage",
        "returnGeometry": "true", "f": "json"})
    assert not data.get("exceededTransferLimit"), "need paging"
    rows = []
    for f in data["features"]:
        a = f["attributes"]
        rows.append({
            "crossing_id": f"LWC-{a['objectid']}",
            "road": (a["road"] or "").strip().title(),
            "stream": (a["flowsource"] or "").strip().title(),
            "county": (a["county"] or "").strip().title(),
            "type": (a["lwx_type"] or "").strip().title(),
            "owner": (a["owner"] or "").strip(),
            "location": (a["location_1"] or "").strip(),
            "data_source": (a["source"] or "").strip(),
            "lon": round(f["geometry"]["x"], 6), "lat": round(f["geometry"]["y"], 6),
        })
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------
# 2. Match crossings to gauges using the river network (NLDI)
# ----------------------------------------------------------------------------
# NLDI shares USGS's 1,000-requests-per-hour limit, so asking it about each of
# ~900 crossings would take hours. Instead we ask it ~80 questions, one pair per
# gauge: "which river reaches are downstream of this gauge?" and "which are
# upstream?". Then we snap every crossing to those reaches on our own computer.
SNAP_M = 150  # a crossing within 150 m of a river reach is "on" that reach


def gauge_network(site_id):
    """Flowline vertices downstream (DM, 60 km) and upstream (UT, 30 km) of a gauge."""
    out = {}
    for nav, dist in (("DM", 60), ("UT", 30)):
        try:
            d = usgs.get_json(f"{NLDI_API}/linked-data/nwissite/{site_id}/navigation/{nav}/flowlines",
                              {"distance": dist, "f": "json"})
        except requests.HTTPError:
            out[nav] = np.empty((0, 2))
            continue
        pts = []
        for f in d["features"]:
            g = f["geometry"]
            lines = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]
            for line in lines:
                pts.extend(c[:2] for c in line)
        out[nav] = np.array(pts) if pts else np.empty((0, 2))
    return out


def haversine_km(lon1, lat1, lon2, lat2):
    lon1, lat1, lon2, lat2 = map(np.radians, (lon1, lat1, lon2, lat2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * np.arcsin(np.sqrt(a))


def min_dist_m(lon, lat, pts):
    if len(pts) == 0:
        return np.inf
    return float(haversine_km(lon, lat, pts[:, 0], pts[:, 1]).min() * 1000)


def stream_key(name):
    """'White Rk Ck at Greenville Ave' -> 'white', 'White Rock Creek' -> 'white'.
    First word of the stream name, used to check the crossing and gauge are on
    the same named creek."""
    w = (name or "").lower().replace(".", " ").split()
    return w[0] if w else ""


def match_crossings(crossings, gauges):
    nets = {sid: gauge_network(sid) for sid in gauges["site_id"]}
    rows = []
    for c in crossings.itertuples():
        best = None
        # Priority 1: gauge UPSTREAM of the crossing (crossing lies on the gauge's
        # downstream path) - water passes the gauge first, the best early signal.
        # Priority 2: gauge DOWNSTREAM of the crossing (crossing is in the gauge's
        # upstream network) - same water, measured later.
        for nav, label in (("DM", "gauge_upstream"), ("UT", "gauge_downstream")):
            cands = []
            for g in gauges.itertuples():
                if min_dist_m(c.lon, c.lat, nets[g.site_id][nav]) <= SNAP_M:
                    cands.append((haversine_km(c.lon, c.lat, g.lon, g.lat), g.site_id, g.name))
            if cands:
                d, sid, gname = min(cands)
                best = (sid, label, d, gname)
                break
        if best is None:
            d = haversine_km(c.lon, c.lat, gauges["lon"].values, gauges["lat"].values)
            i = int(np.argmin(d))
            g = gauges.iloc[i]
            best = (g.site_id, "nearby_other_stream" if d[i] <= 15 else "none", float(d[i]), g["name"])
        sid, label, d, gname = best
        same_name = stream_key(c.stream) == stream_key(gname) and stream_key(c.stream) != ""
        # How much should we trust that this gauge represents this crossing?
        if label.startswith("gauge_") and same_name:
            quality = "good"      # connected by the river AND same named creek
        elif label.startswith("gauge_"):
            quality = "fair"      # connected by the river, but a different creek name
        else:
            quality = "weak"      # not connected: only "same storm, nearby"
        rows.append({"gauge_id": sid if label != "none" else None, "match_type": label,
                     "gauge_dist_km": round(d, 2), "same_stream_name": same_name,
                     "match_quality": quality})
    return pd.concat([crossings.reset_index(drop=True), pd.DataFrame(rows)], axis=1)


# ----------------------------------------------------------------------------
# 3. Rainfall: NOAA MRMS radar+gauge grid, and USGS rain gauges
# ----------------------------------------------------------------------------
def download_mrms_event():
    """Hourly MRMS 'MultiSensor QPE 01H Pass2' (radar adjusted with rain gauges),
    1 km grid, from NOAA's public AWS bucket. Cropped to DFW and cached."""
    out = PROCESSED / "mrms_event.npz"
    if out.exists():
        return dict(np.load(out))
    cache = RAW / "mrms"
    cache.mkdir(exist_ok=True)
    hours = pd.date_range(EVENT_START, EVENT_END, freq="1h", inclusive="right")
    grids, lats, lons, ok_hours = [], None, None, []
    for h in hours:
        gz = cache / f"{h:%Y%m%d-%H%M}.grib2.gz"
        if not gz.exists():
            r = requests.get(MRMS_URL.format(d=h.tz_convert(None)), timeout=120)
            if r.status_code != 200:
                print(f"  MRMS missing {h}")
                continue
            gz.write_bytes(r.content)
        grib = cache / "tmp.grib2"
        grib.write_bytes(gzip.decompress(gz.read_bytes()))
        ds = xr.open_dataset(grib, engine="cfgrib", backend_kwargs={"indexpath": ""})
        a = ds[list(ds.data_vars)[0]]
        # MRMS longitudes run 230..300 (degrees east), latitudes north->south
        sub = a.sel(latitude=slice(BBOX[3], BBOX[1]), longitude=slice(360 + BBOX[0], 360 + BBOX[2]))
        grids.append(np.where(sub.values < 0, np.nan, sub.values).astype(np.float32))  # -3 = no coverage
        lats, lons = sub.latitude.values, sub.longitude.values - 360
        ok_hours.append(h)
        ds.close()
    data = {"rain_mm": np.stack(grids), "lat": lats, "lon": lons,
            # MRMS file at time T holds rain for the hour ENDING at T
            "hour_end_utc": np.array([h.strftime("%Y-%m-%dT%H:%M:%SZ") for h in ok_hours])}
    np.savez_compressed(out, **data)
    return data


def main():
    gauges = pd.read_csv(PROCESSED / "gauges.csv")
    # Only gauges that actually recorded the 2022 event can be tested in the backtest
    gauges = gauges[gauges["has_event_data"]].copy()

    crossings = load_crossings()
    print(f"Low-water crossings in DFW box: {len(crossings)}")
    print(crossings["type"].value_counts().head(8).to_string())

    crossings = match_crossings(crossings, gauges)

    # Rainfall grid + nearest cell for each crossing
    mrms = download_mrms_event()
    lat, lon = mrms["lat"], mrms["lon"]
    crossings["rain_row"] = [int(np.abs(lat - y).argmin()) for y in crossings["lat"]]
    crossings["rain_col"] = [int(np.abs(lon - x).argmin()) for x in crossings["lon"]]
    total_mm = np.nansum(mrms["rain_mm"], axis=0)
    crossings["event_rain_in"] = (total_mm[crossings.rain_row, crossings.rain_col] / 25.4).round(2)
    crossings.to_csv(PROCESSED / "crossings.csv", index=False)

    print("\nMatch types:\n" + crossings["match_type"].value_counts().to_string())
    print("\nMatch quality:\n" + crossings["match_quality"].value_counts().to_string())
    print(f"\nMRMS hours downloaded: {len(mrms['hour_end_utc'])}")
    i, j = np.unravel_index(np.nanargmax(total_mm), total_mm.shape)
    print(f"Max 6-day MRMS total in box: {total_mm[i, j] / 25.4:.2f} in at "
          f"({lat[i]:.3f}, {lon[j]:.3f})")

    # Airport rain gauges (ASOS) for the same window: cross-check for the radar.
    # (USGS rain gauges in DFW have no data before 2023 in the new API; see REVIEW.md.)
    st = rain_asos.stations()
    rain = pd.DataFrame({sid: rain_asos.hourly(sid, EVENT_START, EVENT_END) for sid in st.site_id})
    rain.to_parquet(PROCESSED / "event_rain_asos_hourly.parquet")
    tot = rain.sum()
    stl = st.set_index("site_id")
    print(f"ASOS stations with event data: {rain.shape[1]}; "
          f"max 6-day total {tot.max():.2f} in at {stl.loc[tot.idxmax(), 'name']}")
    radar_at_g = [total_mm[np.abs(lat - stl.loc[s, 'lat']).argmin(),
                           np.abs(lon - stl.loc[s, 'lon']).argmin()] / 25.4 for s in tot.index]
    cmp = pd.DataFrame({"station_in": tot.values.round(2), "radar_in": np.round(radar_at_g, 2)}, index=tot.index)
    cmp.to_csv(OUTPUTS / "p2_radar_vs_raingauge.csv")
    r = np.corrcoef(cmp.station_in, cmp.radar_in)[0, 1]
    print(cmp.to_string())
    print(f"Radar vs airport-gauge 6-day totals: correlation {r:.2f}, "
          f"mean gauge {cmp.station_in.mean():.2f} in, mean radar {cmp.radar_in.mean():.2f} in")

    # ---- Map -----------------------------------------------------------------
    fig, ax = plt.subplots(figsize=(11, 7.5))
    im = ax.pcolormesh(lon, lat, total_mm / 25.4, cmap="Blues", shading="auto", vmin=0)
    fig.colorbar(im, ax=ax, label="Total rain Aug 20-25 2022 (inches, NOAA MRMS)")
    colors = {"good": "#2ca25f", "fair": "#feb24c", "weak": "#de2d26", "unknown": "#888888"}
    for q, grp in crossings.groupby("match_quality"):
        ax.scatter(grp.lon, grp.lat, s=9, c=colors[q], label=f"crossing, {q} gauge match ({len(grp)})")
    ax.scatter(gauges.lon, gauges.lat, marker="^", s=55, c="black", edgecolor="white",
               label=f"USGS stream gauge ({len(gauges)})")
    ax.set_xlim(BBOX[0], BBOX[2]); ax.set_ylim(BBOX[1], BBOX[3])
    ax.set_aspect(1 / math.cos(math.radians(32.85)))
    ax.set_title("Aug 2022 rainfall, low-water crossings, and stream gauges")
    ax.legend(loc="lower left", fontsize=8)
    fig.tight_layout()
    fig.savefig(OUTPUTS / "p2_event_rain_map.png", dpi=150)
    print("Saved outputs/p2_event_rain_map.png")


if __name__ == "__main__":
    main()
