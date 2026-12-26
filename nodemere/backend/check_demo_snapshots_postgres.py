"""Disposable PostgreSQL exercise of the Locker snapshot and cleanup transactions."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
import json
import os
import secrets

from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg2.extras import Json

from .check_demo_postgres import run
from .check_demo_receptionists_postgres import exercise as prior
from .test_demo_preparation import sample_report, decision
from .test_demo_receptionists import DESIGN
from .test_phase1_security import FakeDatabase, main
from .authorization import Tenant, tenant_scope
from .demo_catalog import Review, build_catalog
from .demo_preparation import encode_plan
from .demo_receptionists import selection
from .demo_snapshots import build_router, seal
from .envelope import Envelope, b64
from .protected_data import ProtectedClient


def extend(cur):
    cur.execute("""
      alter table staff add column email text,add column phone text,add column avatar text,add column escalations boolean,add column acknowledgements jsonb;
      alter table appointments add column custom_fields jsonb;
      alter table appointments_schema add column field_key text,add column label text,add column field_type text,
        add column position int,add column is_active boolean,add column config jsonb;
      alter table account_settings add column id uuid,add column user_id uuid,
        add column default_appointment_duration int,add column appointment_buffer_minutes int,
        add column auto_confirm_appointments boolean,add column allow_cancellations boolean,
        add column cancellation_window_hours int,add column intro_message_prompt text,
        add column autonomy_index int,add column preferences jsonb;
      alter table people_docs add column storage_path text,add column storage_bucket text;
      alter table call_logs add column audio_storage_path text;
      alter table call_logs add column conversation_id text;
      alter table intercom add column elevenlabs_conversation_id text;
      create table custom_voices(provider_voice_id text,business_id bigint);
    """)
    migration=Path(__file__).parents[1]/"sql/2026_12_23_demo_snapshots.sql"
    cur.execute(migration.read_text(encoding="utf8"))
    root = Path(__file__).parents[1]/"sql"
    cur.execute((root / "2026_12_25_demo_salon_escalations.sql").read_text(encoding="utf8"))
    cur.execute((root / "2026_12_25_demo_salon_v3_loader.sql").read_text(encoding="utf8"))


def exercise(cur,scalar,rejected,act,owner,rep,viewer,connect,report_check=None):
    prior(cur,scalar,rejected,act,owner,rep,viewer,connect)
    extend(cur)
    assert act(owner,"reset",3)=="completed"
    assert scalar("select nodemere_demo_cleanup_pending(1)")
    assert not scalar("select nodemere_claim_demo(4)")
    assert scalar("select nodemere_prepare_demo(%s,1,4,'check')",(rep,)) is None
    def cleanup(operation, target=None, epoch=None, worker=None, problem=None, version=None):
        return scalar("select nodemere_demo_cleanup(%s,%s,%s,%s,%s,%s,%s)",
                      (owner,operation,target,epoch,worker,problem,version))
    queue=cleanup("claim_reset")
    assert queue["generation"]==3
    assert cleanup("finish_reset",epoch=3,worker=queue["lease"],problem="temporary failure")["ok"]
    assert scalar("select nodemere_demo_cleanup_pending(1)")
    queue=cleanup("claim_reset")
    assert cleanup("finish_reset",epoch=3,worker=queue["lease"])["ok"]
    assert not scalar("select nodemere_demo_cleanup_pending(1)")

    class Database(FakeDatabase):
        def rpc(self,name,args):
            if name=="nodemere_provision_data_key":
                row=dict(args["candidate"],active=True)
                self.rows["business_data_keys"].append(row)
                return SimpleNamespace(execute=lambda:SimpleNamespace(data=row))
            fields={"nodemere_demo_snapshot":("actor","operation","epoch","target","expected_version","input"),
                    "nodemere_demo_cleanup":("actor","operation","target","epoch","worker","problem","expected_version"),
                    "nodemere_demo_report":("actor","operation","target","expected_version","attestation"),
                    "nodemere_demo_import":("actor","destination","operation","target","review_id","input")}[name]
            def execute():
                with connect() as db, db.cursor() as cursor:
                    cursor.execute("set role service_role")
                    values=tuple(Json(args[k]) if k in ("input","attestation") and args.get(k) else args.get(k) for k in fields)
                    try:
                        cursor.execute("select "+name+"("+",".join(["%s"]*len(fields))+")",values)
                    except Exception as error:
                        print("Local fixture SQL:",name,args.get("operation"),str(error)[:550])
                        raise
                    return SimpleNamespace(data=cursor.fetchone()[0])
            return SimpleNamespace(execute=execute)
    raw=Database()
    raw.rows["business_data_keys"]=[]
    store=ProtectedClient(raw)
    app=FastAPI()
    app.include_router(build_router(store))
    client=TestClient(app)
    tenant=Tenant(owner,2,owner)
    def post(action,generation, status=200, **kwargs):
        with tenant_scope(tenant):
            response=client.post("/api/demo/snapshots",json=dict(action=action,generation=generation,**kwargs))
        assert response.status_code==status,response.text[:400]
        return response.json()
    def listing(who=tenant):
        with tenant_scope(who):
            response=client.get("/api/demo/snapshots")
        assert response.status_code==200,response.text[:400]
        return response.json()
    def prepare(epoch,name):
        user=Tenant(rep,1,rep,is_demo=True,demo_generation=epoch)
        report=sample_report()
        catalog=build_catalog(report,Review(**decision(report),answers=[
            dict(area="identity",field="name",value=name,confirmed=True),
            dict(area="staff",field="escalation_hours",entity="Sam Hall",value="Mon 09:00-18:00")]))
        job={"id":str(uuid4()),"binding":scalar("select encryption_record_id from businesses where id=1")}
        assert scalar("select nodemere_claim_demo(%s)",(epoch,))
        job["contact_details"] = seal(Envelope(store.database),
            {"phone": "+12075550123", "email": "rep@example.org", "escalation_phone": "+12075550199"}, 1, job["id"],
            "demo_preparations", field="contact_details")
        overrides={"fields":[{"field_key":"custom_goal","label":"Guest goals"}],
                   "notes":[{"ref":"client-1","notes":"Prefers a quiet visit."}]}
        plan=encode_plan(store,user,job,catalog,overrides)
        cur.execute("select nodemere_private.load_salon(b,%s) from businesses b where id=1",(Json(plan),))
        draft=dict(catalog=catalog,report=report,crm_overrides=overrides,summary=dict(template=plan["template"],as_of=plan["as_of"],counts={}))
        engine=Envelope(store.database)
        cur.execute("""insert into nodemere_private.demo_preparations(id,business_id,generation,actor,stage,payload)
                   values(%s,1,%s,%s,'prepared',%s)""",(job["id"],epoch,rep,Json(seal(engine,draft,1,job["id"],"demo_preparations"))))
        voice="voice-"+name.replace(" ","-")
        candidate="candidate-"+name
        cid=scalar("""insert into created_receptionists(business_id,user_id,status,voice_id,design_candidate_id,demo_generation,
            full_name,first_name,description,traits,age,gender,selected_portrait_url,voice_preview_url)
            values(1,%s,'ready',%s,%s,%s,'Maya Reed','Maya','Warm','["Friendly"]','Young adult','Female',%s,%s) returning id""",
            (rep,voice,candidate,epoch,name+".png",name+".mp3"))
        receivers=dict(design=DESIGN,created_id=cid,custom_voice=voice,catalog_voice="catalog-voice",
                       candidate_id=candidate,generation_id=candidate,provider_description="Voice",portrait_model="preset")
        result=scalar("select nodemere_private.hire_demo_pair(b,%s) from businesses b where id=1",(Json(selection(receivers)),))
        cur.execute("""insert into nodemere_private.demo_receptionists(preparation_id,business_id,generation,stage,payload,result)
                   values(%s,1,%s,'done',%s,%s)""",
                   (job["id"],epoch,Json(seal(engine,receivers,1,job["id"],"demo_receptionists")),Json(result)))
        return cid

    with patch.dict(os.environ,NODEMERE_KEK_RING=json.dumps({"test":b64(secrets.token_bytes(32))}),NODEMERE_ACTIVE_KEK="test"), \
            patch("backend.demo_snapshot_cleanup.verify_assets"),patch("backend.demo_snapshots.refresh_knowledge"), \
            patch("backend.demo_snapshot_cleanup.remove_knowledge"),patch("backend.demo_snapshot_cleanup.provider_absent"), \
            patch("backend.demo_snapshot_cleanup.remove_conversation") as conversation_cleanup, \
            patch("backend.demo_snapshot_cleanup.audition_path",return_value=("voices","test/path")), \
            patch("backend.demo_snapshot_cleanup.remove_file") as remove:
        for role in ("anon","authenticated"):
            rejected(role,f"select nodemere_demo_snapshot('{owner}','list')")
            rejected(role,"select * from nodemere_private.demo_snapshots")
        aid=prepare(4,"Salon A")
        assert listing()["active"]["state"]=="Not Saved"
        a=post("save",4)["id"]
        assert listing()["active"]["state"]=="Saved"
        first=next(i for i in listing()["items"] if i["id"]==a)
        assert first["version"]==1 and "credential" not in first
        code=post("reveal",4,snapshot_id=a,version=1)["code"]
        assert len(code)==8 and code.isdigit()
        assert scalar("select payload::text not like %s from nodemere_private.demo_snapshots where id=%s",("%Salon A%",a))
        assert act(owner,"grant",4,user=viewer)=="updated"
        # Viewer may read metadata but not obtain credentials or mutate.
        with tenant_scope(Tenant(viewer,2,owner)):
            assert client.get("/api/demo/snapshots").json()["role"]=="viewer"
            assert client.post("/api/demo/snapshots",json=dict(action="reveal",generation=4,snapshot_id=a,version=1)).status_code==409
        if report_check:
            report_check("saved",cur,scalar,rejected,store,app,client,owner,rep,viewer,a)
        # Incidental call and People data do not dirty the prepared configuration.
        cur.execute("insert into people(business_id,user_id) values(1,%s)",(rep,))
        cur.execute("insert into call_logs(business_id,demo_generation,conversation_id,status,ended_at) values(1,4,'demo-call','completed',now())")
        assert listing()["active"]["state"]=="Saved"
        cur.execute("update services set description='intentional change' where business_id=1")
        assert listing()["active"]["state"]=="Unsaved Changes"
        if report_check:
            report_check("changed",cur,scalar,rejected,store,app,client,owner,rep,viewer,a)
        with patch("backend.demo_snapshots.snapshot_data",side_effect=RuntimeError("interrupted")):
            post("save",4,503)
        assert listing()["active"]["state"]=="Save Failed"
        assert scalar("select version from nodemere_private.demo_snapshots where id=%s",(a,))==1
        assert post("reveal",4,snapshot_id=a,version=1)["code"]==code
        assert post("save_reset",4,confirm=True)["outcome"]=="completed"
        conversation_cleanup.assert_called_once_with(1,4,"demo-call")
        assert not scalar("select nodemere_demo_cleanup_pending(1)")
        assert scalar("select count(*) from people where business_id=1")==0
        assert scalar("select voice_id from created_receptionists where id=%s",(aid,))=="voice-Salon-A"
        prepare(5,"Salon B")
        assert scalar("select name from businesses where id=1")=="Salon B"
        assert scalar("select count(*) from services where business_id=1 and description='intentional change'")==0
        assert scalar("select elevenlabs_voice_id from hired_receptionists where business_id=1 and direction='all'")=="voice-Salon-B"
        b=post("save",5)["id"]
        assert b!=a
        assert post("restore",5,409,snapshot_id=a,version=2,confirm=True)
        assert act(owner,"reset",5)=="completed"
        post("cleanup",6)
        restored=post("restore",6,snapshot_id=a,version=2,confirm=True)
        assert restored["restored"] and restored["receptionists"]["custom"]["created_id"]==aid
        assert scalar("select name from businesses where id=1")=="Salon A"
        assert scalar("select count(*) from people where business_id=1")==200
        assert scalar("select label from people_schema where business_id=1 and field_key='custom_goal'")=="Guest goals"
        cur.execute("select to_jsonb(p) from people p where business_id=1")
        assert any(store.decode("people", row)["notes"] == "Prefers a quiet visit." for (row,) in cur.fetchall())
        assert scalar("select count(*) from appointments where business_id=1")>=1500
        assert scalar("select count(*) from call_logs where business_id=1 and demo_generation=6")>=300
        assert scalar("select count(*) from appointments where business_id=1 and date between current_date and current_date+30")>0
        assert scalar("select count(*) from call_logs where business_id=1 and started_at >= now()-interval '14 days'")>0
        assert scalar("select count(*) from services where business_id=1 and description='intentional change'")==3
        assert scalar("select count(*) from appointments a join people p on a.person_id=p.id where a.business_id=1 and p.business_id=1")>=1500
        assert listing()["active"]["state"]=="Saved"
        if report_check:
            report_check("restored",cur,scalar,rejected,store,app,client,owner,rep,viewer,a)
        assert post("delete_preview",6,snapshot_id=a,version=2)["active"] is True
        # Shared voice is retained even while the prospect and exclusive assets are deleted.
        cur.execute("insert into custom_voices values('voice-Salon-B',2)")
        cur.execute("insert into hired_receptionists(business_id,user_id,avatar,elevenlabs_voice_id,is_active) values(2,%s,'Salon B.png','voice-Salon-B',true)",(owner,))
        preview=post("delete_preview",6,snapshot_id=b,version=1)
        assert preview["keep_voice"] is True
        assert preview["keep_portrait"] is True
        remove.side_effect=RuntimeError("storage failure")
        post("delete",6,snapshot_id=b,version=1,confirm=True)
        assert next(v for v in listing()["items"] if v["id"]==b)["deletion_state"]=="failed"
        remove.side_effect=None
        post("delete",6,snapshot_id=b,version=1,confirm=True)
        assert all(v["id"]!=b for v in listing()["items"])
        assert scalar("select count(*) from custom_voices where provider_voice_id='voice-Salon-B' and business_id=2")==1
        assert scalar("select name from businesses where id=2")=="Normal"
        # The active-prospect delete performs the confirmed owner reset and
        # cleanup before deleting its exclusively owned creation.
        post("delete",6,snapshot_id=a,version=2,confirm=True)
        assert listing()["state"]=="ready"
        assert all(v["id"]!=a for v in listing()["items"]),listing()["items"]
        assert scalar("select count(*) from created_receptionists where id=%s",(aid,))==0
        assert scalar("select count(*) from people where business_id=1")==0
        if report_check:
            report_check("deleted",cur,scalar,rejected,store,app,client,owner,rep,viewer,a)
    print("PASS: save and failed save retention, fixed code, owner/viewer, reset cleanup, B load, A restore and shared-asset deletion retry")


if __name__=="__main__":
    run(exercise)
