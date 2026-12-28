"""Exercise both prospect and Locker paths on a disposable loopback database."""
from pathlib import Path
from uuid import uuid4
from .check_demo_postgres import run
from .check_preparation_postgres import extend


def prepare_exterior(root, cur, scalar, connect, first, workspace):
    """Use the API, encryption and actual loader, with synthetic public-source results."""
    from types import SimpleNamespace
    from unittest.mock import patch
    import json
    import os
    import secrets
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from psycopg2.extras import Json
    from .authorization import Tenant, tenant_scope
    from .demo_preparation import build_router
    from .demo_research_facts import Evidence, SuppliedFact
    from .envelope import b64
    from .protected_data import ProtectedClient
    from .test_phase1_security import FakeDatabase

    cur.execute("alter table staff add column phone text,add column escalations boolean,add column acknowledgements jsonb")
    cur.execute("alter table appointments add column custom_fields jsonb")
    cur.execute("alter table businesses alter column industry type jsonb using to_jsonb(industry)")
    for name in ('2026_12_24_demo_outbound_destination','2026_12_25_demo_contact_details',
                 '2026_12_25_demo_contact_argument','2026_12_25_demo_preparation_contacts'):
        cur.execute((root/'sql'/(name+'.sql')).read_text())
    cur.execute((root/'supabase/migrations/20261226183411_exterior_demo_template.sql').read_text())
    target = dict(name="North Ridge Exteriors", website="https://contractor.example", demo_industry="exterior")
    evidence = Evidence()
    def fact(area, field, value, entity=""):
        evidence.add(SuppliedFact(area=area, field=field, value=value, entity=entity),
                     dict(origin="researched", url=target["website"], quote=value))
    fact("identity","name",target["name"])
    fact("identity","website",target["website"])
    fact("identity","timezone","America/New_York")
    fact("operations","weekly_hours","09:00-17:00","Mon-Sat")
    fact("operations","weekly_hours","Closed","Sunday")
    for service in ("Roof inspection","Siding estimate","Window replacement consultation"):
        fact("services","name",service,service)
        fact("services","duration","60 minutes",service)
        fact("services","price","Quote on request",service)
    fact("staff","name","Alex Reed","Alex Reed")
    fact("staff","role","Project Manager","Alex Reed")
    fact("staff","working_hours","Mon-Sat 09:00-17:00","Alex Reed")
    report = dict(target=target, facts=evidence.result(), status="partial", questions=[],
                  coverage={"limitations":[]}, provider_usage={})

    class Database(FakeDatabase):
        def rpc(self, name, args):
            if name == "nodemere_provision_data_key":
                key = dict(args["candidate"], active=True)
                self.rows["business_data_keys"].append(key)
                return SimpleNamespace(execute=lambda: SimpleNamespace(data=key))
            fields = ("actor_id","workspace","epoch","op","token","sealed","plan") if name == "nodemere_prepare_demo" else (
                "actor_id","workspace","epoch","token","sealed")
            assert name in ("nodemere_prepare_demo","nodemere_set_demo_contacts")
            def execute():
                values = [Json(args[k]) if k in ("sealed","plan") and args.get(k) else args.get(k) for k in fields]
                with connect() as db, db.cursor() as cursor:
                    cursor.execute("set role service_role")
                    cursor.execute("select "+name+"("+",".join(["%s"]*len(fields))+")", values)
                    return SimpleNamespace(data=cursor.fetchone()[0])
            return SimpleNamespace(execute=execute)
    raw = Database()
    raw.rows.update(business_data_keys=[],demo_resets=[],businesses=[
        dict(id=workspace,user_id=first,is_demo=True,demo_generation=1,demo_state="preparing")])
    store = ProtectedClient(raw)
    app = FastAPI()
    app.include_router(build_router(store))
    client = TestClient(app)
    def post(op, previous=None, **body):
        if previous:
            body["revision"] = previous["revision"]
        response = client.post("/api/demo/preparation/"+op, json=body)
        assert response.status_code == 200, response.text[:300]
        return response.json()

    with patch.dict(os.environ, NODEMERE_KEK_RING=json.dumps({"test":b64(secrets.token_bytes(32))}),
                    NODEMERE_ACTIVE_KEK="test"), patch("backend.demo_preparation.ResearchEngine") as engine, \
         patch("backend.demo_preparation.refresh_knowledge",return_value="stub"), \
         tenant_scope(Tenant(first,workspace,first,is_demo=True,demo_generation=1)):
        engine.return_value.research.return_value = report
        ready = post("readiness")
        post("contacts",ready,phone="2075550123",email="rep@example.org",escalation_phone="2075550199")
        post("research",ready,target=target)
        review = post("readiness")
        assert review["stage"] == "review"
        mini = post("mini-preview",review,review={"allow_fiction":True})
        assert mini["template"] == "exterior-v1" and len(mini["samples"]) == 2
        assert "custom_site" in mini["samples"][0]["custom_fields"]
        assert "rep@example.org" not in str(mini)
        preview = post("preview",review,review={"allow_fiction":True})
        assert preview["totals"]["services"] == 3 and preview["escalation_contact"] == "Alex Reed"
        applied = post("apply",preview,confirm=True)
        assert applied["stage"] == "prepared" and not applied["presentation_ready"]
        assert applied["summary"]["counts"]["people"] == 200
        assert applied["summary"]["counts"]["call_logs"] == 400
        assert scalar("select count(*) from people where business_id=%s and notes like 'ndmenc:v1:%%'",(workspace,)) == 200
        assert scalar("select count(*) from appointments where business_id=%s",(workspace,)) == 200
        assert scalar("select count(*) from call_logs where business_id=%s and appointment_id is not null",(workspace,)) == 200
        assert scalar("select count(*) from staff where business_id=%s and escalations",(workspace,)) == 1
        assert scalar("select industry->>'industry' from businesses where id=%s",(workspace,)) == "Construction & Remodeling"
        print("PASS: exterior readiness, review, mini preview, encrypted application and linked records")


