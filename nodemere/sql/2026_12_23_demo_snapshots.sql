-- Phase 6. Snapshot contents and separately stored credentials are service-only.
begin;
alter table public.created_receptionists add column if not exists demo_generation bigint;
create table nodemere_private.demo_snapshots (
  id uuid primary key,
  business_id bigint not null references public.businesses(id),
  name text not null,
  logo text,
  logos text[] not null default '{}',
  created_at timestamptz not null default now(),
  saved_at timestamptz,
  presented_at timestamptz,
  version int not null default 0,
  approval_state text not null default 'draft' check (approval_state in ('draft','approved')),
  report_id uuid,
  payload jsonb check (payload ? '_nodemere_envelope'),
  credential jsonb check (credential ? '_nodemere_envelope'),
  code_hash text,
  assets jsonb not null default '{}',
  assets_checked_at timestamptz,
  assets_status text,
  generations bigint[] not null default '{}',
  deletion_state text not null default 'available' check (deletion_state in ('available','deleting','failed')),
  delete_lease uuid,
  delete_until timestamptz,
  error text
);
create index demo_snapshot_workspace on nodemere_private.demo_snapshots(business_id,saved_at desc);
create table nodemere_private.demo_snapshot_active (
  business_id bigint primary key references public.businesses(id),
  generation bigint not null,
  snapshot_id uuid references nodemere_private.demo_snapshots(id),
  fingerprint text,
  error text
);
create table nodemere_private.demo_reset_cleanup (
  business_id bigint not null references public.businesses(id),
  generation bigint not null,
  files jsonb not null default '[]',
  conversations jsonb not null default '[]',
  completed_at timestamptz,
  lease uuid,
  lease_until timestamptz,
  error text,
  primary key(business_id,generation)
);
create function nodemere_private.demo_cleanup_pending(workspace bigint) returns boolean
language sql security definer set search_path='' as $$
  select exists(select from nodemere_private.demo_reset_cleanup q join public.businesses b on b.id=q.business_id
    where b.id=workspace and b.is_demo and q.completed_at is null)
$$;
revoke all on function nodemere_private.demo_cleanup_pending(bigint) from public,anon,authenticated;
grant execute on function nodemere_private.demo_cleanup_pending(bigint) to service_role;
create function public.nodemere_demo_cleanup_pending(workspace bigint) returns boolean
language sql security invoker set search_path='' as $$ select nodemere_private.demo_cleanup_pending(workspace) $$;
revoke all on function public.nodemere_demo_cleanup_pending(bigint) from public,anon,authenticated;
grant execute on function public.nodemere_demo_cleanup_pending(bigint) to service_role;
alter table nodemere_private.demo_snapshots enable row level security;
alter table nodemere_private.demo_snapshot_active enable row level security;
alter table nodemere_private.demo_reset_cleanup enable row level security;
revoke all on nodemere_private.demo_snapshots,nodemere_private.demo_snapshot_active,nodemere_private.demo_reset_cleanup
  from public,anon,authenticated,service_role;

-- Only allowlisted business setup is captured. Volatile activity, routing, tokens
-- and billing columns are excluded from both the payload and change detection.
create function nodemere_private.demo_fields(row_data jsonb, keys text[]) returns jsonb
language sql immutable set search_path='' as $$
  select coalesce(jsonb_object_agg(key,value),'{}') from jsonb_each(row_data) where key=any(keys)
