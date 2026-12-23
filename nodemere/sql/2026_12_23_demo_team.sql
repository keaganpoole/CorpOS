-- Demo workspace invitations, rep identity, and presence. Apply after Phase 7.
begin;
create table public.demo_team_invites (
  id uuid primary key default gen_random_uuid(),
  business_id bigint not null references public.businesses(id),
  email text not null,
  label text not null default '',
  token_hash text not null unique,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null default now()+interval '7 days',
  opened_at timestamptz,
  revoked_at timestamptz,
  joined_at timestamptz,
  rep_id uuid unique,
  photo text,
  last_active_at timestamptz,
  check (email=lower(trim(email))),
  check (length(token_hash)=64)
);
create index demo_team_invites_workspace on public.demo_team_invites(business_id,created_at desc);
alter table public.demo_team_invites enable row level security;
revoke all on public.demo_team_invites from public,anon,authenticated,service_role;

-- Only this invite's confirmed, server-created identity may join its workspace.
-- It can never become a separate business owner or join another workspace.
create function nodemere_private.demo_rep_binding() returns trigger
language plpgsql security definer set search_path='' as $$
declare marker jsonb;
  actor uuid;
begin
  actor := new.user_id;
  select raw_app_meta_data->'nodemere_demo_rep' into marker from auth.users where id=actor;
  if marker is not null then
    if tg_table_name='businesses' then
      raise exception 'Demo representatives cannot create a workspace' using errcode='42501';
    end if;
    if new.business_id::text is distinct from marker->>'business_id' or new.role<>'MANAGER' then
      raise exception 'Demo representative membership is workspace-bound' using errcode='42501';
    end if;
  end if;
  return new;
end $$;
create trigger demo_rep_business_binding before insert or update of user_id on public.businesses
  for each row execute function nodemere_private.demo_rep_binding();
create trigger demo_rep_membership_binding before insert or update of user_id,business_id,role on public.business_memberships
  for each row execute function nodemere_private.demo_rep_binding();

-- One RPC serializes invite and membership mutations; callers never supply a workspace.
create function public.nodemere_demo_team(operation text, actor uuid default null,
  token_digest text default null, target uuid default null, input jsonb default '{}'::jsonb)
returns jsonb language plpgsql security definer set search_path='' as $$
declare
  b public.businesses;
  i public.demo_team_invites;
  manager uuid;
  email_value text;
  stamp timestamptz := now();
  result jsonb;
  auth_email text;
  marker jsonb;
begin
  select * into b from public.businesses where is_demo;
  if b.id is null then return null; end if;
  if operation in ('preview','join') then
    select * into i from public.demo_team_invites where business_id=b.id and token_hash=token_digest for update;
    if i.id is null or i.revoked_at is not null or i.joined_at is not null or i.expires_at<=stamp then return null; end if;
    if operation='preview' then
      update public.demo_team_invites set opened_at=coalesce(opened_at,stamp) where id=i.id;
      return jsonb_build_object('id',i.id,'email',i.email,'business_id',b.id);
    end if;
    select lower(a.email),a.raw_app_meta_data->'nodemere_demo_rep' into auth_email,marker
      from auth.users a where a.id=actor and a.email_confirmed_at is not null;
    if auth_email is distinct from i.email or marker->>'invite_id' is distinct from i.id::text
      or marker->>'business_id' is distinct from b.id::text or actor=b.user_id
      or exists(select from public.businesses where user_id=actor)
      or exists(select from public.business_memberships where user_id=actor) then return null; end if;
    insert into public.users(id,email,full_name,onboarded,plan,subscription_status,terms_of_service)
      values(actor,i.email,input->>'name',true,'ultra','inactive',input->'terms')
      on conflict(id) do update set full_name=excluded.full_name,onboarded=true,plan='ultra',terms_of_service=excluded.terms_of_service;
    insert into public.business_memberships(business_id,user_id,role,status) values(b.id,actor,'MANAGER','active');
    update public.demo_team_invites set opened_at=coalesce(opened_at,stamp),joined_at=stamp,rep_id=actor,photo=input->>'photo' where id=i.id;
    return jsonb_build_object('joined',true);
  end if;
  if operation='presence' then
    update public.demo_team_invites inv set last_active_at=stamp where inv.business_id=b.id and inv.rep_id=actor
      and exists(select from public.business_memberships m where m.business_id=b.id and m.user_id=actor and m.status='active');
    return jsonb_build_object('ok',true);
  end if;
  select owner_id into manager from public.demo_locker where singleton for update;
  if manager is null or manager is distinct from actor or not nodemere_private.account_active(actor) then return null; end if;
  if operation='list' then
    return jsonb_build_object('invites',coalesce((select jsonb_agg(to_jsonb(inv)-'token_hash'-'photo'-'last_active_at' order by created_at desc)
      from public.demo_team_invites inv where inv.business_id=b.id),'[]'::jsonb),
      'reps',coalesce((select jsonb_agg(jsonb_build_object('id',inv.rep_id,'name',u.full_name,'email',inv.email,'photo',inv.photo,
        'joined_at',inv.joined_at,'last_active_at',inv.last_active_at,'enabled',m.status='active',
        'online',m.status='active' and coalesce(inv.last_active_at>stamp-interval '90 seconds',false)) order by inv.joined_at desc)
        from public.demo_team_invites inv join public.users u on u.id=inv.rep_id
        join public.business_memberships m on m.business_id=inv.business_id and m.user_id=inv.rep_id
        where inv.business_id=b.id),'[]'::jsonb));
  elsif operation='invite' then
    email_value := lower(trim(input->>'email'));
    if email_value is null or exists(select from auth.users where lower(email)=email_value) then return null; end if;
    update public.demo_team_invites set revoked_at=stamp where business_id=b.id and email=email_value and joined_at is null and revoked_at is null;
    insert into public.demo_team_invites(business_id,email,label,token_hash)
      values(b.id,email_value,coalesce(input->>'label',''),token_digest) returning * into i;
    return to_jsonb(i)-'token_hash'-'photo';
  elsif operation='revoke' then
    update public.demo_team_invites set revoked_at=stamp where id=target and business_id=b.id and joined_at is null and revoked_at is null;
    if not found then return null; end if;
  elsif operation in ('enable','disable','password') then
    select * into i from public.demo_team_invites where rep_id=target and business_id=b.id for update;
    if i.id is null or target=b.user_id or target=manager then return null; end if;
    perform from public.business_memberships where business_id=b.id and user_id=target and role='MANAGER' for update;
    if not found then return null; end if;
    if operation='password' then return jsonb_build_object('id',target); end if;
    update public.business_memberships set status=case when operation='enable' then 'active' else 'removed' end
      where business_id=b.id and user_id=target and role='MANAGER';
    if operation='disable' then update public.demo_team_invites set last_active_at=null where id=i.id; end if;
  else return null;
  end if;
  return jsonb_build_object('ok',true);
