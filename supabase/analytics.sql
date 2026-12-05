-- Better analytics for the admin's Insights tab: where visitors come from, which buy buttons
-- they press, and which sources turn into buy clicks.
-- Run this once in the Supabase SQL editor (Dashboard > SQL editor > paste > Run). It is safe to run twice.
-- It only adds things. The existing views table and what it has recorded are kept.

-- 1. The detail each page view carries. Until now the table only kept the page and the time,
--    and the site was sending more than that, so visits were being turned away.
alter table public.views add column if not exists entry boolean;  -- true for the first page of a visit
alter table public.views add column if not exists ref text;       -- the site they came from, e.g. google.com
alter table public.views add column if not exists device text;    -- mobile or desktop
alter table public.views add column if not exists sid text;       -- one random number per visit, never stored in the browser
alter table public.views add column if not exists src text;       -- ?from=instagram or ?utm_source=instagram
alter table public.views add column if not exists campaign text;  -- ?utm_campaign=finals
alter table public.views add column if not exists tz text;        -- the visitor's time zone, e.g. Europe/London
create index if not exists views_created_at_idx on public.views (created_at);
alter table public.views enable row level security;
grant insert on public.views to anon, authenticated;
drop policy if exists "anyone can record a view" on public.views;
create policy "anyone can record a view" on public.views for insert to anon, authenticated
  with check (
    char_length(coalesce(path,'')) between 1 and 70
    and char_length(coalesce(ref,'')) <= 60 and char_length(coalesce(src,'')) <= 40
    and char_length(coalesce(campaign,'')) <= 40 and char_length(coalesce(tz,'')) <= 40
    and char_length(coalesce(sid,'')) <= 20 and coalesce(device,'') in ('mobile','desktop','')
  );

-- 2. Clicks on buy buttons, videos, product pages and outside links.
create table if not exists public.clicks (
  id bigint generated always as identity primary key,
  created_at timestamptz not null default now(),
  sid text, kind text not null, label text, target text, path text, ref text, src text, device text
);
create index if not exists clicks_created_at_idx on public.clicks (created_at);
alter table public.clicks enable row level security;
grant insert on public.clicks to anon, authenticated;
grant select on public.clicks to authenticated;

drop policy if exists "anyone can record a click" on public.clicks;
create policy "anyone can record a click" on public.clicks for insert to anon, authenticated
  with check (
    kind in ('buy','video','email','product-page','out')
    and char_length(coalesce(sid,'')) <= 20 and char_length(coalesce(label,'')) <= 80
    and char_length(coalesce(target,'')) <= 120 and char_length(coalesce(path,'')) <= 70
    and char_length(coalesce(ref,'')) <= 60 and char_length(coalesce(src,'')) <= 40
    and coalesce(device,'') in ('mobile','desktop','')
  );
drop policy if exists "owner reads clicks" on public.clicks;
create policy "owner reads clicks" on public.clicks for select to authenticated using (public.is_admin());

-- 3. The headline numbers at the top of the Insights tab.
create or replace function public.views_summary(days int default 30)
returns jsonb language plpgsql security definer set search_path = public as $$
declare
  t0 timestamptz := now() - greatest(1, least(days, 365)) * interval '1 day';
  res jsonb;
begin
  if not public.is_admin() then raise exception 'not allowed'; end if;
  select jsonb_build_object(
    'views',  (select count(*) from public.views where created_at >= t0),
    'visits', (select count(*) from public.views where entry and created_at >= t0),
    'by_day', coalesce((select jsonb_agg(x order by x.day) from (
        select to_char(created_at at time zone 'Europe/London', 'YYYY-MM-DD') as day, count(*) as views
        from public.views where created_at >= t0 group by 1) x), '[]'::jsonb),
    'by_path', coalesce((select jsonb_agg(x order by x.n desc) from (
        select path, count(*) as n from public.views where created_at >= t0 group by path order by 2 desc limit 12) x), '[]'::jsonb),
    'by_ref', coalesce((select jsonb_agg(x order by x.n desc) from (
        select coalesce(nullif(src,''), ref) as ref, count(*) as n from public.views
        where entry and created_at >= t0 and coalesce(nullif(src,''), nullif(ref,'')) is not null group by 1 order by 2 desc limit 12) x), '[]'::jsonb),
    'by_device', coalesce((select jsonb_agg(x order by x.n desc) from (
        select coalesce(device,'') as device, count(*) as n from public.views where entry and created_at >= t0 group by 1) x), '[]'::jsonb),
    'subs',     (select count(*) from public.subscribers),
    'new_subs', (select count(*) from public.subscribers where created_at >= t0),
    'unread',   (select count(*) from public.messages where not coalesce(is_read, false))
  ) into res;
  return res;
end $$;
revoke all on function public.views_summary(int) from public, anon;
grant execute on function public.views_summary(int) to authenticated;

-- 4. The clicks, sources and latest visits for the admin page.
create or replace function public.insights_v2(days int default 30)
returns jsonb language plpgsql security definer set search_path = public as $$
declare
  t0 timestamptz := now() - greatest(1, least(days, 365)) * interval '1 day';
  p0 timestamptz := now() - 2 * greatest(1, least(days, 365)) * interval '1 day';
  res jsonb;
