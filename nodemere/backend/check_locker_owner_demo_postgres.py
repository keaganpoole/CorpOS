"""The configured Locker owner can enter the shared demo without changing ordinary tenants."""
from pathlib import Path
from .check_demo_postgres import run
from .check_demo_receptionists_postgres import exercise as prior
from .check_demo_snapshots_postgres import extend


def exercise(cur, scalar, rejected, act, owner, rep, viewer, connect):
    prior(cur, scalar, rejected, act, owner, rep, viewer, connect)
    extend(cur)
    cur.execute("""
      create or replace function nodemere_private.account_active(actor uuid) returns boolean language sql as
        'select exists(select from public.users where id=actor and account_status=''active'')';
      create or replace function auth.uid() returns uuid language sql stable as
        'select nullif(current_setting(''fixture.actor'',true),'''')::uuid';
      create or replace function auth.jwt() returns jsonb language sql stable as
        'select jsonb_build_object(''aal'',''aal2'')';
    """)
    migration=Path(__file__).parents[1]/'sql/2026_12_23_locker_owner_demo_access.sql'
    cur.execute(migration.read_text(encoding='utf-8'))
    cur.execute("create unique index one_active_workforce_business on public.business_memberships(user_id) where status='active'")
    cur.execute((migration.parent/'2026_12_23_locker_owner_membership_exception.sql').read_text(encoding='utf-8-sig'))
    assert scalar('select business_id from nodemere_workforce_session(%s)',(owner,))==2
    rejected('postgres',f"insert into business_memberships(user_id,business_id,role,status) values('{owner}',1,'OWNER','active')")
    cur.execute("insert into business_memberships(user_id,business_id,role,status,locker_demo_owner) values(%s,1,'OWNER','active',true)",(owner,))
    assert scalar('select business_id from nodemere_workforce_session(%s)',(owner,))==1
    assert scalar('select active_membership_count from nodemere_workforce_session(%s)',(owner,))==1
    assert scalar('select owner_id from nodemere_workforce_session(%s)',(owner,))==rep
    assert scalar('select membership_role from nodemere_workforce_session(%s)',(owner,))=='OWNER'
    assert scalar('select is_demo from nodemere_workforce_session(%s)',(owner,))
    assert scalar('select business_id from nodemere_workforce_session(%s)',(rep,))==1
    cur.execute("select set_config('fixture.actor',%s,false)",(owner,))
    assert scalar("select nodemere_private.member_role('1')")=='OWNER'
    assert scalar("select nodemere_private.member_role('2')") is None
    cur.execute("select set_config('fixture.actor',%s,false)",(rep,))
    assert scalar("select nodemere_private.member_role('1')")=='OWNER'
    assert scalar("select nodemere_private.member_role('2')") is None
    # Real admin can manage/reset the demo, but ordinary reps cannot act as admin.
    assert act(rep,'reset',3)=='forbidden'
    assert act(owner,'request',3)=='forbidden'
    assert act(owner,'reset',3)=='completed'
    assert scalar("select name from businesses where id=2")=='Normal'
    assert scalar("select count(*) from business_memberships where user_id=%s and business_id=2",(owner,))==1
    cur.execute('update nodemere_private.demo_reset_cleanup set completed_at=now() where business_id=1 and completed_at is null')
    ready=scalar("select nodemere_prepare_demo(%s,1,4,'check')",(owner,))
    assert ready and ready['stage']=='ready',ready
    listing=scalar("select nodemere_demo_snapshot(%s,'list')",(owner,))
    assert listing['role']=='owner'
    cur.execute("insert into business_memberships(user_id,business_id,role,status) values(%s,2,'MANAGER','active')",(viewer,))
    rejected('postgres',f"insert into business_memberships(user_id,business_id,role,status) values('{viewer}',1,'MANAGER','active')")
    rejected('postgres',f"insert into business_memberships(user_id,business_id,role,status,locker_demo_owner) values('{viewer}',1,'OWNER','active',true)")
    assert scalar('select active_membership_count from nodemere_workforce_session(%s)',(viewer,))==1
    assert scalar('select nodemere_private.locker_demo_workspace(%s)',(viewer,)) is None
    print('PASS: dual owner session, demo-only RLS, Locker reset and preparation, unchanged rep and ordinary memberships')


if __name__=='__main__':
    run(exercise)
