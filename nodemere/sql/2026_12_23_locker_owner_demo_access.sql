begin;
-- A configured Locker owner with an explicit demo owner membership uses
-- that workspace as the sole effective tenant. All other members retain
-- the existing single-workspace rule. No business or billing records move.
create function nodemere_private.locker_demo_workspace(actor uuid) returns bigint
language sql stable security definer set search_path='' as $$
  select b.id from public.demo_locker l
  join public.businesses b on b.is_demo
  join public.business_memberships m on m.business_id=b.id and m.user_id=l.owner_id
  where l.singleton and l.owner_id=actor and m.status='active' and m.role='OWNER'
$$;
revoke all on function nodemere_private.locker_demo_workspace(uuid) from public,anon,authenticated,service_role;
create or replace function nodemere_private.member_role(business text)
returns text language sql stable security definer set search_path='' as $$
 select m.role from public.business_memberships m
 join public.businesses b on b.id=m.business_id
 where m.business_id::text=business and m.user_id=auth.uid() and m.status='active'
 and nodemere_private.account_active(m.user_id) and nodemere_private.account_active(b.user_id)
 and (b.id=nodemere_private.locker_demo_workspace(m.user_id) or nodemere_private.locker_demo_workspace(m.user_id) is null)
 and ((not b.workforce_mfa_required and not nodemere_private.has_mfa(m.user_id)) or auth.jwt()->>'aal'='aal2')
$$;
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
      and (nodemere_private.locker_demo_workspace(target_actor) is null
           or m.business_id=nodemere_private.locker_demo_workspace(target_actor))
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

create or replace function public.nodemere_demo_control(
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
  elsif actor<>admin_id then return 'forbidden';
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
  -- Keep the ownerâ€™s reset request pending until the current Audition step finishes.
  if action in ('reset','approve') and exists(select from nodemere_private.demo_receptionists
       where business_id=b.id and generation=b.demo_generation and lease_until>now()) then
    return 'audition_busy';
  end if;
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

    perform nodemere_private.record_demo_reset(b);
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

create or replace function nodemere_private.prepare_demo(actor_id uuid, workspace bigint, epoch bigint,
  op text, token uuid, sealed jsonb, plan jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare
  b public.businesses;
  job nodemere_private.demo_preparations;
  next_stage text;
  owner_id uuid;
begin
  select l.owner_id into owner_id from public.demo_locker l where singleton for update;
  select * into b from public.businesses where id=workspace and is_demo for update;
  if not found or owner_id is null or owner_id=b.user_id
     or b.demo_generation is distinct from epoch or epoch<=0
     or not exists(select from public.users u where u.id=b.user_id
       and coalesce(u.account_status,'') not in ('disabled','closed','pending_deletion') for share)
     or not exists(select from public.business_memberships m join public.users u on u.id=m.user_id
       where m.business_id=b.id and m.user_id=actor_id and m.status='active' and m.role in ('OWNER','MANAGER')
       and coalesce(u.account_status,'') not in ('disabled','closed','pending_deletion') for share of m,u)
     or exists(select from public.demo_resets r where r.business_id=b.id and r.outcome='pending')
     or not exists(select from public.demo_resets r where r.business_id=b.id and r.generation=epoch-1
       and r.outcome='completed') then
    return null;
  end if;
  if exists(select from nodemere_private.demo_reset_cleanup where business_id=b.id and completed_at is null) then return null; end if;
  if b.demo_state in ('ready','preparing') and
     (b.name is distinct from 'Demo' or nodemere_private.demo_occupied(b.id)) then return null; end if;
  if op='check' and b.demo_state='ready' then
    insert into nodemere_private.demo_preparations(business_id,generation,actor,profile_updated)
      values (b.id,epoch,actor_id,b.updated_at) on conflict do nothing;
  end if;
  select * into job from nodemere_private.demo_preparations
    where business_id=b.id and generation=epoch and actor=actor_id for update;
  if not found or (op<>'check' and token is distinct from job.revision)
     or b.demo_state <> (case job.stage when 'ready' then 'ready' when 'prepared' then 'active' else 'preparing' end)
     or (job.stage<>'prepared' and b.updated_at is distinct from job.profile_updated) then return null; end if;
  if op='guard' and job.stage='researching' then
    return jsonb_build_object('stage',job.stage);
  elsif op='start' and job.stage='ready' then
    if not public.nodemere_claim_demo(epoch) then return null; end if;
    delete from nodemere_private.demo_preparations where business_id=b.id and actor<>actor_id;
    select updated_at into job.profile_updated from public.businesses where id=b.id;
    next_stage := 'researching';
  elsif op='start' and (job.stage in ('failed','identity')
        or (job.stage='researching' and job.changed_at < now()-interval '20 minutes')) then
    next_stage := 'researching';
  elsif (op in ('identity','review','failed') and job.stage='researching')
        or (op='review' and job.stage='identity') then
    next_stage := op;
  elsif op='preview' and job.stage in ('review','preview') then
    next_stage := 'preview';
  elsif op='apply' and job.stage='preview' then
    perform nodemere_private.load_salon(b,plan);
    next_stage := 'prepared';
  elsif op not in ('check','read') then
    return null;
  end if;
  if next_stage is not null then
    if sealed is null then raise exception 'Missing sealed preparation'; end if;
    update nodemere_private.demo_preparations set stage=next_stage,payload=sealed,
      profile_updated=job.profile_updated,revision=gen_random_uuid(),changed_at=now()
      where id=job.id returning * into job;
  end if;
  return to_jsonb(job) || jsonb_build_object('binding',b.encryption_record_id,
    'retryable',job.stage='failed' or (job.stage='researching' and job.changed_at < now()-interval '20 minutes'));
end $$;

notify pgrst,'reload schema';
commit;
