begin;
-- The Locker continues to manage its original workspace. Separate prospect
-- workspaces are opt-in and retain all demo protections through the handoff.
alter table public.businesses add column prospect_demo boolean not null default false,
  add constraint prospect_requires_demo check (not prospect_demo or is_demo);
create unique index nodemere_one_locker_demo on public.businesses(is_demo)
  where is_demo and not prospect_demo;
drop index public.nodemere_single_demo;

-- Preserve the installed versions, including local reset and snapshot guards.
-- Abort on unexpected definitions instead of silently leaving a global selector.
do $scope$
declare f record; body text;
begin
  for f in select p.oid, p.proname, pg_get_functiondef(p.oid) as definition
    from pg_proc p join pg_namespace n on n.oid=p.pronamespace
    where n.nspname in ('public','nodemere_private') and p.proname in
      ('demo_cleanup','demo_report_step','snapshot_step','nodemere_demo_control',
       'nodemere_demo_team','nodemere_create_demo_workspace','nodemere_claim_demo',
       'locker_demo_workspace','prepare_demo')
  loop
    body := f.definition;
    if f.proname='prepare_demo' then
      body := replace(body, 'public.nodemere_claim_demo(epoch)', 'nodemere_private.claim_workspace(b.id,epoch)');
    elsif f.proname='locker_demo_workspace' then
      body := replace(body,'join public.businesses b on b.is_demo','join public.businesses b on b.is_demo and not b.prospect_demo');
    elsif f.proname='nodemere_claim_demo' then
      body := replace(body,'where b.is_demo and b.demo_state','where b.is_demo and not b.prospect_demo and b.demo_state');
    else
      body := replace(body,'from public.businesses where is_demo','from public.businesses where is_demo and not prospect_demo');
    end if;
    if body=f.definition then raise exception 'Unexpected definition of %', f.proname; end if;
    execute body;
  end loop;
end $scope$;

create function nodemere_private.claim_workspace(workspace bigint, epoch bigint)
returns boolean language plpgsql security definer set search_path='' as $$
begin
  if not exists(select from public.businesses where id=workspace and prospect_demo) then
    return public.nodemere_claim_demo(epoch);
  end if;
  update public.businesses set demo_state='preparing'
   where id=workspace and prospect_demo and demo_state='ready' and demo_generation=epoch;
  return found;
end $$;
revoke all on function nodemere_private.claim_workspace(bigint,bigint) from public,anon,authenticated,service_role;

create table nodemere_private.demo_handoffs (
  invitation_id uuid primary key references public.business_invitations(id),
  business_id bigint not null references public.businesses(id),
  original_owner uuid not null references public.users(id),
  generation bigint not null,
  accepted_by uuid references public.users(id)
);
alter table nodemere_private.demo_handoffs enable row level security;
revoke all on nodemere_private.demo_handoffs from public,anon,authenticated,service_role;
alter table public.business_invitations drop constraint business_invitations_role_check,
  add constraint business_invitations_role_check check(role in ('MANAGER','STAFF','OWNER'));

create or replace function public.nodemere_demo_protect() returns trigger
language plpgsql set search_path='' as $$
declare trusted boolean := current_user in ('postgres',pg_get_userbyid((select relowner from pg_class where oid=tg_relid)));
begin
  if tg_op='DELETE' then
    if old.is_demo then raise exception 'Demo requires Locker reset'; end if;
    return old;
  end if;
  if tg_op='UPDATE' and old.is_demo and (new.user_id,new.id) is distinct from (old.user_id,old.id) then
    if not trusted or not old.prospect_demo or new.id<>old.id or not exists(
      select from nodemere_private.demo_handoffs h where h.business_id=old.id
      and h.original_owner=old.user_id and h.accepted_by=new.user_id and h.generation=old.demo_generation
    ) then raise exception 'Dedicated demo identity is immutable'; end if;
  end if;
  if not trusted and ((tg_op='INSERT' and (new.is_demo or new.demo_generation<>0 or new.demo_state<>'active'))
     or (tg_op='UPDATE' and (new.is_demo,new.demo_generation,new.demo_state,new.prospect_demo)
         is distinct from (old.is_demo,old.demo_generation,old.demo_state,old.prospect_demo))) then
    raise exception 'Demo settings are server managed';
  end if;
  return new;
end $$;

