-- Requires the owner-controlled Phase 1 migration. No demo is designated here.
begin;
create table nodemere_private.demo_preparations (
  business_id bigint not null references public.businesses(id) on delete cascade,
  generation bigint not null check (generation > 0),
  actor uuid not null,
  id uuid not null unique default gen_random_uuid(),
  revision uuid not null default gen_random_uuid(),
  stage text not null default 'ready' check (stage in
    ('ready','researching','identity','review','preview','failed','prepared')),
  payload jsonb check (payload ? '_nodemere_envelope'),
  profile_updated timestamptz,
  changed_at timestamptz not null default now(),
  primary key (business_id, actor)
);
alter table nodemere_private.demo_preparations enable row level security;
revoke all on nodemere_private.demo_preparations from public,anon,authenticated,service_role;

-- The working draft is generation-local. It is never a saved prospect snapshot.
create function nodemere_private.discard_demo_preparation() returns trigger
language plpgsql security definer set search_path='' as $$
begin
  delete from nodemere_private.demo_preparations where business_id=old.id;
  return new;
end $$;
revoke all on function nodemere_private.discard_demo_preparation() from public,anon,authenticated,service_role;
create trigger discard_demo_preparation after update of demo_generation,is_demo on public.businesses
  for each row when ((old.demo_generation,old.is_demo) is distinct from (new.demo_generation,new.is_demo))
  execute function nodemere_private.discard_demo_preparation();

create function nodemere_private.demo_occupied(workspace bigint) returns boolean
language sql security invoker set search_path='' as $$
  select exists(select from public.staff where business_id=workspace)
      or exists(select from public.services where business_id=workspace)
      or exists(select from public.people where business_id=workspace)
      or exists(select from public.people_schema where business_id=workspace)
      or exists(select from public.appointments where business_id=workspace)
      or exists(select from public.call_logs where business_id=workspace)
      or exists(select from public.intercom where business_id=workspace)
      or exists(select from public.drop_ins where business_id=workspace)
$$;
revoke all on function nodemere_private.demo_occupied(bigint) from public,anon,authenticated,service_role;

-- Explicit columns only. All ownership, generation and numeric People IDs come from Postgres.
create function nodemere_private.load_salon(b public.businesses, plan jsonb) returns void
language plpgsql security invoker set search_path='' as $$
declare
  profile public.businesses;
  item record;
  ids jsonb := '{}';
  inserted bigint;
  expected int;
