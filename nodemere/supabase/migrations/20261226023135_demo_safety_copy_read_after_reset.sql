-- The interim database-only copy is not a restorable snapshot. Permit an owner
-- to read and verify it after a later reset; this migration does not restore.
begin;
create or replace function nodemere_private.demo_database_safety_copy(
  actor uuid, workspace bigint, epoch bigint, operation text,
  copy_id uuid default null, expected_digest text default null, sealed jsonb default null
) returns jsonb language plpgsql security definer set search_path='' as $$
declare b public.businesses; source jsonb; digest text; saved nodemere_private.demo_database_safety_copies;
begin
  if not exists(select 1 from public.demo_locker l where l.singleton and l.owner_id=actor) then return null; end if;
  select * into b from public.businesses where id=workspace and is_demo for share;
  if not found or b.demo_generation is distinct from epoch then return null; end if;
  if operation in ('read','verify_content') then
    select * into saved from nodemere_private.demo_database_safety_copies where id=copy_id and business_id=workspace;
    if not found or saved.generation > b.demo_generation then return null; end if;
    if operation='read' then
      return jsonb_build_object('id',saved.id,'generation',saved.generation,'digest',saved.source_digest,'payload',saved.payload);
    end if;
    if sealed is null then return null; end if;
    digest := encode(pg_catalog.sha256(convert_to(sealed::text,'UTF8')),'hex');
    return jsonb_build_object('id',saved.id,'contents_match',saved.source_digest=digest);
  end if;
  if b.demo_state <> 'active' then return null; end if;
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
  elsif operation='verify' then
    select * into saved from nodemere_private.demo_database_safety_copies where id=copy_id and business_id=workspace;
    if not found then return null; end if;
    return jsonb_build_object('id',saved.id,'same_generation',saved.generation=epoch,'source_unchanged',saved.source_digest=digest);
  end if;
  return null;
end $$;
commit;
