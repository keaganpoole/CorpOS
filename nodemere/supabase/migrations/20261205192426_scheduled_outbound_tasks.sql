create table public.scheduled_call_tasks (
    id uuid primary key,
    business_id bigint not null references public.businesses(id) on delete cascade,
    user_id uuid not null,
    person_id bigint not null,
    source text not null check (source in ('tasks', 'intercom')),
    details jsonb not null,
    due_at timestamptz not null,
    wall_time timestamp not null,
    time_zone text not null,
    repeat_rule text not null check (repeat_rule in ('once', 'daily', 'weekly')),
    state text not null default 'scheduled' check (state in ('scheduled', 'starting', 'missed', 'failed', 'cancelled')),
    revision integer not null default 0,
    security_revision bigint not null default 0,
    attempt_id uuid,
    claim_time timestamptz,
    cancelled_at timestamptz,
    failure_reason text,
    created_at timestamptz not null default now()
);

alter table public.scheduled_call_tasks enable row level security;
revoke all on table public.scheduled_call_tasks from public, anon, authenticated;
grant select, insert, update on table public.scheduled_call_tasks to service_role;

create trigger phase6_security_revision before update on public.scheduled_call_tasks
    for each row execute function nodemere_private.bump_security_revision();
create trigger phase5_audit_change after insert or update or delete on public.scheduled_call_tasks
    for each row execute function nodemere_private.audit_row_change();

create index scheduled_call_tasks_by_business on public.scheduled_call_tasks (business_id, due_at, id);
create index scheduled_call_tasks_due on public.scheduled_call_tasks (due_at, id) where state = 'scheduled';
create index scheduled_call_tasks_cancelled on public.scheduled_call_tasks (business_id, cancelled_at)
    where cancelled_at is not null;

-- Compare against the version the worker read. In the same transaction, keep
-- a recurring schedule alive even when this occurrence cannot be dispatched.
create function public.claim_scheduled_call_task(
    task_id uuid, business bigint, expected_revision integer,
    attempt uuid, is_retry boolean, successor jsonb
)
returns text
language plpgsql
security invoker
set search_path = ''
as $$
declare
    claimed public.scheduled_call_tasks;
    claim_state text;
begin
    update public.scheduled_call_tasks
    set state = case when not is_retry and due_at < now() - interval '2 minutes'
                     then 'missed' else 'starting' end,
        revision = revision + 1,
        attempt_id = case when not is_retry and due_at < now() - interval '2 minutes'
                          then null else attempt end,
        claim_time = now(),
        failure_reason = null
    where id = task_id and business_id = business and revision = expected_revision
      and ((not is_retry and state = 'scheduled' and due_at <= now())
          or (is_retry and state in ('starting', 'failed', 'missed')))
    returning * into claimed;

    if not found then
        return null;
    end if;
    claim_state := claimed.state;
    if not is_retry and successor is not null then
        insert into public.scheduled_call_tasks
            (id, business_id, user_id, person_id, source, details, due_at, wall_time, time_zone, repeat_rule)
        values ((successor->>'id')::uuid, claimed.business_id, claimed.user_id,
                claimed.person_id, claimed.source, successor->'details',
                (successor->>'due_at')::timestamptz, (successor->>'wall_time')::timestamp,
                claimed.time_zone, claimed.repeat_rule);
    end if;
    return claim_state;
end;
$$;

revoke all on function public.claim_scheduled_call_task(uuid, bigint, integer, uuid, boolean, jsonb)
    from public, anon, authenticated;
grant execute on function public.claim_scheduled_call_task(uuid, bigint, integer, uuid, boolean, jsonb)
    to service_role;

-- A failed Scenario occurrence may already have performed some of its actions.
-- The worker advances a recurring schedule to its next occurrence on failure.
create or replace function public.claim_due_scenario_jobs(worker_id text, batch_size integer default 10)
returns setof public.jobs
language sql
security invoker
set search_path = ''
as $$
    with due_jobs as (
        select id from public.jobs
        where type = 'scenario_schedule' and status = 'active' and next_run_at <= now()
          and (locked_at is null or locked_at < now() - interval '10 minutes')
        order by next_run_at, id
        limit greatest(1, least(coalesce(batch_size, 10), 50))
        for update skip locked
    )
    update public.jobs as job
    set status = 'running', locked_at = now(), locked_by = worker_id,
        attempt_count = job.attempt_count + 1, updated_at = now()
    from due_jobs
    where job.id = due_jobs.id
    returning job.*;
$$;

revoke all on function public.claim_due_scenario_jobs(text, integer) from public, anon, authenticated;
grant execute on function public.claim_due_scenario_jobs(text, integer) to service_role;