begin
  if plan->>'template' is distinct from 'salon-v2'
     or (plan->>'business_id')::bigint is distinct from b.id
     or (plan->>'generation')::bigint is distinct from b.demo_generation
     or (plan->'profile'->>'encryption_record_id')::uuid is distinct from b.encryption_record_id
     or b.encryption_record_id is null then
    raise exception 'Demo is no longer empty or plan is stale';
  end if;
  select * into profile from jsonb_populate_record(null::public.businesses,plan->'profile');
  insert into public.services(id,business_id,user_id,name,description,category,unit,price_type,price_min,price_max,is_active,sort_order)
    select id,b.id,b.user_id,name,description,category,unit,price_type,price_min,price_max,true,sort_order
    from jsonb_populate_recordset(null::public.services,plan->'services');
  if not found then raise exception 'No salon services'; end if;
  insert into public.staff(id,business_id,full_name,first_name,last_name,role,staff_type,knowledge,working_hours,escalation_hours,is_active)
    select id,b.id,full_name,first_name,last_name,role,'team_member',knowledge,working_hours,escalation_hours,true
    from jsonb_populate_recordset(null::public.staff,plan->'staff');
  if not found then raise exception 'No salon team'; end if;
  insert into public.people_schema(business_id,field_key,field_type,label,position,is_active,config)
    select b.id,field_key,field_type,label,position,true,config
    from jsonb_populate_recordset(null::public.people_schema,plan->'people_schema');
  insert into public.drop_ins(id,business_id,name,purpose,prompt,available_on_status,sort_order,is_active)
    select id,b.id,name,purpose,prompt,available_on_status,sort_order,true
    from jsonb_populate_recordset(null::public.drop_ins,plan->'drop_ins');
  for item in select * from jsonb_each(plan->'people') loop
    insert into public.people(business_id,user_id,encryption_record_id,first_name,last_name,phone,email,notes,
      custom_fields,created_at,street_address,city,state,zip_code,preferred_contact_method,preferred_language,
      best_time_to_contact,status,source,lead_source_detail,last_call_status,last_intent,last_outcome,
      last_sms_status,last_email_status,assigned_staff,call_route,payment_status,invoice_id,special_instructions,
      stripe_customer_id,stripe_payment_method_id)
    select b.id,b.user_id,encryption_record_id,first_name,last_name,phone,email,notes,
      custom_fields,created_at,street_address,city,state,zip_code,preferred_contact_method,preferred_language,
      best_time_to_contact,status,source,lead_source_detail,last_call_status,last_intent,last_outcome,
      last_sms_status,last_email_status,assigned_staff,call_route,payment_status,invoice_id,special_instructions,
      stripe_customer_id,stripe_payment_method_id
    from jsonb_populate_record(null::public.people,item.value) returning id into strict inserted;
    ids := ids || jsonb_build_object(item.key,inserted);
  end loop;
  insert into public.appointments(id,business_id,person_id,service_id,staff_id,date,time,duration,status,notes,created_at,updated_at)
    select a.id,b.id,(ids->>(x->>'person_ref'))::bigint,a.service_id,a.staff_id,a.date,a.time,a.duration,a.status,
           a.notes,a.created_at,a.updated_at
    from jsonb_array_elements(plan->'appointments') x
    cross join lateral jsonb_populate_record(null::public.appointments,x) a
    join public.services s on s.id=a.service_id and s.business_id=b.id
    join public.staff t on t.id=a.staff_id and t.business_id=b.id
    where ids ? (x->>'person_ref');
  get diagnostics expected = row_count;
  if expected=0 or expected <> jsonb_array_length(plan->'appointments') then raise exception 'Invalid appointment links'; end if;
  insert into public.call_logs(id,business_id,user_id,demo_generation,person_id,appointment_id,source,status,
    caller_name,caller_phone,direction,started_at,ended_at,created_at,duration_seconds,summary,outcome,
    transcript_jsonb,has_audio,has_user_audio,has_response_audio)
    select c.id,b.id,b.user_id,b.demo_generation,(ids->>(x->>'person_ref'))::bigint,c.appointment_id,'demo','completed',
      c.caller_name,c.caller_phone,c.direction,c.started_at,c.ended_at,c.created_at,c.duration_seconds,c.summary,c.outcome,
      c.transcript_jsonb,false,false,false
    from jsonb_array_elements(plan->'call_logs') x
    cross join lateral jsonb_populate_record(null::public.call_logs,x) c
    where ids ? (x->>'person_ref') and (c.appointment_id is null or exists (
      select from public.appointments a where a.id=c.appointment_id and a.business_id=b.id
       and a.person_id=(ids->>(x->>'person_ref'))::bigint));
  get diagnostics expected = row_count;
  if expected=0 or expected <> jsonb_array_length(plan->'call_logs') then raise exception 'Invalid call links'; end if;
  update public.businesses set name=profile.name,industry=profile.industry,phone=profile.phone,email=profile.email,
    address=profile.address,city=profile.city,state=profile.state,zip=profile.zip,website=profile.website,
    about_us=profile.about_us,policies=profile.policies,faq=profile.faq,business_hours=profile.business_hours,
    business_timezone=profile.business_timezone,people_field_config=plan->'people_field_config',
    updated_at=now(),demo_state='active' where id=b.id;
end $$;
revoke all on function nodemere_private.load_salon(public.businesses,jsonb) from public,anon,authenticated,service_role;

-- Phase 1's trigger permits only the table owner to advance demo_state.
-- Keep this privileged implementation private. Match its locker -> business lock order.
create function nodemere_private.prepare_demo(actor_id uuid, workspace bigint, epoch bigint,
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
  if not found or owner_id is null or owner_id in (actor_id,b.user_id)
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
revoke all on function nodemere_private.prepare_demo(uuid,bigint,bigint,text,uuid,jsonb,jsonb) from public,anon,authenticated;
grant usage on schema nodemere_private to service_role;
grant execute on function nodemere_private.prepare_demo(uuid,bigint,bigint,text,uuid,jsonb,jsonb) to service_role;
create function public.nodemere_prepare_demo(actor_id uuid, workspace bigint, epoch bigint,
  op text, token uuid default null, sealed jsonb default null, plan jsonb default null)
returns jsonb language sql security invoker set search_path='' as $$
  select nodemere_private.prepare_demo(actor_id,workspace,epoch,op,token,sealed,plan)
$$;
revoke all on function public.nodemere_prepare_demo(uuid,bigint,bigint,text,uuid,jsonb,jsonb) from public,anon,authenticated;
grant execute on function public.nodemere_prepare_demo(uuid,bigint,bigint,text,uuid,jsonb,jsonb) to service_role;
notify pgrst,'reload schema';
commit;
