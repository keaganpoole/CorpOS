-- Retain the ordinary one-active-workspace rule and separately allow one
-- explicitly flagged demo OWNER membership for the configured Locker owner.
begin;
alter table public.business_memberships add column locker_demo_owner boolean not null default false;

create function nodemere_private.guard_locker_demo_membership() returns trigger
language plpgsql security definer set search_path='' as $$
begin
  if new.locker_demo_owner and not exists (
    select from public.demo_locker l join public.businesses b on b.is_demo
    where l.singleton and l.owner_id=new.user_id and b.id=new.business_id and new.role='OWNER'
  ) then
    raise exception 'Only the configured Locker owner may have the additional demo membership' using errcode='42501';
  end if;
  return new;
end $$;
revoke all on function nodemere_private.guard_locker_demo_membership() from public,anon,authenticated,service_role;
create trigger guard_locker_demo_membership before insert or update of locker_demo_owner,business_id,user_id,role,status
  on public.business_memberships for each row execute function nodemere_private.guard_locker_demo_membership();

create unique index one_active_workforce_business_standard on public.business_memberships(user_id)
  where status='active' and not locker_demo_owner;
create unique index one_active_locker_demo_business on public.business_memberships(user_id)
  where status='active' and locker_demo_owner;
drop index public.one_active_workforce_business;
alter index public.one_active_workforce_business_standard rename to one_active_workforce_business;

create or replace function nodemere_private.locker_demo_workspace(actor uuid) returns bigint
language sql stable security definer set search_path='' as $$
  select b.id from public.demo_locker l
  join public.businesses b on b.is_demo
  join public.business_memberships m on m.business_id=b.id and m.user_id=l.owner_id
  where l.singleton and l.owner_id=actor and m.status='active' and m.role='OWNER' and m.locker_demo_owner
$$;
notify pgrst,'reload schema';
commit;