$$;
create function nodemere_private.demo_config(b public.businesses) returns jsonb
language sql security invoker set search_path='' as $$
  select jsonb_build_object(
    'profile',nodemere_private.demo_fields(to_jsonb(b),array['id','encryption_record_id','name','avatar','phone','email',
      'address','city','state','zip','website','about_us','policies','faq','industry','business_hours','business_timezone',
      'people_field_config','appointments_field_config']),
    'services',(select coalesce(jsonb_agg(nodemere_private.demo_fields(to_jsonb(s),array[
      'id','business_id','name','category','description','unit','price_type','price_min','price_max','is_active','sort_order']) order by s.id),'[]')
      from public.services s where s.business_id=b.id),
    'staff',(select coalesce(jsonb_agg(nodemere_private.demo_fields(to_jsonb(s),array[
      'id','business_id','full_name','first_name','last_name','role','staff_type','is_active','working_hours','knowledge',
      'email','phone','avatar','escalations','escalation_hours']) order by s.id),'[]')
      from public.staff s where s.business_id=b.id),
    'drop_ins',(select coalesce(jsonb_agg(nodemere_private.demo_fields(to_jsonb(d),array[
      'id','business_id','name','purpose','prompt','available_on_status','sort_order','is_active']) order by d.id),'[]')
      from public.drop_ins d where d.business_id=b.id and (to_jsonb(d)->>'deleted_at') is null),
    'people_schema',(select coalesce(jsonb_agg(nodemere_private.demo_fields(to_jsonb(s),array[
      'field_key','label','field_type','position','is_active','config']) order by to_jsonb(s)->>'field_key'),'[]')
      from public.people_schema s where s.business_id=b.id),
    'appointments_schema',(select coalesce(jsonb_agg(nodemere_private.demo_fields(to_jsonb(s),array[
      'field_key','label','field_type','position','is_active','config']) order by to_jsonb(s)->>'field_key'),'[]')
      from public.appointments_schema s where s.business_id=b.id),
    'settings',(select nodemere_private.demo_fields(to_jsonb(s),array['default_appointment_duration',
      'appointment_buffer_minutes','auto_confirm_appointments','allow_cancellations','cancellation_window_hours',
      'intro_message_prompt','autonomy_index']) || jsonb_build_object('brand_color',to_jsonb(s)->'preferences'->'general'->'brand_color')
      from public.account_settings s where s.business_id=b.id limit 1)
  )
$$;
revoke all on function nodemere_private.demo_fields(jsonb,text[]),nodemere_private.demo_config(public.businesses)
 from public,anon,authenticated,service_role;

create function nodemere_private.demo_asset_manifest(b public.businesses, prep uuid) returns jsonb
language sql security invoker set search_path='' as $$
  select coalesce((select jsonb_build_object('created_id',c.id,'custom_voice',c.voice_id,'portrait',c.selected_portrait_url,
    'preview',c.voice_preview_url,'candidate_id',c.design_candidate_id,'catalog_voice',r.result->'catalog'->>'voice_id',
    'catalog_key',h.catalog_id,'logo',b.avatar,'owner_id',b.user_id)
    from nodemere_private.demo_receptionists r
    join public.created_receptionists c on c.id=(r.result->'custom'->>'created_id')::bigint and c.business_id=b.id
    join public.hired_receptionists h on h.id=(r.result->'catalog'->>'id')::bigint and h.business_id=b.id
    where r.preparation_id=prep and r.stage='done'),
    (select jsonb_build_object('created_id',c.id,'custom_voice',c.voice_id,'portrait',c.selected_portrait_url,
      'preview',c.voice_preview_url,'candidate_id',c.design_candidate_id,'logo',b.avatar,'owner_id',b.user_id)
      from public.created_receptionists c where c.business_id=b.id and c.demo_generation=b.demo_generation
      order by c.id desc limit 1), jsonb_build_object('owner_id',b.user_id,'logo',b.avatar))
$$;
revoke all on function nodemere_private.demo_asset_manifest(public.businesses,uuid) from public,anon,authenticated,service_role;

-- Collect files and asset identities before the native reset deletes rows. Even
-- discarding an unsaved prepared prospect leaves a manageable cleanup entry.
create function nodemere_private.record_demo_reset(b public.businesses) returns void
language plpgsql security invoker set search_path='' as $$
declare
  saved uuid;
  prep uuid;
  assets jsonb;
  files jsonb;
  conversations jsonb;
