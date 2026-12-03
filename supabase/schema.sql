-- FloodWatch DFW Supabase schema. Paste into the Supabase SQL editor and run.
-- Safe to run again (it only adds what is missing).
--
-- Who can do what:
--   * The PUBLIC key (publishable / anon), used by the web app:
--       read live_predictions, insert a sign-up, call unsubscribe(token). Nothing else.
--   * The SECRET key (service role), used ONLY by the GitHub Action
--     (pipeline/p7_live.py and pipeline/p14_notify.py), never by the web app:
--       writes predictions, reads sign-ups, writes the alert log.

create extension if not exists pgcrypto;

-- Latest prediction per gauge (one row per gauge, overwritten every live run)
create table if not exists live_predictions (
  site_id      text primary key,
  obs_time     timestamptz not null,
  stage_ft     double precision,
  pred_1h_ft   double precision,
  pred_2h_ft   double precision,
  pred_3h_ft   double precision,
  threshold_ft double precision,
  state        smallint not null,          -- 0 no warning, 1 rising, 2 flood forecast, 3 at flood level
  updated_at   timestamptz not null default now()
);

-- People who want alerts
create table if not exists alert_signups (
  id           bigint generated always as identity primary key,
  contact      text not null,              -- phone or email
  channel      text not null check (channel in ('sms', 'email')),
  crossing_ids text[] not null,
  created_at   timestamptz not null default now()
);
alter table alert_signups add column if not exists lang text not null default 'en';
alter table alert_signups add column if not exists unsub_token uuid not null default gen_random_uuid();
create unique index if not exists alert_signups_unsub_token on alert_signups (unsub_token);

-- Every alert sent, so the same alert is not repeated every run
create table if not exists alert_log (
  id          bigint generated always as identity primary key,
  signup_id   bigint references alert_signups (id) on delete cascade,
  crossing_id text not null,
  state       smallint not null,
  channel     text not null,
  delivery    text not null,                -- 'email', 'sms', or 'stub'
  sent_at     timestamptz not null default now()
);

-- Row Level Security
alter table live_predictions enable row level security;
alter table alert_signups enable row level security;
alter table alert_log enable row level security;

drop policy if exists "public read predictions" on live_predictions;
create policy "public read predictions" on live_predictions for select using (true);

drop policy if exists "public can sign up" on alert_signups;
create policy "public can sign up" on alert_signups for insert with check (
  char_length(contact) between 5 and 254
  and cardinality(crossing_ids) between 1 and 50
  and lang in ('en', 'es')
);
-- No select/update/delete policies on alert_signups and none at all on alert_log:
-- with the public key nobody can read anyone's phone number or email.

-- Unsubscribe by the secret token in an alert email. SECURITY DEFINER lets the
-- public key delete exactly the one row whose token matches, without being able
-- to read or delete anything else.
create or replace function unsubscribe(token uuid) returns boolean
language plpgsql security definer set search_path = public as $$
declare n integer;
begin
  delete from alert_signups where unsub_token = token;
  get diagnostics n = row_count;
  return n > 0;
end $$;
revoke all on function unsubscribe(uuid) from public;
grant execute on function unsubscribe(uuid) to anon, authenticated;