-- Only the Locker owner may enroll an independently confirmed, unused login.
create function public.nodemere_enroll_prospect(actor uuid, login_email text)
returns bigint language plpgsql security definer set search_path='' as $$
declare principal uuid; bid bigint;
begin
  perform from public.demo_locker where singleton and owner_id=actor for update;
  if not found or not nodemere_private.account_active(actor) then raise exception 'Locker access required'; end if;
  select a.id into strict principal from auth.users a join public.users u on u.id=a.id
    where lower(a.email)=lower(trim(login_email)) and a.email_confirmed_at is not null
    and a.id<>actor and nodemere_private.account_active(a.id) and not u.onboarded
    and u.stripe_customer_id is null and u.stripe_subscription_id is null
    and not exists(select from public.businesses where user_id=a.id)
    and not exists(select from public.business_memberships where user_id=a.id)
    for update of u;
  update public.users set onboarded=true where id=principal;
  insert into public.businesses(user_id,name,business_timezone,workforce_mfa_required,
      is_demo,prospect_demo,demo_generation,demo_state)
    values(principal,'Demo','UTC',false,true,true,1,'ready') returning id into bid;
  insert into public.business_memberships(business_id,user_id,role,status)
    values(bid,principal,'OWNER','active') on conflict do nothing;
  -- A newly provisioned empty workspace has the same readiness as a cleared one.
  insert into public.demo_resets(business_id,generation,requested_by,decided_by,decided_at,outcome)
    values(bid,0,actor,actor,now(),'completed');
  return bid;
end $$;
revoke all on function public.nodemere_enroll_prospect(uuid,text) from public,anon,authenticated;
grant execute on function public.nodemere_enroll_prospect(uuid,text) to service_role;

create function public.nodemere_invite_demo_owner(actor uuid, workspace bigint, recipient text)
returns uuid language plpgsql security definer set search_path='' as $$
declare b public.businesses; invite_id uuid;
begin
  select * into strict b from public.businesses where id=workspace and prospect_demo
    and user_id=actor and demo_state='active' for update;
  if not exists(select from public.business_memberships where business_id=b.id and user_id=actor
        and role='OWNER' and status='active')
    or exists(select from nodemere_private.demo_handoffs where business_id=b.id and accepted_by is not null)
    or exists(select from auth.users where id=actor and lower(email)=lower(trim(recipient))) then
    raise exception 'Transfer unavailable';
  end if;
  update public.business_invitations set revoked_at=now()
    where business_id=b.id and role='OWNER' and accepted_at is null and revoked_at is null;
  insert into public.business_invitations(business_id,email,role,invited_by,expires_at)
    values(b.id,lower(trim(recipient)),'OWNER',actor,now()+interval '24 hours') returning id into invite_id;
  insert into nodemere_private.demo_handoffs(invitation_id,business_id,original_owner,generation)
    values(invite_id,b.id,actor,b.demo_generation);
  return invite_id;
end $$;
revoke all on function public.nodemere_invite_demo_owner(uuid,bigint,text) from public,anon,authenticated;
grant execute on function public.nodemere_invite_demo_owner(uuid,bigint,text) to service_role;

create function public.nodemere_demo_transfer_available(actor uuid, workspace bigint)
returns boolean language sql stable security definer set search_path='' as $$
  select exists(select from public.businesses b where b.id=workspace and b.user_id=actor
    and b.prospect_demo and b.demo_state='active'
    and not exists(select from nodemere_private.demo_handoffs h where h.business_id=b.id and h.accepted_by is not null))
$$;
revoke all on function public.nodemere_demo_transfer_available(uuid,bigint) from public,anon,authenticated;
grant execute on function public.nodemere_demo_transfer_available(uuid,bigint) to service_role;
-- Existing workforce invitations retain their original semantics.
alter function public.nodemere_accept_invitation(uuid,uuid,text) set schema nodemere_private;
revoke all on function nodemere_private.nodemere_accept_invitation(uuid,uuid,text) from public,anon,authenticated,service_role;

create function public.nodemere_accept_invitation(invitation uuid,actor uuid,verified_email text)
returns bigint language plpgsql security definer set search_path='' as $$
declare i public.business_invitations; b public.businesses; h nodemere_private.demo_handoffs;
  resource text; foreign_rows boolean;
