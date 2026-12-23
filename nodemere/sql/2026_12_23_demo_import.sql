-- Phase 8. Customer review sessions are bound to an authenticated destination.
begin;
create table nodemere_private.demo_import_attempts (
  business_id bigint primary key references public.businesses(id) on delete cascade,
  window_start timestamptz not null default now(),
  attempts int not null default 0
);
create table nodemere_private.demo_import_reviews (
  id uuid primary key default gen_random_uuid(),
  actor uuid not null,
  destination bigint not null references public.businesses(id) on delete cascade,
  snapshot_id uuid not null,
  version int not null,
  created_at timestamptz not null default now(),
  canceled_at timestamptz,
  summary jsonb,
  knowledge_requested_at timestamptz,
  knowledge_lease uuid,
  knowledge_until timestamptz
);
create index demo_import_reviews_destination on nodemere_private.demo_import_reviews(destination, snapshot_id);
revoke all on nodemere_private.demo_import_attempts,nodemere_private.demo_import_reviews from public,anon,authenticated,service_role;

create function nodemere_private.demo_import_source_deleted() returns trigger
language plpgsql security definer set search_path='' as $$
begin
  delete from nodemere_private.demo_import_reviews where snapshot_id=old.id and summary is null;
  return old;
end $$;
create trigger demo_import_source_deleted after delete on nodemere_private.demo_snapshots
  for each row execute function nodemere_private.demo_import_source_deleted();
revoke all on function nodemere_private.demo_import_source_deleted() from public,anon,authenticated,service_role;

-- Restricted, typed patches preserve native defaults and existing relationships.
create function nodemere_private.demo_import_patch(bid bigint, owner_id uuid, resource text, entry jsonb)
returns void language plpgsql set search_path='' as $$
declare
  patch jsonb := entry->'values';
  keys text[];
  allowed text[];
  assignments text;
  columns text;
  selectors text;
  affected int;
begin
  case resource
    when 'businesses' then allowed:=array['name','phone','email','address','city','state','zip','website','about_us','policies','faq','industry','business_timezone','business_hours'];
    when 'services' then allowed:=array['id','name','category','description','unit','price_type','price_min','price_max','is_active','sort_order'];
    when 'staff' then allowed:=array['id','full_name','first_name','last_name','role','staff_type','knowledge','working_hours','escalation_hours','is_active'];
    else raise exception 'Unsupported customer import table';
  end case;
  select coalesce(array_agg(k),'{}') into keys from jsonb_object_keys(patch) k;
  if not keys <@ allowed then raise exception 'Unsupported customer import field'; end if;
  if cardinality(keys)=0 then return; end if;
  if resource='businesses' then
    select string_agg(format('%I = r.%I',k,k),',') into assignments from unnest(keys) k;
    execute format('update public.businesses t set %s,updated_at=now() from jsonb_populate_record(null::public.businesses,$1) r where t.id=$2',assignments)
      using patch,bid;
  elsif (entry->>'insert')::boolean then
    patch:=patch||jsonb_build_object('business_id',bid);
    if resource='services' then
      patch:=patch||jsonb_build_object('user_id',owner_id,'sort_order',
        coalesce((select max(sort_order)+1 from public.services where business_id=bid),0));
    end if;
    select string_agg(format('%I',k),','),string_agg(format('r.%I',k),',') into columns,selectors from jsonb_object_keys(patch) k;
    execute format('insert into public.%I(%s) select %s from jsonb_populate_record(null::public.%I,$1) r',
      resource,columns,selectors,resource) using patch;
  else
    if 'id'=any(keys) or 'is_active'=any(keys) or 'staff_type'=any(keys) or 'sort_order'=any(keys) then
      raise exception 'Unsupported customer import update';
    end if;
    select string_agg(format('%I = r.%I',k,k),',') into assignments from unnest(keys) k;
    execute format('update public.%I t set %s from jsonb_populate_record(null::public.%I,$1) r where t.business_id=$2 and t.id=$3',
      resource,assignments,resource) using patch,bid,(entry->>'id')::uuid;
  end if;
  get diagnostics affected=row_count;
  if affected<>1 then raise exception 'Customer import record changed'; end if;
end $$;
revoke all on function nodemere_private.demo_import_patch(bigint,uuid,text,jsonb) from public,anon,authenticated,service_role;

