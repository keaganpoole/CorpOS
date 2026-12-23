"""Exercise the actual migration on a throwaway loopback PostgreSQL cluster.

Run with python -m backend.check_demo_postgres. Never accepts a database URL.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
from uuid import uuid4

import psycopg2


def exercise(connect, configure, after_reset=None):
    migration = Path(__file__).parents[1] / "sql/2026_12_22_demo_control.sql"
    db = connect()
    db.autocommit = True
    cur = db.cursor()
    owner, rep, viewer = (str(uuid4()) for _ in range(3))
    cur.execute("""
        create role service_role;
        create role anon;
        create role authenticated;
        create schema nodemere_private;
        create function nodemere_private.has_mfa(uuid) returns boolean language sql as 'select false';
        create schema auth;
        create table auth.users(id uuid primary key, email text, email_confirmed_at timestamptz);
        create table users(id uuid primary key, account_status text, stripe_subscription_id text, stripe_customer_id text);
        create table integrations(user_id uuid);
        create table business_memberships(user_id uuid, business_id bigint, role text, status text);
        create table businesses(id bigint primary key, user_id uuid, name text not null, phone text, email text,
            address text,city text,state text,zip text,website text,avatar text,about_us text,policies text,faq text,
            industry text,business_hours jsonb,business_timezone text not null default 'UTC',people_field_config jsonb,
            appointments_field_config jsonb,updated_at timestamptz,workforce_mfa_required boolean, forwarding_config text);
        grant all on businesses to service_role,authenticated;
        create table hired_receptionists(id bigint primary key,business_id bigint,status text,is_active boolean,
            direction text,phone_number text,total_calls int,inbound_calls_count int,outbound_calls_count int,
            completed_calls_count int,failed_calls_count int,missed_calls_count int,last_call_at timestamptz,
            average_call_duration_seconds int);
        create table created_receptionists(business_id bigint,hired_receptionist_id bigint references hired_receptionists,
            status text,updated_at timestamptz);
        create table invoices(user_id uuid);
        create table payments(user_id uuid,business_id bigint);
        create table scheduled_call_tasks(business_id bigint,state text,attempt_id uuid);
        create table intercom(business_id bigint,status text,ended_at timestamptz);
        create table call_logs(business_id bigint,status text,ended_at timestamptz,id uuid default gen_random_uuid());
    """)
    for name in ("flow_executions scenario_events people_docs requests contracts jobs drop_ins appointments "
                 "scenarios staff services people people_schema appointments_schema nest account_settings").split():
        cur.execute(f"create table {name}(business_id bigint references businesses)")
    cur.execute("insert into users values (%s,'active'),(%s,'active'),(%s,'active')", (owner, rep, viewer))
    cur.execute("insert into businesses(id,user_id,name,forwarding_config) values (1,%s,'Salon','line'),(2,%s,'Normal',null)",
                (rep, owner))
    cur.execute("insert into business_memberships values (%s,1,'OWNER','active'),(%s,2,'OWNER','active')", (rep, owner))
    cur.execute(migration.read_text(encoding="utf8"))

    def scalar(sql, args=()):
        cur.execute(sql, args)
        return cur.fetchone()[0]

    def rejected(role, statement):
        cur.execute("set role " + role)
        try:
            cur.execute(statement)
        except psycopg2.Error:
            return
        else:
            raise AssertionError(statement)
        finally:
            cur.execute("reset role")

    def act(who, action, generation=0, ticket=None, user=None):
        return scalar("select nodemere_demo_control(%s,%s,%s,%s,%s)", (who,action,generation,ticket,user))

    assert not scalar("select bool_or(is_demo) from businesses")
    assert act(owner, "reset") == "forbidden"
    cur.execute("insert into auth.users values (%s,'owner@example.org',now()),(%s,'demo@example.org',now())", (owner, rep))
    configure()
    assert scalar("select owner_id from demo_locker") == owner
    assert act(owner, "reset") == "unassigned"
    for role in ("authenticated", "service_role"):
        rejected(role, "update businesses set is_demo=true where id=1")
    for role in ("anon", "authenticated"):
        rejected(role, "select * from demo_resets")
        rejected(role, "select * from demo_locker")
        rejected(role, "select nodemere_claim_demo(0)")
        rejected(role, f"select nodemere_demo_control('{owner}','reset',0)")
    configure(1)
    rejected("postgres", "update businesses set is_demo=true where id=2")
    rejected("postgres", "delete from businesses where id=1")
    rejected("service_role", "update businesses set demo_state='ready' where id=1")
    assert scalar("select is_demo from nodemere_workforce_session(%s)",(rep,))
    assert not scalar("select is_demo from nodemere_workforce_session(%s)",(owner,))
    cur.execute("insert into people values (1),(2); insert into staff values (1),(2)")
    cur.execute("insert into hired_receptionists values(5,1,'active',true,'both','123'),(6,1,'active',true,'both','456')")
    cur.execute("insert into created_receptionists values(1,5,'converted',now())")
    assert act(owner,"grant",user=viewer) == "updated"
    assert act(viewer,"reset") == "forbidden"
    assert act(owner,"revoke",user=viewer) == "updated"
    assert act(rep,"reset") == "forbidden"
    assert act(rep,"request") == act(rep,"request") == "pending"
    assert scalar("select count(*) from demo_resets") == 1
    ticket = scalar("select id from demo_resets")
    assert act(rep,"approve",ticket=ticket) == "forbidden"
    assert act(owner,"approve",ticket=str(uuid4())) == "stale"
    assert act(owner,"reset") == "stale"
    assert act(owner,"deny",ticket=ticket) == "denied"
    assert scalar("select count(*) from people") == 2
    assert not scalar("select nodemere_claim_demo(0)")
    cur.execute("insert into call_logs(business_id,status,demo_generation) values(1,'connected',0)")
    cur.execute("insert into scheduled_call_tasks select 1,'starting',id from call_logs")
    assert act(owner,"reset") == "busy"
    cur.execute("update call_logs set ended_at=now()")
    cur.execute("alter table account_settings rename to missing")
    assert act(owner,"reset") == "failed"
    assert scalar("select count(*) from staff") == 2
    assert scalar("select demo_state from businesses where id=1") == "failed"
    assert not scalar("select nodemere_claim_demo(0)")
    cur.execute("alter table missing rename to account_settings")
    assert act(rep,"request") == "pending"
    ticket = scalar("select id from demo_resets where outcome='pending'")
    assert act(owner,"approve",ticket=ticket) == "completed"
    rejected("postgres", "insert into call_logs(business_id,demo_generation) values (1,0)")
    rejected("postgres", "insert into intercom(business_id,demo_generation) values (1,0)")
    cur.execute("insert into call_logs(business_id) values(2)")
    assert act(owner,"approve",ticket=ticket) == "stale"
    assert scalar("select array_agg(business_id) from people") == [2]
    assert scalar("select array_agg(business_id) from staff") == [2]
    assert scalar("select name from businesses where id=2") == "Normal"
    assert scalar("select forwarding_config from businesses where id=1") == "line"
    assert scalar("select count(*) from business_memberships") == 2
    assert scalar("select status from created_receptionists") == "archived"
    assert scalar("select array_agg(id) from hired_receptionists") == [5]
    assert not scalar("select nodemere_claim_demo(0)")
    assert act(rep,"request",1) == "pending"
    assert not scalar("select nodemere_claim_demo(1)")
    assert act(owner,"deny",1,scalar("select id from demo_resets where outcome='pending'")) == "denied"

    def claim(_):
        other = connect()
        try:
            with other, other.cursor() as tx:
                tx.execute("select nodemere_claim_demo(1)")
                return tx.fetchone()[0]
        finally:
            other.close()
    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(claim, range(8))) == 1
    assert act(owner, "reset", 1) == "completed"
    if after_reset:
        after_reset(cur, scalar, rejected, act, owner, rep, viewer, connect)
    db.close()
    print("PASS: migration, access, decisions, rollback, preservation, stale requests, eight concurrent claims")


def run(after_reset=None):
    root = Path(os.environ.get("PG_BIN") or (Path(shutil.which("initdb")).parent if shutil.which("initdb")
                                             else "C:/Program Files/PostgreSQL/17/bin"))
    def pg(tool, *args, **options):
        subprocess.run([str(root / tool), *args], check=True, **options,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    password = secrets.token_urlsafe(36)
    with tempfile.TemporaryDirectory(prefix="nodemere-demo-test-") as tmp:
        path = Path(tmp)
        pwfile = path / "pw"
        pwfile.write_text(password)
        cluster = path / "db"
        pg("initdb", "-D", cluster, "-U", "postgres", "--pwfile", pwfile, "-A", "scram-sha-256",
           "--encoding=UTF8", "--locale=C")
        pg("pg_ctl", "-D", cluster, "-l", path / "log", "-o", f"-h 127.0.0.1 -p {port}", "-w", "start")
        try:
            def configure(business=None):
                script = Path(__file__).parents[1] / "scripts/configure-demo.sql"
                args = ["-v", "owner_email=owner@example.org"]
                if business:
                    args.extend(["-v", "demo_login=demo@example.org", "-v", f"demo_business_id={business}"])
                pg("psql", "-X", "-h", "127.0.0.1", "-p", str(port), "-U", "postgres", "-d", "postgres",
                   *args, "-f", script, env={**os.environ, "PGPASSWORD": password})
            exercise(lambda: psycopg2.connect(user="postgres", host="127.0.0.1", port=port,
                                              dbname="postgres", password=password), configure, after_reset)
        finally:
            pg("pg_ctl", "-D", cluster, "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    run()
