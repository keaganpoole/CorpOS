"""Exercise demo team SQL on the existing disposable PostgreSQL harness."""
import hashlib
from pathlib import Path
from uuid import uuid4
from psycopg2.extras import Json
from .check_demo_postgres import run


def exercise(cur, scalar, rejected, act, owner, rep, viewer, connect):
    root = Path(__file__).parents[1]
    cur.execute("""
        alter table auth.users add column raw_app_meta_data jsonb default '{}';
        alter table users add column email text, add column full_name text, add column onboarded boolean,
          add column plan text default 'free', add column subscription_status text default 'inactive', add column terms_of_service jsonb;
        alter table users alter column account_status set default 'active';
        alter table business_memberships add unique(business_id,user_id);
        create table plans(slug text, entitlements jsonb, features jsonb);
        create sequence demo_test_business_id start 100;
        alter table businesses alter column id set default nextval('demo_test_business_id');
        create function nodemere_private.account_active(actor uuid) returns boolean language sql as
          'select exists(select from public.users where id=actor and account_status=''active'')';
    """)
    cur.execute((root/'sql/2026_11_01_audition_creation_quota.sql').read_text(encoding='utf-8'))
    intercom_schema=(root/'sql/2026_09_11_add_intercom.sql').read_text(encoding='utf-8')
    cur.execute(intercom_schema[intercom_schema.index('create table if not exists public.intercom_usage_daily'):intercom_schema.index('alter table public.intercom enable row level security')])
    cur.execute((root/'sql/2026_12_23_demo_team.sql').read_text(encoding='utf-8'))
    # Existing customer and Locker owner cannot be made into reps by a link.
    def rpc(operation, actor=None, token=None, target=None, data=None):
        return scalar('select nodemere_demo_team(%s,%s,%s,%s,%s)', (operation,actor,token,target,Json(data or {})))
    token = hashlib.sha256(b'test invite').hexdigest()
    email = 'new-rep@example.org'
    assert rpc('invite', viewer, token, data={'email':email}) is None
    assert rpc('invite', owner, token, data={'email':'owner@example.org'}) is None
    invite = rpc('invite', owner, token, data={'email':email, 'label':'Test rep'})
    assert 'token_hash' not in invite
    assert rpc('list', viewer) is None
    assert rpc('preview', token=token)['email'] == email
    assert rpc('list', owner)['invites'][0]['opened_at']
    assert rpc('join', owner, token, data={'name':'Wrong identity'}) is None
    actor = str(uuid4())
    cur.execute('insert into auth.users values(%s,%s,now(),%s)', (actor,email,Json({'nodemere_demo_rep':{'invite_id':invite['id'],'business_id':1}})))
    assert rpc('join', actor, token, data={'name':'Test Rep', 'terms':{}})['joined']
    assert rpc('join', actor, token, data={'name':'Test Rep'}) is None
    assert scalar('select count(*) from businesses where user_id=%s',(actor,))==0
    assert scalar('select role from business_memberships where user_id=%s',(actor,))=='MANAGER'
    assert scalar('select is_demo from nodemere_workforce_session(%s)',(actor,))
    assert rpc('presence',actor)['ok']
    assert rpc('list',owner)['reps'][0]['online']
    assert rpc('disable',viewer,target=actor) is None
    assert rpc('disable',owner,target=actor)['ok']
    assert not rpc('list',owner)['reps'][0]['online']
    assert scalar('select active_membership_count from nodemere_workforce_session(%s)',(actor,))==0
    assert rpc('enable',owner,target=actor)['ok']
    assert rpc('password',owner,target=actor)['id']==actor
    assert rpc('password',owner,target=rep) is None
    assert rpc('password',actor,target=actor) is None
    rejected('postgres',f"insert into businesses(user_id,name) values('{actor}','Wrong')")
    rejected('postgres',f"insert into business_memberships(business_id,user_id,role,status) values(2,'{actor}','MANAGER','active')")
    rejected('postgres',f"update business_memberships set role='OWNER' where user_id='{actor}'")
    rejected('authenticated','select * from demo_team_invites')
    rejected('authenticated',"select nodemere_demo_team('list')")
    # Revoke and expiration prevent access; token is never returned from listing.
    other_token = hashlib.sha256(b'next invitation').hexdigest()
    other=rpc('invite',owner,other_token,data={'email':'other-rep@example.org'})
    assert rpc('revoke',owner,target=other['id'])['ok']
    assert rpc('preview',token=other_token) is None
    assert all('token_hash' not in item for item in rpc('list',owner)['invites'])
    # Demo quotas bypass the normal two/fifteen creation limits.
    for n in range(20):
        assert scalar('select nodemere_reserve_audition_creation(%s,1,%s)',(rep,f'candidate-{n}'))==n+1
    for n in range(2):
        assert scalar('select nodemere_reserve_audition_creation(%s,2,%s)',(owner,f'normal-{n}'))==n+1
    rejected('postgres',f"select nodemere_reserve_audition_creation('{owner}',2,'normal-blocked')")
    for n in range(3):
        assert scalar('select nodemere_claim_intercom_turn(1,%s,%s,1)',(actor,'ultra'))['turns_used']==n+1
    assert scalar('select nodemere_claim_intercom_turn(2,%s,%s,1)',(owner,'free'))['turns_used']==1
    rejected('postgres',f"select nodemere_claim_intercom_turn(2,'{owner}','free',1)")
    assert scalar('select count(*) from businesses where not is_demo')==1
    assert scalar('select count(*) from business_memberships where user_id=%s and business_id=2',(owner,))==1
    # Provisioning is owner-only and refuses duplicate demo workspaces.
    principal=str(uuid4())
    cur.execute('insert into auth.users values(%s,%s,now(),%s)', (principal,'new-demo@example.org',Json({'nodemere_demo_principal':True})))
    assert scalar('select nodemere_create_demo_workspace(%s,%s)',(owner,principal)) is None
    # Temporarily un-designate the fixture in a transaction, then verify provisioning and roll back.
    cur.execute('begin; update businesses set is_demo=false where id=1;')
    try:
        assert scalar('select nodemere_create_demo_workspace(%s,%s)',(viewer,principal)) is None
        bid=scalar('select nodemere_create_demo_workspace(%s,%s)',(owner,principal))
        assert bid and bid>=100
        assert scalar('select demo_state from businesses where id=%s',(bid,))=='ready'
        assert scalar('select role from business_memberships where business_id=%s and user_id=%s',(bid,principal))=='OWNER'
        assert scalar('select plan from users where id=%s',(principal,))=='ultra'
    finally:
        cur.execute('rollback')
    print('PASS: demo Team invitation, identity binding, presence, revoke, access control, quotas, workspace provisioning')


if __name__=='__main__':
    run(exercise)
