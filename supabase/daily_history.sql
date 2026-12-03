create table public.octavi_daily_history(
 user_id uuid not null references public.octavi_owner(user_id) on delete cascade,
 day_utc date not null, attempted_at timestamptz not null default now(),
 outcome text not null check(outcome in ('started','data_received','no_vehicle_data','failed','skipped','historical_observations','historical_empty')),
 http_status integer, usable_sections integer check(usable_sections between 0 and 5),
 note text not null default '' check(length(note)<=200), primary key(user_id,day_utc)
);
alter table public.octavi_daily_history enable row level security;
revoke all on public.octavi_daily_history from public,anon,authenticated;
grant select on public.octavi_daily_history to authenticated;
grant all on public.octavi_daily_history to service_role;
create policy octavi_daily_history_owner on public.octavi_daily_history for select to authenticated using ((select auth.uid())=user_id and exists(select 1 from public.octavi_owner o where o.user_id=(select auth.uid())));
-- Production has already been backfilled from prior daily runs; no private rows included in Git.
