"""Shared settings for every pipeline step.

Everything that a judge might ask "why that number?" about lives here,
so there is one place to look and one place to change.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"            # downloaded files (cache, not in git)
PROCESSED = ROOT / "data" / "processed"  # cleaned tables we build
OUTPUTS = ROOT / "outputs"             # charts, animations, metrics
APP_DATA = ROOT / "app" / "public" / "data"  # JSON the web app reads

for p in (RAW, PROCESSED, OUTPUTS, APP_DATA):
    p.mkdir(parents=True, exist_ok=True)

# DFW bounding box: (min lon, min lat, max lon, max lat)
BBOX = (-97.6, 32.5, -96.4, 33.2)

# USGS Water Data OGC API (the new API; waterservices.usgs.gov is retiring)
USGS_API = "https://api.waterdata.usgs.gov/ogcapi/v1"
# NLDI = Network Linked Data Index: tells us which gauges are upstream of which
NLDI_API = "https://api.water.usgs.gov/nldi"

P_STAGE = "00065"   # gage height, feet
P_PRECIP = "00045"  # precipitation, inches (per 15-minute interval)

# The test event. Times are UTC. Dallas local time (CDT) = UTC - 5 hours.
# Heavy rain started the evening of Aug 21 local and peaked overnight / morning Aug 22.
EVENT_START = "2022-08-20T00:00:00Z"
EVENT_END = "2022-08-26T00:00:00Z"   # end-exclusive, so this covers Aug 20-25
# Training must never see the test event. We cut out a wider buffer around it so
# no "almost the same storm" hours slip into training.
HOLDOUT_START = "2022-08-10T00:00:00Z"
HOLDOUT_END = "2022-09-10T00:00:00Z"

# Training history window
HISTORY_START = "2015-01-01T00:00:00Z"
HISTORY_END = "2025-11-01T00:00:00Z"

HORIZONS = [1, 2, 3]  # hours ahead we predict

# User agent for NWS / NLDI requests (NWS asks clients to identify themselves)
USER_AGENT = "FloodWatchDFW student research project"
