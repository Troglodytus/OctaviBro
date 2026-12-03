create table public.octavi_legacy_trips(
 user_id uuid not null default auth.uid() references public.octavi_owner(user_id) on delete cascade,
 id text not null check(length(id) between 1 and 128),
 occurred_at timestamptz not null,
 local_date date not null,
 end_local_time text not null,
 distance numeric not null check(distance between 0 and 5000),
 duration_min numeric check(duration_min between 0 and 10080),
 average_consumption numeric check(average_consumption between 0 and 200),
 average_speed numeric check(average_speed between 0 and 300),
 litres numeric check(litres between 0 and 10000),
 start_mileage numeric check(start_mileage between 0 and 3000000),
 end_mileage numeric check(end_mileage between 0 and 3000000),
 fuel_cost numeric check(fuel_cost between 0 and 1000000),
 fuel_currency text check(fuel_currency ~ '^[A-Z]{3}$'),
 price_per_unit numeric check(price_per_unit between 0 and 10000),
 total_cost numeric check(total_cost between 0 and 1000000),
 total_currency text check(total_currency ~ '^[A-Z]{3}$'),
 received_at timestamptz not null default now(),
 primary key(user_id,id)
);
create index octavi_legacy_trips_date on public.octavi_legacy_trips(user_id,occurred_at);
alter table public.octavi_legacy_trips enable row level security;
revoke all on public.octavi_legacy_trips from public,anon,authenticated;
grant select on public.octavi_legacy_trips to authenticated;
grant all on public.octavi_legacy_trips to service_role;
create policy octavi_legacy_owner_read on public.octavi_legacy_trips for select to authenticated using ((select auth.uid())=user_id and exists(select 1 from public.octavi_owner o where o.user_id=(select auth.uid())));
