"""Round 2, item 7: at what gauge reading does water reach the ROAD at a crossing?

Only done where it is physically valid. A crossing qualifies only if ALL hold:
  1. It is a FORD (vented or unvented): the road crosses the creek at grade, so
     the bare-earth lidar elevation map includes the road surface. (For bridges,
     bare-earth maps remove the deck, so the map shows the creek bed: invalid.)
  2. Its gauge is on the SAME creek and connected by the river network
     (match quality "good").
  3. It is within 3 km of the gauge, so the water surface between them is
     nearly the same (the small drop is estimated and reported).
  4. The gauge's datum (the elevation of its zero) is published by USGS.

Method:
  road elevation   USGS 3DEP 1-meter lidar, Elevation Point Query Service, at the
                   crossing point; the 8 points 10 m around it give a spread.
  gauge zero       USGS monitoring-location altitude (converted to NAVD88 with
                   NOAA NCAT if it is published in NGVD29).
  creek drop       lowest lidar point within 20 m of the gauge minus lowest within
                   20 m of the crossing (a rough creek-bed slope).
  overtopping gage height  H = road elevation - gauge zero + creek drop
     ("water reaches the road when the gauge reads H feet")

Then the Aug 2022 storm and 2024-25 are replayed using H as that crossing's own
threshold, and checked for plausibility (H must be above the creek's normal level).

Run:  .venv/bin/python pipeline/p13_crossing_elevation.py
Outputs: outputs/p13_crossing_elevation.csv / .json / .png
"""
import json
import time

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import requests

import usgs
from config import EVENT_END, EVENT_START, OUTPUTS, PROCESSED, RAW, USER_AGENT, USGS_API
from features import FEATURES
from p6_export_app import clean
from scoring15 import load_stage15, score_gauge_precise, summarize_precise

EPQS = "https://epqs.nationalmap.gov/v1/json"
NCAT = "https://geodesy.noaa.gov/api/ncat/llh"
MAX_KM = 3.0
CACHE = RAW / "elevation"
CACHE.mkdir(exist_ok=True)
M_PER_DEG = 111_320


def elev(lon, lat):
    """Lidar ground elevation in feet (NAVD88), cached."""
    key = CACHE / f"{lon:.6f}_{lat:.6f}.json"
    if key.exists():
        return json.loads(key.read_text())["value"]
    for attempt in range(5):
        try:
            r = requests.get(EPQS, params={"x": lon, "y": lat, "wkid": 4326, "units": "Feet"},
                             headers={"User-Agent": USER_AGENT}, timeout=60)
            if r.ok:
                key.write_text(r.text)
                time.sleep(0.2)
                return r.json()["value"]
        except requests.RequestException:
            pass
        time.sleep(5 * (attempt + 1))
    return None


def ring(lon, lat, d_m, n_side):
    """Grid of points within +-d_m meters (n_side x n_side)."""
    off = np.linspace(-d_m, d_m, n_side)
    dlat = off / M_PER_DEG
    dlon = off / (M_PER_DEG * np.cos(np.radians(lat)))
    return [(lon + a, lat + b) for a in dlon for b in dlat]


def to_navd88(lon, lat, value_ft, datum):
    if datum and "88" in datum:
        return value_ft, "published in NAVD88"
    if datum and "29" in datum:
        try:
            r = requests.get(NCAT, params={"lat": lat, "lon": lon, "inDatum": "NAD83(1986)", "outDatum": "NAD83(1986)",
                                           "inVertDatum": "NGVD29", "outVertDatum": "NAVD88",
                                           "orthoHt": value_ft * 0.3048}, timeout=90,
                             headers={"User-Agent": USER_AGENT})
            v = float(r.json()["destOrthoht"]) / 0.3048
            return v, f"NGVD29 converted with NOAA NCAT ({v - value_ft:+.2f} ft)"
        except Exception as e:
            return None, f"NGVD29; conversion failed ({type(e).__name__})"
    return None, f"datum not usable: {datum}"


