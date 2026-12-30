-- Isolated, service-role-only account-bound X Lead billing handoffs.
create table if not exists public.nodemere_xlead_proposal_attempts (
  attempt uuid primary key,
  proposal_id uuid not null,
  metadata jsonb not null,
  quote jsonb not null,
  token_hash text unique not null check (token_hash ~ '^[0-9a-f]{64}$'),
  expires_at bigint not null,
  user_id uuid references public.users(id),
  customer_id text,
  price_id text,
  setup_price_id text,
  checkout_id text unique,
  created_at timestamptz not null default now()
);
create index if not exists nodemere_xlead_attempt_proposal on public.nodemere_xlead_proposal_attempts(proposal_id);
create table if not exists public.nodemere_checkout_reservations (
  user_id uuid primary key references public.users(id),
  attempt uuid not null,
  kind text not null check (kind in ('xlead','regular')),
  expires_at bigint not null
);
alter table public.nodemere_xlead_proposal_attempts enable row level security;
alter table public.nodemere_checkout_reservations enable row level security;
revoke all on public.nodemere_xlead_proposal_attempts,public.nodemere_checkout_reservations from public,anon,authenticated;

create or replace function public.nodemere_xlead_proposal_action(p_action text, p_data jsonb)
returns jsonb language plpgsql security definer set search_path=pg_catalog,public as $$
declare
  a public.nodemere_xlead_proposal_attempts%rowtype;
  r public.nodemere_checkout_reservations%rowtype;
  u public.users%rowtype;
  uid uuid;
  aid uuid;
  now_epoch bigint:=extract(epoch from clock_timestamp())::bigint;
  until_epoch bigint;
  verified_email text;
  unavailable constant jsonb := '{"error":"Proposal unavailable.","status":404}';
  conflict constant jsonb := '{"error":"An existing checkout or subscription requires review.","status":409}';
