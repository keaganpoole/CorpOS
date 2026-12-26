-- Fail closed before altering any rows or provider assets.
-- The body hash prevents replacing an independently upgraded reset function.
begin;
do $guard$
declare current_hash text; cleanup_hash text;
begin
  select encode(pg_catalog.sha256(convert_to(p.prosrc,'UTF8')),'hex') into current_hash
    from pg_catalog.pg_proc p join pg_catalog.pg_namespace n on n.oid=p.pronamespace
    where n.nspname='public' and p.proname='nodemere_demo_control' and p.pronargs=5;
  select encode(pg_catalog.sha256(convert_to(p.prosrc,'UTF8')),'hex') into cleanup_hash
    from pg_catalog.pg_proc p join pg_catalog.pg_namespace n on n.oid=p.pronamespace
    where n.nspname='nodemere_private' and p.proname='demo_cleanup' and p.pronargs=7;
  if cleanup_hash is distinct from 'e52ce78fca6598a2da69251cce92e5d95cbe0602c3e442568e26bbb9f9fcd25c' then
    raise exception 'The demo cleanup function changed; review the asset safety guard';
  end if;
  if current_hash is distinct from 'ef011432b883028c0499c244e7564d65110af8b0b2d4cf7b739ac01c28624e8e' then
    raise exception 'The demo reset function changed; review the safety guard against its current body';
  end if;
end $guard$;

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
  -- A database-only copy is not yet restorable; never clear this generation.
  if action in ('reset','approve') and exists (select 1 from nodemere_private.demo_database_safety_copies c
      where c.business_id=b.id and c.generation=b.demo_generation) then
    return 'safety_copy_unrestorable';
  end if;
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

create or replace function nodemere_private.demo_cleanup(actor uuid, operation text, target uuid, epoch bigint,
  worker uuid, problem text, expected_version int) returns jsonb
language plpgsql security definer set search_path='' as $$
declare
  b public.businesses;
  queue nodemere_private.demo_reset_cleanup;
  snap nodemere_private.demo_snapshots;
  plan jsonb;
  cid bigint;
  hid bigint;
begin
  perform from public.demo_locker where singleton and owner_id=actor for update;
  if not found then return null; end if;
  select * into b from public.businesses where is_demo for update;
  if not found then return null; end if;
  if operation='claim_reset' then
    select * into queue from nodemere_private.demo_reset_cleanup where business_id=b.id and completed_at is null
      and (epoch is null or generation=epoch) and (lease_until is null or lease_until<=now()) order by generation limit 1 for update;
    if not found then return null; end if;
    update nodemere_private.demo_reset_cleanup set lease=gen_random_uuid(),lease_until=now()+interval '20 minutes',error=null
      where business_id=b.id and generation=queue.generation returning * into queue;
    return to_jsonb(queue) || jsonb_build_object('files',(select coalesce(jsonb_agg(f),'[]') from jsonb_array_elements(queue.files) f
      where not exists(select from public.people_docs d where to_jsonb(d)->>'storage_path'=f->>'path')
        and not exists(select from public.call_logs c where to_jsonb(c)->>'audio_storage_path'=f->>'path')),
      'conversations',(select coalesce(jsonb_agg(c),'[]') from jsonb_array_elements_text(queue.conversations) c
        where not exists(select from public.call_logs l where to_jsonb(l)->>'conversation_id'=c)
          and not exists(select from public.intercom i where to_jsonb(i)->>'elevenlabs_conversation_id'=c)));
  elsif operation='finish_reset' then
    update nodemere_private.demo_reset_cleanup set completed_at=case when problem is null then now() end,
      error=left(problem,160),lease=null,lease_until=null
      where business_id=b.id and generation=epoch and lease=worker and lease_until>now();
    if not found then return null; end if;
    return jsonb_build_object('ok',true);
  end if;
  select * into snap from nodemere_private.demo_snapshots where id=target and business_id=b.id for update;
  if not found or (operation<>'delete_preview' and exists(select from nodemere_private.demo_snapshot_active where snapshot_id=target))
    or exists(select from nodemere_private.demo_reset_cleanup where business_id=b.id and generation=any(snap.generations) and completed_at is null)
    then return null; end if;
  -- Existing saved database copies do not enumerate provider assets in cleartext.
  -- Until exact asset retention is available, block deletion for this workspace.
  if operation in ('claim_delete','check_delete','finish_delete') and exists (
    select 1 from nodemere_private.demo_database_safety_copies c where c.business_id=b.id
  ) then return jsonb_build_object('error','safety_copy_unrestorable'); end if;
  if operation in ('delete_preview','claim_delete') and expected_version is distinct from snap.version then return null; end if;
  if operation='delete_preview' then
    return nodemere_private.demo_deletion_plan(snap)||jsonb_build_object('active',
      exists(select from nodemere_private.demo_snapshot_active where snapshot_id=target));
  elsif operation='claim_delete' then
    if exists(select from nodemere_private.demo_snapshots where business_id=b.id and delete_until>now()) then return null; end if;
    update nodemere_private.demo_snapshots set deletion_state='deleting',delete_lease=gen_random_uuid(),
      delete_until=now()+interval '20 minutes',error=null where id=target returning * into snap;
    return nodemere_private.demo_deletion_plan(snap)||jsonb_build_object('lease',snap.delete_lease);
  elsif operation in ('check_delete','finish_delete') then
    if snap.delete_lease is distinct from worker or worker is null or snap.delete_until<=now() then return null; end if;
    plan := nodemere_private.demo_deletion_plan(snap);
    if operation='check_delete' then return plan; end if;
    if problem is not null then
      update nodemere_private.demo_snapshots set deletion_state='failed',error=left(problem,160),delete_lease=null,delete_until=null where id=target;
      return jsonb_build_object('ok',false);
    end if;
    if not (plan->>'keep_record')::boolean then
      cid := (snap.assets->>'created_id')::bigint;
      select hired_receptionist_id into hid from public.created_receptionists
        where id=cid and business_id=b.id and status='archived' for update;
      delete from public.created_receptionists where id=cid and business_id=b.id and status in ('archived','draft');
      delete from public.hired_receptionists where id=hid and business_id=b.id and is_active=false;
    end if;
    delete from nodemere_private.demo_snapshots where id=target;
    return jsonb_build_object('ok',true);
  end if;
  return null;
end $$;
commit;
