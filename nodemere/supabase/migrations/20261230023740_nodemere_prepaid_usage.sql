-- Monthly prepaid X Lead contract usage, isolated from regular subscription billing.
create table public.nodemere_prepaid_contracts(
  subscription_id text primary key,
  user_id uuid not null references public.users(id),
  business_id bigint not null references public.businesses(id),
  anchor timestamptz not null,
  paid_through timestamptz not null,
  term_months integer not null check(term_months in(3,6,12)),
  plan text not null check(plan in('essentials','pro','ultra')),
  included_seconds bigint not null check(included_seconds>0),
  rate_cents integer not null check(rate_cents>0),
  cap_cents integer not null check(cap_cents>0),
  ended_at timestamptz,
  check(paid_through>anchor)
);
create unique index nodemere_prepaid_active_business on public.nodemere_prepaid_contracts(business_id) where ended_at is null;
create table public.nodemere_prepaid_terms(
  invoice_id text primary key,
  subscription_id text not null references public.nodemere_prepaid_contracts(subscription_id),
  starts_at timestamptz not null,
  ends_at timestamptz not null,
  paid_at timestamptz not null,
  unique(subscription_id,starts_at),check(ends_at>starts_at)
);
create table public.nodemere_prepaid_cycles(
  subscription_id text not null references public.nodemere_prepaid_contracts(subscription_id),
  cycle_number integer not null check(cycle_number>=0),
  starts_at timestamptz not null,
  ends_at timestamptz not null,
  closed_at timestamptz,
  primary key(subscription_id,cycle_number),
  unique(subscription_id,starts_at),check(ends_at>starts_at)
);
create table public.nodemere_prepaid_calls(
  business_id bigint not null references public.businesses(id),
  call_id text not null,
  started_at timestamptz not null,
  duration_seconds bigint not null check(duration_seconds>=0),
  primary key(business_id,call_id)
);
create table public.nodemere_prepaid_overages(
  id bigint generated always as identity primary key,
  subscription_id text not null,
  cycle_number integer not null,
  amount_cents integer not null check(amount_cents>0),
  target_cents integer not null check(target_cents>=amount_cents),
  state text not null default 'pending' check(state in('pending','unknown','paid')),
  provider_id text unique,
  created_at timestamptz not null default now(),
  foreign key(subscription_id,cycle_number) references public.nodemere_prepaid_cycles(subscription_id,cycle_number),
  unique(subscription_id,cycle_number,target_cents)
);
alter table public.nodemere_prepaid_contracts enable row level security;
alter table public.nodemere_prepaid_terms enable row level security;
alter table public.nodemere_prepaid_cycles enable row level security;
alter table public.nodemere_prepaid_calls enable row level security;
alter table public.nodemere_prepaid_overages enable row level security;
revoke all on public.nodemere_prepaid_contracts,public.nodemere_prepaid_terms,public.nodemere_prepaid_cycles,public.nodemere_prepaid_calls,public.nodemere_prepaid_overages from public,anon,authenticated;
revoke all on sequence public.nodemere_prepaid_overages_id_seq from public,anon,authenticated;

-- Calculate each boundary directly from the original UTC anchor (not the
-- preceding clamped date, which would permanently drift after February).
create function public.nodemere_prepaid_boundary(a timestamptz,n integer) returns timestamptz
language sql immutable strict set search_path=pg_catalog as $$
select ((a at time zone 'UTC') + make_interval(months=>n)) at time zone 'UTC'
$$;
create function public.nodemere_prepaid_used(s text,n integer) returns bigint
language sql stable set search_path=pg_catalog,public as $$
select coalesce(sum(greatest(0,
  least(e.duration_seconds, floor(extract(epoch from least(c.ends_at,coalesce(p.ended_at,c.ends_at))-e.started_at))::bigint)
  - greatest(0,floor(extract(epoch from c.starts_at-e.started_at))::bigint)
)),0)::bigint
from public.nodemere_prepaid_cycles c join public.nodemere_prepaid_contracts p using(subscription_id)
left join public.nodemere_prepaid_calls e on e.business_id=p.business_id and e.started_at<c.ends_at
and e.started_at+make_interval(secs=>e.duration_seconds)>c.starts_at
where c.subscription_id=s and c.cycle_number=n
$$;
-- Secondary dashboard mirror only; ledger remains source of truth.
create function public.nodemere_prepaid_mirror(uid uuid,bid bigint) returns void
language sql set search_path=pg_catalog,public as $$
update public.businesses b set
 current_cycle_started_at=x.starts_at,current_cycle_ends_at=x.ends_at,
 current_cycle_included_seconds=p.included_seconds,
 current_cycle_used_seconds=public.nodemere_prepaid_used(x.subscription_id,x.cycle_number),
 current_cycle_overage_seconds=greatest(0,public.nodemere_prepaid_used(x.subscription_id,x.cycle_number)-p.included_seconds)
