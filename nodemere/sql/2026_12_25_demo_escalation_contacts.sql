-- Upgrade an in-progress preparation that predates the separate escalation
-- destination. Existing encrypted contact details are compared atomically.
begin;
create function public.nodemere_upgrade_demo_contacts(
  actor_id uuid, workspace bigint, epoch bigint, token uuid, expected jsonb, sealed jsonb
) returns boolean language plpgsql security definer set search_path='' as $$
declare checked jsonb;
begin
  checked := nodemere_private.prepare_demo(actor_id,workspace,epoch,'read',token,null,null);
  if checked is null or checked->>'stage' not in ('ready','identity','failed','review','preview')
     or sealed->'_nodemere_envelope' is null or expected->'_nodemere_envelope' is null then
    return false;
  end if;
  update nodemere_private.demo_preparations j set contact_details=sealed
    where j.id=(checked->>'id')::uuid and j.business_id=workspace and j.actor=actor_id
      and j.generation=epoch and j.revision=token and j.contact_details=expected;
  return found;
end $$;
revoke all on function public.nodemere_upgrade_demo_contacts(uuid,bigint,bigint,uuid,jsonb,jsonb)
  from public,anon,authenticated;
grant execute on function public.nodemere_upgrade_demo_contacts(uuid,bigint,bigint,uuid,jsonb,jsonb) to service_role;

-- Save all People contacts, every staff escalation phone and the encrypted
-- destination together. A stale roster or revision rolls the entire save back.
create function public.nodemere_update_demo_all_contacts(
  actor_id uuid, workspace bigint, epoch bigint, preparation uuid, contacts jsonb,
  sealed jsonb, expected jsonb, staff_contacts jsonb
) returns integer language plpgsql security definer set search_path='' as $$
declare checked jsonb; changed integer; roster_count integer; staff_count integer; expected_changes integer;
begin
  checked := nodemere_private.prepare_demo(actor_id,workspace,epoch,'check',null,null,null);
  if checked->>'stage' is distinct from 'prepared' or (checked->>'id')::uuid is distinct from preparation
     or nullif(checked->'contact_details','null'::jsonb) is distinct from expected
     or sealed->'_nodemere_envelope' is null or jsonb_typeof(contacts) is distinct from 'array'
     or jsonb_array_length(contacts) > 10000 then
    raise exception 'Demo contacts unavailable';
  end if;
  perform p.id from public.people p where p.business_id=workspace order by p.id for update;
  select count(*) into roster_count from public.people where business_id=workspace;
  if roster_count <> jsonb_array_length(contacts)
     or roster_count <> (select count(distinct c.id) from jsonb_to_recordset(nodemere_update_demo_all_contacts.contacts) as c(id bigint)) then
    raise exception 'Demo roster changed';
  end if;
  if roster_count <> (select count(*) from public.people p
      join jsonb_to_recordset(nodemere_update_demo_all_contacts.contacts) as c(id bigint,binding uuid,revision bigint)
      on p.id=c.id and p.business_id=workspace and p.encryption_record_id=c.binding and p.security_revision=c.revision) then
    raise exception 'Demo roster changed';
  end if;
  if staff_contacts is not null then
    if jsonb_typeof(staff_contacts) is distinct from 'array' or jsonb_array_length(staff_contacts) not between 1 and 200 then
      raise exception 'Demo staff list changed';
    end if;
    perform s.id from public.staff s where s.business_id=workspace order by s.id for update;
    select count(*) into staff_count from public.staff where business_id=workspace;
    if staff_count <> jsonb_array_length(staff_contacts)
       or staff_count <> (select count(distinct c.id) from jsonb_to_recordset(nodemere_update_demo_all_contacts.staff_contacts) as c(id uuid)) then
      raise exception 'Demo staff list changed';
    end if;
    if staff_count <> (select count(*) from public.staff s
        join jsonb_to_recordset(nodemere_update_demo_all_contacts.staff_contacts) as c(id uuid,revision bigint)
        on s.id=c.id and s.business_id=workspace and s.security_revision=c.revision) then
      raise exception 'Demo staff list changed';
    end if;
    select count(*) into expected_changes from jsonb_to_recordset(nodemere_update_demo_all_contacts.staff_contacts) as c(needs_update boolean) where c.needs_update is true;
    update public.staff s set phone=c.phone
      from jsonb_to_recordset(nodemere_update_demo_all_contacts.staff_contacts) as c(id uuid,revision bigint,phone text,needs_update boolean)
      where s.business_id=workspace and s.id=c.id and s.security_revision=c.revision
        and c.needs_update is true and c.phone like 'ndmenc:v1:%';
    get diagnostics changed = row_count;
    if changed <> expected_changes then raise exception 'Demo staff list changed'; end if;
  end if;
  select count(*) into expected_changes from jsonb_to_recordset(nodemere_update_demo_all_contacts.contacts) as c(needs_update boolean) where c.needs_update is true;
  update public.people p set phone=c.phone,email=c.email
    from jsonb_to_recordset(nodemere_update_demo_all_contacts.contacts) as c(id bigint,binding uuid,revision bigint,phone text,email text,needs_update boolean)
    where p.business_id=workspace and p.id=c.id and p.encryption_record_id=c.binding
      and p.security_revision=c.revision and c.needs_update is true and c.phone like 'ndmenc:v1:%' and c.email like 'ndmenc:v1:%';
  get diagnostics changed = row_count;
  if changed <> expected_changes then raise exception 'Demo roster changed'; end if;
  if sealed is distinct from expected then
    update nodemere_private.demo_preparations set contact_details=sealed,
        outbound_destination_confirmed=true,changed_at=now()
      where id=preparation and business_id=workspace and generation=epoch and actor=actor_id
        and stage='prepared' and contact_details is not distinct from expected;
    if not found then raise exception 'Demo confirmation changed'; end if;
  end if;
  return changed;
end $$;
revoke all on function public.nodemere_update_demo_all_contacts(uuid,bigint,bigint,uuid,jsonb,jsonb,jsonb,jsonb)
  from public,anon,authenticated;
grant execute on function public.nodemere_update_demo_all_contacts(uuid,bigint,bigint,uuid,jsonb,jsonb,jsonb,jsonb) to service_role;
notify pgrst,'reload schema';
commit;
