#!/bin/bash
# Runs the two slow, network-bound steps back to back. Safe to re-run: all cached.
set -e
cd "$(dirname "$0")/pipeline"
../.venv/bin/python p2_rain_crossings.py
../.venv/bin/python p3_download_history.py