begin
  if not public.is_admin() then raise exception 'not allowed'; end if;

  with v as (
    select *, coalesce(nullif(src,''), nullif(ref,''), 'direct') as source from public.views where created_at >= t0
  ), c as (
    select *, coalesce(nullif(src,''), nullif(ref,''), 'direct') as source from public.clicks where created_at >= t0
  ), buys as (select * from c where kind = 'buy')
  select jsonb_build_object(
    'visits',       (select count(*) from v where entry),
    'prev_visits',  (select count(*) from public.views where entry and created_at >= p0 and created_at < t0),
    'buy_clicks',   (select count(*) from buys),
    'prev_buy_clicks', (select count(*) from public.clicks where kind = 'buy' and created_at >= p0 and created_at < t0),
    'buyers',       (select count(distinct sid) from buys),
    'tracked_visits', (select count(*) from v where entry and sid is not null),
    'shop_visits',  (select count(distinct sid) from v where sid is not null and path in ('shop','ukmla-mnemonics','anki')),
    'one_page',     (select count(*) from (select sid from v where sid is not null group by sid having count(*) = 1) x),
    'sources', coalesce((select jsonb_agg(s order by s.visits desc) from (
        select e.source, e.visits, coalesce(b.buyers, 0) as buyers, coalesce(b.clicks, 0) as clicks
        from (select source, count(*) as visits from v where entry group by source) e
        left join (select source, count(distinct sid) as buyers, count(*) as clicks from buys group by source) b using (source)
        order by e.visits desc limit 15) s), '[]'::jsonb),
    'campaigns', coalesce((select jsonb_agg(s order by s.visits desc) from (
        select campaign, count(*) as visits from v where entry and coalesce(campaign,'') <> '' group by campaign order by 2 desc limit 10) s), '[]'::jsonb),
    'places', coalesce((select jsonb_agg(s order by s.n desc) from (
        select tz, count(*) as n from v where entry and coalesce(tz,'') <> '' group by tz order by 2 desc limit 10) s), '[]'::jsonb),
    'products', coalesce((select jsonb_agg(s order by s.n desc) from (
        select target, max(label) as label, count(*) as n, count(distinct sid) as people from buys group by target order by 3 desc limit 20) s), '[]'::jsonb),
    'buy_from', coalesce((select jsonb_agg(s order by s.n desc) from (
        select path, count(*) as n from buys group by path order by 2 desc limit 10) s), '[]'::jsonb),
    'other_clicks', coalesce((select jsonb_agg(s order by s.n desc) from (
        select kind, max(label) as label, target, count(*) as n from c where kind <> 'buy' group by kind, target order by 4 desc limit 12) s), '[]'::jsonb),
    'posts', coalesce((select jsonb_agg(s order by s.views desc) from (
        select pv.path, pv.views, pv.readers,
          (select x.source from v x where x.path = pv.path and x.entry group by x.source order by count(*) desc limit 1) as top_source,
          (select count(distinct b.sid) from buys b where b.sid in (select y.sid from v y where y.path = pv.path)) as buyers
        from (select path, count(*) as views, count(distinct coalesce(sid, id::text)) as readers from v where path like 'post-%' group by path) pv
        order by pv.views desc limit 20) s), '[]'::jsonb),
    'landing', coalesce((select jsonb_agg(s order by s.n desc) from (
        select path, count(*) as n from v where entry group by path order by 2 desc limit 8) s), '[]'::jsonb),
    'device', coalesce((select jsonb_agg(s) from (
        select e.device, e.visits, coalesce(b.buyers, 0) as buyers
        from (select coalesce(device,'') as device, count(*) as visits from v where entry group by 1) e
        left join (select coalesce(device,'') as device, count(distinct sid) as buyers from buys group by 1) b using (device)) s), '[]'::jsonb),
    'weekdays', coalesce((select jsonb_agg(s order by s.dow) from (
        select extract(isodow from created_at at time zone 'Europe/London')::int as dow, count(*) as n from v where entry group by 1) s), '[]'::jsonb),
    'hours', coalesce((select jsonb_agg(s order by s.h) from (
        select extract(hour from created_at at time zone 'Europe/London')::int as h, count(*) as n from v where entry group by 1) s), '[]'::jsonb),
    'recent', coalesce((select jsonb_agg(s order by s.seen_at desc) from (
        select min(v.created_at) as seen_at, (array_agg(v.source order by v.created_at))[1] as source,
          max(v.tz) as tz, max(v.device) as device, count(*) as pages,
          (array_agg(v.path order by v.created_at))[1:6] as trail,
          (select string_agg(distinct coalesce(nullif(b.label,''), b.target), ', ') from buys b where b.sid = v.sid) as bought
        from v where v.sid is not null group by v.sid order by 1 desc limit 40) s), '[]'::jsonb)
  ) into res;
  return res;
end $$;
revoke all on function public.insights_v2(int) from public, anon;
grant execute on function public.insights_v2(int) to authenticated;
