// Server-only Supabase client using the PUBLIC key (publishable / anon key).
// Row Level Security (supabase/schema.sql) means this key can only read
// predictions, insert a sign-up and call unsubscribe(). The secret key is
// never used by the web app. Returns null when Supabase isn't configured, so
// the app still runs locally from the JSON files in public/data.
import { createClient, SupabaseClient } from "@supabase/supabase-js";

let client: SupabaseClient | null | undefined;

export function getSupabase(): SupabaseClient | null {
  if (client !== undefined) return client;
  const url = process.env.SUPABASE_URL;
  const key = process.env.SUPABASE_PUBLISHABLE_KEY ?? process.env.SUPABASE_ANON_KEY;
  client = url && key ? createClient(url, key, { auth: { persistSession: false } }) : null;
  return client;
}
