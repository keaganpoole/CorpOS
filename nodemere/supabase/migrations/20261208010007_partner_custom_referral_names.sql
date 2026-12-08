alter table public.partner_accounts
    add column referral_link_changes smallint not null default 0
    check (referral_link_changes between 0 and 5);

create table public.partner_referral_aliases (
    slug text primary key check (
        char_length(slug) between 3 and 24
        and slug ~ '^[a-z][a-z0-9]*(-[a-z0-9]+)*$'
        and slug !~ '^[a-f0-9]{12}$'
    ),
    partner_id uuid not null references public.partner_accounts(id) on delete cascade,
    is_current boolean not null default false
);

create unique index partner_referral_aliases_one_current
    on public.partner_referral_aliases (partner_id) where is_current;

alter table public.partner_referral_aliases enable row level security;
revoke all on public.partner_referral_aliases from public, anon, authenticated;
grant select, insert, update on public.partner_referral_aliases to service_role;

create function public.partner_set_referral_slug(owner uuid, requested_slug text)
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

    insert into public.partner_referral_aliases (slug, partner_id)
    values (requested_slug, owner) on conflict (slug) do nothing;
    select partner_id into alias_owner from public.partner_referral_aliases where slug = requested_slug;
    if alias_owner is distinct from owner then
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

revoke all on function public.partner_set_referral_slug(uuid, text) from public, anon, authenticated;
grant execute on function public.partner_set_referral_slug(uuid, text) to service_role;

create function public.partner_referral_link_settings(owner uuid)
returns jsonb language sql stable set search_path = '' as $$
    select jsonb_build_object(
        'slug', a.slug,
        'can_edit', p.referral_link_changes < 5,
        'last_change', p.referral_link_changes = 4
    )
    from public.partner_accounts p
    left join public.partner_referral_aliases a on a.partner_id = p.id and a.is_current
    where p.id = owner;
$$;

revoke all on function public.partner_referral_link_settings(uuid) from public, anon, authenticated;
grant execute on function public.partner_referral_link_settings(uuid) to service_role;

create or replace function public.partner_track_click(ref_code text, visitor uuid, visitor_fingerprint text)
returns uuid language plpgsql set search_path = '' as $$
declare
    owner_id uuid;
    visitor_id uuid;
    attempts integer;
begin
    select id into owner_id from public.partner_accounts where short_code = ref_code or code = ref_code;
    if owner_id is null then
        select a.partner_id into owner_id from public.partner_referral_aliases a where a.slug = lower(ref_code);
        if owner_id is null then return null; end if;
    end if;

    insert into public.partner_click_limits as limits (partner_id, fingerprint, bucket)
    values (owner_id, visitor_fingerprint, date_bin('10 minutes', now(), '2000-01-01'::timestamptz))
    on conflict (partner_id, fingerprint, bucket) do update set attempts = least(limits.attempts + 1, 10000)
    returning limits.attempts into attempts;
    if attempts > 60 then return null; end if;

    -- Retain the first partner and original expiration for the lifetime of this cookie.
    select id into visitor_id from public.partner_visitors where id = visitor and expires_at > now();
    if visitor_id is null then
        insert into public.partner_visitors (partner_id) values (owner_id) returning id into visitor_id;
    end if;
    insert into public.partner_clicks (partner_id, visitor_id, bucket)
    values (owner_id, visitor_id, date_bin('30 minutes', now(), '2000-01-01'::timestamptz))
    on conflict do nothing;
    return visitor_id;
end;
$$;