def exercise(cur, scalar, rejected, act, owner, rep, viewer, connect):
    root = Path(__file__).parents[1]
    extend(cur)
    cur.execute("""
      alter table auth.users add column raw_app_meta_data jsonb default '{}';
      alter table users add column onboarded boolean default false;
      alter table users add column closed_at timestamptz,
        add constraint users_account_status_check check(account_status in ('active','closed','pending_deletion'));
      alter table businesses alter column id add generated by default as identity (start 100);
      alter table business_memberships add unique(business_id,user_id);
      create function nodemere_private.account_active(actor uuid) returns boolean language sql as
        'select exists(select from public.users where id=actor and account_status=''active'')';
      create table business_invitations(id uuid primary key default gen_random_uuid(),business_id bigint,
        email text,role text check(role in ('MANAGER','STAFF')), invited_by uuid,expires_at timestamptz,
        accepted_at timestamptz,revoked_at timestamptz);
      create table custom_voices(business_id bigint);
      create table reviews(business_id bigint);
      create table intercom_usage_daily(business_id bigint);
      create table audition_creation_usage(business_id bigint);
      create table nodemere_private.demo_receptionists(business_id bigint,lease_until timestamptz);
    """)
    for table in ('account_settings appointments contracts created_receptionists custom_voices flow_executions '
                  'hired_receptionists intercom intercom_usage_daily jobs nest requests reviews scenarios '
                  'scheduled_call_tasks audition_creation_usage').split():
        cur.execute(f'alter table {table} add column user_id uuid')
    workforce = (root/'sql/2026_09_03_phase3_membership_mfa.sql').read_text()
    cur.execute(workforce[workforce.index('create or replace function public.nodemere_accept_invitation'):
                          workforce.index('create or replace function public.nodemere_transfer_ownership')])
    team = (root/'sql/2026_12_23_demo_team.sql').read_text()
    cur.execute(team[team.index('create table public.demo_team_invites'):
                     team.index('create or replace function public.nodemere_reserve_audition_creation')])
    locker = (root/'sql/2026_12_23_locker_owner_demo_access.sql').read_text()
    cur.execute(locker[locker.index('create function nodemere_private.locker_demo_workspace'):
                       locker.index('create or replace function nodemere_private.member_role')])
    cur.execute("create table nodemere_private.demo_reset_cleanup(business_id bigint,completed_at timestamptz)")
    cur.execute(locker[locker.index('create or replace function nodemere_private.prepare_demo'):
                       locker.index("notify pgrst")])
    cur.execute((root/'supabase/migrations/20261226032948_demo_workspace_handoff.sql').read_text())
    cur.execute("alter table businesses alter column about_us set default '', alter column policies set default '', alter column faq set default ''")
    cur.execute((root/'supabase/migrations/20261226042436_demo_prospect_empty_profile.sql').read_text())
    cur.execute((root/'supabase/migrations/20261226060519_demo_handoff_close_previous_owner.sql').read_text())
    for role in ('anon', 'authenticated'):
        rejected(role, f"select nodemere_enroll_prospect('{owner}','demo@example.org')")
    first, second, customer = (str(uuid4()) for _ in range(3))
    for identity, email in zip((first, second, customer), ('first', 'second', 'jack')):
        cur.execute("insert into users(id,account_status) values(%s,'active')", (identity,))
        cur.execute("insert into auth.users(id,email,email_confirmed_at) values(%s,%s,now())",
                    (identity, email+'@example.org'))
    a, b = [scalar('select nodemere_enroll_prospect(%s,%s)', (owner, address+'@example.org'))
            for address in ('first', 'second')]
    assert a != b
    assert scalar("select count(*) from businesses where is_demo") == 3
    assert act(first, 'request', 2) == 'forbidden'
    assert scalar("select nodemere_demo_team('invite',%s,repeat('a',64),null,'{\"email\":\"rep@example.org\"}')",
                  (owner,))['business_id'] == 1
    assert not scalar("select nodemere_claim_demo(1)")
    assert scalar('select nodemere_prepare_demo(%s,%s,1,\'check\')', (first,a))['stage'] == 'ready'
    assert scalar('select nodemere_prepare_demo(%s,%s,1,\'check\')', (second,b))['stage'] == 'ready'
    prepare_exterior(root, cur, scalar, connect, first, a)
    assert scalar("select demo_state from businesses where id=%s", (b,)) == 'ready'
    person = scalar("select min(id) from people where business_id=%s", (a,))
    cur.execute("insert into hired_receptionists(id,business_id,user_id) values(99,%s,%s)", (a,first))
    def snapshot():
        return [scalar(f"select jsonb_agg(to_jsonb(t)-'user_id' order by to_jsonb(t)) from {table} t where business_id=%s", (a,))
                for table in ('people','appointments','call_logs','staff','services','hired_receptionists','people_schema')]
    before = snapshot()
    original = scalar('select to_jsonb(b) from businesses b where id=1')
    rejected('service_role',f"select nodemere_invite_demo_owner('{rep}',1,'jack@example.org')")
    invite = scalar('select nodemere_invite_demo_owner(%s,%s,%s)', (first,a,'jack@example.org'))
    assert scalar("select nodemere_demo_transfer_available(%s,%s)", (first,a))
    accept = f"select nodemere_accept_invitation('{invite}','{customer}','jack@example.org')"
    rejected('authenticated', accept)
    rejected('service_role', accept.replace(customer,second))
    cur.execute("update auth.users set email_confirmed_at=null where id=%s",(customer,))
    rejected('service_role',accept)
    cur.execute("update auth.users set email_confirmed_at=now() where id=%s",(customer,))
    cur.execute("update users set stripe_customer_id='test' where id=%s",(first,))
    rejected('service_role',accept)
    cur.execute("update users set stripe_customer_id=null where id=%s",(first,))
    cur.execute("update services set user_id=%s where business_id=%s",(second,a))
    rejected('service_role', accept)
    assert scalar("select user_id from people where id=%s",(person,)) == first
    assert scalar("select owner_id from nodemere_workforce_session(%s)",(first,)) == first
    assert scalar("select active_membership_count from nodemere_workforce_session(%s)",(customer,)) == 0
    cur.execute("update services set user_id=%s where business_id=%s",(first,a))
    cur.execute("set role service_role")
    assert scalar(accept) == a
    cur.execute("reset role")
    rejected('service_role',accept)
    assert snapshot() == before
    assert scalar('select to_jsonb(b) from businesses b where id=1') == original
    assert scalar("select owner_id from nodemere_workforce_session(%s)",(second,)) == second
    assert scalar("select owner_id from nodemere_workforce_session(%s)",(customer,)) == customer
    assert scalar("select is_demo from nodemere_workforce_session(%s)",(customer,))
    assert not scalar("select nodemere_demo_transfer_available(%s,%s)", (customer,a))
    assert scalar("select nodemere_prepare_demo(%s,%s,1,'check')", (customer,a))['stage'] == 'prepared'
    assert scalar("select active_membership_count from nodemere_workforce_session(%s)",(first,)) == 0
    assert scalar("select account_status='closed' and closed_at is not null from users where id=%s",(first,))
    for table in ('people','appointments','call_logs','services','hired_receptionists'):
        assert scalar(f"select bool_and(user_id is not distinct from %s::uuid) from {table} where business_id=%s",
                      (customer,a)), table
    print('PASS: two prospect demos, legacy isolation, verified ownership, rollback, replay and record preservation')


if __name__ == '__main__':
    run(exercise)
