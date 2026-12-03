"""Round 2, item 8: send alerts for watched crossings. Runs right after p7_live.py
(in the GitHub Action, every 30 minutes).

For every sign-up, a watched crossing triggers an alert only if the MAP would
show it orange or red, using the same rules as the app (app/src/lib/risk.ts):
  * its gauge's state is 2 (flood forecast within 3 h) or 3 (at flood level now),
  * the gauge's last reading is less than 3 hours old,
SAFETY rules: we never send "all clear" or "safe" messages; every message says
crossings are not measured directly and "Turn Around, Don't Drown"; the same
crossing is not re-sent to the same person for 6 hours unless it gets worse.

Delivery, chosen automatically from environment variables:
  email  Brevo (free tier) if BREVO_API_KEY and ALERT_FROM_EMAIL are set
  sms    Twilio if TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER are set
  stub   otherwise: prints that a message WOULD be sent (contact masked)
Sign-ups and the alert log come from Supabase (SUPABASE_URL + SUPABASE_SECRET_KEY)
or, without Supabase, from app/data/signups.json and data/processed/alert_log.json.

PRIVACY: logs never show a full phone number or email (GitHub Action logs can be public).
"""
import json
import os
from datetime import datetime, timedelta, timezone

import requests

from config import APP_DATA, PROCESSED, ROOT

