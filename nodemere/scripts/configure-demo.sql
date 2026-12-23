-- Operator-only psql script. No passwords, IDs or email addresses in source.
-- Supply owner_email to bind the owner. Supplying both demo_login and
-- demo_business_id also designates a dedicated, empty workspace.
\set ON_ERROR_STOP on
begin;
select set_config('nodemere.setup_owner', :'owner_email', true) as owner_input \gset
\if :{?demo_login}
select set_config('nodemere.setup_demo', :'demo_login', true) as demo_input,
       set_config('nodemere.setup_business', :'demo_business_id', true) as business_input \gset
\endif
do $setup$
declare
  admin_id uuid;
  rep_id uuid;
  target bigint := nullif(current_setting('nodemere.setup_business',true),'')::bigint;
begin
  select a.id into strict admin_id from auth.users a join public.users u on u.id=a.id
    where lower(a.email)=lower(current_setting('nodemere.setup_owner')) and a.email_confirmed_at is not null
      and coalesce(u.account_status,'active') not in ('disabled','pending_deletion','closed');
  if exists(select 1 from public.businesses where user_id=admin_id and is_demo) then
    raise exception 'Owner must be separate';
  end if;
  insert into public.demo_locker(owner_id) values(admin_id) on conflict(singleton) do nothing;
  if not exists(select from public.demo_locker where owner_id=admin_id) then
    raise exception 'Locker already belongs to another owner';
  end if;
  if target is null then return; end if;

  select a.id into strict rep_id from auth.users a join public.users u on u.id=a.id
    where lower(a.email)=lower(current_setting('nodemere.setup_demo')) and a.email_confirmed_at is not null
      and coalesce(u.account_status,'active') not in ('disabled','pending_deletion','closed')
      and u.stripe_subscription_id is null and u.stripe_customer_id is null;
  perform from public.businesses where user_id=rep_id and id=target and not is_demo for update;
  if not found or rep_id=admin_id
    or exists(select from public.businesses where user_id=rep_id and id<>target)
    or not exists(select from public.business_memberships where business_id=target and user_id=rep_id and status='active' and role='OWNER')
    or exists(select from public.business_memberships where business_id=target and user_id<>rep_id and status='active')
    or exists(select from public.integrations where user_id=rep_id)
    or exists(select from public.invoices where user_id=rep_id)
    or exists(select from public.payments where user_id=rep_id or business_id=target)
    or exists(select from public.people where business_id=target)
    or exists(select from public.services where business_id=target)
    or exists(select from public.staff where business_id=target)
    or exists(select from public.appointments where business_id=target)
    or exists(select from public.intercom where business_id=target)
    or exists(select from public.call_logs where business_id=target)
    or exists(select from public.scenarios where business_id=target)
    or exists(select from public.scheduled_call_tasks where business_id=target)
    or exists(select from public.hired_receptionists where business_id=target)
    or exists(select from public.created_receptionists where business_id=target)
  then raise exception 'Use a separate new, empty, unbilled business'; end if;
  update public.businesses set is_demo=true where id=target and user_id=rep_id;
end $setup$;
commit;
