alter table public.partner_rewards
    drop constraint if exists partner_rewards_amount_cents_check;

alter table public.partner_rewards
    add constraint partner_rewards_amount_cents_check
    check (amount_cents in (10000, 20000));

create or replace function public.partner_billing_result(
    target uuid,
    lease uuid,
    paid_time timestamptz,
    seconds_paid integer,
    qualified_time timestamptz,
    evidence jsonb,
    keep_lease boolean default false
) returns boolean language plpgsql set search_path = '' as $$
declare
    referral public.partner_referrals;
    reward_plan text;
    reward_amount integer;
begin
    if qualified_time is not null and (
        qualified_time > now()
        or paid_time is null
        or seconds_paid < 2592000
    ) then
        return false;
    end if;

    update public.partner_referrals r set
        paid_at = paid_time,
        paid_seconds = seconds_paid,
        qualified_at = qualified_time,
        billing_checked_at = now(),
        billing_evidence = evidence,
        check_token = case when keep_lease then r.check_token else null end,
        next_check_at = case when keep_lease then r.next_check_at else now() + interval '1 hour' end
    where r.customer_id = target
        and r.check_token = lease
        and r.next_check_at > now()
    returning r.* into referral;

    if not found then return false; end if;

    if paid_time is not null then
        insert into public.partner_email_outbox (customer_id, event)
        values (target, 'subscribed') on conflict do nothing;
    end if;

    if qualified_time is not null
        and qualified_time <= referral.expires_at
        and paid_time >= referral.registered_at
        and qualified_time >= paid_time + interval '720 hours' then
        -- Use the paid interval that contributed the final instant of coverage.
        -- At a plan boundary that is the period ending at qualification.
        select entry.plan into reward_plan
        from jsonb_to_recordset(evidence) as entry(
            plan text, "start" timestamptz, "end" timestamptz, paid_at timestamptz, invoice text
        )
        where entry.plan in ('essentials', 'pro', 'ultra')
            and greatest(entry."start", entry.paid_at, referral.registered_at) < qualified_time
            and entry."end" >= qualified_time
        order by greatest(entry."start", entry.paid_at, referral.registered_at), entry."end", entry.invoice, entry.plan
        limit 1;

        if reward_plan is null then
            raise exception 'Qualifying referral has no eligible paid plan';
        end if;

        reward_amount := case
            when reward_plan = 'essentials' then 10000
            when reward_plan in ('pro', 'ultra') then 20000
        end;

        insert into public.partner_rewards (customer_id, amount_cents, status)
        values (target, reward_amount, 'ready')
        on conflict (customer_id) do update
            set status = 'ready'
            where partner_rewards.status = 'held';

        insert into public.partner_email_outbox (customer_id, event)
        values (target, 'qualified') on conflict do nothing;
    else
        update public.partner_rewards set status = 'held'
        where customer_id = target and status in ('ready', 'owed');
        if found then
            insert into public.partner_reward_events (customer_id, action, note)
            values (target, 'hold', 'Updated billing evidence no longer supports eligibility.');
        end if;
    end if;
    return true;
end;
$$;

revoke all on function public.partner_billing_result(
    uuid, uuid, timestamptz, integer, timestamptz, jsonb, boolean
) from public, anon, authenticated;

grant execute on function public.partner_billing_result(
    uuid, uuid, timestamptz, integer, timestamptz, jsonb, boolean
) to service_role;
