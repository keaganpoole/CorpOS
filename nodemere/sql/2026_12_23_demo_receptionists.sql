-- Phase 5: a private per-generation Audition checkpoint; saved provider assets remain in the native catalog.
begin;
alter table public.created_receptionists add column if not exists demo_design jsonb;
create table nodemere_private.demo_receptionists (
  preparation_id uuid primary key references nodemere_private.demo_preparations(id) on delete cascade,
  business_id bigint not null references public.businesses(id),
  generation bigint not null,
  stage text not null check (stage in ('design','portrait','save','hire','done')),
  payload jsonb not null check (payload ? '_nodemere_envelope'),
  lease uuid,
  lease_until timestamptz,
  failure text,
  result jsonb
);
alter table nodemere_private.demo_receptionists enable row level security;
revoke all on nodemere_private.demo_receptionists from public,anon,authenticated,service_role;

create function nodemere_private.hire_demo_pair(b public.businesses, selection jsonb) returns jsonb
language plpgsql security invoker set search_path='' as $$
declare
  catalog public.receptionist_catalog;
  creation public.created_receptionists;
  first_hire public.hired_receptionists;
  custom_hire public.hired_receptionists;
  hired jsonb;
begin
  select * into catalog from public.receptionist_catalog
    where id::text=selection->>'catalog_key' and is_active is distinct from false;
  if not found or nullif(catalog.elevenlabs_voice_id,'') is null or nullif(catalog.avatar,'') is null
     or catalog.elevenlabs_voice_id is distinct from selection->>'catalog_voice' then
    raise exception 'Catalog choice changed';
  end if;
  select * into creation from public.created_receptionists
    where id=(selection->>'created_id')::bigint and business_id=b.id and user_id=b.user_id
      and status='ready' and voice_id=selection->>'custom_voice' for update;
  if not found or nullif(creation.selected_portrait_url,'') is null or nullif(creation.voice_preview_url,'') is null then
    raise exception 'Audition assets are incomplete';
  end if;
  if exists(select from public.hired_receptionists where business_id=b.id and is_active is distinct from false) then
    raise exception 'Demo now has another hire';
  end if;
  insert into public.hired_receptionists
    (catalog_id,full_name,first_name,description,stereotype,avatar,traits,voice,age,gender,
     is_active,status,direction,user_id,business_id,elevenlabs_voice_id)
  values (catalog.id,catalog.full_name,catalog.first_name,catalog.description,catalog.stereotype,
    catalog.avatar,catalog.traits,catalog.voice,catalog.age,catalog.gender,true,'Idle','none',
    b.user_id,b.id,catalog.elevenlabs_voice_id) returning * into first_hire;
  -- Use native Audition conversion. The demo account receives Pro simulation entitlements.
  hired := public.nodemere_hire_created_receptionist(creation.id,b.user_id,b.id,null);
  update public.hired_receptionists set status='Online',direction='all',is_active=true
    where id=(hired->'receptionist'->>'id')::bigint and business_id=b.id and user_id=b.user_id returning * into custom_hire;
  if not found or custom_hire.elevenlabs_voice_id is distinct from creation.voice_id then
    raise exception 'Custom hire could not be verified';
  end if;
  update public.created_receptionists set demo_design=selection->'design' where id=creation.id;
  return jsonb_build_object('catalog',jsonb_build_object('id',first_hire.id,'name',first_hire.full_name,
      'voice_id',first_hire.elevenlabs_voice_id,'direction',first_hire.direction,'portrait',first_hire.avatar),
    'custom',jsonb_build_object('id',custom_hire.id,'name',custom_hire.full_name,'voice_id',custom_hire.elevenlabs_voice_id,
      'direction',custom_hire.direction,'portrait',custom_hire.avatar,'created_id',creation.id,'preview',creation.voice_preview_url),
    'default_id',custom_hire.id);
end $$;
revoke all on function nodemere_private.hire_demo_pair(public.businesses,jsonb) from public,anon,authenticated,service_role;

create function nodemere_private.demo_receptionist_step(actor_id uuid, workspace bigint, epoch bigint,
  revision uuid, operation text, worker uuid, sealed jsonb, selection jsonb, error_code text) returns jsonb
language plpgsql security definer set search_path='' as $$
declare
  b public.businesses;
  draft nodemere_private.demo_preparations;
  job nodemere_private.demo_receptionists;
  outcome jsonb;
  next_stage text;
