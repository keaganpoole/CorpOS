"""Exercise the interim safety-copy migration on disposable PostgreSQL only."""
from pathlib import Path
from uuid import uuid4
from psycopg2.extras import Json
from .check_demo_postgres import run


def exercise(cur, scalar, rejected, act, owner, rep, viewer, connect):
    # `run` uses only an isolated temporary loopback cluster.
    cur.execute("update public.businesses set demo_state='active' where id=1")
    cur.execute("create table nodemere_private.demo_preparations(id uuid,business_id bigint)")
    cur.execute("create table nodemere_private.demo_receptionists(id uuid,business_id bigint)")
    cur.execute("insert into public.people(business_id) values (1),(1),(2)")
    cur.execute("insert into public.account_settings(business_id) values (1),(1),(2)")
    foreign_count = scalar("select count(*) from public.people where business_id=2")
    cur.execute((Path(__file__).parents[1] / 'supabase/migrations/20261226023026_demo_interim_database_safety_copy.sql').read_text(encoding='utf8'))

    def query(who, op, *, target=None, digest=None, payload=None, workspace=1, epoch=2):
        return scalar("select public.nodemere_demo_database_safety_copy(%s,%s,%s,%s,%s,%s,%s)",
                      (who, workspace, epoch, op, target, digest, Json(payload) if payload else None))

    assert query(rep, 'capture') is None
    assert query(owner, 'capture', workspace=2) is None
    rejected('authenticated', "select public.nodemere_demo_database_safety_copy(null,1,2,'capture')")
    before = query(owner, 'capture')
    assert len(before['source']['people']) == 2
    assert len(before['source']['account_settings']) == 2
    assert before['business_id'] == 1 and before['generation'] == 2
    copy_id = str(uuid4())
    cur.execute("insert into public.people(business_id) values (1)")
    sealed = {'_nodemere_envelope': {'ciphertext': 'fixture-only'}}
    assert query(owner, 'commit', target=copy_id, digest=before['digest'], payload=sealed) is None
    captured = query(owner, 'capture')
    saved = query(owner, 'commit', target=copy_id, digest=captured['digest'], payload=sealed)
    assert saved['id'] == copy_id
    got = query(owner, 'read', target=copy_id)
    assert got['payload'] == sealed and got['digest'] == captured['digest']
    assert query(owner, 'verify', target=copy_id)['source_unchanged']
    cur.execute("insert into public.people(business_id) values (1)")
    assert not query(owner, 'verify', target=copy_id)['source_unchanged']
    assert scalar("select count(*) from public.people where business_id=2") == foreign_count
    # Future-only read path: after a simulated reset, the database copy remains
    # readable and the stored digest can validate decrypted content.
    cur.execute((Path(__file__).parents[1] / 'supabase/migrations/20261226023135_demo_safety_copy_read_after_reset.sql').read_text(encoding='utf8'))
    cur.execute("update public.businesses set demo_state='ready',demo_generation=3 where id=1")
    assert query(owner, 'read', target=copy_id, epoch=3)['payload'] == sealed
    assert query(owner, 'verify_content', target=copy_id, epoch=3, payload=captured['source'])['contents_match']
    changed = dict(captured['source'], people=[])
    assert not query(owner, 'verify_content', target=copy_id, epoch=3, payload=changed)['contents_match']
    assert query(rep, 'read', target=copy_id, epoch=3) is None
    assert query(owner, 'read', target=copy_id, epoch=2) is None
    print('PASS: owner gate, tenant isolation, consistent capture, stale rejection, immutable save and drift detection')


if __name__ == '__main__':
    run(exercise)
