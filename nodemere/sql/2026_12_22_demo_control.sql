-- Phase 1. No workspace is designated by this migration.
begin;
alter table public.businesses
  add column is_demo boolean not null default false,
  add column demo_generation bigint not null default 0,
  add column demo_state text not null default 'active'
    check (demo_state in ('active', 'ready', 'preparing', 'failed'));
create unique index nodemere_single_demo on public.businesses(is_demo) where is_demo;

-- An old provider request may have passed authentication just before a
-- reset. Serialize its insert with reset and check the original generation.
alter table public.call_logs add column demo_generation bigint;
alter table public.intercom add column demo_generation bigint;
create function public.nodemere_check_call_generation() returns trigger
language plpgsql security definer set search_path='' as $$
declare epoch bigint;
begin
  select demo_generation into epoch from public.businesses
    where id=new.business_id and is_demo for share;
  if epoch is distinct from new.demo_generation then
    raise exception 'Demo session has expired';
  end if;
  return new;
end $$;
create trigger demo_call_generation before insert or update of business_id,demo_generation on public.call_logs
  for each row execute function public.nodemere_check_call_generation();
create trigger demo_intercom_generation before insert or update of business_id,demo_generation on public.intercom
  for each row execute function public.nodemere_check_call_generation();

create table public.demo_locker (
  singleton boolean primary key default true check (singleton),
  owner_id uuid not null references public.users(id),
  viewers uuid[] not null default '{}'
);
create table public.demo_resets (
  id uuid primary key default gen_random_uuid(),
  business_id bigint not null references public.businesses(id),
  generation bigint not null,
  requested_by uuid not null,
  requested_at timestamptz not null default now(),
  decided_by uuid,
  decided_at timestamptz,
  outcome text not null default 'pending' check (outcome in ('pending','denied','completed','failed')),
  error_code text
);
create unique index demo_one_request on public.demo_resets(business_id) where outcome='pending';
alter table public.demo_locker enable row level security;
alter table public.demo_resets enable row level security;
revoke all on public.demo_locker, public.demo_resets from public, anon, authenticated, service_role;
grant select on public.demo_locker, public.demo_resets to service_role;

-- Neither the REST client nor ordinary service-role writes may edit control fields.
create function public.nodemere_demo_protect() returns trigger
language plpgsql set search_path = '' as $$
begin
  if tg_op='DELETE' then
    if old.is_demo then raise exception 'Demo requires Locker reset'; end if;
    return old;
  end if;
  if tg_op='UPDATE' and old.is_demo and (new.user_id,new.id) is distinct from (old.user_id,old.id) then
    raise exception 'Dedicated demo identity is immutable';
  end if;
  if current_user <> pg_get_userbyid((select relowner from pg_class where oid=tg_relid))
     and current_user <> 'postgres' then
    if (tg_op='INSERT' and (new.is_demo or new.demo_generation<>0 or new.demo_state<>'active'))
       or (tg_op='UPDATE' and (new.is_demo,new.demo_generation,new.demo_state)
           is distinct from (old.is_demo,old.demo_generation,old.demo_state)) then
      raise exception 'Demo settings are server managed';
    end if;
  end if;
  return new;
end $$;
create trigger demo_protect before insert or update or delete on public.businesses
for each row execute function public.nodemere_demo_protect();

-- All decisions bind the authenticated actor, the displayed generation and
-- (except for owner-initiated resets) the exact pending request.
create function public.nodemere_demo_control(
  actor uuid, action text, expected_generation bigint default null,
  ticket uuid default null, viewer uuid default null
) returns text language plpgsql security definer set search_path='' as $$
declare
  b public.businesses%rowtype;
  admin_id uuid;
  pending uuid;
  item text;
  is_rep boolean;