end $$;
revoke all on function public.nodemere_demo_team(text,uuid,text,uuid,jsonb) from public,anon,authenticated;
grant execute on function public.nodemere_demo_team(text,uuid,text,uuid,jsonb) to service_role;
-- Bootstrap one dedicated, non-shared billing principal. The Locker owner
-- remains in their own workspace, and only invited representatives get logins.
create function public.nodemere_create_demo_workspace(actor uuid, principal uuid)
returns bigint language plpgsql security definer set search_path='' as $$
declare bid bigint; principal_email text;
begin
  perform from public.demo_locker where singleton and owner_id=actor for update;
  if not found or not nodemere_private.account_active(actor) or actor=principal
    or exists(select from public.businesses where is_demo) then return null; end if;
  select email into principal_email from auth.users where id=principal and email_confirmed_at is not null
    and raw_app_meta_data->>'nodemere_demo_principal'='true';
  if not found or exists(select from public.businesses where user_id=principal)
    or exists(select from public.business_memberships where user_id=principal) then return null; end if;
  insert into public.users(id,email,full_name,onboarded,plan,subscription_status)
    values(principal,principal_email,'Demo Workspace',true,'ultra','inactive')
    on conflict(id) do update set onboarded=true,plan='ultra',subscription_status='inactive';
  insert into public.businesses(user_id,name,business_timezone,phone,email,address,city,state,zip,about_us,policies,faq,
    workforce_mfa_required,is_demo,demo_generation,demo_state)
    values(principal,'Demo Workspace','UTC',null,null,null,null,null,null,null,null,null,false,true,1,'ready') returning id into bid;
  insert into public.business_memberships(business_id,user_id,role,status) values(bid,principal,'OWNER','active') on conflict do nothing;
  return bid;
end $$;
revoke all on function public.nodemere_create_demo_workspace(uuid,uuid) from public,anon,authenticated;
grant execute on function public.nodemere_create_demo_workspace(uuid,uuid) to service_role;
create or replace function public.nodemere_reserve_audition_creation(
  target_owner uuid, target_business bigint, candidate_id text
) returns integer language plpgsql security invoker set search_path = public as $$
declare
  current_month date := (date_trunc('month', now() at time zone 'UTC'))::date;
  plan_slug text;
  monthly_limit integer;
  used integer;
