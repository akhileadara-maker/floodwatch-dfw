// Alert sign-up. Saves to the Supabase table `alert_signups` (public key, insert
// only). Without Supabase it saves to app/data/signups.json, which only works on
// your own computer (a deployed site can't write files). Alerts are SENT by
// pipeline/p14_notify.py in the GitHub Action, not by the web app.
import { randomUUID } from "crypto";
import { readFile, writeFile, mkdir } from "fs/promises";
import path from "path";
import { getSupabase } from "@/lib/supabase";

const PHONE = /^\+?1?\d{10}$/;
const EMAIL = /^[^\s@]{1,64}@[^\s@]+\.[^\s@]{2,}$/;
const MSG = {
  en: { contact: "Enter a 10-digit US phone number or an email address.", pick: "Pick at least one crossing on the map.",
        noDb: "Sign-ups are not available on this copy of the site yet." },
  es: { contact: "Escriba un teléfono de EE. UU. de 10 dígitos o un correo electrónico.", pick: "Elija al menos un cruce en el mapa.",
        noDb: "Las suscripciones todavía no están disponibles en esta copia del sitio." },
};

export async function POST(req: Request) {
  let body: { contact?: string; crossing_ids?: string[]; lang?: string; website?: string };
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "Invalid JSON" }, { status: 400 });
  }
  const lang = body.lang === "es" ? "es" : "en";
  const m = MSG[lang];
  if (body.website) return Response.json({ ok: true });   // hidden "honeypot" field: only bots fill it in
  const raw = (body.contact ?? "").trim();
  const phone = raw.replace(/[\s().-]/g, "");
  const channel = PHONE.test(phone) ? "sms" : EMAIL.test(raw) ? "email" : null;
  const contact = channel === "sms" ? `+1${phone.replace(/^\+?1?/, "")}` : raw.toLowerCase();
  const ids = Array.isArray(body.crossing_ids)
    ? [...new Set(body.crossing_ids.filter((s) => typeof s === "string" && /^LWC-\d+$/.test(s)))].slice(0, 50)
    : [];
  if (!channel) return Response.json({ ok: false, error: m.contact }, { status: 400 });
  if (ids.length === 0) return Response.json({ ok: false, error: m.pick }, { status: 400 });

  const sb = getSupabase();
  if (sb) {
    const { error } = await sb.from("alert_signups").insert({ contact, channel, crossing_ids: ids, lang });
    if (error) return Response.json({ ok: false, error: error.message }, { status: 500 });
    return Response.json({ ok: true, channel, stored: "supabase" });
  }
  if (process.env.VERCEL) return Response.json({ ok: false, error: m.noDb }, { status: 503 });
  const file = path.join(process.cwd(), "data/signups.json");
  await mkdir(path.dirname(file), { recursive: true });
  const existing = JSON.parse(await readFile(file, "utf8").catch(() => "[]"));
  existing.push({ id: existing.length + 1, contact, channel, crossing_ids: ids, lang,
                  unsub_token: randomUUID(), created_at: new Date().toISOString() });
  await writeFile(file, JSON.stringify(existing, null, 1));
  return Response.json({ ok: true, channel, stored: "local file" });
}