from public.nodemere_prepaid_contracts p join public.users u on u.id=p.user_id and u.stripe_subscription_id=p.subscription_id
join public.nodemere_prepaid_cycles x on x.subscription_id=p.subscription_id
where b.id=p.business_id and u.subscription_status='active'
 and (uid is null or u.id=uid) and (bid is null or b.id=bid)
 and x.starts_at<=now() and x.ends_at>now() and (p.ended_at is null or p.ended_at>now())
$$;
create function public.nodemere_prepaid_usage_action(p_action text,p_data jsonb) returns jsonb
language plpgsql security definer set search_path=pg_catalog,public as $$
declare
 u uuid; b bigint; s text; p public.nodemere_prepaid_contracts%rowtype;
 t public.nodemere_prepaid_terms%rowtype; c public.nodemere_prepaid_cycles%rowtype;
 o public.nodemere_prepaid_overages%rowtype; e public.nodemere_prepaid_calls%rowtype;
 st timestamptz; en timestamptz; at_time timestamptz:=coalesce((p_data->>'at')::timestamptz,now());
 ent jsonb; n integer; m integer; dur bigint; used bigint; owed integer; booked integer;
 blocked boolean; reason text; result jsonb;
begin
 -- One lock covers ingestion, closing, activation and settlement; no provider
 -- call is made inside the transaction. Claimed charges are UNKNOWN until verified.
 perform pg_advisory_xact_lock(hashtextextended('nodemere-prepaid-usage-v1',0));
 if p_action='has_history' then
   return jsonb_build_object('has_history',exists(select 1 from public.nodemere_prepaid_contracts where user_id=(p_data->>'user_id')::uuid and business_id=(p_data->>'business_id')::bigint and (p_data->>'at' is null or (anchor<=(p_data->>'at')::timestamptz and (ended_at is null or ended_at>(p_data->>'at')::timestamptz)))));
 elsif p_action='recognize' then
   select * into p from public.nodemere_prepaid_contracts where subscription_id=p_data->>'subscription_id';
   if not found then return jsonb_build_object('managed',false); end if;
   return to_jsonb(p)||jsonb_build_object('managed',true);
 elsif p_action='pending' then
   return jsonb_build_object('items',coalesce((select jsonb_agg(to_jsonb(x)) from
     (select z.*,y.user_id,y.business_id,x.starts_at as cycle_start,x.ends_at as cycle_end from public.nodemere_prepaid_overages z join public.nodemere_prepaid_contracts y using(subscription_id) join public.nodemere_prepaid_cycles x using(subscription_id,cycle_number) where z.state in('pending','unknown') order by z.id) x),'[]'::jsonb));
 elsif p_action='overage' then
   select to_jsonb(z)||jsonb_build_object('user_id',y.user_id,'business_id',y.business_id,'cycle_start',x.starts_at,'cycle_end',x.ends_at,'idempotency_key','nodemere-prepaid-overage-'||z.id)
   into result from public.nodemere_prepaid_overages z join public.nodemere_prepaid_contracts y using(subscription_id)
     join public.nodemere_prepaid_cycles x using(subscription_id,cycle_number) where z.id=(p_data->>'outbox_id')::bigint;
   if result is null then raise exception 'Unknown overage'; end if;
   return result;
 elsif p_action in('claim','resolve') then
   select * into o from public.nodemere_prepaid_overages where id=(p_data->>'outbox_id')::bigint for update;
   if not found then raise exception 'Unknown overage'; end if;
   if p_action='claim' then
     if o.state<>'pending' or exists(select 1 from public.nodemere_prepaid_overages where subscription_id=o.subscription_id and state='unknown') then raise exception 'Unresolved provider state'; end if;
     update public.nodemere_prepaid_overages set state='unknown' where id=o.id returning * into o;
   else
     if p_data->>'state' is distinct from 'paid' or nullif(p_data->>'provider_id','') is null then raise exception 'Verified paid provider reference required'; end if;
     if o.state='paid' and o.provider_id=p_data->>'provider_id' then return to_jsonb(o); end if;
     if o.state<>'unknown' then raise exception 'Charge not claimed'; end if;
     update public.nodemere_prepaid_overages set state='paid',provider_id=p_data->>'provider_id' where id=o.id returning * into o;
   end if;
   return to_jsonb(o)||jsonb_build_object('idempotency_key','nodemere-prepaid-overage-'||o.id);
 end if;
 u:=(p_data->>'user_id')::uuid; b:=(p_data->>'business_id')::bigint; s:=p_data->>'subscription_id';
 if p_action='activate' then
   st:=(p_data->>'period_start')::timestamptz; en:=(p_data->>'period_end')::timestamptz;
   m:=(p_data->>'term_months')::integer;
   if s is null or s !~ '^sub_' or p_data->>'invoice_id' is null or p_data->>'invoice_id' !~ '^in_' or p_data->>'paid_at' is null or st is null or en is null or m is null or m not in(3,6,12)
     or not exists(select 1 from public.businesses where id=b and user_id=u and is_demo is not true) then raise exception 'Invalid prepaid contract'; end if;
   select * into p from public.nodemere_prepaid_contracts where subscription_id=s;
   select * into t from public.nodemere_prepaid_terms where invoice_id=p_data->>'invoice_id';
   if found then
     if t.subscription_id<>s or t.starts_at<>st or t.ends_at<>en or t.paid_at<>(p_data->>'paid_at')::timestamptz or p.user_id<>u or p.business_id<>b or p.term_months<>m or p.plan<>lower(p_data->>'plan') then raise exception 'Conflicting prepaid invoice'; end if;
     return jsonb_build_object('managed',true,'subscription_id',s);
   end if;
   if p.subscription_id is null then
     perform 1 from public.users where id=u and stripe_subscription_id is null and coalesce(plan,'free')='free' and coalesce(account_status,'') not in ('closed','disabled','pending_deletion') for update;
     if not found then raise exception 'Conflicting current subscription'; end if;
     if en<>public.nodemere_prepaid_boundary(st,m) then raise exception 'Invalid first paid term'; end if;
     select entitlements into ent from public.plans where slug=lower(p_data->>'plan');
     if ent is null or ent->>'overage_enabled' is distinct from 'true' then raise exception 'Paid plan policy unavailable'; end if;
     insert into public.nodemere_prepaid_contracts values(s,u,b,st,en,m,lower(p_data->>'plan'),
       (ent->>'included_call_minutes')::bigint*60,(ent->>'overage_price_per_minute_cents')::integer,(ent->>'overage_cap_cents')::integer,null)
       returning * into p;
     n:=0;
   else
     if p.user_id<>u or p.business_id<>b or p.term_months<>m or p.plan<>lower(p_data->>'plan') or p.ended_at is not null or st<>p.paid_through then raise exception 'Conflicting prepaid renewal'; end if;
     perform 1 from public.users where id=u and (stripe_subscription_id=s or (stripe_subscription_id is null and coalesce(plan,'free')='free')) and coalesce(account_status,'') not in ('closed','disabled','pending_deletion') for update;
     if not found then raise exception 'Conflicting current subscription'; end if;
     select max(cycle_number)+1 into n from public.nodemere_prepaid_cycles where subscription_id=s;
     if en<>public.nodemere_prepaid_boundary(p.anchor,n+m) then raise exception 'Invalid renewal boundary'; end if;
     update public.nodemere_prepaid_contracts set paid_through=en where subscription_id=s;
   end if;
   insert into public.nodemere_prepaid_terms values(p_data->>'invoice_id',s,st,en,(p_data->>'paid_at')::timestamptz);
   insert into public.nodemere_prepaid_cycles(subscription_id,cycle_number,starts_at,ends_at)
   select s,i,public.nodemere_prepaid_boundary(p.anchor,i),public.nodemere_prepaid_boundary(p.anchor,i+1)
   from generate_series(n,n+m-1) i;
   if en>now() then
     update public.users set stripe_subscription_id=s,plan=p.plan,subscription_status='active',source='sales',
       billing_period=case m when 3 then 'quarterly' when 6 then 'semiannual' else 'yearly' end,
       months_subscribed=n+m,trial_start_date=null,trial_end_date=null,started_trial=false,
       card_retries=0,log=null where id=u;
   end if;
   perform public.nodemere_prepaid_mirror(u,b);
   return jsonb_build_object('managed',true,'subscription_id',s);
 end if;
 if p_action='cancel' then
   select * into p from public.nodemere_prepaid_contracts where subscription_id=s and user_id=u;
   if not found then return jsonb_build_object('managed',false); end if;
   en:=(p_data->>'ended_at')::timestamptz;
   if en is null or en<p.anchor or (p.ended_at is not null and p.ended_at<>en) then raise exception 'Invalid prepaid cancellation'; end if;
   -- A retroactive cancellation may not reverse already booked provider charges.
   if exists(select 1 from public.nodemere_prepaid_cycles x where x.subscription_id=s and x.closed_at is not null and x.ends_at>en) then raise exception 'Retroactive cancellation requires reconciliation'; end if;
   update public.nodemere_prepaid_contracts set ended_at=en where subscription_id=s;
   update public.users set stripe_subscription_id=null,plan='free',subscription_status='canceled',source=null,billing_period=null,started_trial=false where id=u and stripe_subscription_id=s;
   b:=p.business_id;
 end if;
 if p_action='record' then
   st:=(p_data->>'started_at')::timestamptz; dur:=(p_data->>'duration_seconds')::bigint;
   if not exists(select 1 from public.nodemere_prepaid_contracts where user_id=u and business_id=b and anchor<=st+make_interval(secs=>dur) and (ended_at is null or ended_at>st)) then return jsonb_build_object('managed',false); end if;
   if nullif(p_data->>'call_id','') is null or dur is null or dur<0 or dur>86400 or st is null then raise exception 'Invalid call usage'; end if;
   select * into e from public.nodemere_prepaid_calls where business_id=b and call_id=p_data->>'call_id';
   if found and e.started_at<>st then raise exception 'Conflicting call timestamp'; end if;
   insert into public.nodemere_prepaid_calls values(b,p_data->>'call_id',st,dur)
   on conflict(business_id,call_id) do update set duration_seconds=greatest(nodemere_prepaid_calls.duration_seconds,excluded.duration_seconds);
 end if;
 if p_action in('close','record','cancel') then
   -- Revisit closed cycles too: a late/cumulative call can create an additional
   -- capped delta, never overwrite an amount already handed to the provider.
   for c in select x.* from public.nodemere_prepaid_cycles x join public.nodemere_prepaid_contracts y using(subscription_id)
     where (u is null or y.user_id=u) and (b is null or y.business_id=b)
       and least(x.ends_at,coalesce(y.ended_at,x.ends_at))<=at_time
       and x.starts_at<coalesce(y.ended_at,x.ends_at)
   loop
     select * into p from public.nodemere_prepaid_contracts where subscription_id=c.subscription_id;
     used:=public.nodemere_prepaid_used(c.subscription_id,c.cycle_number);
     owed:=least(p.cap_cents,ceil(greatest(0,used-p.included_seconds)/60.0)*p.rate_cents)::integer;
     select coalesce(sum(amount_cents),0) into booked from public.nodemere_prepaid_overages where subscription_id=c.subscription_id and cycle_number=c.cycle_number;
     if owed>booked then
       insert into public.nodemere_prepaid_overages(subscription_id,cycle_number,amount_cents,target_cents)
         values(c.subscription_id,c.cycle_number,owed-booked,owed);
     end if;
     update public.nodemere_prepaid_cycles set closed_at=coalesce(closed_at,at_time) where subscription_id=c.subscription_id and cycle_number=c.cycle_number;
   end loop;
   perform public.nodemere_prepaid_mirror(u,b);
   if p_action<>'record' then return jsonb_build_object('ok',true); end if;
   return jsonb_build_object('managed',true);
 end if;
 if p_action='snapshot' then
   select * into p from public.nodemere_prepaid_contracts where user_id=u and business_id=b and anchor<=at_time and (ended_at is null or ended_at>at_time) order by anchor desc limit 1;
   if not found then
     if exists(select 1 from public.nodemere_prepaid_contracts where user_id=u and business_id=b and ended_at is null) then raise exception 'Prepaid coverage unavailable'; end if;
     return jsonb_build_object('managed',false);
   end if;
   select * into c from public.nodemere_prepaid_cycles where subscription_id=p.subscription_id and starts_at<=at_time and ends_at>at_time;
   if not found then raise exception 'Paid prepaid term expired'; end if;
   used:=public.nodemere_prepaid_used(c.subscription_id,c.cycle_number);
   owed:=least(p.cap_cents,ceil(greatest(0,used-p.included_seconds)/60.0)*p.rate_cents)::integer;
   blocked:=exists(select 1 from public.nodemere_prepaid_overages z join public.nodemere_prepaid_contracts y using(subscription_id) where y.business_id=b and z.state<>'paid');
   -- A past cycle not yet closed must also prevent new calls from silently
   -- spending into a new allowance before its overage obligation is created.
   blocked:=blocked or exists(select 1 from public.nodemere_prepaid_cycles where subscription_id=p.subscription_id and ends_at<=at_time and closed_at is null);
   return jsonb_build_object('managed',true,'subscription_id',p.subscription_id,'plan',p.plan,
     'period_start',c.starts_at,'period_end',c.ends_at,'included_seconds',p.included_seconds,'used_seconds',used,
     'overage_seconds',greatest(0,used-p.included_seconds),'overage_price_per_minute_cents',p.rate_cents,
     'overage_cap_cents',p.cap_cents,'estimated_overage_amount_cents',owed,
     'overage_limit_reached',owed>=p.cap_cents,'billing_blocked',blocked);
 end if;
 raise exception 'Unknown prepaid usage operation';
end
$$;
revoke all on function public.nodemere_prepaid_boundary(timestamptz,integer),public.nodemere_prepaid_used(text,integer),public.nodemere_prepaid_mirror(uuid,bigint),public.nodemere_prepaid_usage_action(text,jsonb) from public,anon,authenticated;
grant execute on function public.nodemere_prepaid_usage_action(text,jsonb) to service_role;