begin
  if p_action='prepare' then
    aid:=(p_data->>'attempt')::uuid;
    perform pg_advisory_xact_lock(hashtextextended(p_data->'metadata'->>'xlead_proposal_id',90217));
    select * into a from public.nodemere_xlead_proposal_attempts where attempt=aid;
    if found then
      if a.metadata<>p_data->'metadata' or a.quote<>p_data->'quote' or a.token_hash<>p_data->>'token_hash' or a.expires_at<>(p_data->>'expires_at')::bigint then return conflict; end if;
      return jsonb_build_object('attempt',a.attempt);
    end if;
    if exists(select 1 from public.nodemere_xlead_proposal_attempts where proposal_id=(p_data->'metadata'->>'xlead_proposal_id')::uuid and (expires_at>now_epoch or user_id is not null)) then return conflict; end if;
    insert into public.nodemere_xlead_proposal_attempts(attempt,proposal_id,metadata,quote,token_hash,expires_at)
      values(aid,(p_data->'metadata'->>'xlead_proposal_id')::uuid,p_data->'metadata',p_data->'quote',p_data->>'token_hash',(p_data->>'expires_at')::bigint);
    return jsonb_build_object('attempt',aid);
  elsif p_action='regular_claim' then
    uid:=(p_data->>'user_id')::uuid; aid:=(p_data->>'attempt')::uuid; until_epoch:=(p_data->>'expires_at')::bigint;
    perform pg_advisory_xact_lock(hashtextextended(uid::text,90218));
    select * into r from public.nodemere_checkout_reservations where user_id=uid;
    if found and (r.kind='xlead' or r.expires_at>now_epoch) then return conflict; end if;
    insert into public.nodemere_checkout_reservations values(uid,aid,'regular',until_epoch)
       on conflict(user_id) do update set attempt=aid,kind='regular',expires_at=until_epoch;
    return jsonb_build_object('ok',true);
  elsif p_action='bind' then
    uid:=(p_data->>'user_id')::uuid;
    perform pg_advisory_xact_lock(hashtextextended(uid::text,90218));
    select * into a from public.nodemere_xlead_proposal_attempts where token_hash=p_data->>'token_hash' for update;
    if not found or a.expires_at<=now_epoch or (a.user_id is not null and a.user_id<>uid) then return unavailable; end if;
    select email into verified_email from auth.users where id=uid and email_confirmed_at is not null;
    if not found or lower(verified_email)<>lower(a.quote->>'email') then return unavailable; end if;
    select * into u from public.users where id=uid for update;
    if not found or coalesce(u.onboarded,false)=false or coalesce(u.account_status,'') in ('closed','disabled','pending_deletion')
       or not exists(select 1 from public.businesses where user_id=uid and is_demo is not true) then return unavailable; end if;
    if a.user_id=uid and a.checkout_id is not null then return to_jsonb(a)-'token_hash'; end if;
    if u.stripe_subscription_id is not null or coalesce(u.plan,'free')<>'free' then return conflict; end if;
    select * into r from public.nodemere_checkout_reservations where user_id=uid;
    if found and r.attempt<>a.attempt and (r.kind='xlead' or r.expires_at>now_epoch) then return conflict; end if;
    if a.expires_at-now_epoch<1800 then return unavailable; end if;
    insert into public.nodemere_checkout_reservations values(uid,a.attempt,'xlead',a.expires_at)
      on conflict(user_id) do update set attempt=a.attempt,kind='xlead',expires_at=a.expires_at;
    update public.nodemere_xlead_proposal_attempts set user_id=uid,customer_id=coalesce(customer_id,u.stripe_customer_id) where attempt=a.attempt returning * into a;
    return to_jsonb(a)-'token_hash';
  elsif p_action in ('verify','bound_subscription') then
    select * into a from public.nodemere_xlead_proposal_attempts where attempt=(p_data->>'attempt')::uuid;
    if not found or a.metadata<>p_data->'metadata' or a.checkout_id is null or (p_action='verify' and a.checkout_id is distinct from p_data->>'checkout_id') or a.user_id is null or a.customer_id is null or a.price_id is null then return conflict; end if;
    return to_jsonb(a)-'token_hash';
  elsif p_action in ('customer','checkout') then
    uid:=(p_data->>'user_id')::uuid; aid:=(p_data->>'attempt')::uuid;
    perform pg_advisory_xact_lock(hashtextextended(uid::text,90218));
    select * into a from public.nodemere_xlead_proposal_attempts where attempt=aid and user_id=uid for update;
    if not found or not exists(select 1 from public.nodemere_checkout_reservations where user_id=uid and attempt=aid and kind='xlead') then return unavailable; end if;
    if p_action='customer' then
      if (a.customer_id is not null and a.customer_id<>p_data->>'customer_id') or (a.price_id is not null and (a.price_id<>p_data->>'price_id' or a.setup_price_id is distinct from p_data->>'setup_price_id')) then return conflict; end if;
      if exists(select 1 from public.users where stripe_customer_id=p_data->>'customer_id' and id<>uid) then return conflict; end if;
      update public.users set stripe_customer_id=p_data->>'customer_id' where id=uid and (stripe_customer_id is null or stripe_customer_id=p_data->>'customer_id');
      if not found then return conflict; end if;
      update public.nodemere_xlead_proposal_attempts set customer_id=p_data->>'customer_id',price_id=p_data->>'price_id',setup_price_id=p_data->>'setup_price_id' where attempt=aid returning * into a;
    else
      if a.customer_id is null or a.price_id is null or (a.checkout_id is not null and a.checkout_id<>p_data->>'checkout_id') then return conflict; end if;
      update public.nodemere_xlead_proposal_attempts set checkout_id=p_data->>'checkout_id' where attempt=aid returning * into a;
    end if;
    return to_jsonb(a)-'token_hash';
  end if;
  return unavailable;
end;
$$;
revoke all on function public.nodemere_xlead_proposal_action(text,jsonb) from public,anon,authenticated;
grant execute on function public.nodemere_xlead_proposal_action(text,jsonb) to service_role;