begin
  perform from public.demo_locker where singleton for update;
  if not found then return null; end if;
  select * into b from public.businesses where id=workspace and is_demo and demo_generation=epoch and demo_state='active' for update;
  if not found then return null; end if;
  select * into draft from nodemere_private.demo_preparations where business_id=b.id and generation=epoch
    and actor=actor_id and stage='prepared' and nodemere_private.demo_preparations.revision=demo_receptionist_step.revision for update;
  if not found then return null; end if;
  if operation in ('read','init','claim','guard','restart') then
    if public.nodemere_prepare_demo(actor_id,workspace,epoch,'read',revision) is null then return null; end if;
  end if;
  select * into job from nodemere_private.demo_receptionists where preparation_id=draft.id for update;
  if operation='init' and not found then
    if exists(select from public.hired_receptionists where business_id=b.id and is_active is distinct from false) then return null; end if;
    insert into nodemere_private.demo_receptionists(preparation_id,business_id,generation,stage,payload)
      values(draft.id,b.id,epoch,'design',sealed) returning * into job;
  elsif not found then
    if operation='read' then return jsonb_build_object('stage','unstarted'); end if;
    return null;
  end if;
  if operation='restart' then
    if job.stage not in ('portrait','save') or coalesce(job.lease_until>now(),false) then return null; end if;
    if nullif(selection->>'candidate_id','') is null or exists (
      select from public.created_receptionists where business_id=b.id and user_id=b.user_id
        and design_candidate_id=selection->>'candidate_id' and (voice_id is not null or status<>'draft')
    ) then return null; end if;
    update nodemere_private.demo_receptionists set stage='design',payload=sealed,lease=null,lease_until=null,failure=null
      where preparation_id=draft.id returning * into job;
  elsif operation='claim' then
    if job.stage='done' or (job.lease_until is not null and job.lease_until>now()) then return null; end if;
    update nodemere_private.demo_receptionists set lease=gen_random_uuid(),lease_until=now()+interval '20 minutes',failure=null
      where preparation_id=draft.id returning * into job;
  elsif operation in ('guard','complete','fail') then
    if worker is null or worker is distinct from job.lease or job.lease_until<=now() then return null; end if;
    if operation='guard' then return jsonb_build_object('stage',job.stage); end if;
    if operation='complete' then
      next_stage := case job.stage when 'design' then 'portrait' when 'portrait' then 'save'
        when 'save' then 'hire' when 'hire' then 'done' end;
      if next_stage is null then return null; end if;
      if job.stage='save' then
        update public.created_receptionists set demo_design=selection->'design'
          where id=(selection->>'created_id')::bigint and business_id=b.id and user_id=b.user_id
            and voice_id=selection->>'custom_voice' and status='ready';
        if not found then raise exception 'Saved creation could not be verified'; end if;
      elsif job.stage='hire' then
        if public.nodemere_prepare_demo(actor_id,workspace,epoch,'read',revision) is null then return null; end if;
        outcome := nodemere_private.hire_demo_pair(b,selection);
      end if;
      update nodemere_private.demo_receptionists set stage=next_stage,payload=sealed,lease=null,lease_until=null,result=outcome
        where preparation_id=draft.id returning * into job;
    else
      update nodemere_private.demo_receptionists set lease=null,lease_until=null,failure=left(error_code,160)
        where preparation_id=draft.id returning * into job;
    end if;
  elsif operation not in ('init','read') then return null;
  end if;
  return to_jsonb(job) || jsonb_build_object('busy',coalesce(job.lease_until>now(),false));
end $$;
revoke all on function nodemere_private.demo_receptionist_step(uuid,bigint,bigint,uuid,text,uuid,jsonb,jsonb,text)
  from public,anon,authenticated;
grant execute on function nodemere_private.demo_receptionist_step(uuid,bigint,bigint,uuid,text,uuid,jsonb,jsonb,text) to service_role;
create function public.nodemere_demo_receptionist_step(actor_id uuid,workspace bigint,epoch bigint,revision uuid,
  operation text,worker uuid default null,sealed jsonb default null,selection jsonb default null,error_code text default null)