begin
  select snapshot_id into saved from nodemere_private.demo_snapshot_active where business_id=b.id and generation=b.demo_generation;
  select id into prep from nodemere_private.demo_preparations where business_id=b.id and generation=b.demo_generation and stage='prepared';
  assets := nodemere_private.demo_asset_manifest(b,prep);
  if (prep is not null or assets->>'created_id' is not null or b.avatar is not null) and saved is null then
    saved := gen_random_uuid();
    insert into nodemere_private.demo_snapshots(id,business_id,name,logo,logos,assets,generations)
      values(saved,b.id,b.name,b.avatar,array_remove(array[b.avatar],null),assets,array[b.demo_generation]);
  elsif saved is not null then
    update nodemere_private.demo_snapshots set generations=array(
      select distinct unnest(generations||b.demo_generation)),logos=array_remove(array(select distinct unnest(logos||b.avatar)),null)
      where id=saved;
  end if;
  select coalesce(jsonb_agg(x),'[]') into files from (
    select jsonb_build_object('bucket',to_jsonb(d)->>'storage_bucket','path',to_jsonb(d)->>'storage_path') x
      from public.people_docs d where d.business_id=b.id and to_jsonb(d)->>'storage_path' is not null
    union
    select jsonb_build_object('bucket','call_recordings','path',to_jsonb(c)->>'audio_storage_path')
      from public.call_logs c where c.business_id=b.id and to_jsonb(c)->>'audio_storage_path' is not null
  ) f;
  select coalesce(jsonb_agg(x),'[]') into conversations from (
    select to_jsonb(c)->>'conversation_id' x from public.call_logs c where c.business_id=b.id
      and c.demo_generation=b.demo_generation and to_jsonb(c)->>'conversation_id' is not null
    union
    select to_jsonb(i)->>'elevenlabs_conversation_id' from public.intercom i where i.business_id=b.id
      and i.demo_generation=b.demo_generation and to_jsonb(i)->>'elevenlabs_conversation_id' is not null
  ) c;
  if prep is not null or assets->>'created_id' is not null or files <> '[]' or conversations <> '[]'
    or b.demo_state in ('active','failed') then
    insert into nodemere_private.demo_reset_cleanup(business_id,generation,files,conversations)
      values(b.id,b.demo_generation,files,conversations) on conflict do nothing;
  end if;
  delete from nodemere_private.demo_snapshot_active where business_id=b.id;
end $$;
revoke all on function nodemere_private.record_demo_reset(public.businesses) from public,anon,authenticated,service_role;

create function nodemere_private.snapshot_step(actor uuid, operation text, epoch bigint,
  target uuid, expected_version int, input jsonb) returns jsonb
language plpgsql security definer set search_path='' as $$
declare
  b public.businesses;
  locker public.demo_locker;
  active nodemere_private.demo_snapshot_active;
  snap nodemere_private.demo_snapshots;
  prep nodemere_private.demo_preparations;
  receivers nodemere_private.demo_receptionists;
  current_config jsonb;
  fingerprint text;
  manifest jsonb;
  answer jsonb;
  role text;
  restored jsonb;
  draft_id uuid;
  code text;
  new_id uuid;
