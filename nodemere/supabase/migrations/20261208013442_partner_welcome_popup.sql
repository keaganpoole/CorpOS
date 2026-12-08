-- Match the main dashboard's account-level popups.<name>.shown structure.
alter table public.partner_accounts
    add column popups jsonb not null default '{}'::jsonb
    check (jsonb_typeof(popups) = 'object');

create function public.partner_claim_welcome_popup(owner uuid)
returns boolean language plpgsql set search_path = '' as $$
begin
    update public.partner_accounts
    set popups = jsonb_set(
        popups,
        '{welcome_popup}',
        coalesce(popups -> 'welcome_popup', '{}'::jsonb)
            || jsonb_build_object('type', 'gasp', 'shown', true, 'shown_at', now())
    )
    where id = owner
        and btrim(payout_contact) = ''
        and (popups #>> '{welcome_popup,shown}') is distinct from 'true';

    return found;
end;
$$;

revoke all on function public.partner_claim_welcome_popup(uuid) from public, anon, authenticated;
grant execute on function public.partner_claim_welcome_popup(uuid) to service_role;
