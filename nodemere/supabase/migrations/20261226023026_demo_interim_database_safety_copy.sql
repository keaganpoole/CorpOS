-- Interim database-only safety copy. This is NOT a Locker snapshot, does not
-- retain external provider or Storage assets, and has no restore operation.
begin;

create table nodemere_private.demo_database_safety_copies (
  id uuid primary key,
  business_id bigint not null references public.businesses(id),
  generation bigint not null,
  captured_at timestamptz not null default now(),
  source_digest text not null,
  payload jsonb not null check (payload ? '_nodemere_envelope')
);
alter table nodemere_private.demo_database_safety_copies enable row level security;
revoke all on nodemere_private.demo_database_safety_copies from public, anon, authenticated, service_role;

-- STABLE gives all SELECTs the same PostgreSQL statement snapshot. Capture is
-- limited to the nominated demo workspace; account auth, billing tables,
-- memberships, invoices and audit events are not part of this interim copy.
-- Full selected rows can still contain billing-related or other sensitive fields;
-- they are encrypted before the copy is stored.
create function nodemere_private.demo_database_safety_source(workspace bigint)
returns jsonb language plpgsql stable security invoker set search_path='' as $$
declare result jsonb; rows jsonb; item text; b public.businesses;
begin
  select * into strict b from public.businesses where id=workspace and is_demo;
  result := jsonb_build_object('business',to_jsonb(b));
  foreach item in array array[
    'people','people_schema','appointments','appointments_schema','call_logs',
    'staff','services','drop_ins','account_settings','intercom','people_docs',
    'created_receptionists','hired_receptionists','scheduled_call_tasks',
    'flow_executions','scenario_events','requests','contracts','jobs','scenarios','nest'
  ] loop
    execute format('select coalesce(jsonb_agg(to_jsonb(t) order by to_jsonb(t)::text),''[]''::jsonb) from public.%I t where t.business_id=$1',item)
      into rows using workspace;
    result := result || jsonb_build_object(item,rows);
  end loop;
  select coalesce(jsonb_agg(to_jsonb(p) order by to_jsonb(p)::text),'[]'::jsonb)
    into rows from nodemere_private.demo_preparations p where p.business_id=workspace;
  result := result || jsonb_build_object('preparations',rows);
  select coalesce(jsonb_agg(to_jsonb(r) order by to_jsonb(r)::text),'[]'::jsonb)
    into rows from nodemere_private.demo_receptionists r where r.business_id=workspace;
  return result || jsonb_build_object('receptionist_checkpoints',rows);
end $$;
revoke all on function nodemere_private.demo_database_safety_source(bigint) from public,anon,authenticated,service_role;

create function nodemere_private.demo_database_safety_copy(
  actor uuid, workspace bigint, epoch bigint, operation text,
  copy_id uuid default null, expected_digest text default null, sealed jsonb default null
) returns jsonb language plpgsql security definer set search_path='' as $$
declare b public.businesses; source jsonb; digest text; saved nodemere_private.demo_database_safety_copies;
begin
  if not exists(select 1 from public.demo_locker l where l.singleton and l.owner_id=actor) then return null; end if;
  select * into b from public.businesses where id=workspace and is_demo for share;
  if not found or b.demo_generation is distinct from epoch or b.demo_state <> 'active' then return null; end if;
  if operation in ('capture','commit','verify') then
    source := nodemere_private.demo_database_safety_source(workspace);
    digest := encode(pg_catalog.sha256(convert_to(source::text,'UTF8')),'hex');
  end if;
  if operation='capture' then
    return jsonb_build_object('source',source,'digest',digest,'business_id',workspace,'generation',epoch);
  elsif operation='commit' then
    if copy_id is null or expected_digest is distinct from digest or sealed is null
       or not (sealed ? '_nodemere_envelope') then return null; end if;
    insert into nodemere_private.demo_database_safety_copies(id,business_id,generation,source_digest,payload)
      values(copy_id,workspace,epoch,digest,sealed);
    return jsonb_build_object('id',copy_id,'digest',digest);
  elsif operation in ('read','verify') then
    select * into saved from nodemere_private.demo_database_safety_copies where id=copy_id and business_id=workspace;
    if not found then return null; end if;
    if operation='read' then
      return jsonb_build_object('id',saved.id,'generation',saved.generation,'digest',saved.source_digest,'payload',saved.payload);
    end if;
    return jsonb_build_object('id',saved.id,'same_generation',saved.generation=epoch,'source_unchanged',saved.source_digest=digest);
  end if;
  return null;
end $$;
revoke all on function nodemere_private.demo_database_safety_copy(uuid,bigint,bigint,text,uuid,text,jsonb) from public,anon,authenticated;
grant execute on function nodemere_private.demo_database_safety_copy(uuid,bigint,bigint,text,uuid,text,jsonb) to service_role;

create function public.nodemere_demo_database_safety_copy(
  actor uuid, workspace bigint, epoch bigint, operation text,
  copy_id uuid default null, expected_digest text default null, sealed jsonb default null
) returns jsonb language sql security invoker set search_path='' as $$
  select nodemere_private.demo_database_safety_copy(actor,workspace,epoch,operation,copy_id,expected_digest,sealed)
$$;
revoke all on function public.nodemere_demo_database_safety_copy(uuid,bigint,bigint,text,uuid,text,jsonb) from public,anon,authenticated;
grant execute on function public.nodemere_demo_database_safety_copy(uuid,bigint,bigint,text,uuid,text,jsonb) to service_role;
notify pgrst,'reload schema';
commit;