create function public.nodemere_demo_import(actor uuid,destination bigint,operation text,target uuid default null,
  review_id uuid default null,input jsonb default null)
returns jsonb language plpgsql security definer set search_path='' as $$
#variable_conflict use_variable
declare
  b public.businesses;
  s nodemere_private.demo_snapshots;
  r nodemere_private.demo_import_reviews;
  attempts int;
  config jsonb;
  creations jsonb;
  creation jsonb;
  source_row public.created_receptionists;
  fingerprint text;
  entry jsonb;
  category text;
  plan jsonb;
begin
  -- The owner membership and ordinary workspace must still exist at every step.
  -- All source snapshot lifecycle operations take the same Locker lock first.
  perform 1 from public.demo_locker where singleton for update;
  if not found then return null; end if;
  select * into b from public.businesses where id=destination and user_id=actor and is_demo is false for update;
  if not found or not exists(select from public.business_memberships m where m.business_id=destination and m.user_id=actor
      and m.role='OWNER' and m.status='active')
    or not exists(select from public.users u where u.id=actor and coalesce(u.account_status,'active') not in ('closed','pending_deletion','disabled'))
    then return null; end if;
  if operation='attempt' then
    insert into nodemere_private.demo_import_attempts(business_id,attempts) values(destination,1)
      on conflict(business_id) do update set
        attempts=case when demo_import_attempts.window_start<now()-interval '15 minutes' then 1 else demo_import_attempts.attempts+1 end,
        window_start=case when demo_import_attempts.window_start<now()-interval '15 minutes' then now() else demo_import_attempts.window_start end
      returning demo_import_attempts.attempts into attempts;
    if attempts>10 then return jsonb_build_object('limited',true); end if;
    select * into s from nodemere_private.demo_snapshots where id=target and approval_state='approved'
       and approved_version=version and deletion_state='available' and payload is not null;
    if not found then return '{}'; end if;
    return jsonb_build_object('code_hash',s.code_hash,'version',s.version);
  end if;
  if operation='open' then
    select * into s from nodemere_private.demo_snapshots where id=target and approval_state='approved'
      and approved_version=version and deletion_state='available' and payload is not null for update;
    if not found or s.version is distinct from (input->>'version')::int or s.code_hash is distinct from input->>'code_hash' then
      return null;
    end if;
    -- A fixed code remains usable for the original destination. An already
    -- converted prospect cannot be imported into a different customer account.
    if exists(select from nodemere_private.demo_import_reviews x where x.snapshot_id=s.id and x.destination<>destination and x.summary is not null)
      then return null; end if;
    select * into r from nodemere_private.demo_import_reviews x where x.snapshot_id=s.id and x.destination=destination
      and x.actor=actor and x.version=s.version and x.canceled_at is null order by x.created_at desc limit 1;
    if not found then
      insert into nodemere_private.demo_import_reviews(actor,destination,snapshot_id,version)
        values(actor,destination,s.id,s.version) returning * into r;
    end if;
    delete from nodemere_private.demo_import_attempts a where a.business_id=destination;
    return jsonb_build_object('review_id',r.id);
  end if;
  select * into r from nodemere_private.demo_import_reviews x where x.id=review_id and x.actor=actor
    and x.destination=destination and x.canceled_at is null for update;
  if not found then return null; end if;
  if r.summary is not null then
    if operation='knowledge_claim' and r.knowledge_requested_at is null
       and (r.knowledge_until is null or r.knowledge_until<now()) then
      update nodemere_private.demo_import_reviews set knowledge_lease=gen_random_uuid(),knowledge_until=now()+interval '2 minutes'
        where id=r.id returning * into r;
      return jsonb_build_object('lease',r.knowledge_lease);
    elsif operation='knowledge_finish' and r.knowledge_lease=(input->>'lease')::uuid then
      update nodemere_private.demo_import_reviews set knowledge_lease=null,knowledge_until=null,
        knowledge_requested_at=case when (input->>'requested')::boolean then now() else null end where id=r.id returning * into r;
    end if;
    return jsonb_build_object('summary',r.summary,'knowledge',case when r.knowledge_requested_at is not null then 'refresh requested'
      when r.knowledge_until>now() then 'refresh pending' else 'refresh unconfirmed; recheck to retry' end);
  end if;
  if operation='cancel' then
    update nodemere_private.demo_import_reviews set canceled_at=now() where id=r.id;
    return jsonb_build_object('canceled',true);
  end if;
  select * into s from nodemere_private.demo_snapshots where id=r.snapshot_id and version=r.version
    and approval_state='approved' and approved_version=version and deletion_state='available' and payload is not null for update;
  if not found or exists(select from nodemere_private.demo_import_reviews x where x.snapshot_id=s.id and x.destination<>destination and x.summary is not null)
    then return null; end if;
  if operation='apply' then
    -- Brief transaction-only locks make the final comparison and row inserts
    -- atomic even against legacy writes which do not lock the parent business.
    lock table public.services,public.staff,public.created_receptionists,public.hired_receptionists in share row exclusive mode;
  elsif operation<>'scan' then return null;
  end if;
  config:=nodemere_private.demo_config(b)-'drop_ins'-'people_schema'-'appointments_schema'-'settings';
  select coalesce(jsonb_agg(to_jsonb(c) order by c.kind,c.id),'[]') into creations from (
    select 'creation' as kind,id,voice_id,status from public.created_receptionists where business_id=b.id
    union all select 'hire' as kind,id,elevenlabs_voice_id,status from public.hired_receptionists where business_id=b.id
  ) c;
  select * into source_row from public.created_receptionists c where c.id::text=s.assets->>'created_id'
    and c.business_id=s.business_id and c.voice_id=s.assets->>'custom_voice'
    and c.selected_portrait_url=s.assets->>'portrait' and c.voice_preview_url=s.assets->>'preview';
  if found and source_row.voice_id is not null and source_row.selected_portrait_url is not null then
    creation:=nodemere_private.demo_fields(to_jsonb(source_row),array['full_name','first_name','gender','age','description','traits',
      'voice_id','voice_name','voice_description','selected_portrait_id','selected_portrait_url','voice_preview_url']);
  end if;
  fingerprint:=md5(config::text||creations::text||coalesce(creation::text,''));
  if operation='scan' then
    return jsonb_build_object('source_id',s.business_id,'snapshot_id',s.id,'business_id',b.id,'prospect',s.name,
      'payload',s.payload,'config',config,'creations',creations,'creation',creation,'fingerprint',fingerprint);
  end if;
  if fingerprint is distinct from input->>'fingerprint' then return null; end if;
  plan:=input->'plan';
  perform nodemere_private.demo_import_patch(b.id,b.user_id,'businesses',jsonb_build_object('values',plan->'profile'));
  foreach category in array array['services','staff'] loop
    for entry in select value from jsonb_array_elements(plan->category) loop
      perform nodemere_private.demo_import_patch(b.id,b.user_id,category,entry);
    end loop;
  end loop;
  if (plan->>'receptionist')::boolean then
    if creation is null or exists(select from public.created_receptionists c where c.business_id=b.id and c.voice_id=source_row.voice_id)
       or exists(select from public.hired_receptionists h where h.business_id=b.id and h.elevenlabs_voice_id=source_row.voice_id)
       then raise exception 'Customer receptionist changed'; end if;
    -- Clone the native ready creation, preserving the exact provider voice and
    -- storage references. Normal hiring and plan limits remain available.
    insert into public.created_receptionists(business_id,user_id,status,full_name,first_name,gender,age,description,traits,
       voice_id,voice_name,voice_description,selected_portrait_id,selected_portrait_url,voice_preview_url)
      values(b.id,b.user_id,'ready',source_row.full_name,source_row.first_name,source_row.gender,source_row.age,
       source_row.description,source_row.traits,source_row.voice_id,source_row.voice_name,source_row.voice_description,
       source_row.selected_portrait_id,source_row.selected_portrait_url,source_row.voice_preview_url);
  end if;
  update nodemere_private.demo_import_reviews set summary=input->'summary' where id=r.id returning * into r;
  return jsonb_build_object('summary',r.summary);
end $$;
revoke all on function public.nodemere_demo_import(uuid,bigint,text,uuid,uuid,jsonb) from public,anon,authenticated;
grant execute on function public.nodemere_demo_import(uuid,bigint,text,uuid,uuid,jsonb) to service_role;
notify pgrst,'reload schema';
commit;
