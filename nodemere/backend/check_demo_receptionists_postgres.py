"""Run the Phase 5 transaction and reset races on a throwaway PostgreSQL cluster."""
from pathlib import Path
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch
import json
import os
import secrets

from psycopg2.extras import Json
from fastapi import FastAPI
from fastapi.testclient import TestClient

from .check_demo_postgres import run
from .check_preparation_postgres import extend
from .authorization import Tenant, tenant_scope
from .envelope import Envelope, b64
from .protected_data import ProtectedClient
from .test_phase1_security import FakeDatabase, main
from .test_demo_receptionists import DESIGN, CATALOG, BASE
from . import demo_receptionists as phase


def exercise(cur, scalar, rejected, act, owner, rep, viewer, connect):
    extend(cur)
    root = Path(__file__).parents[1]
    cur.execute("""
      alter table users add column plan text default 'free';
      create table receptionist_catalog(id bigint primary key,full_name text,first_name text,description text,
        stereotype text,avatar text,traits jsonb,voice text,age int,gender text,is_active boolean,elevenlabs_voice_id text);
      create sequence hired_fixture_seq start 100;
      alter table hired_receptionists alter column id set default nextval('hired_fixture_seq'),
        add column catalog_id bigint references receptionist_catalog,add column full_name text,add column first_name text,
        add column description text,add column stereotype text,add column avatar text,add column traits jsonb,add column voice text,
        add column age int,add column gender text,add column user_id uuid,add column elevenlabs_voice_id text,add column hired_at timestamptz default now();
      alter table created_receptionists add column id bigserial primary key,add column user_id uuid,
        add column design_candidate_id text,add column voice_id text,add column full_name text,add column first_name text,add column description text,
        add column traits jsonb,add column age text,add column gender text,add column selected_portrait_url text,
        add column voice_preview_url text,add column converted_at timestamptz;
      create table plans(slug text,entitlements jsonb, features jsonb);
      insert into receptionist_catalog values(10,'Avery Stone','Avery','Calm and warm','Professional','catalog.png','["Calm"]','preview',31,'Female',true,'catalog-voice');
    """)
    native = (root / "sql/2026_09_27_created_receptionist_lifecycle.sql").read_text()
    begin = native.index("create or replace function public.nodemere_hire_created_receptionist")
    cur.execute(native[begin:native.index("end $$;", begin)+len("end $$;")])
    cur.execute((root / "sql/2026_11_01_audition_creation_quota.sql").read_text())
    cur.execute((root / "sql/2026_12_23_demo_receptionists.sql").read_text())
    # Synthetic prepared draft, bound to the last completed owner reset.
    cur.execute("update businesses set demo_state='active' where id=1")
    revision = str(uuid4())
    sealed = Json({"_nodemere_envelope": {"fixture": True}})
    cur.execute("""insert into nodemere_private.demo_preparations(business_id,generation,actor,revision,stage,payload)
                   values(1,2,%s,%s,'prepared',%s)""", (rep,revision,sealed))
    call = "select nodemere_demo_receptionist_step(%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    def step(op, *, who=rep, workspace=1, epoch=2, worker=None, payload=None, selection=None, failure=None):
        return scalar(call, (who,workspace,epoch,revision,op,worker,Json(payload) if payload else None,
                             Json(selection) if selection else None,failure))
    for role in ("anon", "authenticated"):
        rejected(role, f"select nodemere_demo_receptionist_step('{rep}',1,2,'{revision}','read')")
        rejected(role, "select * from nodemere_private.demo_receptionists")
    assert step("read", who=owner) is None
    assert step("read", workspace=2) is None
    assert step("read", epoch=1) is None
    assert step("read")["stage"] == "unstarted"
    envelope = {"_nodemere_envelope": {"fixture": True}}
    assert step("init", payload=envelope)["stage"] == "design"
    def claim(_):
        with connect() as db, db.cursor() as c:
            c.execute("set role service_role")
            c.execute(call,(rep,1,2,revision,"claim",None,None,None,None))
            return c.fetchone()[0]
    with ThreadPoolExecutor(6) as pool:
        winners = [v for v in pool.map(claim,range(6)) if v]
    assert len(winners)==1
    job=winners[0]
    assert act(owner,"reset",2)=="audition_busy"
    assert act(rep,"request",2)=="pending"
    pending=scalar("select id from demo_resets where outcome='pending'")
    assert act(owner,"approve",2,pending)=="audition_busy"
    assert step("guard",worker=job["lease"]) is None
    assert step("complete",worker=job["lease"],payload=envelope)["stage"]=="portrait"
    assert step("claim") is None
    assert act(owner,"deny",2,pending)=="denied"
    job=step("claim")
    assert step("complete",worker=str(uuid4()),payload=envelope) is None
    assert step("fail",worker=job["lease"],failure="portrait failed")["stage"]=="portrait"
    assert step("restart",payload=envelope,selection={"candidate_id":"expired-preview"})["stage"]=="design"
    old=step("claim")
    cur.execute("update nodemere_private.demo_receptionists set lease_until=now()-interval '1 minute'")
    job=step("claim")
    assert job["lease"]!=old["lease"]
    assert step("complete",worker=old["lease"],payload=envelope) is None
    assert step("complete",worker=job["lease"],payload=envelope)["stage"]=="portrait"
    job=step("claim")
    assert step("complete",worker=job["lease"],payload=envelope)["stage"]=="save"
    job=step("claim")
    created_id=scalar("""insert into created_receptionists(business_id,user_id,status,design_candidate_id,voice_id,full_name,first_name,
        description,traits,age,gender,selected_portrait_url,voice_preview_url)
        values(1,%s,'ready','candidate','custom-voice','Maya Reed','Maya','Warm voice','["Friendly"]','Young adult','Female','custom.png','custom.mp3')
        returning id""",(rep,))
    assert step("fail",worker=job["lease"],failure="lost response")["stage"]=="save"
    assert step("restart",payload=envelope,selection={"candidate_id":"candidate"}) is None
    job=step("claim")
    selection={"catalog_key":"10","catalog_voice":"catalog-voice","created_id":created_id,
               "custom_voice":"custom-voice","design":{"voice_description":"Tailored salon voice"}}
    assert step("complete",worker=job["lease"],payload=envelope,selection=selection)["stage"]=="hire"
    assert scalar("select demo_design->>'voice_description' from created_receptionists where id=%s",(created_id,))=="Tailored salon voice"
    job=step("claim")
    assert step("guard",worker=job["lease"])["stage"]=="hire"
    # Bad provider binding cannot half-hire.
    rejected("postgres",f"select nodemere_demo_receptionist_step('{rep}',1,2,'{revision}','complete','{job['lease']}',"
             +"""'{"_nodemere_envelope":{}}','{"catalog_key":"10","catalog_voice":"wrong","created_id":1}')""")
    assert scalar("select count(*) from hired_receptionists where business_id=1 and is_active") == 0
    done=step("complete",worker=job["lease"],payload=envelope,selection=selection)
    assert done["stage"]=="done" and done["result"]["custom"]["voice_id"]=="custom-voice"
    assert done["result"]["default_id"]==done["result"]["custom"]["id"]
    assert step("claim") is None
    assert step("complete",worker=job["lease"],payload=envelope,selection=selection) is None
    assert scalar("select count(*) from hired_receptionists where business_id=1 and is_active")==2
    assert scalar("select elevenlabs_voice_id from hired_receptionists where business_id=1 and direction='all'")=="custom-voice"
    # Server-side quota inherits the demo's Pro simulation. Ordinary Free remains capped at two.
    for i in range(15):
        scalar("select nodemere_reserve_audition_creation(%s,1,%s)",(rep,f"demo-{i}"))
    rejected("postgres",f"select nodemere_reserve_audition_creation('{rep}',1,'demo-16')")
    for i in range(2):
        scalar("select nodemere_reserve_audition_creation(%s,2,%s)",(owner,f"normal-{i}"))
    rejected("postgres",f"select nodemere_reserve_audition_creation('{owner}',2,'normal-3')")
    assert act(owner,"reset",2)=="completed"
    assert step("read") is None
    assert scalar("select status from created_receptionists where id=%s",(created_id,))=="archived"
    assert scalar("select voice_id from created_receptionists where id=%s",(created_id,))=="custom-voice"
    assert scalar("select selected_portrait_url from created_receptionists where id=%s",(created_id,))=="custom.png"
    assert scalar("select count(*) from hired_receptionists where business_id=1 and is_active")==0
    print("PASS: concurrent claim, reset lease, retries, pair transaction, simulated quota, asset preservation")
    http_workflow(cur, scalar, rep, connect)


