-- Empty demo profiles must bypass plaintext defaults by explicitly using NULL.
create or replace function public.nodemere_enroll_prospect(actor uuid, login_email text)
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
  insert into public.businesses(user_id,name,business_timezone,about_us,policies,faq,workforce_mfa_required,
      is_demo,prospect_demo,demo_generation,demo_state)
    values(principal,'Demo','UTC',null,null,null,false,true,true,1,'ready') returning id into bid;
  insert into public.business_memberships(business_id,user_id,role,status)
    values(bid,principal,'OWNER','active') on conflict do nothing;
  -- A newly provisioned empty workspace has the same readiness as a cleared one.
  insert into public.demo_resets(business_id,generation,requested_by,decided_by,decided_at,outcome)
    values(bid,0,actor,actor,now(),'completed');
  return bid;
end $$;
