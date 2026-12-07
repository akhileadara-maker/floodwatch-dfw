// Latest model predictions for every gauge.
// Reads Supabase table `live_predictions` if configured; otherwise the
// public/data/live.json file written by pipeline/p7_live.py.
//
// source in the response:
//   "supabase"        live data from the GitHub Action (the normal case when deployed)
//   "file"            Supabase isn't configured (local runs): the bundled file
//   "file-fallback"   Supabase IS configured but the read failed: the bundled file,
//                     which is old. The app says so instead of silently showing it.
import { readFile } from "fs/promises";
import path from "path";
import { connection } from "next/server";
import { getSupabase } from "@/lib/supabase";

export async function GET() {
  await connection();          // always run at request time, never prerendered at build
  const sb = getSupabase();
  let source = "file";
  if (sb) {
    const { data, error } = await sb.from("live_predictions").select("*");
    if (!error && data && data.length > 0) {
      const generated_at = data.reduce((m, r) => (r.updated_at > m ? r.updated_at : m), "");
      return Response.json({ source: "supabase", generated_at, gauges: data });
    }
    // Shows up in the Vercel function logs
    console.error("live_predictions read failed:", error?.message ?? "no rows");
    source = "file-fallback";
  }
  try {
    const file = await readFile(path.join(process.cwd(), "public/data/live.json"), "utf8");
    return Response.json({ ...JSON.parse(file), source });
  } catch {
    return Response.json({ source: "none", generated_at: null, gauges: [] });
  }
}
