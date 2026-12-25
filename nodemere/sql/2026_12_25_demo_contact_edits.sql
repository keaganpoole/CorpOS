-- Compare the prior encrypted confirmation while holding the existing preparation locks.
begin;
create function public.nodemere_update_demo_contacts(
  actor_id uuid, workspace bigint, epoch bigint, preparation uuid, contacts jsonb, sealed jsonb, expected jsonb
) returns integer language plpgsql security definer set search_path='' as $$
declare
  checked jsonb;
  changed integer;
begin
  -- Reuse preparation authorization and its locker/business/prepare row locks.
  checked := nodemere_private.prepare_demo(actor_id,workspace,epoch,'check',null,null,null);
  if checked->>'stage' is distinct from 'prepared' or (checked->>'id')::uuid is distinct from preparation
     or nullif(checked->'contact_details','null'::jsonb) is distinct from expected or sealed->'_nodemere_envelope' is null
     or jsonb_typeof(contacts) is distinct from 'array' or jsonb_array_length(contacts) <> 200 then
    raise exception 'Demo contacts unavailable';
  end if;
  if (select count(*) from public.people where business_id=workspace) <> 200 then
    raise exception 'Demo roster changed';
  end if;
  update public.people p set phone=c.phone,email=c.email
    from jsonb_to_recordset(nodemere_update_demo_contacts.contacts) as c(id bigint,binding uuid,revision bigint,phone text,email text)
    where p.business_id=workspace and p.id=c.id and p.encryption_record_id=c.binding
      and p.security_revision=c.revision and c.phone like 'ndmenc:v1:%' and c.email like 'ndmenc:v1:%';
  get diagnostics changed = row_count;
  if changed <> 200 then raise exception 'Demo roster changed'; end if;
  update nodemere_private.demo_preparations set contact_details=sealed,
      outbound_destination_confirmed=true,changed_at=now()
    where id=preparation and business_id=workspace and generation=epoch and actor=actor_id
      and stage='prepared' and contact_details is not distinct from expected;
  if not found then raise exception 'Demo confirmation changed'; end if;
  return changed;
end $$;
revoke all on function public.nodemere_update_demo_contacts(uuid,bigint,bigint,uuid,jsonb,jsonb,jsonb)
  from public,anon,authenticated;
grant execute on function public.nodemere_update_demo_contacts(uuid,bigint,bigint,uuid,jsonb,jsonb,jsonb)
  to service_role;
notify pgrst,'reload schema';
commit;
