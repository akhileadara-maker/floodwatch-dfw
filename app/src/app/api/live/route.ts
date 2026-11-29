// Latest model predictions for every gauge.
// Reads Supabase table `live_predictions` if configured; otherwise the
// public/data/live.json file written by pipeline/p7_live.py.
import { readFile } from "fs/promises";
import path from "path";
import { getSupabase } from "@/lib/supabase";

export async function GET() {
  const sb = getSupabase();
  if (sb) {
    const { data, error } = await sb.from("live_predictions").select("*");
    if (!error && data) {
      const generated_at = data.reduce((m, r) => (r.updated_at > m ? r.updated_at : m), "");
      return Response.json({ source: "supabase", generated_at, gauges: data });
    }
  }
  try {
    const file = await readFile(path.join(process.cwd(), "public/data/live.json"), "utf8");
    return Response.json({ source: "file", ...JSON.parse(file) });
  } catch {
    return Response.json({ source: "none", generated_at: null, gauges: [] });
  }
}
