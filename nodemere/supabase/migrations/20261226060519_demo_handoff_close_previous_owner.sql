begin;
create or replace function public.nodemere_accept_invitation(invitation uuid,actor uuid,verified_email text)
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
  update public.users set account_status='closed',closed_at=now() where id=b.user_id;
  update public.business_invitations set accepted_at=now() where id=i.id;
  return b.id;
end $$;
revoke all on function public.nodemere_accept_invitation(uuid,uuid,text) from public,anon,authenticated;
grant execute on function public.nodemere_accept_invitation(uuid,uuid,text) to service_role;
notify pgrst,'reload schema';
commit;
