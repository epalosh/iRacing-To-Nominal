-- Shared cloud leaderboard index for the iRacing → Nominal app.
-- Run ONCE in the Supabase SQL editor (Dashboard → SQL → New query → Run).
-- Safe to re-run: every statement is idempotent.
--
-- Model: Nominal stays the source of truth for telemetry / video / replay. This
-- table is a denormalized, ranked-by-query INDEX of valid laps so leaderboards are
-- fast, merge across multiple rigs, and can be read by a public website. The
-- Nominal lap-run RID is the primary key, so mirroring a lap is an idempotent
-- UPSERT (safe to retry, safe to backfill).

create table if not exists public.laps (
    run_rid         text primary key,            -- Nominal lap-run RID (dedup key)
    session_run_rid text not null default '',     -- parent session run
    driver          text not null default 'Unknown',
    track           text not null default '',
    track_config    text not null default '',
    car             text not null default '',
    lap_time_s      double precision not null,
    lap_number      integer not null default 0,
    start_ns        bigint not null default 0,
    duration_ns     bigint not null default 0,
    run_url         text not null default '',      -- deep link into Nominal (auth-gated)
    session_id      text not null default '',
    is_session_best boolean not null default false,
    workbook_url    text not null default '',      -- Nominal workbook for this lap, '' if none
    created_at      timestamptz not null default now()
);

-- Migration for existing tables (safe to re-run): add the workbook column.
alter table public.laps add column if not exists workbook_url text not null default '';

-- Leaderboard reads filter by track+config+car and order by lap_time_s.
create index if not exists laps_board_idx
    on public.laps (track, track_config, car, lap_time_s);

-- Per-driver lookups (a driver's history / personal bests).
create index if not exists laps_driver_idx
    on public.laps (driver, track, track_config, car, lap_time_s);

-- Distinct filter values for the dashboard dropdowns. Postgres does the DISTINCT;
-- the app reads this instead of scanning the whole table for facets.
create or replace view public.lap_facets as
    select distinct track, track_config, car from public.laps;

-- ---------------------------------------------------------------------------
-- Row-level security: PUBLIC READ, privileged WRITE.
--   * Reads (dashboard + public site) use the ANON key  -> SELECT only.
--   * Writes (rigs) use the SERVICE-ROLE key, which BYPASSES RLS entirely, so no
--     INSERT/UPDATE policy is needed — and none is granted to anon, by design.
--
-- NOTE: with the public-read policy below, anyone holding the project URL + anon
-- key can read every row. That is intended for a public leaderboard. Do NOT put
-- anything private in this table, and never ship the service-role key to the web.
-- ---------------------------------------------------------------------------
alter table public.laps enable row level security;

drop policy if exists "public read laps" on public.laps;
create policy "public read laps" on public.laps
    for select using (true);

-- Let the anon / authenticated roles read the table and the facets view.
grant select on public.laps to anon, authenticated;
grant select on public.lap_facets to anon, authenticated;
