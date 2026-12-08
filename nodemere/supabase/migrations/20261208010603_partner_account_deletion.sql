-- Keep retired public codes reserved without retaining an account association.
create table public.partner_retired_referral_codes (code text primary key);
alter table public.partner_retired_referral_codes enable row level security;
revoke all on public.partner_retired_referral_codes from public, anon, authenticated;
grant select on public.partner_retired_referral_codes to service_role;

-- Paid referrals remain available for reconciliation and duplicate prevention.
alter table public.partner_referrals alter column partner_id drop not null;

-- Prevent a concurrent request authenticated just before deletion from
-- re-creating the old partner profile without its Auth user.
alter table public.partner_accounts
    add constraint partner_accounts_auth_user_fk foreign key (id) references auth.users(id) not valid;

create function public.partner_account_has_unpaid_rewards(owner uuid)
returns boolean language sql stable set search_path = '' as $$
    select exists (
        select 1
        from public.partner_referrals r
        join public.partner_rewards w using (customer_id)
        where r.partner_id = owner and w.status in ('ready', 'owed', 'held')
    );
$$;

revoke all on function public.partner_account_has_unpaid_rewards(uuid) from public, anon, authenticated;
grant execute on function public.partner_account_has_unpaid_rewards(uuid) to service_role;

create or replace function public.partner_assign_short_code()
returns trigger language plpgsql set search_path = '' as $$
begin
    -- Serialize allocation so simultaneous signups cannot pick the same number.
    perform pg_advisory_xact_lock(hashtextextended('public.partner_accounts.short_code', 0));

    -- A retried account insert keeps its original assignment, even at capacity.
    select p.short_code into new.short_code from public.partner_accounts p where p.id = new.id;
    if found then return new; end if;

    select candidate::text into new.short_code
    from generate_series(1000, 9999) as candidate
    where not exists (select 1 from public.partner_accounts p where p.short_code = candidate::text)
      and not exists (select 1 from public.partner_retired_referral_codes r where r.code = candidate::text)
    order by random() limit 1;
    if new.short_code is null then
        raise exception using errcode = 'P9000', message = 'No four-digit referral codes are available';
    end if;
    return new;
end;
$$;

create or replace function public.partner_set_referral_slug(owner uuid, requested_slug text)
returns text language plpgsql set search_path = '' as $$
declare
    payout text;
    changes smallint;
    alias_owner uuid;
begin
    -- Serialize edits from the same account and preserve the payout setup gate.
    select payout_contact, referral_link_changes into payout, changes
    from public.partner_accounts where id = owner for update;
    if not found or nullif(btrim(payout), '') is null then
        return 'payout_required';
    end if;

    if exists (select 1 from public.partner_referral_aliases
               where partner_id = owner and is_current and slug = requested_slug) then
        return 'saved';
    end if;
    if changes >= 5 then
        return 'limit_reached';
    end if;

    if exists (select 1 from public.partner_retired_referral_codes where code = requested_slug) then
        return 'unavailable';
    end if;

    insert into public.partner_referral_aliases (slug, partner_id)
    values (requested_slug, owner) on conflict (slug) do nothing;
    select partner_id into alias_owner from public.partner_referral_aliases where slug = requested_slug;
    if alias_owner is distinct from owner
       or exists (select 1 from public.partner_retired_referral_codes where code = requested_slug) then
        delete from public.partner_referral_aliases
        where slug = requested_slug and partner_id = owner and not is_current;
        return 'unavailable';
    end if;

    update public.partner_referral_aliases set is_current = false
    where partner_id = owner and is_current and slug <> requested_slug;
    update public.partner_referral_aliases set is_current = true
    where slug = requested_slug and partner_id = owner;
    update public.partner_accounts set referral_link_changes = changes + 1 where id = owner;
    return 'saved';
end;
$$;

create schema partner_internal;
revoke all on schema partner_internal from public, anon, authenticated;

create function partner_internal.cleanup_deleted_auth_user()
returns trigger language plpgsql security definer set search_path = '' as $$
declare
    account public.partner_accounts;
begin
    if old.role is distinct from 'nodemere_partner' then
        return old;
    end if;

    select * into account from public.partner_accounts where id = old.id for update;
    if not found then
        return old;
    end if;

    -- Reconciliation locks the referral before updating its reward. Take those
    -- same locks before checking the balance and deleting the account.
    perform 1 from public.partner_referrals where partner_id = old.id
    order by customer_id for update;
    perform 1 from public.partner_rewards w
    join public.partner_referrals r using (customer_id)
    where r.partner_id = old.id order by w.customer_id for update of w;

    if public.partner_account_has_unpaid_rewards(old.id) then
        raise exception using errcode = 'P0001', message = 'Partner account has an unresolved reward';
    end if;

    insert into public.partner_retired_referral_codes(code)
    select account.short_code
    union select account.code
    union select slug from public.partner_referral_aliases where partner_id = old.id
    on conflict do nothing;

    delete from public.partner_email_outbox o using public.partner_referrals r
    where r.customer_id = o.customer_id and r.partner_id = old.id;

    delete from public.partner_reward_events e using public.partner_referrals r, public.partner_rewards w
    where r.customer_id = e.customer_id and w.customer_id = e.customer_id
      and r.partner_id = old.id and w.status <> 'paid';

    delete from public.partner_rewards w using public.partner_referrals r
    where r.customer_id = w.customer_id and r.partner_id = old.id and w.status <> 'paid';

    update public.partner_reward_events e set note = null
    from public.partner_referrals r
    where r.customer_id = e.customer_id and r.partner_id = old.id;

    update public.partner_referrals r
    set partner_id = null, billing_evidence = '[]', check_token = null
    from public.partner_rewards w
    where w.customer_id = r.customer_id and w.status = 'paid' and r.partner_id = old.id;

    delete from public.partner_referrals where partner_id = old.id;
    update public.partner_reward_events set actor_id = null where actor_id = old.id;
    delete from public.partner_clicks where partner_id = old.id;
    delete from public.partner_visitors where partner_id = old.id;
    delete from public.partner_click_limits where partner_id = old.id;
    delete from public.partner_admins where partner_id = old.id;
    delete from public.partner_accounts where id = old.id;
    return old;
end;
$$;

revoke all on function partner_internal.cleanup_deleted_auth_user() from public, anon, authenticated;

create trigger partner_cleanup_before_auth_delete
before delete on auth.users
for each row when (old.role = 'nodemere_partner')
execute function partner_internal.cleanup_deleted_auth_user();
