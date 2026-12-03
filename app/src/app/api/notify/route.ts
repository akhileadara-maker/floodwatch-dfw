// Checks live predictions against sign-ups and "sends" alerts (SMS stub).
// Meant to be called by a scheduler right after pipeline/p7_live.py runs.
// Local-file mode only reads app/data/signups.json; Supabase mode needs a
// service-role key, which should never be exposed to browsers.
import { readFile } from "fs/promises";
import path from "path";
import { sendSms } from "@/lib/sms";
import type { Crossing, LiveGauge } from "@/lib/types";

export async function POST(req: Request) {
  // Simple shared secret so random visitors can't trigger alerts
  if (process.env.NOTIFY_SECRET && req.headers.get("x-notify-secret") !== process.env.NOTIFY_SECRET) {
    return Response.json({ ok: false }, { status: 401 });
  }
  const base = process.cwd();
  const crossings: Crossing[] = JSON.parse(await readFile(path.join(base, "public/data/crossings.json"), "utf8"));
  const live = JSON.parse(await readFile(path.join(base, "public/data/live.json"), "utf8").catch(() => '{"gauges":[]}'));
  const signups = JSON.parse(await readFile(path.join(base, "data/signups.json"), "utf8").catch(() => "[]"));
  const stateBy = new Map<string, LiveGauge>((live.gauges as LiveGauge[]).map((g) => [g.site_id, g]));
  const byId = new Map(crossings.map((c) => [c.id, c]));
  let sent = 0;
  for (const s of signups as { contact: string; channel: string; crossing_ids: string[] }[]) {
    const risky = s.crossing_ids
      .map((id) => byId.get(id))
      .filter((c): c is Crossing => !!c && !!c.gauge_id && (stateBy.get(c.gauge_id)?.state ?? 0) >= 2);
    if (risky.length && s.channel === "sms") {
      const names = risky.slice(0, 3).map((c) => `${c.road} at ${c.stream}`).join("; ");
      // SAFETY wording: forecast for the creek GAUGE, crossing not measured, never "safe/all clear".
      await sendSms(
        s.contact,
        `FloodWatch DFW (student forecast, not official): the creek gauge for ${names} is forecast to reach high water within 3 h. ` +
          `Crossings are not measured directly. Never drive into water. Turn Around, Don't Drown. Official warnings: weather.gov`,
      );
      sent++;
    }
  }
  return Response.json({ ok: true, checked: signups.length, sent, sms: "stub" });
}