def main():
    c = pd.read_csv(PROCESSED / "crossings.csv")
    thr = pd.read_csv(PROCESSED / "thresholds.csv").set_index("site_id")
    gauges = pd.read_csv(PROCESSED / "gauges.csv").set_index("site_id")
    fords = c[c.type.str.contains("Ford") & c.gauge_id.isin(thr.index[thr.threshold_ft.notna()])]
    cand = fords[(fords.match_quality == "good") & (fords.gauge_dist_km <= MAX_KM)].copy()
    funnel = {"crossings": len(c), "fords_with_a_modeled_gauge": len(fords),
              "fords_on_same_creek_as_gauge": int((fords.match_quality == "good").sum()),
              f"and_within_{MAX_KM:g}_km": len(cand)}
    print("Funnel:", funnel)
    rows = []
    for x in cand.itertuples():
        g = usgs.get_json(f"{USGS_API}/collections/monitoring-locations/items/{x.gauge_id}", {"f": "json"})
        p = g["properties"]
        glon, glat = g["geometry"]["coordinates"][:2]
        datum = p.get("vertical_datum") or p.get("altitude_datum_code")
        alt = p.get("altitude")
        zero, how = (to_navd88(glon, glat, float(alt), datum) if alt is not None else (None, "no altitude published"))
        pts = [elev(lo, la) for lo, la in ring(x.lon, x.lat, 10, 3)]
        road = elev(x.lon, x.lat)
        bed_g = np.nanmin([e for e in (elev(lo, la) for lo, la in ring(glon, glat, 20, 5)) if e is not None])
        bed_c = np.nanmin([e for e in (elev(lo, la) for lo, la in ring(x.lon, x.lat, 20, 5)) if e is not None])
        drop = bed_g - bed_c
        H = None if zero is None or road is None else road - zero + drop
        rows.append({"crossing_id": x.crossing_id, "road": x.road, "stream": x.stream, "type": x.type,
                     "gauge_id": x.gauge_id, "gauge_name": gauges.name.get(x.gauge_id), "match_type": x.match_type,
                     "gauge_dist_km": x.gauge_dist_km, "road_elev_ft_navd88": road,
                     "road_elev_spread_10m_ft": float(np.nanmax(pts) - np.nanmin(pts)),
                     "gauge_altitude_published_ft": alt, "gauge_datum": datum, "gauge_zero_ft_navd88": zero,
                     "datum_note": how, "altitude_accuracy": p.get("altitude_accuracy"),
                     "creek_drop_gauge_to_crossing_ft": round(float(drop), 2),
                     "overtopping_gage_height_ft": None if H is None else round(H, 2),
                     "p995_threshold_ft": thr.threshold_ft.get(x.gauge_id),
                     "nws_flood_stage_ft": gauges.nws_flood_stage_ft.get(x.gauge_id)})
    res = pd.DataFrame(rows)

    # ---- plausibility + replay with each crossing's own threshold -------------
    # Replay with the HEADLINE model (15-minute steps) and its warning rule
    from p12_experiments import build_dataset15
    from p15_headline import F, predict
    df = build_dataset15()
    df = df[df.site_id.isin(res.gauge_id.unique())]
    models = joblib.load(PROCESSED / "models_15min.joblib")
    s15 = load_stage15(res.gauge_id.unique())
    windows = {"test": (pd.Timestamp(EVENT_START), pd.Timestamp(EVENT_END)),
               "validation": (pd.Timestamp("2024-01-01T00:00Z"), pd.Timestamp("2025-11-01T00:00Z"))}
    extra = []
    for r in res.itertuples():
        s = s15[r.gauge_id]
        info = {"median_gage_height_ft": float(s.median()), "pct_time_above_H": None, "plausible": False}
        if r.overtopping_gage_height_ft is not None:
            H = r.overtopping_gage_height_ft
            info["pct_time_above_H"] = round(float((s >= H).mean() * 100), 3)
            # Plausible only if the road is normally DRY: H above the creek's median level
            slope = r.creek_drop_gauge_to_crossing_ft / (r.gauge_dist_km * 3280.84)
            info["creek_slope"] = round(float(slope), 4)
            # PHYSICAL CHECKS (any failure = not trustworthy, reported but not used):
            #  1. the road must normally be dry: H above the creek's median level
            #  2. the creek bed can't rise going downstream (drop >= 0), and a slope over
            #     2% is far steeper than these DFW creeks: the lidar points missed the channel
            checks = {"road_normally_dry": bool(H > info["median_gage_height_ft"]),
                      "creek_slope_0_to_2pct": bool(0 <= slope <= 0.02)}
            info["failed_checks"] = [k for k, ok in checks.items() if not ok]
            info["plausible"] = all(checks.values())
            for split, (a, b) in windows.items():
                rows_ = df[(df.site_id == r.gauge_id) & (df.time >= a) & (df.time < b)].dropna(subset=["stage"])
                if rows_.empty:
                    info[f"{split}_note"] = "no gauge data in this period"
                    continue
                rows_ = predict(rows_, models)
                warn = (rows_.stage < H) & (rows_.pmax >= H - F * (H - rows_.base).clip(lower=0))
                sc = score_gauge_precise(pd.DatetimeIndex(rows_.time), warn.values, s, H, a, b, step_min=15)
                info[f"{split}_max_gage_height_ft"] = float(s[(s.index >= a) & (s.index < b)].max())
                info[f"{split}_road_overtopped"] = bool(info[f"{split}_max_gage_height_ft"] >= H)
                info[f"{split}_score"] = summarize_precise([sc])
                info[f"{split}_onsets"] = sc["onsets"]
                info[f"{split}_leads_min"] = sc["leads_min"]
        extra.append(info)
    res = pd.concat([res, pd.DataFrame(extra)], axis=1)
    res.to_csv(OUTPUTS / "p13_crossing_elevation.csv", index=False)
    (OUTPUTS / "p13_crossing_elevation.json").write_text(json.dumps(clean(
        {"funnel": funnel, "crossings": res.to_dict("records")}), indent=1, default=str, allow_nan=False))
    print(res.drop(columns=[c for c in res.columns if c.endswith("_score")]).T.to_string())

    # ---- chart: Aug 2022 at each gauge with the road line ----------------------
    ok = res[res.plausible]
    if len(ok):
        fig, axes = plt.subplots(len(ok), 1, figsize=(11, 2.8 * len(ok)), squeeze=False)
        for ax, r in zip(axes[:, 0], ok.itertuples()):
            s = s15[r.gauge_id]
            ev = s[(s.index >= "2022-08-21T12:00Z") & (s.index <= "2022-08-23T12:00Z")].dropna()
            if ev.empty:   # gauge didn't exist in 2022: show its biggest 2024-25 event instead
                v = s[s.index >= "2024-01-01T00:00Z"]
                peak = v.idxmax()
                ev = v[(v.index >= peak - pd.Timedelta(hours=30)) & (v.index <= peak + pd.Timedelta(hours=18))]
            s = ev
            ax.plot(s.index.tz_convert("America/Chicago"), s.values, color="black", lw=1.6, label="Gauge reading (15-min)")
            ax.axhline(r.overtopping_gage_height_ft, color="#c92a2a", lw=1.5,
                       label=f"Water reaches {r.road} (est. {r.overtopping_gage_height_ft:.1f} ft)")
            if pd.notna(r.p995_threshold_ft):
                ax.axhline(r.p995_threshold_ft, color="#f76707", lw=1, ls="--", label="Gauge high-water threshold")
            ax.set_title(f"{r.road} over {r.stream}, {r.gauge_dist_km:.2f} km from {r.gauge_name}", fontsize=10, loc="left")
            ax.set_ylabel("ft")
            ax.grid(alpha=0.3)
            ax.legend(fontsize=8, loc="upper right")
        fig.tight_layout()
        fig.savefig(OUTPUTS / "p13_crossing_elevation.png", dpi=140)


if __name__ == "__main__":
    main()