returns jsonb language sql security invoker set search_path='' as $$
  select nodemere_private.demo_receptionist_step(actor_id,workspace,epoch,revision,operation,worker,sealed,selection,error_code)
$$;
revoke all on function public.nodemere_demo_receptionist_step(uuid,bigint,bigint,uuid,text,uuid,jsonb,jsonb,text)
  from public,anon,authenticated;
grant execute on function public.nodemere_demo_receptionist_step(uuid,bigint,bigint,uuid,text,uuid,jsonb,jsonb,text) to service_role;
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
-- Match the server-side demo Pro entitlements without altering billing or ordinary quotas.
create or replace function public.nodemere_reserve_audition_creation(
  target_owner uuid, target_business bigint, candidate_id text
) returns integer language plpgsql security invoker set search_path = public as $$
declare
  current_month date := (date_trunc('month', now() at time zone 'UTC'))::date;
  plan_slug text;
  monthly_limit integer;
  used integer;
begin
  if candidate_id is null or length(candidate_id) = 0 or length(candidate_id) > 255 then
    raise exception 'invalid_audition_candidate';
  end if;
  -- Serialize all reservations for this owner, including requests with different candidates.
  perform pg_advisory_xact_lock(hashtextextended(target_owner::text, 20261101));
  if not exists (select 1 from public.businesses where id = target_business and user_id = target_owner) then
    raise exception 'audition_business_not_found';
  end if;
  select lower(coalesce(plan, 'free')) into plan_slug from public.users where id = target_owner;
  if exists(select from public.businesses where id=target_business and user_id=target_owner and is_demo)
    then plan_slug := 'pro'; end if;
  monthly_limit := case plan_slug when 'essentials' then 5 when 'pro' then 15 when 'ultra' then 15 else 2 end;
  select count(*) into used from public.audition_creation_usage
    where user_id = target_owner and month_start = current_month;
  if exists (select 1 from public.audition_creation_usage
             where user_id = target_owner and business_id = target_business and design_candidate_id = candidate_id) then
    return -1;
  end if;
  if used >= monthly_limit then raise exception 'audition_creation_limit_reached'; end if;
  insert into public.audition_creation_usage (user_id, business_id, design_candidate_id, month_start)
    values (target_owner, target_business, candidate_id, current_month);
  return used + 1;
end $$;

create or replace function public.nodemere_claim_audition_generation(
  target_owner uuid, target_business bigint, generation_id text, candidate_id text
) returns integer language plpgsql security invoker set search_path = public as $$
declare
  current_month date := (date_trunc('month', now() at time zone 'UTC'))::date;
  plan_slug text;
  monthly_limit integer;
  used integer;
  claimed integer;
begin
  if generation_id is null or length(generation_id) = 0 or length(generation_id) > 255
     or candidate_id is null or length(candidate_id) = 0 or length(candidate_id) > 255 then
    raise exception 'invalid_audition_candidate';
  end if;
  perform pg_advisory_xact_lock(hashtextextended(target_owner::text, 20261101));
  if not exists (select 1 from public.businesses where id = target_business and user_id = target_owner) then
    raise exception 'audition_business_not_found';
  end if;
  if exists (select 1 from public.audition_creation_usage
             where user_id = target_owner and business_id = target_business
               and design_candidate_id = candidate_id) then
    return -1;
  end if;
  update public.audition_creation_usage
    set design_candidate_id = candidate_id
    where user_id = target_owner and business_id = target_business
      and design_candidate_id = 'generation:' || generation_id
      and month_start = current_month and state = 'completed';
  get diagnostics claimed = row_count;
  if claimed = 1 then return 1; end if;

  select lower(coalesce(plan, 'free')) into plan_slug from public.users where id = target_owner;
  if exists(select from public.businesses where id=target_business and user_id=target_owner and is_demo)
    then plan_slug := 'pro'; end if;
  monthly_limit := case plan_slug when 'essentials' then 5 when 'pro' then 15 when 'ultra' then 15 else 2 end;
  select count(*) into used from public.audition_creation_usage
    where user_id = target_owner and month_start = current_month;
  if used >= monthly_limit then raise exception 'audition_creation_limit_reached'; end if;
  insert into public.audition_creation_usage (user_id, business_id, design_candidate_id, month_start)
    values (target_owner, target_business, candidate_id, current_month);
  return used + 1;
end $$;
notify pgrst,'reload schema';
commit;