begin
  if candidate_id is null or length(candidate_id) = 0 or length(candidate_id) > 255 then
    raise exception 'invalid_audition_candidate';
  end if;
  -- Serialize all reservations for this owner, including requests with different candidates.
  perform pg_advisory_xact_lock(hashtextextended(target_owner::text, 20261101));
  if not exists (select 1 from public.businesses where id = target_business and user_id = target_owner) then
    raise exception 'audition_business_not_found';
  end if;
  select lower(coalesce(plan, 'free')) into plan_slug from public.users where id = target_owner;
  if exists(select from public.businesses where id=target_business and user_id=target_owner and is_demo)
    then monthly_limit := null;
  else monthly_limit := case plan_slug when 'essentials' then 5 when 'pro' then 15 when 'ultra' then 15 else 2 end; end if;
  select count(*) into used from public.audition_creation_usage
    where user_id = target_owner and month_start = current_month;
  if exists (select 1 from public.audition_creation_usage
             where user_id = target_owner and business_id = target_business and design_candidate_id = candidate_id) then
    return -1;
  end if;
  if used >= monthly_limit then raise exception 'audition_creation_limit_reached'; end if;
  insert into public.audition_creation_usage (user_id, business_id, design_candidate_id, month_start)
    values (target_owner, target_business, candidate_id, current_month);
  return used + 1;
end $$;

create or replace function public.nodemere_claim_audition_generation(
  target_owner uuid, target_business bigint, generation_id text, candidate_id text
) returns integer language plpgsql security invoker set search_path = public as $$
declare
  current_month date := (date_trunc('month', now() at time zone 'UTC'))::date;
  plan_slug text;
  monthly_limit integer;
  used integer;
  claimed integer;
begin
  if generation_id is null or length(generation_id) = 0 or length(generation_id) > 255
     or candidate_id is null or length(candidate_id) = 0 or length(candidate_id) > 255 then
    raise exception 'invalid_audition_candidate';
  end if;
  perform pg_advisory_xact_lock(hashtextextended(target_owner::text, 20261101));
  if not exists (select 1 from public.businesses where id = target_business and user_id = target_owner) then
    raise exception 'audition_business_not_found';
  end if;
  if exists (select 1 from public.audition_creation_usage
             where user_id = target_owner and business_id = target_business
               and design_candidate_id = candidate_id) then
    return -1;
  end if;
  update public.audition_creation_usage
    set design_candidate_id = candidate_id
    where user_id = target_owner and business_id = target_business
      and design_candidate_id = 'generation:' || generation_id
      and month_start = current_month and state = 'completed';
  get diagnostics claimed = row_count;
  if claimed = 1 then return 1; end if;

  select lower(coalesce(plan, 'free')) into plan_slug from public.users where id = target_owner;
  if exists(select from public.businesses where id=target_business and user_id=target_owner and is_demo)
    then monthly_limit := null;
  else monthly_limit := case plan_slug when 'essentials' then 5 when 'pro' then 15 when 'ultra' then 15 else 2 end; end if;
  select count(*) into used from public.audition_creation_usage
    where user_id = target_owner and month_start = current_month;
  if used >= monthly_limit then raise exception 'audition_creation_limit_reached'; end if;
  insert into public.audition_creation_usage (user_id, business_id, design_candidate_id, month_start)
    values (target_owner, target_business, candidate_id, current_month);
  return used + 1;
end $$;
create or replace function public.nodemere_claim_intercom_turn(
  target_business_id bigint,
  target_user_id uuid,
  target_plan_slug text,
  target_limit_turns integer
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  usage_row public.intercom_usage_daily%rowtype;
  unlimited boolean;
begin
  select coalesce(is_demo,false) into unlimited from public.businesses where id=target_business_id;
  insert into public.intercom_usage_daily (
    business_id,
    user_id,
    usage_date,
    plan_slug,
    turns_used,
    limit_turns
  ) values (
    target_business_id,
    target_user_id,
    current_date,
    target_plan_slug,
    0,
    greatest(target_limit_turns, 0)
  )
  on conflict (business_id, user_id, usage_date) do update
    set plan_slug = excluded.plan_slug,
        limit_turns = excluded.limit_turns,
        updated_at = now()
  returning * into usage_row;

  if not coalesce(unlimited,false) and usage_row.turns_used >= usage_row.limit_turns then
    raise exception 'intercom_limit_reached' using errcode = 'P0001';
  end if;

  update public.intercom_usage_daily
    set turns_used = (case when unlimited then least(turns_used::bigint+1,2147483647)::integer else turns_used+1 end),
        updated_at = now()
    where id = usage_row.id
    returning * into usage_row;

  return jsonb_build_object(
    'id', usage_row.id,
    'turns_used', usage_row.turns_used,
    'limit_turns', usage_row.limit_turns,
    'plan_slug', usage_row.plan_slug,
    'usage_date', usage_row.usage_date
  );
end;
$$;

revoke all on function public.nodemere_claim_intercom_turn(bigint,uuid,text,integer) from public,anon,authenticated;
grant execute on function public.nodemere_claim_intercom_turn(bigint,uuid,text,integer) to service_role;
notify pgrst,'reload schema';
commit;
