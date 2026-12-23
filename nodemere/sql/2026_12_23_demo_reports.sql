-- Phase 7. Report identity is stable per saved prospect; approval binds its exact saved version.
begin;
alter table nodemere_private.demo_snapshots add column approved_at timestamptz,
  add column approved_by uuid, add column approved_version int,
  add column review_attestation jsonb;
update nodemere_private.demo_snapshots set report_id=gen_random_uuid() where payload is not null and report_id is null;
create unique index demo_report_id_unique on nodemere_private.demo_snapshots(report_id) where report_id is not null;
create function nodemere_private.demo_report_version() returns trigger
language plpgsql set search_path='' as $$
begin
  if new.payload is not null and new.report_id is null then new.report_id:=gen_random_uuid(); end if;
  if tg_op='INSERT' or (new.version is distinct from old.version or new.payload is distinct from old.payload) then
    new.approval_state:='draft';
    new.approved_at:=null; new.approved_by:=null; new.approved_version:=null; new.review_attestation:=null;
  end if;
  return new;
end $$;
create trigger demo_report_version before insert or update on nodemere_private.demo_snapshots
  for each row execute function nodemere_private.demo_report_version();
revoke all on function nodemere_private.demo_report_version() from public,anon,authenticated,service_role;

-- Check the saved configuration, original native receptionist and exclusive default.
create function nodemere_private.demo_report_current(b public.businesses,s nodemere_private.demo_snapshots) returns boolean
language sql security invoker set search_path='' as $$
  select coalesce(b.demo_state='active' and s.deletion_state='available'
    and exists(select from nodemere_private.demo_snapshot_active a where a.business_id=b.id and a.generation=b.demo_generation
      and a.snapshot_id=s.id and a.error is null and a.fingerprint=md5(nodemere_private.demo_config(b)::text))
    and not exists(select from public.demo_resets r where r.business_id=b.id and r.outcome='pending')
    and not exists(select from nodemere_private.demo_reset_cleanup q where q.business_id=b.id and q.completed_at is null)
    and exists(select from public.created_receptionists c join public.hired_receptionists h on h.id=c.hired_receptionist_id
      where c.id::text=s.assets->>'created_id' and c.business_id=b.id and c.user_id=b.user_id and c.status='converted'
      and c.voice_id=s.assets->>'custom_voice' and c.selected_portrait_url=s.assets->>'portrait'
      and c.voice_preview_url=s.assets->>'preview'
      and h.business_id=b.id and h.elevenlabs_voice_id=c.voice_id and h.direction='all' and h.is_active
      and lower(h.status) not in ('offline','disabled','inactive','archived'))
    and exists(select from public.hired_receptionists h where h.business_id=b.id and h.catalog_id::text=s.assets->>'catalog_key'
      and h.elevenlabs_voice_id=s.assets->>'catalog_voice' and h.is_active and h.direction='none')
    and (select count(*) from public.hired_receptionists h where h.business_id=b.id and h.is_active)=2,false)
$$;
revoke all on function nodemere_private.demo_report_current(public.businesses,nodemere_private.demo_snapshots) from public,anon,authenticated,service_role;

create function nodemere_private.demo_report_step(actor uuid,operation text,target uuid,expected_version int,attestation jsonb)
returns jsonb language plpgsql security definer set search_path='' as $$
declare
  locker public.demo_locker;
  b public.businesses;
  s nodemere_private.demo_snapshots;
  role text;
  reviewer boolean;
  current_ready boolean;
  active_id uuid;
