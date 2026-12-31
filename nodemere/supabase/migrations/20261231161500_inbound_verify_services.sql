-- One independently branded Twilio Verify service per regular business.
-- This table is server-managed; tenant clients cannot read or change the
-- provider mapping, claim, or provisioning state.
create table if not exists public.inbound_verify_services (
  business_id bigint primary key references public.businesses(id) on delete cascade,
  service_sid text unique check (service_sid is null or service_sid ~ '^VA[0-9a-fA-F]{32}$'),
  brand text not null check (char_length(brand) between 1 and 30),
  state text not null check (state in ('provisioning', 'active')),
  claim_id uuid not null default gen_random_uuid(),
  updated_at timestamptz not null default now(),
  check (state <> 'active' or service_sid is not null)
);
alter table public.inbound_verify_services enable row level security;
revoke all on table public.inbound_verify_services from public, anon, authenticated;
grant select, insert, update, delete on table public.inbound_verify_services to service_role;
