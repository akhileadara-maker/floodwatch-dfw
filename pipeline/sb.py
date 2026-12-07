"""Supabase REST helpers for the GitHub Action (pipeline/p7_live.py, pipeline/p14_notify.py).

Uses the SECRET key from the environment; the web app never sees it.

SUPABASE_URL must be the bare project URL (https://<ref>.supabase.co). A trailing slash
or a pasted REST endpoint (".../rest/v1") used to break every request, so both are
stripped here (the web app does the same in app/src/lib/supabase.ts).
"""
import os
import re
import time

import requests


def supabase_url(raw=None):
    u = (os.environ.get("SUPABASE_URL", "") if raw is None else raw).strip().rstrip("/")
    return re.sub(r"/rest/v1$", "", u, flags=re.IGNORECASE).rstrip("/")


def secret_key():
    return os.environ.get("SUPABASE_SECRET_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or ""


def configured():
    return bool(supabase_url() and secret_key())


def headers(extra=None):
    key = secret_key()
    h = {"apikey": key, "Content-Type": "application/json"}
    if not key.startswith("sb_"):           # legacy JWT keys also go in Authorization
        h["Authorization"] = f"Bearer {key}"
    return h | (extra or {})


def call(method, table, *, attempts=3, extra_headers=None, **kw):
    """One REST call with a 30 s timeout, retried on network errors, 429 and 5xx.
    Client errors (400-499 except 429) are raised at once: retrying can't fix them."""
    url = f"{supabase_url()}/rest/v1/{table}"
    for a in range(attempts):
        try:
            r = requests.request(method, url, headers=headers(extra_headers), timeout=30, **kw)
        except requests.RequestException as e:
            err = e
        else:
            if r.status_code < 400:
                return r
            if r.status_code != 429 and r.status_code < 500:
                r.raise_for_status()
            err = requests.HTTPError(f"HTTP {r.status_code}", response=r)
        if a < attempts - 1:
            print(f"  Supabase {method} {table}: {type(err).__name__}, retrying", flush=True)
            time.sleep(5 * (a + 1))
    raise err