begin
  select * into locker from public.demo_locker where singleton for update;
  if not found or actor is null then return null; end if;
  select * into b from public.businesses where is_demo for update;
  if not found then return null; end if;
  role:=case when actor=locker.owner_id then 'owner' when actor=any(locker.viewers) then 'viewer'
    when exists(select from public.business_memberships m join public.users u on u.id=m.user_id
      where m.business_id=b.id and m.user_id=actor and m.status='active'
      and m.role in ('OWNER','MANAGER','STAFF') and coalesce(u.account_status,'') not in ('disabled','closed','pending_deletion')) then 'rep' end;
  reviewer:=role='owner' or (role='rep' and exists(select from public.business_memberships m
    where m.business_id=b.id and m.user_id=actor and m.status='active' and m.role in ('OWNER','MANAGER')));
  if role is null or (operation='approve' and not reviewer) then return null; end if;
  select snapshot_id into active_id from nodemere_private.demo_snapshot_active where business_id=b.id and generation=b.demo_generation;
  select * into s from nodemere_private.demo_snapshots where business_id=b.id
    and ((target is null and id=active_id) or report_id=target) and payload is not null and deletion_state='available' for update;
  if not found or (role='rep' and s.id is distinct from active_id)
    or (expected_version is not null and s.version<>expected_version) then return null; end if;
  current_ready:=nodemere_private.demo_report_current(b,s);
  if operation='approve' then
    if not current_ready or expected_version is distinct from s.version or
      attestation->'reviewed_information' is distinct from 'true'::jsonb
      or attestation->'evaluated_receptionists' is distinct from 'true'::jsonb
      or attestation->'tested_demo' is distinct from 'true'::jsonb then return null; end if;
    if s.approval_state<>'approved' or s.approved_version is distinct from s.version then
      update nodemere_private.demo_snapshots set approval_state='approved',approved_at=now(),approved_by=actor,
        approved_version=version,review_attestation=attestation where id=s.id returning * into s;
    end if;
  elsif operation<>'read' then return null; end if;
  return jsonb_build_object('report_id',s.report_id,'snapshot_id',s.id,'business_id',b.id,'version',s.version,
    'saved_at',s.saved_at,'approval_state',s.approval_state,'approved_at',s.approved_at,'approved_version',s.approved_version,
    'role',role,'current',s.id=active_id,'current_ready',current_ready,'can_approve',reviewer and current_ready,
    'payload',s.payload);
end $$;
revoke all on function nodemere_private.demo_report_step(uuid,text,uuid,int,jsonb) from public,anon,authenticated;
grant execute on function nodemere_private.demo_report_step(uuid,text,uuid,int,jsonb) to service_role;
create function public.nodemere_demo_report(actor uuid,operation text,target uuid default null,
  expected_version int default null,attestation jsonb default null) returns jsonb language sql security invoker set search_path='' as $$
  select nodemere_private.demo_report_step(actor,operation,target,expected_version,attestation)
$$;
revoke all on function public.nodemere_demo_report(uuid,text,uuid,int,jsonb) from public,anon,authenticated;
grant execute on function public.nodemere_demo_report(uuid,text,uuid,int,jsonb) to service_role;

-- The existing Locker action must enforce approval even if a client invokes it directly.
create function nodemere_private.demo_presented_guard() returns trigger
language plpgsql security invoker set search_path='' as $$
declare b public.businesses;
begin
  if new.presented_at is distinct from old.presented_at then
    select * into b from public.businesses where id=new.business_id and is_demo;
    if not found or new.approval_state<>'approved' or new.approved_version is distinct from new.version
       or not nodemere_private.demo_report_current(b,new) then
      raise exception 'demo_approval_required' using errcode='23514';
    end if;
  end if;
  return new;
end $$;
revoke all on function nodemere_private.demo_presented_guard() from public,anon,authenticated,service_role;
create trigger demo_presented_guard before update of presented_at on nodemere_private.demo_snapshots
  for each row execute function nodemere_private.demo_presented_guard();
create or replace function nodemere_private.demo_asset_manifest(b public.businesses, prep uuid) returns jsonb
language sql security invoker set search_path='' as $$
  select coalesce((select jsonb_build_object('created_id',c.id,'custom_voice',c.voice_id,'portrait',c.selected_portrait_url,
    'preview',c.voice_preview_url,'candidate_id',c.design_candidate_id,'catalog_voice',r.result->'catalog'->>'voice_id',
    'catalog_key',h.catalog_id,'catalog_preview',h.voice,'logo',b.avatar,'owner_id',b.user_id)
    from nodemere_private.demo_receptionists r
    join public.created_receptionists c on c.id=(r.result->'custom'->>'created_id')::bigint and c.business_id=b.id
    join public.hired_receptionists h on h.id=(r.result->'catalog'->>'id')::bigint and h.business_id=b.id
    where r.preparation_id=prep and r.stage='done'),
    (select jsonb_build_object('created_id',c.id,'custom_voice',c.voice_id,'portrait',c.selected_portrait_url,
      'preview',c.voice_preview_url,'candidate_id',c.design_candidate_id,'logo',b.avatar,'owner_id',b.user_id)
      from public.created_receptionists c where c.business_id=b.id and c.demo_generation=b.demo_generation
      order by c.id desc limit 1), jsonb_build_object('owner_id',b.user_id,'logo',b.avatar))
$$;
notify pgrst,'reload schema';
commit;
