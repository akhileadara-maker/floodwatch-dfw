"""Phase 1: find every DFW stream gauge that measures gage height,
download Aug 20-25 2022 for each, cache it, and plot them all on one chart.

Run:  .venv/bin/python pipeline/p1_gauges.py
Outputs:
  data/processed/gauges.csv            one row per stream gauge
  data/processed/event_stage_15min.parquet   15-min gage height, Aug 20-25 2022
  outputs/p1_event_all_gauges.png      the chart
"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

import usgs
from config import BBOX, EVENT_END, EVENT_START, OUTPUTS, P_STAGE, PROCESSED


def nws_flood_stage(thresholds):
    """Pull the 'NWS Flood Stage' value out of USGS threshold metadata, if present."""
    for t in thresholds or []:
        if "flood stage" in (t.get("Name") or "").lower():
            periods = t.get("Periods") or []
            if periods:
                return periods[-1].get("ReferenceValue")
    return None


def main():
    series = usgs.find_series(P_STAGE, BBOX)
    print(f"Instantaneous gage-height series in bbox: {len(series)}")
    meta = pd.DataFrame([{
        "site_id": s["monitoring_location_id"],
        "begin": s["begin"], "end": s["end"],
        "primary": s["primary"],
        "nws_flood_stage_ft": nws_flood_stage(s["thresholds"]),
    } for s in series])
    # A few sites have two series (e.g. a backup sensor). Keep the "Primary" one.
    meta = meta.sort_values("primary", key=lambda c: c != "Primary").drop_duplicates("site_id")

    locs = usgs.monitoring_locations(meta["site_id"].tolist())
    gauges = meta.merge(locs, on="site_id")
    print("Site types:", gauges["site_type"].value_counts().to_dict())

    # Low-water crossings sit on streams. Lake/reservoir level gauges behave very
    # differently (slow, controlled by dams), so we keep stream gauges only.
    gauges = gauges[gauges["site_type"] == "Stream"].copy()
    print(f"Stream gauges with gage height: {len(gauges)}")

    # Download the event window for every gauge
    event = {}
    for _, g in gauges.iterrows():
        s = usgs.continuous(g["site_id"], P_STAGE, EVENT_START, EVENT_END)
        if len(s):
            event[g["site_id"]] = s
    stage = pd.DataFrame(event)
    gauges["has_event_data"] = gauges["site_id"].isin(stage.columns)
    print(f"Gauges with Aug 20-25 2022 data: {stage.shape[1]}")
    gauges.to_csv(PROCESSED / "gauges.csv", index=False)
    stage.to_parquet(PROCESSED / "event_stage_15min.parquet")

    # ---- Chart: rise above each gauge's Aug 20 baseline -------------------------
    # Each gauge has its own zero (datum), so raw gage heights aren't comparable.
    # Subtracting each gauge's median level on Aug 20 shows "how much it rose".
    base = stage.loc[:"2022-08-21T00:00Z"].median()
    rise = stage - base
    local = rise.copy()
    local.index = local.index.tz_convert("America/Chicago")

    fig, ax = plt.subplots(figsize=(13, 6.5))
    peak = rise.max().sort_values(ascending=False)
    top = peak.index[:6]
    names = gauges.set_index("site_id")["name"]
    for sid in rise.columns:
        if sid in top:
            continue
        ax.plot(local.index, local[sid], color="#9aa5b1", lw=0.8, alpha=0.7)
    for sid in top:
        ax.plot(local.index, local[sid], lw=1.8, label=f"{names[sid][:45]} (+{peak[sid]:.1f} ft)")
    ax.set_title(f"All {stage.shape[1]} DFW stream gauges, Aug 20-25 2022: "
                 "rise in water level above Aug 20 baseline")
    ax.set_ylabel("Rise above baseline (ft)")
    ax.set_xlabel("Local time (CDT)")
    ax.legend(title="Six largest rises", fontsize=8, loc="upper right")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(OUTPUTS / "p1_event_all_gauges.png", dpi=150)
    print("Saved outputs/p1_event_all_gauges.png")
    print("Largest rises (ft):")
    print(peak.head(10).round(1).rename(names).to_string())


if __name__ == "__main__":
    main()
