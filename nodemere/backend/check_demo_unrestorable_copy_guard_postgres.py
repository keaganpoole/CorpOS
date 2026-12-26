"""Exercise fail-closed demo reset/asset deletion on disposable PostgreSQL."""
from pathlib import Path
from uuid import uuid4
from psycopg2.extras import Json

from .check_demo_postgres import run
from .check_demo_receptionists_postgres import exercise as prior
from .check_demo_snapshots_postgres import extend


def exercise(cur, scalar, rejected, act, owner, rep, viewer, connect):
    prior(cur, scalar, rejected, act, owner, rep, viewer, connect)
    extend(cur)
    root = Path(__file__).parents[1]
    cur.execute("""
      create or replace function nodemere_private.account_active(actor uuid) returns boolean language sql as
        'select exists(select from public.users where id=actor and account_status=''active'')';
      create or replace function auth.uid() returns uuid language sql stable as
        'select nullif(current_setting(''fixture.actor'',true),'''')::uuid';
      create or replace function auth.jwt() returns jsonb language sql stable as
        'select jsonb_build_object(''aal'',''aal2'')';
    """)
    cur.execute((root / 'sql/2026_12_23_locker_owner_demo_access.sql').read_text(encoding='utf8'))
    cur.execute((root / 'supabase/migrations/20261226023026_demo_interim_database_safety_copy.sql').read_text(encoding='utf8'))
    cur.execute((root / 'supabase/migrations/20261226023432_demo_unrestorable_copy_reset_guard.sql').read_text(encoding='utf8'))

    copy_id, snapshot_id, worker = str(uuid4()), str(uuid4()), str(uuid4())
    cur.execute("""insert into nodemere_private.demo_database_safety_copies
      (id,business_id,generation,source_digest,payload) values(%s,1,3,%s,%s)""",
      (copy_id, 'a' * 64, Json({'_nodemere_envelope': {'ciphertext': 'fixture'}})))
    baseline = scalar("select to_jsonb(b) from public.businesses b where id=1")
    people_count = scalar("select count(*) from public.people where business_id=1")
    hire_count = scalar("select count(*) from public.hired_receptionists where business_id=1")

    assert act(owner, 'reset', 3) == 'safety_copy_unrestorable'
    assert act(rep, 'request', 3) == 'pending'
    ticket = scalar("select id from public.demo_resets where business_id=1 and outcome='pending'")
    assert act(owner, 'approve', 3, str(ticket)) == 'safety_copy_unrestorable'
    assert scalar("select decided_at is null from public.demo_resets where id=%s", (ticket,))
    assert act(owner, 'deny', 3, str(ticket)) == 'denied'

    cur.execute("""insert into nodemere_private.demo_snapshots(id,business_id,name,version,payload,generations)
      values(%s,1,'synthetic',1,%s,array[3])""",
      (snapshot_id, Json({'_nodemere_envelope': {'ciphertext': 'fixture'}})))
    cur.execute("""insert into nodemere_private.demo_snapshot_active(business_id,generation,snapshot_id,fingerprint)
      select 1,3,%s,md5(nodemere_private.demo_config(b)::text) from public.businesses b where b.id=1""", (snapshot_id,))
    result = scalar("select public.nodemere_demo_snapshot(%s,'save_reset',3,%s,1,%s)",
                    (owner, snapshot_id, Json({'action': 'reset'})))
    assert result['outcome'] == 'safety_copy_unrestorable'
    result = scalar("select public.nodemere_demo_snapshot(%s,'active_delete_reset',3,%s,1,%s)",
                    (owner, snapshot_id, Json({'action': 'reset'})))
    assert result['outcome'] == 'safety_copy_unrestorable'
    assert scalar("select deletion_state from nodemere_private.demo_snapshots where id=%s", (snapshot_id,)) == 'available'
    assert scalar("select to_jsonb(b) from public.businesses b where id=1") == baseline
    assert scalar("select count(*) from public.people where business_id=1") == people_count
    assert scalar("select count(*) from public.hired_receptionists where business_id=1") == hire_count

    cur.execute("delete from nodemere_private.demo_snapshot_active where business_id=1")
    def cleanup(operation, lease=None):
        return scalar("select public.nodemere_demo_cleanup(%s,%s,%s,null,%s,null,1)",
                      (owner, operation, snapshot_id, lease))
    assert cleanup('claim_delete')['error'] == 'safety_copy_unrestorable'
    cur.execute("""update nodemere_private.demo_snapshots set delete_lease=%s,
      delete_until=now()+interval '10 minutes',deletion_state='deleting' where id=%s""", (worker, snapshot_id))
    assert cleanup('check_delete', worker)['error'] == 'safety_copy_unrestorable'
    assert cleanup('finish_delete', worker)['error'] == 'safety_copy_unrestorable'

    # Explicitly remove the synthetic copy only in this disposable database.
    cur.execute("delete from nodemere_private.demo_database_safety_copies where id=%s", (copy_id,))
    assert act(owner, 'reset', 3) == 'completed'
    print('PASS: protected direct/approved/save-and-reset/delete paths, owner denial, data intact, ordinary reset restored')


if __name__ == '__main__':
    run(exercise)
