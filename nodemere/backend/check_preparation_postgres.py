"""Run python -m backend.check_preparation_postgres. Loopback Postgres and synthetic data only."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import json
import os
import secrets
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg2.extras import Json

from . import check_demo_postgres
from .test_demo_preparation import BASE, TARGET, decision, sample_report
from .test_phase1_security import FakeDatabase
from .authorization import Tenant, tenant_scope
from .demo_preparation import build_router
from .envelope import b64
from .protected_data import FIELDS, ProtectedClient


def extend(cur):
    def columns(table, fields):
        cur.execute(f"alter table {table} " + ", ".join("add column " + c.strip() for c in fields.split(",")))

    columns("businesses", "encryption_record_id uuid not null default gen_random_uuid()")
    columns("services", """id uuid primary key default gen_random_uuid(),user_id uuid,name text,price_min numeric,
        price_max numeric,price_type text,category text,unit text,description text,is_active boolean,sort_order int""")
    columns("staff", """id uuid primary key default gen_random_uuid(),full_name text,first_name text,last_name text,
        role text,staff_type text,knowledge text,working_hours jsonb,escalation_hours jsonb,is_active boolean""")
    columns("people_schema", "field_key text,field_type text,label text,position int,is_active boolean,config jsonb")
    columns("people", "id bigserial primary key, user_id uuid,encryption_record_id uuid unique,created_at timestamptz," +
            ",".join(k + (" jsonb" if v else " text") for k, v in FIELDS["people"].items()))
    columns("appointments", """id uuid primary key,person_id bigint references people,service_id uuid references services,
        staff_id uuid references staff,date date,time time,duration int,status text,notes text,created_at timestamptz,updated_at timestamptz""")
    columns("call_logs", """user_id uuid,person_id bigint references people,appointment_id uuid references appointments,
        source text,caller_name text,caller_phone text,direction text,started_at timestamptz,created_at timestamptz,
        duration_seconds int,summary text,outcome text,transcript_jsonb jsonb,has_audio boolean,has_user_audio boolean,
        has_response_audio boolean""")
    columns("drop_ins", """id uuid primary key,name text,purpose text,prompt text,available_on_status text,
        sort_order int,is_active boolean""")
    root = Path(__file__).parents[1] / "sql"
    # Exercise the real mandatory envelope guards for the tables this loader touches.
    guards = (root / "2026_09_05_phase6_sensitive_field_completion.sql").read_text(encoding="utf8")
    for suffix, tables in (("payload", ("businesses", "staff", "appointments", "call_logs")), ("people", ("people",))):
        name = "nodemere_private.guard_encrypted_" + suffix
        start = guards.index("create or replace function " + name)
        cur.execute(guards[start:guards.index("$$;", start)+3])
        for table in tables:
            cur.execute(f"create trigger guard before insert or update on {table} for each row execute function {name}()")
    cur.execute((root / "2026_12_23_demo_preparation.sql").read_text(encoding="utf8"))


def exercise(cur, scalar, rejected, act, owner, rep, viewer, connect):
    extend(cur)
    cur.execute("alter table staff add column phone text, add column escalations boolean, add column acknowledgements jsonb")
    cur.execute("alter table appointments add column custom_fields jsonb")
    root = Path(__file__).parents[1] / "sql"
    for name in ("2026_12_24_demo_outbound_destination", "2026_12_25_demo_contact_details",
                 "2026_12_25_demo_contact_argument", "2026_12_25_demo_preparation_contacts",
                 "2026_12_25_demo_salon_escalations", "2026_12_25_demo_salon_v3_loader",
                 "2026_12_25_demo_escalation_contacts"):
        cur.execute((root / (name + ".sql")).read_text(encoding="utf8"))
    for role in ("anon", "authenticated"):
        rejected(role, f"select nodemere_prepare_demo('{rep}',1,2,'check')")
        rejected(role, "select * from nodemere_private.demo_preparations")
    assert not scalar("select nodemere_prepare_demo(%s,1,2,'check')", (owner,))
    assert not scalar("select nodemere_prepare_demo(%s,2,2,'check')", (rep,))
    assert not scalar("select nodemere_prepare_demo(%s,1,1,'check')", (rep,))
    assert not scalar("select nodemere_prepare_demo(%s,1,2,'start')", (rep,))
    cur.execute("insert into staff(business_id) values(1)")
    assert not scalar("select nodemere_prepare_demo(%s,1,2,'check')", (rep,))
    cur.execute("delete from staff where business_id=1")
    assert act(rep, "request", 2) == "pending"
    assert not scalar("select nodemere_prepare_demo(%s,1,2,'check')", (rep,))
    assert act(owner, "deny", 2, scalar("select id from demo_resets where outcome='pending'")) == "denied"
    cur.execute("insert into business_memberships values (%s,1,'MANAGER','active')", (viewer,))
    competing = scalar("select nodemere_prepare_demo(%s,1,2,'check')", (viewer,))
    assert competing["stage"] == "ready"

    class Database(FakeDatabase):
        corrupt = False
        rejected_link = False
        calls_sent = 0

        def rpc(self, name, args):
            if name == "nodemere_provision_data_key":
                key = dict(args["candidate"], active=True)
                self.rows["business_data_keys"].append(key)
                return SimpleNamespace(execute=lambda: SimpleNamespace(data=key))
            if name == "nodemere_set_demo_contacts":
                def confirm():
                    with connect() as db, db.cursor() as cursor:
                        cursor.execute("set role service_role")
                        cursor.execute("select nodemere_set_demo_contacts(%s,%s,%s,%s,%s)",
                                       (args["actor_id"], args["workspace"], args["epoch"],
                                        args["token"], Json(args["sealed"])))
                        return SimpleNamespace(data=cursor.fetchone()[0])
                return SimpleNamespace(execute=confirm)
            assert name == "nodemere_prepare_demo"

            def execute():
                if "plan" in args:
                    self.calls_sent += 1
                    if self.corrupt:
                        args["plan"]["call_logs"][-1]["person_ref"] = "missing"
                with connect() as db, db.cursor() as cursor:
                    cursor.execute("set role service_role")
                    try:
                        cursor.execute("select nodemere_prepare_demo(%s,%s,%s,%s,%s,%s,%s)",
                                       tuple(Json(args[k]) if k in args and k in ("sealed", "plan") else args.get(k)
                                             for k in ("actor_id", "workspace", "epoch", "op", "token", "sealed", "plan")))
                    except Exception as exc:
                        if self.corrupt and "Invalid call links" in str(exc):
                            self.rejected_link = True
                        else:
                            print("Local fixture SQL:", str(exc)[:280])
                        raise
                    return SimpleNamespace(data=cursor.fetchone()[0])
            return SimpleNamespace(execute=execute)

    raw = Database()
    raw.rows.update(business_data_keys=[], demo_resets=[],
                    businesses=[dict(id=1, is_demo=True, user_id=rep, demo_generation=2, demo_state="preparing")])
    store = ProtectedClient(raw)
    app = FastAPI()
    app.include_router(build_router(store))
    client = TestClient(app)
    tenant = Tenant(rep, 1, rep, is_demo=True, demo_generation=2)

    def post(path, job=None, status=200, **body):
        if job:
            body.update(revision=job["revision"])
        with tenant_scope(tenant):
            response = client.post(BASE + path, json=body)
        assert response.status_code == status, response.text[:350]
        return response.json()

    def confirm_contacts(job):
        details = dict(phone="(207) 555-0123", email="rep@example.org", escalation_phone="(207) 555-0199")
        confirmed = post("contacts", job, **details)
        assert confirmed["contact_details_ready"] and confirmed["revision"] == job["revision"]
        assert not any(value in str(confirmed) for value in details.values())
        assert post("contacts", job, **details) == confirmed
        return confirmed

    report = sample_report()
    with patch.dict(os.environ, NODEMERE_KEK_RING=json.dumps({"test": b64(secrets.token_bytes(32))}),
                    NODEMERE_ACTIVE_KEK="test"), patch("backend.demo_preparation.ResearchEngine") as engine, \
            patch("backend.demo_preparation.refresh_knowledge", return_value="stub") as refresh:
        lookup = engine.return_value.research
        lookup.side_effect = [RuntimeError("sensitive error"),
                              dict(report, status="needs_identity", questions=[{"kind":"identity", "message":"Which location?"}]),
                              report]
        ready = post("readiness")
        assert ready["stage"] == "ready"
        assert post("readiness") == ready
        post("research", competing, 409, target=TARGET)
        post("apply", ready, 409, confirm=True)
        assert not lookup.called
        post("research", ready, 409, target=TARGET)
        post("contacts", ready, 422, phone="2075550123")
        assert not lookup.called
        ready = confirm_contacts(ready)
        running = post("research", ready, target=TARGET)
        assert running["stage"] == "researching"
        assert not scalar("select nodemere_prepare_demo(%s,1,2,'check')", (viewer,))
        post("research", ready, 409, target=TARGET)
        failed = post("readiness")
        assert failed["retryable"] and failed["stage"] == "failed" and lookup.call_count == 1
        post("research", failed, 409, target=dict(TARGET, name="Other"))
        post("research", failed, target=TARGET)
        identity = post("readiness")
        assert post("inspect", identity)["items"][0]["kind"] == "identity"
        post("research", identity, 409, target=TARGET, listing_only=True)
        post("preview", identity, 409, review={})
        post("research", identity, target=dict(TARGET, place_id="test"))
        review = post("readiness")
        assert review["stage"] == "review"
        questions = post("inspect", review)
        assert questions["items"][0]["options"] == ["$45+", "$58"]
        assert post("inspect", review, section="facts")["next_offset"] == 12
        overrides = {"fields": [{"field_key": "custom_goal", "label": "Guest goals"}],
                     "notes": [{"ref": "client-1", "notes": "Prefers a quiet visit."}]}
        mini = post("mini-preview", review, review=decision(report), crm_overrides=overrides)
        assert mini["template"] == "salon-v3" and len(mini["samples"]) == 2
        assert all(row["notes"] for row in mini["samples"])
        assert mini["samples"][0]["notes"] == "Prefers a quiet visit."
        assert "rep@example.org" not in str(mini) and "2075550199" not in str(mini)
        post("preview", review, 422, review={"allow_fiction": True})
        preview = post("preview", review, crm_overrides=overrides, review={**decision(report), "answers": [
            dict(area="staff", field="escalation_hours", entity="Sam Hall", value="Mon 09:00-18:00")
        ]})
        assert preview["totals"]["services"] == 3 and preview["totals"]["assignments"] == 3
        assert not scalar("select payload::text like %s from nodemere_private.demo_preparations", ("%Judy%",))
        cur.execute("update business_memberships set status='inactive' where business_id=1")
        post("apply", preview, 409, confirm=True)
        cur.execute("update business_memberships set status='active' where business_id=1")
        assert act(rep, "request", 2) == "pending"
        post("apply", preview, 409, confirm=True)
        assert act(owner, "deny", 2, scalar("select id from demo_resets where outcome='pending'")) == "denied"
        raw.corrupt = True
        post("apply", preview, 503, confirm=True)
        assert raw.rejected_link
        assert scalar("select count(*) from people where business_id=1") == 0
        assert scalar("select count(*) from staff where business_id=1") == 0
        assert post("readiness")["stage"] == "preview"
        raw.corrupt = False
        started = time.monotonic()
        with ThreadPoolExecutor(2) as pool:
            def attempt(_):
                with tenant_scope(tenant):
                    return client.post(BASE+"apply", json=dict(revision=preview["revision"], confirm=True))
            responses = list(pool.map(attempt, range(2)))
        assert sorted(r.status_code for r in responses) == [200,409], [r.text[:160] for r in responses]
        saved = post("readiness")
        assert saved["stage"] == "prepared" and refresh.call_count == 1
        counts = post("inspect", saved)["summary"]["counts"]
        print("Concurrent apply in %.2fs" % (time.monotonic()-started), counts)
        assert counts["people"] == 200 and counts["appointments"] >= 1500 and counts["call_logs"] >= 300
        for name, count in counts.items():
            assert scalar(f"select count(*) from {name} where business_id=1") == count
        assert scalar("select count(*) from people where business_id=2") == 1
        assert scalar("select name from businesses where id=2") == "Normal"
        assert scalar("select name from businesses where id=1") == TARGET["name"]
        assert not scalar("select count(*) from call_logs where business_id=1 and (has_audio or demo_generation<>2 or source<>'demo')")
        assert not scalar("select count(*) from call_logs c join appointments a on c.appointment_id=a.id where c.person_id<>a.person_id")
        person = scalar("select to_jsonb(p) from people p where business_id=1 limit 1")
        assert person["first_name"].startswith("ndmenc:")
        assert scalar("select count(*) from people where business_id=1 and left(phone,10)='ndmenc:v1:' and left(email,10)='ndmenc:v1:'") == 200
        assert scalar("select label from people_schema where business_id=1 and field_key='custom_goal'") == "Guest goals"
        cur.execute("select to_jsonb(s) from staff s where business_id=1")
        assert all(store.decode("staff", row)["phone"] == "+12075550199" for (row,) in cur.fetchall())
        cur.execute("select to_jsonb(p) from people p where business_id=1")
        decoded_notes = []
        for (row,) in cur.fetchall():
            decoded = store.decode("people", row)
            assert (decoded["phone"], decoded["email"]) == ("+12075550123", "rep@example.org")
            decoded_notes.append(decoded["notes"])
        assert "Prefers a quiet visit." in decoded_notes
        assert not any("rep@example.org" in str(call) or "2075550123" in str(call) for call in lookup.call_args_list)
        assert scalar("select contact_details is not null from nodemere_private.demo_preparations where business_id=1")
        call = scalar("select to_jsonb(c) from call_logs c where business_id=1 limit 1")
        assert store.decode("call_logs", call)["transcript_jsonb"][0]["role"] == "agent"
        assert act(owner, "reset", 2) == "completed"
        assert not scalar("select count(*) from nodemere_private.demo_preparations")
        post("inspect", saved, 409)
        assert post("readiness")["stage"] == "blocked"
        assert not scalar("select count(*) from people where business_id=1")
        # Simulate a process loss between claim and research completion.
        tenant = Tenant(rep, 1, rep, is_demo=True, demo_generation=3)
        with patch("backend.demo_preparation.research_worker"):
            abandoned = post("research", confirm_contacts(post("readiness")), target=TARGET)
            post("research", abandoned, 409, target=TARGET)
            cur.execute("update nodemere_private.demo_preparations set changed_at=now()-interval '21 minutes'")
            assert post("readiness")["retryable"]
            resumed = post("research", abandoned, target=TARGET)
            assert resumed["revision"] != abandoned["revision"]
            assert not scalar("select nodemere_prepare_demo(%s,1,3,'guard',%s)", (rep, abandoned["revision"]))
            assert act(owner, "reset", 3) == "completed"
            post("inspect", resumed, 409)
        tenant = Tenant(rep, 1, rep, is_demo=True, demo_generation=4)
        raw.rows["businesses"][0]["demo_generation"] = 4
        lookup.side_effect = [dict(report, status="partial", candidates=[{"match": "verified"}],
                                   questions=[{"kind": "identity", "message": "Official website?"}])]
        post("research", confirm_contacts(post("readiness")), target=TARGET)
        identity = post("readiness")
        assert post("inspect", identity)["can_use_listing"]
        before = lookup.call_count
        listed = post("research", identity, target=TARGET, listing_only=True)
        assert listed["stage"] == "review" and lookup.call_count == before
        assert "No confirmed" in post("inspect", listed)["coverage"][-1]
    print("PASS: private draft, encrypted bulk load, rollback, stale requests, concurrency, reset and tenant isolation")


if __name__ == "__main__":
    check_demo_postgres.run(exercise)