begin
  select * into locker from public.demo_locker where singleton for update;
  if not found or actor is null then return null; end if;
  role := case when actor=locker.owner_id then 'owner' when actor=any(locker.viewers) then 'viewer' end;
  if role is null or (role<>'owner' and operation<>'list') then return null; end if;
  select * into b from public.businesses where is_demo for update;
  if not found then return jsonb_build_object('role',role,'active',null,'items','[]'::jsonb); end if;
  if operation<>'list' and b.demo_generation is distinct from epoch then return null; end if;
  select * into active from nodemere_private.demo_snapshot_active where business_id=b.id and generation=b.demo_generation;
  select * into prep from nodemere_private.demo_preparations where business_id=b.id and generation=b.demo_generation and stage='prepared';
  select * into receivers from nodemere_private.demo_receptionists where preparation_id=prep.id and stage='done';
  if operation in ('list','capture','save','save_reset') and b.demo_state in ('active','failed') then
    current_config := nodemere_private.demo_config(b);
    fingerprint := md5(current_config::text);
  end if;
  if target is not null then
    select * into snap from nodemere_private.demo_snapshots where demo_snapshots.id=target and business_id=b.id for update;
    if not found or (expected_version is not null and snap.version<>expected_version) then return null; end if;
  end if;
  if operation='list' then
    return jsonb_build_object('role',role,'generation',b.demo_generation,'state',b.demo_state,'active',
      jsonb_build_object('id',active.snapshot_id,'can_save',b.demo_state in ('active','failed') and receivers.stage='done',
        'state',case when active.error is not null then 'Save Failed' when active.snapshot_id is null then 'Not Saved'
                    when fingerprint is distinct from active.fingerprint then 'Unsaved Changes' else 'Saved' end,'error',active.error),
      'cleanup',(select coalesce(jsonb_agg(jsonb_build_object('generation',generation,'error',error,
        'busy',coalesce(lease_until>now(),false)) order by generation),'[]') from nodemere_private.demo_reset_cleanup where business_id=b.id and completed_at is null),
      'items',(select coalesce(jsonb_agg(jsonb_build_object('id',s.id,'name',s.name,'logo',s.logo,'version',s.version,
        'created_at',s.created_at,'saved_at',s.saved_at,'presented_at',s.presented_at,'approval_state',s.approval_state,
        'report_id',s.report_id,'deletion_state',s.deletion_state,'error',s.error,'busy',coalesce(s.delete_until>now(),false),
        'assets_checked_at',s.assets_checked_at,
        'assets',case when nullif(s.assets->>'custom_voice','') is null then 'Missing'
        when exists(select from public.created_receptionists c where c.id=(s.assets->>'created_id')::bigint
          and c.business_id=b.id and c.voice_id=s.assets->>'custom_voice' and c.selected_portrait_url=s.assets->>'portrait'
          and c.voice_preview_url=s.assets->>'preview') then coalesce(s.assets_status,'References present') else 'Missing' end) order by s.saved_at desc nulls last,s.created_at desc),'[]')
        from nodemere_private.demo_snapshots s where s.business_id=b.id));
  elsif operation='capture' then
    if b.demo_state not in ('active','failed') or prep.id is null or receivers.stage is distinct from 'done' then return null; end if;
    return jsonb_build_object('snapshot_id',active.snapshot_id,'version',coalesce((select version from nodemere_private.demo_snapshots where demo_snapshots.id=active.snapshot_id),0),
       'config',current_config,'fingerprint',fingerprint,'draft',to_jsonb(prep),'receivers',to_jsonb(receivers),
       'assets',nodemere_private.demo_asset_manifest(b,prep.id),'owner_id',b.user_id,'business_id',b.id,'generation',b.demo_generation);
  elsif operation='save' then
    if b.demo_state not in ('active','failed') or prep.id is null or receivers.stage is distinct from 'done'
      or input->>'fingerprint' is distinct from fingerprint or (input->>'prep')::uuid is distinct from prep.id
      or (active.snapshot_id is not null and (active.snapshot_id is distinct from target or snap.version is distinct from expected_version))
      or (active.snapshot_id is null and target is not null) then return null; end if;
    manifest := nodemere_private.demo_asset_manifest(b,prep.id);
    if nullif(manifest->>'custom_voice','') is null then return null; end if;
    if target is null then
      new_id := (input->>'id')::uuid;
      insert into nodemere_private.demo_snapshots(id,business_id,name,logo,logos,saved_at,version,payload,credential,code_hash,assets,generations)
        values(new_id,b.id,b.name,b.avatar,array_remove(array[b.avatar],null),now(),1,input->'payload',input->'credential',input->>'code_hash',manifest,array[b.demo_generation]);
    else
      new_id := target;
      if snap.deletion_state<>'available' then return null; end if;
      update nodemere_private.demo_snapshots set name=b.name,logo=b.avatar,saved_at=now(),version=version+1,
        payload=input->'payload',assets=manifest,assets_checked_at=null,assets_status=null,approval_state='draft',
        logos=array_remove(array(select distinct unnest(logos||b.avatar)),null),
        generations=array(select distinct unnest(generations||b.demo_generation))
        where demo_snapshots.id=target;
    end if;
    insert into nodemere_private.demo_snapshot_active(business_id,generation,snapshot_id,fingerprint)
      values(b.id,b.demo_generation,new_id,fingerprint)
      on conflict(business_id) do update set generation=excluded.generation,snapshot_id=excluded.snapshot_id,
        fingerprint=excluded.fingerprint,error=null;
    return jsonb_build_object('id',new_id,'saved',true);
  elsif operation='save_failed' then
    if b.demo_state not in ('active','failed') then return null; end if;
    insert into nodemere_private.demo_snapshot_active(business_id,generation,error)
      values(b.id,b.demo_generation,'Save could not be verified. Retry before resetting.')
      on conflict(business_id) do update set error=excluded.error;
    return jsonb_build_object('ok',true);
  elsif operation='save_reset' then
    if active.snapshot_id is distinct from target or target is null or active.fingerprint is distinct from fingerprint
       or active.error is not null then return null; end if;
    code := public.nodemere_demo_control(actor,input->>'action',epoch,(input->>'ticket')::uuid,null);
    return jsonb_build_object('outcome',code);
  elsif operation='active_delete_reset' then
    if target is null or active.snapshot_id is distinct from target or expected_version is distinct from snap.version
       or snap.deletion_state<>'available' then return null; end if;
    code := public.nodemere_demo_control(actor,input->>'action',epoch,(input->>'ticket')::uuid,null);
    if code='completed' then
      update nodemere_private.demo_snapshots set deletion_state='deleting',error=null where demo_snapshots.id=target;
    end if;
    return jsonb_build_object('outcome',code);
  elsif operation='reveal' then
    if target is null or snap.credential is null or snap.deletion_state<>'available' then return null; end if;
    return jsonb_build_object('credential',snap.credential,'business_id',b.id);
  elsif operation='presented' then
    if target is null or active.snapshot_id is distinct from target or b.demo_state<>'active' or snap.payload is null then return null; end if;
    update nodemere_private.demo_snapshots set presented_at=now() where demo_snapshots.id=target;
    return jsonb_build_object('ok',true);
  elsif operation='asset_read' then
    if target is null or snap.payload is null or snap.deletion_state<>'available' then return null; end if;
    return jsonb_build_object('assets',snap.assets,'business_id',b.id,'version',snap.version);
  elsif operation='asset_result' then
    if target is null or snap.deletion_state<>'available' or expected_version is distinct from snap.version
      or input->>'state' not in ('Available','Missing','Unverified') then return null; end if;
    update nodemere_private.demo_snapshots set assets_checked_at=now(),assets_status=input->>'state' where demo_snapshots.id=target;
    return jsonb_build_object('ok',true);
  elsif operation='restore_read' then
    if target is null or snap.payload is null or snap.deletion_state<>'available' or b.demo_state<>'ready'
       or b.name is distinct from 'Demo' or nodemere_private.demo_occupied(b.id)
       or exists(select from nodemere_private.demo_reset_cleanup where business_id=b.id and completed_at is null)
       or exists(select from public.demo_resets where business_id=b.id and outcome='pending') then return null; end if;
    return jsonb_build_object('payload',snap.payload,'assets',snap.assets,'business_id',b.id,'owner_id',b.user_id,
      'binding',b.encryption_record_id,'generation',b.demo_generation,'version',snap.version);
  elsif operation='restore' then
    if target is null or snap.payload is null or snap.deletion_state<>'available' or b.demo_state<>'ready'
       or b.name is distinct from 'Demo'
       or expected_version is distinct from snap.version
       or exists(select from nodemere_private.demo_reset_cleanup where business_id=b.id and completed_at is null)
       or not exists(select from public.demo_resets where business_id=b.id and generation=epoch-1 and outcome='completed')
       or nodemere_private.demo_occupied(b.id) or not public.nodemere_claim_demo(epoch) then return null; end if;
    perform nodemere_private.load_salon(b,input->'plan');
    -- Restore safe profile/schema settings that are outside the initial template.
    update public.businesses set avatar=snap.logo,appointments_field_config=input->'plan'->'appointments_field_config' where businesses.id=b.id;
    update public.services s set is_active=coalesce(p.is_active,true) from
      jsonb_populate_recordset(null::public.services,input->'plan'->'services') p where s.id=p.id and s.business_id=b.id;
    update public.staff s set is_active=coalesce(p.is_active,true),staff_type=p.staff_type,email=p.email,phone=p.phone,
      avatar=p.avatar,escalations=p.escalations from jsonb_populate_recordset(null::public.staff,input->'plan'->'staff') p
      where s.id=p.id and s.business_id=b.id;
    update public.people_schema s set is_active=coalesce(p.is_active,true) from
      jsonb_populate_recordset(null::public.people_schema,input->'plan'->'people_schema') p where s.business_id=b.id and s.field_key=p.field_key;
    insert into public.appointments_schema(business_id,field_key,field_type,label,position,is_active,config)
      select b.id,p.field_key,p.field_type,p.label,p.position,p.is_active,p.config
      from jsonb_populate_recordset(null::public.appointments_schema,input->'plan'->'appointments_schema') p;
    update public.drop_ins d set is_active=coalesce(p.is_active,true) from
      jsonb_populate_recordset(null::public.drop_ins,input->'plan'->'drop_ins') p where d.id=p.id and d.business_id=b.id;
    if jsonb_typeof(input->'plan'->'settings')='object' then
      insert into public.account_settings(id,business_id,user_id,default_appointment_duration,appointment_buffer_minutes,
        auto_confirm_appointments,allow_cancellations,cancellation_window_hours,intro_message_prompt,autonomy_index,preferences)
      select gen_random_uuid(),b.id,b.user_id,default_appointment_duration,appointment_buffer_minutes,
        auto_confirm_appointments,allow_cancellations,cancellation_window_hours,intro_message_prompt,autonomy_index,
        jsonb_build_object('general',jsonb_build_object('brand_color',input->'plan'->'settings'->'brand_color'))
        from jsonb_populate_record(null::public.account_settings,input->'plan'->'settings');
    end if;
    update public.created_receptionists set status='ready' where created_receptionists.id=(snap.assets->>'created_id')::bigint
      and business_id=b.id and user_id=b.user_id and status='archived' and voice_id=snap.assets->>'custom_voice'
      and selected_portrait_url=snap.assets->>'portrait' and voice_preview_url=snap.assets->>'preview';
    if not found then raise exception 'Saved Audition unavailable'; end if;
    restored := nodemere_private.hire_demo_pair(b,input->'selection');
    draft_id := (input->>'draft_id')::uuid;
    delete from nodemere_private.demo_preparations where business_id=b.id;
    insert into nodemere_private.demo_preparations(id,business_id,generation,actor,stage,payload)
      values(draft_id,b.id,epoch,b.user_id,'prepared',input->'draft');
    insert into nodemere_private.demo_receptionists(preparation_id,business_id,generation,stage,payload,result)
      values(draft_id,b.id,epoch,'done',input->'receivers',restored);
    select * into b from public.businesses where businesses.id=b.id;
    insert into nodemere_private.demo_snapshot_active(business_id,generation,snapshot_id,fingerprint)
      values(b.id,epoch,target,md5(nodemere_private.demo_config(b)::text))
      on conflict(business_id) do update set generation=excluded.generation,snapshot_id=excluded.snapshot_id,
        fingerprint=excluded.fingerprint,error=null;
    update nodemere_private.demo_snapshots set generations=array(select distinct unnest(generations||epoch)),
      assets_status='Available',assets_checked_at=now() where demo_snapshots.id=target;
    return jsonb_build_object('restored',true,'receptionists',restored);
  end if;
  return null;