begin
  select owner_id into admin_id from public.demo_locker where singleton for update;
  if actor is null or admin_id is null then return 'forbidden'; end if;
  select * into b from public.businesses where is_demo for update;
  if not found then return 'unassigned'; end if;
  if admin_id=b.user_id then return 'forbidden'; end if;
  is_rep := exists(select 1 from public.business_memberships m where m.business_id=b.id
                      and m.user_id=actor and m.status='active');
  if action='request' then
    if not is_rep or actor=admin_id then return 'forbidden'; end if;
  elsif actor<>admin_id or is_rep then return 'forbidden';
  end if;
  if action in ('grant','revoke') then
    if viewer is null or viewer in (actor,b.user_id) or not exists(select from public.users where id=viewer)
      then return 'invalid'; end if;
    update public.demo_locker set viewers=array_remove(viewers,viewer)
      || case when action='grant' then array[viewer] else '{}'::uuid[] end;
    return 'updated';
  end if;
  if b.demo_generation is distinct from expected_generation then return 'stale'; end if;
  select id into pending from public.demo_resets where business_id=b.id and outcome='pending';
  if action='request' then
    if pending is null then
      insert into public.demo_resets(business_id,generation,requested_by) values (b.id,b.demo_generation,actor);
    end if;
    return 'pending';
  elsif action='reset' and pending is null and ticket is null then
    insert into public.demo_resets(business_id,generation,requested_by)
      values(b.id,b.demo_generation,actor) returning id into pending;
  elsif action is null or action not in ('approve','deny') or pending is null or ticket is distinct from pending then
    return 'stale';
  end if;
  update public.demo_resets set decided_at=now(),decided_by=actor where id=pending;
  if action='deny' then
    update public.demo_resets set outcome='denied' where id=pending;
    return 'denied';
  end if;
  -- The inner transaction rolls back all cleanup on error, retaining the decision.
  begin
    if exists(select from public.call_logs where business_id=b.id and ended_at is null
                and status in ('dispatching','queued','initiated','dialing','ringing','connected','in-progress','in_progress','active','started'))
       or exists(select from public.intercom where business_id=b.id and ended_at is null
                 and status in ('connecting','connected','active','in_progress'))
       or exists(select from public.scheduled_call_tasks t where t.business_id=b.id
                 and t.state='starting' and not exists (
                   select from public.call_logs l where l.business_id=b.id and l.id=t.attempt_id
                     and (l.ended_at is not null or l.status in ('completed','failed','cancelled','canceled','busy','no-answer'))
                 ))
    then raise exception using errcode='55006',message='Demo busy'; end if;

    -- Keep account identity, encryption keys, device/number routing, membership,
    -- audit and generated assets. Never call nodemere_reset_account here.
    delete from public.invoices where user_id=b.user_id;
    delete from public.payments where business_id=b.id or (business_id is null and user_id=b.user_id);
    foreach item in array array[
      'scheduled_call_tasks','flow_executions','scenario_events','intercom','call_logs',
      'people_docs','requests','contracts','jobs','drop_ins','appointments',
      'scenarios','staff','services','people','people_schema','appointments_schema','nest','account_settings'
    ] loop
      execute format('delete from public.%I where business_id=$1',item) using b.id;
    end loop;
    update public.created_receptionists set status='archived',updated_at=now()
      where business_id=b.id and status in ('ready','converted');
    update public.hired_receptionists h set status='catalog',is_active=false,direction='none',phone_number=null,
      total_calls=0,inbound_calls_count=0,outbound_calls_count=0,completed_calls_count=0,
      failed_calls_count=0,missed_calls_count=0,last_call_at=null,average_call_duration_seconds=0
      where h.business_id=b.id and exists (select from public.created_receptionists c
        where c.hired_receptionist_id=h.id and c.business_id=b.id);
    delete from public.hired_receptionists h where business_id=b.id and not exists
      (select from public.created_receptionists c where c.hired_receptionist_id=h.id);
    update public.businesses set name='Demo', phone=null, email=null, address=null, city=null,
      state=null, zip=null, website=null, avatar=null, about_us=null, policies=null, faq=null,
      business_hours=default, business_timezone=default, industry=default,
      people_field_config=default,appointments_field_config=default, updated_at=now(),
      demo_state='ready',demo_generation=demo_generation+1 where id=b.id and is_demo;
    update public.demo_resets set outcome='completed' where id=pending;
    return 'completed';
  exception when others then
    update public.businesses set demo_state='failed' where id=b.id;
    update public.demo_resets set outcome='failed',error_code=sqlstate where id=pending;
    return case when sqlstate='55006' then 'busy' else 'failed' end;
  end;
end $$;

-- Only a trusted future preparation worker can consume readiness. No HTTP route.
create function public.nodemere_claim_demo(expected_generation bigint)
returns boolean language plpgsql security definer set search_path='' as $$
begin
  perform from public.demo_locker where singleton for update;
  if not found then return false; end if;
  update public.businesses b set demo_state='preparing'
    where b.is_demo and b.demo_state='ready' and b.demo_generation=expected_generation
    and not exists(select from public.demo_resets r where r.business_id=b.id and r.outcome='pending');
  return found;
end $$;

revoke all on function public.nodemere_demo_control(uuid,text,bigint,uuid,uuid),
  public.nodemere_claim_demo(bigint) from public,anon,authenticated;
grant execute on function public.nodemere_demo_control(uuid,text,bigint,uuid,uuid),
  public.nodemere_claim_demo(bigint) to service_role;

-- Return the trusted demo marker without a second authorization round trip.


drop function if exists public.nodemere_workforce_session(uuid);

create or replace function public.nodemere_workforce_session(target_actor uuid)
returns table (
  actor_exists boolean,
  actor_status text,
  active_membership_count bigint,
  business_id bigint,
  owner_id uuid,
  membership_role text,
  owner_exists boolean,
  owner_status text,
  workforce_mfa_required boolean,
  mfa_enrolled boolean,
  is_demo boolean,
  demo_generation bigint
)
language sql
stable
security definer
set search_path = ''
as $$
  with active_memberships as (
    select m.business_id, m.role, b.user_id as owner_id, b.workforce_mfa_required, b.is_demo, b.demo_generation
    from public.business_memberships m
    left join public.businesses b on b.id = m.business_id
    where m.user_id = target_actor and m.status = 'active'
  ), selected as (
    select * from active_memberships order by business_id limit 1
  )
  select
    exists(select 1 from public.users u where u.id = target_actor),
    (select u.account_status from public.users u where u.id = target_actor),
    (select count(*) from active_memberships),
    selected.business_id,
    selected.owner_id,
    selected.role,
    exists(select 1 from public.users u where u.id = selected.owner_id),
    (select u.account_status from public.users u where u.id = selected.owner_id),
    coalesce(selected.workforce_mfa_required, false),
    nodemere_private.has_mfa(target_actor),
    selected.is_demo, selected.demo_generation
  from (values (1)) as singleton(value)
  left join selected on true;
$$;

revoke all on function public.nodemere_workforce_session(uuid) from public, anon, authenticated;
grant execute on function public.nodemere_workforce_session(uuid) to service_role;

commit;