REPEAT_HOURS = 6
STALE_HOURS = 3
APP_URL = os.environ.get("APP_URL", "http://localhost:3000").rstrip("/")
SB_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SB_KEY = os.environ.get("SUPABASE_SECRET_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or ""

TEXT = {
    "en": {"subject": "FloodWatch DFW forecast alert",
           "intro": "FloodWatch DFW (a student research forecast, not an official warning):",
           2: "creek gauge forecast to reach high water within 3 hours",
           3: "creek gauge is at high water now",
           "over": "over",
           "weak": " (the nearest gauge is on a different creek)",
           "not_measured": "Crossings are not measured directly. Water can be over a road even without an alert.",
           "slogan": "Never drive into water. Turn Around, Don't Drown.",
           "official": "Official warnings: https://www.weather.gov/fwd/",
           "unsub": "Stop these alerts: ", "stop": "Reply STOP to stop."},
    "es": {"subject": "Alerta de pronóstico de FloodWatch DFW",
           "intro": "FloodWatch DFW (pronóstico de un proyecto estudiantil, no es una alerta oficial):",
           2: "se pronostica que el medidor del arroyo llegue a agua alta en 3 horas",
           3: "el medidor del arroyo está en agua alta ahora",
           "over": "sobre",
           "weak": " (el medidor más cercano está en otro arroyo)",
           "not_measured": "Los cruces no se miden directamente. Puede haber agua sobre la calle aunque no llegue una alerta.",
           "slogan": "Nunca maneje por el agua. ¡Voltéese, no se ahogue!",
           "official": "Alertas oficiales: https://www.weather.gov/fwd/",
           "unsub": "Cancelar estas alertas: ", "stop": "Responda STOP para cancelar."},
}


def mask(contact):
    if "@" in contact:
        user, dom = contact.split("@", 1)
        return f"{user[:1]}***@{dom[:1]}***"
    return f"***{contact[-4:]}"


def sb_headers():
    h = {"apikey": SB_KEY, "Content-Type": "application/json"}
    if not SB_KEY.startswith("sb_"):       # legacy JWT keys also go in Authorization
        h["Authorization"] = f"Bearer {SB_KEY}"
    return h


# ---------------------------------------------------------------- data in/out
def load_signups():
    if SB_URL and SB_KEY:
        r = requests.get(f"{SB_URL}/rest/v1/alert_signups", headers=sb_headers(), timeout=30,
                         params={"select": "id,contact,channel,crossing_ids,lang,unsub_token"})
        r.raise_for_status()
        return r.json()
    p = ROOT / "app" / "data" / "signups.json"
    return json.loads(p.read_text()) if p.exists() else []


def recent_log(since):
    if SB_URL and SB_KEY:
        r = requests.get(f"{SB_URL}/rest/v1/alert_log", headers=sb_headers(), timeout=30,
                         params={"select": "signup_id,crossing_id,state,sent_at", "sent_at": f"gte.{since.isoformat()}"})
        r.raise_for_status()
        return r.json()
    p = PROCESSED / "alert_log.json"
    rows = json.loads(p.read_text()) if p.exists() else []
    return [x for x in rows if datetime.fromisoformat(x["sent_at"]) >= since]


def write_log(rows):
    if not rows:
        return
    if SB_URL and SB_KEY:
        r = requests.post(f"{SB_URL}/rest/v1/alert_log", headers=sb_headers(), json=rows, timeout=30)
        r.raise_for_status()
        return
    p = PROCESSED / "alert_log.json"
    old = json.loads(p.read_text()) if p.exists() else []
    p.write_text(json.dumps(old + rows, indent=1))


# ---------------------------------------------------------------- delivery
def send_email(to, subject, body):
    key, sender = os.environ.get("BREVO_API_KEY"), os.environ.get("ALERT_FROM_EMAIL")
    if not (key and sender):
        print(f"  [EMAIL STUB] to {mask(to)}: {subject}")
        return "stub"
    r = requests.post("https://api.brevo.com/v3/smtp/email", timeout=30,
                      headers={"api-key": key, "Content-Type": "application/json", "accept": "application/json"},
                      json={"sender": {"name": "FloodWatch DFW", "email": sender}, "to": [{"email": to}],
                            "subject": subject, "textContent": body})
    r.raise_for_status()
    print(f"  email sent to {mask(to)}")
    return "email"


def send_sms(to, body):
    sid, tok, frm = (os.environ.get(k) for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER"))
    if not (sid and tok and frm):
        print(f"  [SMS STUB] to {mask(to)}: {body[:80]}...")
        return "stub"
    r = requests.post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json", auth=(sid, tok),
                      data={"To": to, "From": frm, "Body": body}, timeout=30)
    r.raise_for_status()
    print(f"  SMS sent to {mask(to)}")
    return "sms"


# ---------------------------------------------------------------- main
def display_states(now):
    """crossing_id -> state the map would show (2 or 3 only matter here)."""
    live = json.loads((APP_DATA / "live.json").read_text())
    by_gauge = {}
    for g in live.get("gauges", []):
        obs = datetime.fromisoformat(g["obs_time"].replace("Z", "+00:00"))
        if now - obs <= timedelta(hours=STALE_HOURS):          # stale -> unknown -> never alert
            by_gauge[g["site_id"]] = g["state"]
    crossings = json.loads((APP_DATA / "crossings.json").read_text())
    out = {}
    for c in crossings:
        s = by_gauge.get(c.get("gauge_id"))
        if s is not None and s >= 2:     # weak matches only ever show 2-3 anyway (risk.ts)
            out[c["id"]] = (s, c)
    return out


def compose(lang, items, channel, token):
    t = TEXT.get(lang, TEXT["en"])
    lines = [t["intro"]]
    for s, c in items[: (2 if channel == "sms" else 10)]:
        lines.append(f"- {c.get('road') or '?'} {t['over']} {c.get('stream') or '?'}: {t[s]}"
                     + (t["weak"] if c.get("match_quality") == "weak" else ""))
    lines += [t["not_measured"], t["slogan"], t["official"]]
    lines.append(t["stop"] if channel == "sms" else t["unsub"] + f"{APP_URL}/api/unsubscribe?token={token}")
    return t["subject"], "\n".join(lines)


def main():
    now = datetime.now(timezone.utc)
    flagged = display_states(now)
    signups = load_signups()
    recent = recent_log(now - timedelta(hours=REPEAT_HOURS))
    sent_before = {}
    for x in recent:   # highest state already sent per (signup, crossing) in the last 6 h
        k = (x["signup_id"], x["crossing_id"])
        sent_before[k] = max(sent_before.get(k, 0), x["state"])
    log, n_msgs = [], 0
    for s in signups:
        items = [flagged[cid] for cid in s["crossing_ids"] if cid in flagged
                 and flagged[cid][0] > sent_before.get((s["id"], cid), 0)]   # new, or got worse
        if not items:
            continue
        subject, body = compose(s.get("lang", "en"), items, s["channel"], s.get("unsub_token", ""))
        try:
            how = send_sms(s["contact"], body) if s["channel"] == "sms" else send_email(s["contact"], subject, body)
        except requests.RequestException as e:
            print(f"  delivery failed for {mask(s['contact'])}: {type(e).__name__}")
            continue
        n_msgs += 1
        log += [{"signup_id": s["id"], "crossing_id": c["id"], "state": st, "channel": s["channel"],
                 "delivery": how, "sent_at": now.isoformat()} for st, c in items]
    write_log(log)
    print(f"Flagged crossings: {len(flagged)}; sign-ups: {len(signups)}; messages: {n_msgs}")


if __name__ == "__main__":
    main()
