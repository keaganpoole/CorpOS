-- One encrypted confirmation per existing preparation. A phone-only marker is insufficient.
begin;
alter table nodemere_private.demo_preparations add column contact_details jsonb;

create function public.nodemere_save_demo_contacts(
  actor_id uuid, workspace bigint, epoch bigint, preparation uuid, contacts jsonb, sealed jsonb
) returns integer language plpgsql security definer set search_path='' as $$
declare
  checked jsonb;
  changed integer;
begin
  -- Reuse preparation authorization and its locker/business/prepare row locks.
  checked := nodemere_private.prepare_demo(actor_id,workspace,epoch,'check',null,null,null);
  if checked->>'stage' is distinct from 'prepared' or (checked->>'id')::uuid is distinct from preparation
     or checked->>'contact_details' is not null or sealed->'_nodemere_envelope' is null
     or jsonb_typeof(contacts) is distinct from 'array' or jsonb_array_length(contacts) <> 200 then
    raise exception 'Demo contacts unavailable';
  end if;
  if (select count(*) from public.people where business_id=workspace) <> 200 then
    raise exception 'Demo roster changed';
  end if;
  update public.people p set phone=c.phone,email=c.email
    from jsonb_to_recordset(contacts) as c(id bigint,binding uuid,revision bigint,phone text,email text)
    where p.business_id=workspace and p.id=c.id and p.encryption_record_id=c.binding
      and p.security_revision=c.revision and c.phone like 'ndmenc:v1:%' and c.email like 'ndmenc:v1:%';
  get diagnostics changed = row_count;
  if changed <> 200 then raise exception 'Demo roster changed'; end if;
  update nodemere_private.demo_preparations set contact_details=sealed,
      outbound_destination_confirmed=true,changed_at=now()
    where id=preparation and business_id=workspace and generation=epoch and actor=actor_id
      and stage='prepared' and contact_details is null;
  if not found then raise exception 'Demo confirmation changed'; end if;
  return changed;
end $$;
revoke all on function public.nodemere_save_demo_contacts(uuid,bigint,bigint,uuid,jsonb,jsonb)
  from public,anon,authenticated;
grant execute on function public.nodemere_save_demo_contacts(uuid,bigint,bigint,uuid,jsonb,jsonb) to service_role;

-- Delivery workers have a verified business and generation, but no interactive rep session.
create function public.nodemere_demo_contact_route(workspace bigint, epoch bigint)
returns jsonb language sql security definer set search_path='' as $$
  select jsonb_build_object('id',j.id,'contact_details',j.contact_details)
    from nodemere_private.demo_preparations j
    join public.businesses b on b.id=j.business_id and b.demo_generation=j.generation
    where b.is_demo and b.demo_state='active' and j.stage='prepared'
      and j.business_id=workspace and j.generation=epoch and j.contact_details is not null
      and not exists(select 1 from public.demo_resets r where r.business_id=b.id and r.outcome='pending')
$$;
revoke all on function public.nodemere_demo_contact_route(bigint,bigint) from public,anon,authenticated;
grant execute on function public.nodemere_demo_contact_route(bigint,bigint) to service_role;
notify pgrst,'reload schema';
commit;
