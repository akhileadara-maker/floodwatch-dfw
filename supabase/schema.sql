-- FloodWatch DFW Supabase schema. Paste into the Supabase SQL editor once.

-- Latest prediction per gauge (one row per gauge, overwritten every live run)
create table if not exists live_predictions (
  site_id      text primary key,
  obs_time     timestamptz not null,
  stage_ft     double precision,
  pred_1h_ft   double precision,
  pred_2h_ft   double precision,
  pred_3h_ft   double precision,
  threshold_ft double precision,
  state        smallint not null,          -- 0 normal, 1 elevated, 2 warning, 3 flooding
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

-- Row Level Security: the public (anon key) can READ predictions and can
-- INSERT a sign-up, but can never read other people's contact info.
alter table live_predictions enable row level security;
alter table alert_signups enable row level security;

drop policy if exists "public read predictions" on live_predictions;
create policy "public read predictions" on live_predictions for select using (true);

drop policy if exists "public can sign up" on alert_signups;
create policy "public can sign up" on alert_signups for insert with check (
  char_length(contact) between 5 and 100 and cardinality(crossing_ids) between 1 and 50
);
-- (No select policy on alert_signups: only the service-role key can read it.)
