create extension if not exists pg_cron;
create extension if not exists pg_net;
create schema if not exists octavi_private;
revoke all on schema octavi_private from public,anon,authenticated;
create table if not exists octavi_private.daily_runs(day_utc date primary key, attempted_at timestamptz not null default now());
alter table octavi_private.daily_runs enable row level security;
do $$ begin if not exists(select 1 from vault.secrets where name='octavi_daily_token') then perform vault.create_secret(replace(gen_random_uuid()::text,'-','')||replace(gen_random_uuid()::text,'-',''),'octavi_daily_token'); end if; end $$;
create or replace function public.octavi_daily_authorize(p_token text) returns uuid language plpgsql security invoker set search_path='' as $$
declare owner_id uuid; inserted integer;
begin
 if p_token is null or length(p_token)<>64 or not exists(select 1 from vault.decrypted_secrets where name='octavi_daily_token' and decrypted_secret=p_token) then return null; end if;
 if (select count(*) from public.octavi_owner)<>1 then return null; end if;
 select user_id into owner_id from public.octavi_owner;
 insert into octavi_private.daily_runs(day_utc) values ((now() at time zone 'UTC')::date) on conflict do nothing;
 get diagnostics inserted=row_count;
 if inserted=0 then return null; end if;
 return owner_id;
end $$;
revoke all on function public.octavi_daily_authorize(text) from public,anon,authenticated;
grant execute on function public.octavi_daily_authorize(text) to service_role;
grant usage on schema octavi_private to service_role;
grant insert,select on octavi_private.daily_runs to service_role;
create policy octavi_daily_backend on octavi_private.daily_runs for all to service_role using(true) with check(true);
grant usage on schema vault to service_role;
grant select on vault.decrypted_secrets to service_role;
alter table public.octavi_snapshots drop constraint octavi_snapshots_section_check;
alter table public.octavi_snapshots add constraint octavi_snapshots_section_check check(section in ('status','fuelStatus','odometer','activeVentilation','parkingPosition','weather'));