begin
  select * into strict i from public.business_invitations where id=invitation;
  if i.role<>'OWNER' then
    return nodemere_private.nodemere_accept_invitation(invitation,actor,verified_email);
  end if;
  select * into strict b from public.businesses where id=i.business_id and prospect_demo for update;
  select * into strict i from public.business_invitations where id=invitation for update;
  select * into strict h from nodemere_private.demo_handoffs where invitation_id=i.id for update;
  if i.accepted_at is not null or i.revoked_at is not null or i.expires_at<=now()
     or h.accepted_by is not null or h.business_id<>b.id or h.generation<>b.demo_generation
     or b.demo_state<>'active' or b.user_id<>h.original_owner or i.invited_by<>b.user_id
     or actor=b.user_id or lower(verified_email) is distinct from i.email
     or not exists(select from auth.users where id=actor and lower(email)=i.email
          and email_confirmed_at is not null and not (raw_app_meta_data ? 'nodemere_demo_rep')
          and not (raw_app_meta_data ? 'nodemere_demo_principal') for share)
     or not nodemere_private.account_active(actor) or not nodemere_private.account_active(b.user_id)
     or nodemere_private.has_mfa(actor) or b.workforce_mfa_required then
    raise exception 'Transfer unavailable';
  end if;
  perform from public.users where id in (actor,b.user_id) order by id for update;
  if exists(select from public.businesses where user_id=actor or (user_id=b.user_id and id<>b.id))
     or exists(select from public.business_memberships where user_id=actor and status='active')
     or exists(select from public.business_memberships where business_id=b.id and status='active' and user_id<>b.user_id)
     or exists(select from public.users where id in (actor,b.user_id) and
       (stripe_customer_id is not null or stripe_subscription_id is not null))
     or exists(select from public.integrations where user_id in (actor,b.user_id))
     or exists(select from public.invoices where user_id in (actor,b.user_id))
     or exists(select from public.payments where user_id in (actor,b.user_id) or business_id=b.id)
     or exists(select from public.call_logs where business_id=b.id and ended_at is null
        and status in ('dispatching','queued','initiated','dialing','ringing','connected','in-progress','in_progress','active','started'))
     or exists(select from public.intercom where business_id=b.id and status in ('connecting','connected','active','in_progress'))
     or exists(select from public.demo_resets where business_id=b.id and outcome='pending')
     or exists(select from nodemere_private.demo_receptionists where business_id=b.id and lease_until>now())
     or exists(select from public.scheduled_call_tasks where business_id=b.id and state in ('queued','running','dispatching'))
     or exists(select from public.business_invitations where business_id=b.id and id<>i.id
             and accepted_at is null and revoked_at is null and expires_at>now()) then
    raise exception 'Workspace has active dependencies';
  end if;
  insert into public.business_memberships(business_id,user_id,role,status) values(b.id,actor,'OWNER','active');
  update public.business_memberships set status='removed' where business_id=b.id and user_id=b.user_id
    and role='OWNER' and status='active';
  if not found then raise exception 'Original owner unavailable'; end if;
  update nodemere_private.demo_handoffs set accepted_by=actor where invitation_id=i.id;
  update public.businesses set user_id=actor where id=b.id;
  -- Only change the data principal. Keep record IDs, links, encrypted content,
  -- historical authors, provider references and the current demo generation.
  foreach resource in array array['account_settings','appointments','call_logs','contracts',
    'created_receptionists','custom_voices','flow_executions','hired_receptionists','intercom',
    'intercom_usage_daily','jobs','nest','people','requests','reviews','scenarios',
    'scheduled_call_tasks','services','audition_creation_usage'] loop
    execute format('select exists(select from public.%I where business_id=$1 and user_id<>$2)',resource)
      into foreign_rows using b.id,b.user_id;
    if foreign_rows then raise exception 'Conflicting owner in %',resource; end if;
    execute format('update public.%I set user_id=$1 where business_id=$2 and user_id=$3',resource)
      using actor,b.id,b.user_id;
  end loop;
  update nodemere_private.demo_preparations set actor=nodemere_accept_invitation.actor
    where business_id=b.id and demo_preparations.actor=b.user_id;
  update public.users set onboarded=true where id=actor;
  update public.users set account_status='disabled' where id=b.user_id;
  update public.business_invitations set accepted_at=now() where id=i.id;
  return b.id;
end $$;
revoke all on function public.nodemere_accept_invitation(uuid,uuid,text) from public,anon,authenticated;
grant execute on function public.nodemere_accept_invitation(uuid,uuid,text) to service_role;
notify pgrst,'reload schema';
commit;