end $$;
revoke all on function nodemere_private.snapshot_step(uuid,text,bigint,uuid,int,jsonb) from public,anon,authenticated;
grant execute on function nodemere_private.snapshot_step(uuid,text,bigint,uuid,int,jsonb) to service_role;
create function public.nodemere_demo_snapshot(actor uuid,operation text,epoch bigint default null,
  target uuid default null,expected_version int default null,input jsonb default null)
returns jsonb language sql security invoker set search_path='' as $$
  select nodemere_private.snapshot_step(actor,operation,epoch,target,expected_version,input)
$$;
revoke all on function public.nodemere_demo_snapshot(uuid,text,bigint,uuid,int,jsonb) from public,anon,authenticated;
grant execute on function public.nodemere_demo_snapshot(uuid,text,bigint,uuid,int,jsonb) to service_role;
-- A retained asset can be referenced by another snapshot, a native catalog
-- record, or a different (including real customer) workspace.
create function nodemere_private.demo_deletion_plan(s nodemere_private.demo_snapshots) returns jsonb
language plpgsql security invoker set search_path='' as $$
declare
  a jsonb := s.assets;
  cid bigint := (a->>'created_id')::bigint;
  hid bigint;
  shared_record boolean;
  shared_voice boolean;
  shared_portrait boolean;
  shared_preview boolean;
  shared_logo boolean;
  uncertain boolean;
