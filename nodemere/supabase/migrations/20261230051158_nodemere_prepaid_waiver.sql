-- Audited operator waiver and automatic subminimum forgiveness before provider claim.
-- Stripe USD requires at least 50 cents; never carry a waived amount forward.
alter table public.nodemere_prepaid_overages drop constraint nodemere_prepaid_overages_state_check;
alter table public.nodemere_prepaid_overages add constraint nodemere_prepaid_overages_state_check
 check(state in('pending','unknown','paid','waived','waiver_conflict'));
alter table public.nodemere_prepaid_overages add column waiver_audit jsonb;
alter table public.nodemere_prepaid_overages add constraint nodemere_prepaid_overages_waiver_audit_check
 check ((state in('waived','waiver_conflict'))=(waiver_audit is not null));
create or replace function public.nodemere_prepaid_usage_action(p_action text,p_data jsonb) returns jsonb
language plpgsql security definer set search_path=pg_catalog,public as $$
declare
 u uuid; b bigint; s text; p public.nodemere_prepaid_contracts%rowtype;
 t public.nodemere_prepaid_terms%rowtype; c public.nodemere_prepaid_cycles%rowtype;
 o public.nodemere_prepaid_overages%rowtype; e public.nodemere_prepaid_calls%rowtype;
 st timestamptz; en timestamptz; at_time timestamptz:=coalesce((p_data->>'at')::timestamptz,now());
 ent jsonb; accepted_quote jsonb; accepted_minutes integer; accepted_cap integer; n integer; m integer; dur bigint; used bigint; owed integer; booked integer;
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
   -- Any pre-migration pending amount has not been submitted, so it can be
   -- forgiven before entering the provider path. Unknown is never waived here.
   update public.nodemere_prepaid_overages set state='waived',
     waiver_audit=jsonb_build_object('waived_at',clock_timestamp(),'evidence',jsonb_build_object(
       'method','stripe_usd_minimum','minimum_cents',50,'reason','Increment below Stripe USD minimum; forgiven, no carry-forward'))
     where state='pending' and amount_cents<50;
   return jsonb_build_object('items',coalesce((select jsonb_agg(to_jsonb(x)) from
     (select z.*,y.user_id,y.business_id,x.starts_at as cycle_start,x.ends_at as cycle_end from public.nodemere_prepaid_overages z join public.nodemere_prepaid_contracts y using(subscription_id) join public.nodemere_prepaid_cycles x using(subscription_id,cycle_number) where z.state in('pending','unknown') order by z.id) x),'[]'::jsonb));
 elsif p_action='overage' then
   select to_jsonb(z)||jsonb_build_object('user_id',y.user_id,'business_id',y.business_id,'cycle_start',x.starts_at,'cycle_end',x.ends_at,'idempotency_key','nodemere-prepaid-overage-'||z.id)
   into result from public.nodemere_prepaid_overages z join public.nodemere_prepaid_contracts y using(subscription_id)
     join public.nodemere_prepaid_cycles x using(subscription_id,cycle_number) where z.id=(p_data->>'outbox_id')::bigint;
   if result is null then raise exception 'Unknown overage'; end if;
   return result;
 elsif p_action in('claim','resolve','waive') then
   select * into o from public.nodemere_prepaid_overages where id=(p_data->>'outbox_id')::bigint for update;
   if not found then raise exception 'Unknown overage'; end if;
   if p_action='claim' then
     if o.state<>'pending' or o.amount_cents<50 or exists(select 1 from public.nodemere_prepaid_overages where subscription_id=o.subscription_id and state='unknown')
       or exists(select 1 from public.nodemere_prepaid_overages z join public.nodemere_prepaid_contracts y using(subscription_id)
           join public.nodemere_prepaid_contracts current_contract on current_contract.business_id=y.business_id
           where current_contract.subscription_id=o.subscription_id and z.state='waiver_conflict')
       then raise exception 'Unresolved provider state'; end if;
     update public.nodemere_prepaid_overages set state='unknown' where id=o.id returning * into o;
   elsif p_action='waive' then
     ent:=p_data->'evidence';
     if jsonb_typeof(ent) is distinct from 'object' or ent->'worker_quiesced' is distinct from 'true'::jsonb
       or jsonb_typeof(ent->'principal') is distinct from 'string' or length(trim(ent->>'principal')) not between 1 and 160 or jsonb_typeof(ent->'operator') is distinct from 'string'
       or length(trim(ent->>'operator')) not between 1 and 120 or jsonb_typeof(ent->'reason') is distinct from 'string'
       or length(trim(ent->>'reason')) not between 1 and 500 or jsonb_typeof(ent->'customer_id') is distinct from 'string'
       or ent->>'customer_id' !~ '^cus_[A-Za-z0-9_]+$' then raise exception 'Invalid waiver evidence'; end if;
     if ent->>'method'='void_invoice' then
       if jsonb_typeof(ent->'invoice_id') is distinct from 'string' or ent->>'invoice_id' !~ '^in_[A-Za-z0-9_]+$'
           or ent - array['method','operator','reason','customer_id','invoice_id','principal','worker_quiesced'] <> '{}'::jsonb then raise exception 'Invalid void evidence'; end if;
     elsif ent->>'method'='credited_subminimum' then
       if o.amount_cents>=50 or jsonb_typeof(ent->'invoice_id') is distinct from 'string' or ent->>'invoice_id' !~ '^in_[A-Za-z0-9_]+$'
         or jsonb_typeof(ent->'original_balance_transaction') is distinct from 'string' or ent->>'original_balance_transaction' !~ '^cbtxn_[A-Za-z0-9_]+$'
         or jsonb_typeof(ent->'reversal_balance_transaction') is distinct from 'string' or ent->>'reversal_balance_transaction' !~ '^cbtxn_[A-Za-z0-9_]+$'
         or ent->>'original_balance_transaction'=ent->>'reversal_balance_transaction'
         or ent - array['method','operator','reason','customer_id','invoice_id','principal','worker_quiesced','original_balance_transaction','reversal_balance_transaction'] <> '{}'::jsonb
         then raise exception 'Invalid credited subminimum evidence'; end if;
     elsif ent->>'method'='support_no_invoice' then
       if jsonb_typeof(ent->'support_case') is distinct from 'string' or ent->>'support_case' !~ '^[A-Za-z0-9][A-Za-z0-9._/-]{5,119}$'
          or ent - array['method','operator','reason','customer_id','support_case','principal','worker_quiesced'] <> '{}'::jsonb then raise exception 'Invalid support evidence'; end if;
     else raise exception 'Invalid waiver method'; end if;
     if o.state='waived' and o.waiver_audit->'evidence'=ent then return to_jsonb(o); end if;
     if o.state<>'unknown' then raise exception 'Only unknown charges can be waived'; end if;
     update public.nodemere_prepaid_overages set state='waived',waiver_audit=jsonb_build_object('waived_at',clock_timestamp(),'evidence',ent) where id=o.id returning * into o;
   else
     if p_data->>'state' is distinct from 'paid' or p_data->>'provider_id' is null or p_data->>'provider_id' !~ '^in_[A-Za-z0-9_]+$' then raise exception 'Verified paid provider reference required'; end if;
     if o.state in('paid','waiver_conflict') and o.provider_id=p_data->>'provider_id' then return to_jsonb(o); end if;
     if o.state='waived' then
       update public.nodemere_prepaid_overages set state='waiver_conflict',provider_id=p_data->>'provider_id',
         waiver_audit=waiver_audit||jsonb_build_object('late_paid_at',clock_timestamp()) where id=o.id returning * into o;
       return to_jsonb(o);
     end if;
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
   -- Bind the paid provider evidence to the same immutable proposal/account.
   -- This quote was stored when X Lead sent the accepted order form. Never
   -- derive a newly accepted contract's billing amounts from mutable plans.
   select quote into accepted_quote from public.nodemere_xlead_proposal_attempts
    where attempt=(p_data->>'attempt_id')::uuid and user_id=u
      and checkout_id=p_data->>'checkout_id' and checkout_id is not null;
   if not found or accepted_quote->>'order_form_version' is distinct from '2026-12-30'
     or p_data->>'order_form_version' is distinct from '2026-12-30'
     or lower(accepted_quote->>'plan') is distinct from lower(p_data->>'plan')
     or (accepted_quote->>'months')::integer is distinct from m then raise exception 'Accepted order form unavailable'; end if;
   case lower(p_data->>'plan')
     when 'essentials' then accepted_minutes:=200; accepted_cap:=2500;
     when 'pro' then accepted_minutes:=1000; accepted_cap:=10000;
     when 'ultra' then accepted_minutes:=2500; accepted_cap:=25000;
     else raise exception 'Invalid accepted plan';
   end case;
   ent:=accepted_quote->'overage';
   if ent is distinct from p_data->'overage' or ent is distinct from jsonb_build_object(
     'monthly_minutes',accepted_minutes,'cents_per_excess_minute',30,'monthly_cap_cents',accepted_cap,
     'reset','monthly_anniversary','unused_minutes_carry_forward',false,'round_up',true,
     'billed_separately',true,'saved_payment_method_authorized',true)
     then raise exception 'Accepted monthly usage policy differs'; end if;
   select * into p from public.nodemere_prepaid_contracts where subscription_id=s;
   if p.subscription_id is not null and (p.included_seconds<>accepted_minutes*60 or p.rate_cents<>30 or p.cap_cents<>accepted_cap)
     then raise exception 'Existing prepaid policy differs from accepted order form'; end if;
   select * into t from public.nodemere_prepaid_terms where invoice_id=p_data->>'invoice_id';
   if found then
     if t.subscription_id<>s or t.starts_at<>st or t.ends_at<>en or t.paid_at<>(p_data->>'paid_at')::timestamptz or p.user_id<>u or p.business_id<>b or p.term_months<>m or p.plan<>lower(p_data->>'plan') then raise exception 'Conflicting prepaid invoice'; end if;
     return jsonb_build_object('managed',true,'subscription_id',s);
   end if;
   if p.subscription_id is null then
     perform 1 from public.users where id=u and stripe_subscription_id is null and coalesce(plan,'free')='free' and coalesce(account_status,'') not in ('closed','disabled','pending_deletion') for update;
     if not found then raise exception 'Conflicting current subscription'; end if;
     if en<>public.nodemere_prepaid_boundary(st,m) then raise exception 'Invalid first paid term'; end if;
     insert into public.nodemere_prepaid_contracts values(s,u,b,st,en,m,lower(p_data->>'plan'),
       accepted_minutes::bigint*60,30,accepted_cap,null)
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
       -- Keep waived increments booked. An immutable previously forgiven
       -- amount cannot be carried forward or revived by later call corrections.
       insert into public.nodemere_prepaid_overages(subscription_id,cycle_number,amount_cents,target_cents,state,waiver_audit)
         values(c.subscription_id,c.cycle_number,owed-booked,owed,
           case when owed-booked<50 then 'waived' else 'pending' end,
           case when owed-booked<50 then jsonb_build_object('waived_at',clock_timestamp(),'evidence',jsonb_build_object(
             'method','stripe_usd_minimum','minimum_cents',50,'reason','Increment below Stripe USD minimum; forgiven, no carry-forward')) else null end);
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
   blocked:=exists(select 1 from public.nodemere_prepaid_overages z join public.nodemere_prepaid_contracts y using(subscription_id) where y.business_id=b and z.state not in('paid','waived'));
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
revoke all on function public.nodemere_prepaid_usage_action(text,jsonb) from public,anon,authenticated;
grant execute on function public.nodemere_prepaid_usage_action(text,jsonb) to service_role;
