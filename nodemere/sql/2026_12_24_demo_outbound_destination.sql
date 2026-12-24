-- Explicit rep confirmation is generation-local and contains no phone data.
begin;
alter table nodemere_private.demo_preparations
  add column outbound_destination_confirmed boolean not null default false;

create function nodemere_private.demo_outbound_destination(
  actor_id uuid, workspace bigint, epoch bigint, op text
) returns jsonb
language plpgsql security definer set search_path='' as $$
declare
  checked jsonb;
  job nodemere_private.demo_preparations;
begin
  if op not in ('read','save') then return null; end if;
  checked := nodemere_private.prepare_demo(actor_id,workspace,epoch,'check',null,null,null);
  if checked is null or checked->>'stage' <> 'prepared' then
    return jsonb_build_object('enabled',false,'complete',false);
  end if;
  select * into job from nodemere_private.demo_preparations
    where business_id=workspace and generation=epoch and actor=actor_id and stage='prepared'
    for update;
  if not found then return null; end if;
  if op='save' then
    update nodemere_private.demo_preparations set outbound_destination_confirmed=true,
      changed_at=now() where id=job.id returning * into job;
  end if;
  return jsonb_build_object('enabled',true,'complete',job.outbound_destination_confirmed);
end $$;
revoke all on function nodemere_private.demo_outbound_destination(uuid,bigint,bigint,text) from public,anon,authenticated,service_role;
grant execute on function nodemere_private.demo_outbound_destination(uuid,bigint,bigint,text) to service_role;

create function public.nodemere_demo_outbound_destination(
  actor_id uuid, workspace bigint, epoch bigint, op text
) returns jsonb language sql security invoker set search_path='' as $$
  select nodemere_private.demo_outbound_destination(actor_id,workspace,epoch,op)
$$;
revoke all on function public.nodemere_demo_outbound_destination(uuid,bigint,bigint,text) from public,anon,authenticated;
grant execute on function public.nodemere_demo_outbound_destination(uuid,bigint,bigint,text) to service_role;
notify pgrst,'reload schema';
commit;
