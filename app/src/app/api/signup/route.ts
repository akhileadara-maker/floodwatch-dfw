// Alert sign-up. Saves to Supabase table `alert_signups` if configured,
// otherwise to app/data/signups.json (local development only).
import { readFile, writeFile, mkdir } from "fs/promises";
import path from "path";
import { getSupabase } from "@/lib/supabase";
import { sendSms } from "@/lib/sms";

const PHONE = /^\+?1?\d{10}$/;
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export async function POST(req: Request) {
  let body: { contact?: string; crossing_ids?: string[] };
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "Invalid JSON" }, { status: 400 });
  }
  const contact = (body.contact ?? "").replace(/[\s()-]/g, "");
  const ids = Array.isArray(body.crossing_ids) ? body.crossing_ids.filter((s) => /^LWC-\d+$/.test(s)).slice(0, 50) : [];
  const channel = PHONE.test(contact) ? "sms" : EMAIL.test(contact) ? "email" : null;
  if (!channel) return Response.json({ ok: false, error: "Enter a 10-digit US phone number or an email address." }, { status: 400 });
  if (ids.length === 0) return Response.json({ ok: false, error: "Pick at least one crossing on the map." }, { status: 400 });

  const row = { contact, channel, crossing_ids: ids, created_at: new Date().toISOString() };
  const sb = getSupabase();
  if (sb) {
    const { error } = await sb.from("alert_signups").insert(row);
    if (error) return Response.json({ ok: false, error: error.message }, { status: 500 });
  } else {
    const file = path.join(process.cwd(), "data/signups.json");
    await mkdir(path.dirname(file), { recursive: true });
    const existing = JSON.parse(await readFile(file, "utf8").catch(() => "[]"));
    existing.push(row);
    await writeFile(file, JSON.stringify(existing, null, 1));
  }
  if (channel === "sms") {
    await sendSms(
      contact,
      `FloodWatch DFW: you'll get forecast alerts for ${ids.length} crossing(s). Alerts can be late or wrong; ` +
        `no alert never means a road is passable. Never drive into water. Reply STOP to cancel.`,
    );
  }
  return Response.json({ ok: true, channel, stored: sb ? "supabase" : "local file", sms: "stub" });
}
