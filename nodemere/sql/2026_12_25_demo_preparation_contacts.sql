-- Keep private contact data on the authorized preparation only, outside snapshots and research.
begin;
create function public.nodemere_set_demo_contacts(
  actor_id uuid, workspace bigint, epoch bigint, token uuid, sealed jsonb
) returns boolean language plpgsql security definer set search_path='' as $$
declare
  checked jsonb;
begin
  checked := nodemere_private.prepare_demo(actor_id,workspace,epoch,'read',token,null,null);
  if checked is null or checked->>'stage' not in ('ready','identity','failed','review','preview')
     or sealed->'_nodemere_envelope' is null then return false; end if;
  update nodemere_private.demo_preparations j set contact_details=sealed
    where j.id=(checked->>'id')::uuid and j.business_id=workspace and j.actor=actor_id
      and j.generation=epoch and j.revision=token and j.contact_details is null;
  return found;
end $$;
revoke all on function public.nodemere_set_demo_contacts(uuid,bigint,bigint,uuid,jsonb)
  from public,anon,authenticated;
grant execute on function public.nodemere_set_demo_contacts(uuid,bigint,bigint,uuid,jsonb) to service_role;
notify pgrst,'reload schema';
commit;
