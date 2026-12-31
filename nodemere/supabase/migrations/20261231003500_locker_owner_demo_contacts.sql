-- Allow the authorized owner of the original Locker workspace to manage
-- prepared demo contact settings without taking over the rep's preparation.
begin;
create function public.nodemere_prepared_demo_contacts(actor_id uuid, workspace bigint, epoch bigint)
returns jsonb language plpgsql security definer set search_path='' as $$
declare checked jsonb; b public.businesses; locker_owner uuid; j nodemere_private.demo_preparations;
begin
  select l.owner_id into locker_owner from public.demo_locker l where singleton for update;
  select * into b from public.businesses where id=workspace and is_demo and demo_state='active'
    and demo_generation=epoch for update;
  if not found or locker_owner is null or exists(select from public.demo_resets r where r.business_id=b.id and r.outcome='pending') then return null; end if;
  if not b.prospect_demo and actor_id=locker_owner
      and exists(select from public.business_memberships m join public.users u on u.id=m.user_id
        where m.business_id=b.id and m.user_id=actor_id and m.role='OWNER' and m.status='active' and m.locker_demo_owner is true
          and coalesce(u.account_status,'') not in ('closed','pending_deletion','disabled'))
      and exists(select from public.users u where u.id=b.user_id and coalesce(u.account_status,'') not in ('closed','pending_deletion','disabled')) then
    select * into j from nodemere_private.demo_preparations p where p.business_id=b.id and p.generation=epoch and p.stage='prepared' for update;
    if not found then return null; end if;
    return jsonb_build_object('id',j.id,'stage',j.stage,'contact_details',j.contact_details);
  end if;
  checked:=nodemere_private.prepare_demo(actor_id,workspace,epoch,'check',null,null,null);
  if checked->>'stage' is distinct from 'prepared' then return null; end if;
  return jsonb_build_object('id',checked->'id','stage',checked->'stage','contact_details',checked->'contact_details');
end $$;
revoke all on function public.nodemere_prepared_demo_contacts(uuid,bigint,bigint) from public,anon,authenticated;
grant execute on function public.nodemere_prepared_demo_contacts(uuid,bigint,bigint) to service_role;

-- Reuse the same checked preparation for the existing atomic roster update.
-- Keep every roster, binding, revision, and ciphertext check in place.
do $patch$
declare old_body text; new_body text;
begin
  select pg_get_functiondef('public.nodemere_update_demo_all_contacts(uuid,bigint,bigint,uuid,jsonb,jsonb,jsonb,jsonb)'::regprocedure) into old_body;
  new_body:=replace(old_body, 'nodemere_private.prepare_demo(actor_id,workspace,epoch,''check'',null,null,null)', 'public.nodemere_prepared_demo_contacts(actor_id,workspace,epoch)');
  if new_body=old_body then raise exception 'Unexpected demo contacts function'; end if;
  old_body:=new_body;
  new_body:=replace(old_body, 'and generation=epoch and actor=actor_id', 'and generation=epoch');
  if new_body=old_body then raise exception 'Unexpected demo contacts update authorization'; end if;
  execute new_body;
end $patch$;
notify pgrst,'reload schema';
commit;