begin
  select hired_receptionist_id into hid from public.created_receptionists where id=cid and business_id=s.business_id;
  shared_record := exists(select from nodemere_private.demo_snapshots t where t.id<>s.id and t.assets->>'created_id'=a->>'created_id')
    or exists(select from public.created_receptionists c where c.id=cid and (c.business_id<>s.business_id or c.status not in ('archived','draft')))
    or exists(select from public.hired_receptionists h where h.id=hid and h.business_id<>s.business_id);
  shared_voice := shared_record or exists(select from nodemere_private.demo_snapshots t where t.id<>s.id and t.assets->>'custom_voice'=a->>'custom_voice')
    or exists(select from public.created_receptionists c where c.id is distinct from cid and c.voice_id=a->>'custom_voice')
    or exists(select from public.hired_receptionists h where h.id is distinct from hid and h.elevenlabs_voice_id=a->>'custom_voice')
    or exists(select from public.receptionist_catalog c where c.elevenlabs_voice_id=a->>'custom_voice')
    or exists(select from public.custom_voices v where v.provider_voice_id=a->>'custom_voice');
  shared_portrait := shared_record or exists(select from nodemere_private.demo_snapshots t where t.id<>s.id and t.assets->>'portrait'=a->>'portrait')
    or exists(select from public.created_receptionists c where c.id is distinct from cid and c.selected_portrait_url=a->>'portrait')
    or exists(select from public.hired_receptionists h where h.id is distinct from hid and h.avatar=a->>'portrait')
    or exists(select from public.receptionist_catalog c where c.avatar=a->>'portrait')
    or exists(select from public.businesses b where b.avatar=a->>'portrait');
  shared_preview := shared_record or exists(select from nodemere_private.demo_snapshots t where t.id<>s.id and t.assets->>'preview'=a->>'preview')
    or exists(select from public.created_receptionists c where c.id is distinct from cid and c.voice_preview_url=a->>'preview')
    or exists(select from public.hired_receptionists h where h.id is distinct from hid and h.voice=a->>'preview')
    or exists(select from public.receptionist_catalog c where c.voice=a->>'preview');
  shared_logo := exists(select from nodemere_private.demo_snapshots t where t.id<>s.id and t.logo=s.logo)
    or exists(select from public.businesses b where b.avatar=s.logo)
    or exists(select from public.staff t where to_jsonb(t)->>'avatar'=s.logo);
  uncertain := exists(select from public.created_receptionists c where c.id=cid and c.business_id=s.business_id and c.status='generating');
  return jsonb_build_object('assets',a,'logo',s.logo,'business_id',s.business_id,'generations',s.generations,
    'uncertain',uncertain,
    'logos',(select coalesce(jsonb_agg(jsonb_build_object('url',l,'keep',
      exists(select from nodemere_private.demo_snapshots t where t.id<>s.id and (t.logo=l or l=any(t.logos)))
      or exists(select from public.businesses b where b.avatar=l)
      or exists(select from public.staff t where to_jsonb(t)->>'avatar'=l)
      or exists(select from public.created_receptionists c where c.selected_portrait_url=l)
      or exists(select from public.hired_receptionists h where h.avatar=l)
      or exists(select from public.receptionist_catalog r where r.avatar=l))),'[]')
      from unnest(s.logos) l),
    'keep_record',shared_record,'keep_voice',shared_voice,'keep_portrait',shared_portrait,
    'keep_preview',shared_preview,'keep_logo',shared_logo);