def http_workflow(cur, scalar, rep, connect):
    class Database(FakeDatabase):
        def rpc(self, name, args):
            if name == "nodemere_provision_data_key":
                row = dict(args["candidate"], active=True)
                self.rows["business_data_keys"].append(row)
                return SimpleNamespace(execute=lambda: SimpleNamespace(data=row))
            if name == "nodemere_prepare_demo":
                fields = ("actor_id","workspace","epoch","op","token","sealed","plan")
            elif name == "nodemere_demo_receptionist_step":
                fields = ("actor_id","workspace","epoch","revision","operation","worker","sealed","selection","error_code")
            else:
                raise AssertionError(name)
            def execute():
                values = tuple(Json(args[k]) if k in ("sealed","selection","plan") and args.get(k) else args.get(k) for k in fields)
                with connect() as db, db.cursor() as cursor:
                    cursor.execute("set role service_role")
                    cursor.execute("select "+name+"("+",".join(["%s"]*len(fields))+")", values)
                    return SimpleNamespace(data=cursor.fetchone()[0])
            return SimpleNamespace(execute=execute)

    raw = Database()
    raw.rows.update(business_data_keys=[], receptionist_catalog=[CATALOG], created_receptionists=[])
    store = ProtectedClient(raw)
    tenant = Tenant(rep,1,rep,is_demo=True,demo_generation=3)
    draft_id, revision = str(uuid4()), str(uuid4())
    def save(payload, **kwargs):
        kwargs["before_provider"]()
        with connect() as db, db.cursor() as cursor:
            cursor.execute("""insert into created_receptionists(business_id,user_id,status,design_candidate_id,voice_id,
              full_name,first_name,description,traits,age,gender,selected_portrait_url,voice_preview_url)
              values(1,%s,'ready','candidate-api','voice-api','Maya Reed','Maya','Warm','["Friendly"]',
              'Young adult','Female','portrait-api.png','preview-api.mp3') returning id""",(rep,))
            return {"created_receptionist_id":cursor.fetchone()[0],"voice_id":"voice-api"}
    with patch.dict(os.environ,NODEMERE_KEK_RING=json.dumps({"test":b64(secrets.token_bytes(32))}),NODEMERE_ACTIVE_KEK="test"), \
            patch.object(main,"elevenlabs_api_key","test-secret"),patch.object(main,"openrouter_api_key","test-secret"), \
            patch.object(phase,"verify_voice"),patch.object(phase,"verify_ticket"),patch.object(phase,"reserve_generation",return_value="gen-api"), \
            patch.object(phase,"finish_generation"),patch.object(phase,"main_refresh") as refresh, \
            patch.object(phase,"design_voice") as design,patch.object(phase,"generate_portraits") as portraits, \
            patch.object(phase,"save_voice",side_effect=save) as saved:
        data=Envelope(store.database).encode({"catalog":{}},json_column=True,business_id=1,
            resource="demo_preparations",record_id=draft_id,field="payload")
        cur.execute("update businesses set demo_state='active' where id=1")
        cur.execute("""insert into nodemere_private.demo_preparations(id,business_id,generation,actor,revision,stage,payload)
                    values(%s,1,3,%s,%s,'prepared',%s)""",(draft_id,rep,revision,Json(data)))
        design.return_value={"voice_description":DESIGN["voice_description"],"previews":[
            {"generated_voice_id":"candidate-api","ticket":"x"*50,"audio_base_64":"fake-preview"}]}
        portraits.return_value={"model":"preset","images":[{"data_url":"fake-portrait"}]}
        app=FastAPI()
        app.include_router(phase.build_router(store))
        client=TestClient(app)
        with tenant_scope(tenant):
            response=client.post(BASE+"receptionists_prepare",json={"revision":revision,"confirm":True,"design":DESIGN})
            assert response.status_code==200,response.text[:300]
            cur.execute("select row_to_json(h) from hired_receptionists h where business_id=1")
            raw.rows["hired_receptionists"] = [row[0] for row in cur.fetchall()]
            status=client.post(BASE+"receptionists_status",json={"revision":revision})
            assert status.status_code==200,status.text[:300]
            result=status.json()
            assert result["stage"]=="done",result
            assert result["presentation_ready"],result
            assert result["receptionists"]["custom"]["voice_id"]=="voice-api"
            response=client.post(BASE+"receptionists_prepare",json={"revision":revision,"confirm":True})
            assert response.json()["presentation_ready"]
        assert design.call_count==portraits.call_count==saved.call_count==refresh.call_count==1
        assert not scalar("select payload::text like %s from nodemere_private.demo_receptionists",("%Maya Reed%",))
        assert scalar("select count(*) from hired_receptionists where business_id=1 and is_active")==2
    print("PASS: FastAPI -> encrypted checkpoint worker -> native pair RPC -> persisted completion (simulated providers)")


if __name__ == "__main__":
    run(exercise)
