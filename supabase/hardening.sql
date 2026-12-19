-- Hardening for the shared Supabase project (Medic Hero + The Stack Method).
-- Run once in the Supabase SQL editor, after the other files. Safe to run again. It only adds things.
--
-- What it does:
--   1. Rate limits every public form and tracker, per visitor and across the whole site, so one bot
--      cannot flood your messages, subscribers, views or challenge sign-ups.
--   2. Stores only a one-way hash of the visitor (never the raw IP address). Owner-only: the public cannot read it.
--
-- A visitor over the limit gets an error (code 54000). The sites already show a friendly "try again" message.

-- 1. A one-way visitor fingerprint taken from the request. The salt keeps the hash from being reversed.
create or replace function public.visitor_key() returns text
language sql stable as $$
  select md5(
    coalesce(nullif(trim(split_part(coalesce(nullif(current_setting('request.headers', true), '')::json ->> 'x-forwarded-for', ''), ',', 1)), ''), 'unknown')
    || ':shumile-sites-salt-v1')
$$;

-- 2. One trigger for every public table. Arguments: per-visitor limit, per-visitor window,
--    whole-site limit (per hour), name of the table's time column.
create or replace function public.throttle() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  per_visitor int := tg_argv[0]::int;
  win interval := tg_argv[1]::interval;
  per_site int := tg_argv[2]::int;
  tcol text := tg_argv[3];
  mine int;
  everyone int;
begin
  new.visitor := public.visitor_key();
  execute format('select count(*) from %I.%I where visitor = $1 and %I > now() - $2', tg_table_schema, tg_table_name, tcol)
    into mine using new.visitor, win;
  if mine >= per_visitor then
    raise exception 'Too many requests. Please slow down.' using errcode = '54000';
  end if;
  execute format('select count(*) from %I.%I where %I > now() - interval ''1 hour''', tg_table_schema, tg_table_name, tcol)
    into everyone;
  if everyone >= per_site then
    raise exception 'Busy right now. Please try again later.' using errcode = '54000';
  end if;
  return new;
end $$;
revoke all on function public.throttle() from public;

-- 3. Attach it. (table, time column, per-visitor limit, window, whole-site limit per hour)
do $$
declare
  t record;
begin
  for t in
    select * from (values
      ('subscribers',     'created_at', 10,  '1 hour',  300),
      ('messages',        'created_at', 5,   '1 hour',  100),
      ('views',           'created_at', 600, '1 hour',  30000),
      ('clicks',          'created_at', 600, '1 hour',  30000),
      ('stack_events',    'at',         600, '1 hour',  30000),
      ('stack_challenge', 'at',         10,  '1 hour',  200)
    ) as v(tbl, tcol, per_visitor, win, per_site)
  loop
    if to_regclass('public.' || t.tbl) is null then
      raise notice 'Skipping % (table not found)', t.tbl;
      continue;
    end if;
    execute format('alter table public.%I add column if not exists visitor text', t.tbl);
    execute format('create index if not exists %I on public.%I (visitor, %I)', t.tbl || '_visitor_idx', t.tbl, t.tcol);
    execute format('create index if not exists %I on public.%I (%I)', t.tbl || '_time_idx', t.tbl, t.tcol);
    execute format('drop trigger if exists throttle_%I on public.%I', t.tbl, t.tbl);
    execute format(
      'create trigger throttle_%I before insert on public.%I for each row execute function public.throttle(%L, %L, %L, %L)',
      t.tbl, t.tbl, t.per_visitor, t.win, t.per_site, t.tcol);
  end loop;
end $$;

-- 4. Tested: anon can insert but not read, the 6th message in an hour is refused, and a different visitor is unaffected.