end $$;
revoke all on function nodemere_private.demo_deletion_plan(nodemere_private.demo_snapshots) from public,anon,authenticated,service_role;

create function nodemere_private.demo_cleanup(actor uuid, operation text, target uuid, epoch bigint,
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
revoke all on function nodemere_private.demo_cleanup(uuid,text,uuid,bigint,uuid,text,int) from public,anon,authenticated;
grant execute on function nodemere_private.demo_cleanup(uuid,text,uuid,bigint,uuid,text,int) to service_role;
create function public.nodemere_demo_cleanup(actor uuid,operation text,target uuid default null,epoch bigint default null,
  worker uuid default null,problem text default null,expected_version int default null) returns jsonb language sql security invoker set search_path='' as $$
  select nodemere_private.demo_cleanup(actor,operation,target,epoch,worker,problem,expected_version)
$$;
revoke all on function public.nodemere_demo_cleanup(uuid,text,uuid,bigint,uuid,text,int) from public,anon,authenticated;
grant execute on function public.nodemere_demo_cleanup(uuid,text,uuid,bigint,uuid,text,int) to service_role;

-- The existing owner reset and preparation RPCs keep their signatures. Gate
-- new work until older provider knowledge and uploaded activity are cleaned.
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
create or replace function public.nodemere_claim_demo(expected_generation bigint)
returns boolean language plpgsql security definer set search_path='' as $$
begin
  perform from public.demo_locker where singleton for update;
  if not found then return false; end if;
  update public.businesses b set demo_state='preparing'
    where b.is_demo and b.demo_state='ready' and b.demo_generation=expected_generation
    and not exists(select from public.demo_resets r where r.business_id=b.id and r.outcome='pending')
    and not exists(select from nodemere_private.demo_reset_cleanup q where q.business_id=b.id and q.completed_at is null);
  return found;
end $$;
notify pgrst,'reload schema';
commit;
