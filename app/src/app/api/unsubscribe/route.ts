// One-click unsubscribe from an alert email: /api/unsubscribe?token=<uuid>
// Calls the Supabase function unsubscribe(token), which deletes exactly the
// matching sign-up (the public key can't read or delete anything else).
import { readFile, writeFile } from "fs/promises";
import path from "path";
import { getSupabase } from "@/lib/supabase";

const page = (msg: string) =>
  new Response(
    `<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>FloodWatch DFW</title></head>` +
      `<body style="font-family:system-ui;max-width:520px;margin:40px auto;padding:0 16px"><h1>FloodWatch DFW</h1><p>${msg}</p>` +
      `<p><b>Never drive into water. Turn Around, Don't Drown.</b><br><b>Nunca maneje por el agua. ¡Voltéese, no se ahogue!</b></p></body></html>`,
    { headers: { "Content-Type": "text/html; charset=utf-8" } },
  );

export async function GET(req: Request) {
  const token = new URL(req.url).searchParams.get("token") ?? "";
  if (!/^[0-9a-f-]{36}$/i.test(token)) return page("That link is not valid. / Ese enlace no es válido.");
  const sb = getSupabase();
  let removed = false;
  if (sb) {
    const { data, error } = await sb.rpc("unsubscribe", { token });
    removed = !error && data === true;
  } else if (!process.env.VERCEL) {
    const file = path.join(process.cwd(), "data/signups.json");
    const rows = JSON.parse(await readFile(file, "utf8").catch(() => "[]"));
    const kept = rows.filter((r: { unsub_token?: string }) => r.unsub_token !== token);
    removed = kept.length < rows.length;
    await writeFile(file, JSON.stringify(kept, null, 1));
  }
  return page(removed
    ? "You are unsubscribed. You will not get more FloodWatch alerts. / Se canceló su suscripción. No recibirá más alertas de FloodWatch."
    : "We could not find that sign-up. It may already be removed. / No encontramos esa suscripción. Puede que ya se haya cancelado.");
}
