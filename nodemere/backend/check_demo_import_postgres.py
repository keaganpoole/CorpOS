"""Real PostgreSQL and HTTP conversion checks with throwaway accounts and assets."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

from psycopg2.extras import Json

from .authorization import Tenant, tenant_scope
from .check_demo_postgres import run
from .check_demo_snapshots_postgres import exercise
from .check_demo_reports_postgres import report_check
from .demo_import import build_router
from . import demo_import
from .envelope import Envelope

BASE = "/api/demo/import"


def check(stage, cur, scalar, rejected, store, app, client, owner, rep, viewer, snapshot):
    report_check(stage, cur, scalar, rejected, store, app, client, owner, rep, viewer, snapshot)
    if stage == "saved":
        cur.execute("alter table created_receptionists add column voice_name text,add column voice_description text,add column selected_portrait_id text")
        cur.execute((Path(__file__).parents[1]/"sql/2026_12_23_demo_import.sql").read_text())
        app.include_router(build_router(store))
        for role in ("anon", "authenticated"):
            rejected(role, f"select nodemere_demo_import('{owner}',2,'attempt','{snapshot}')")
            rejected(role, "select * from nodemere_private.demo_import_reviews")
        return
    if stage == "deleted":
        assert scalar("select count(*) from created_receptionists where business_id=2 and voice_id='voice-Salon-A' and selected_portrait_url='Salon A.png' and voice_preview_url='Salon A.mp3'")==1
        assert scalar("select count(*) from people where business_id=2")==1
        assert scalar("select count(*) from call_logs where business_id=2")==1
        assert scalar("select count(*) from nodemere_private.demo_import_reviews where snapshot_id=%s and summary is null",(snapshot,))==0
        created=scalar("select id from created_receptionists where business_id=2 and voice_id='voice-Salon-A'")
        hire=scalar("select nodemere_hire_created_receptionist(%s,%s,2,3)",(created,owner))
        assert hire["receptionist"]["elevenlabs_voice_id"]=="voice-Salon-A"
        assert hire["receptionist"]["avatar"]=="Salon A.png" and hire["receptionist"]["voice"]=="Salon A.mp3"
        print("PASS: imported exact assets survive source deletion")
        return
    if stage != "restored":
        return

    account = Tenant(owner,2,owner)
    with tenant_scope(account):
        code = client.post("/api/demo/snapshots",json=dict(action="reveal",generation=6,snapshot_id=snapshot,version=2)).json()["code"]
    def request(path="", data=None, expected=200, identity=account):
        with tenant_scope(identity):
            response = client.get(BASE+path) if data is None else client.post(BASE+path,json=data)
        assert response.status_code==expected, (response.status_code,response.text[:350])
        return response.json()

    credentials=dict(demo_id=snapshot,code=code)
    request("/access",credentials,403,Tenant(rep,1,rep,is_demo=True))
    request("/access",credentials,403,Tenant(viewer,2,owner,role="STAFF"))
    unapproved=scalar("select jsonb_build_object('id',id,'version',version) from nodemere_private.demo_snapshots where id<>%s and approval_state='draft' and deletion_state='available' and payload is not null order by saved_at desc limit 1",(snapshot,))
    with tenant_scope(account):
        denied_source=client.post("/api/demo/snapshots",json=dict(action="reveal",generation=6,snapshot_id=unapproved["id"],version=unapproved["version"]))
        assert denied_source.status_code==200,denied_source.text[:200]
        unapproved_code=denied_source.json()["code"]
    request("/access",dict(demo_id=unapproved["id"],code=unapproved_code),403)
    cur.execute("delete from nodemere_private.demo_import_attempts where business_id=2")
    for _ in range(10):
        request("/access",dict(demo_id=str(uuid4()),code="00000000"),403)
    request("/access",credentials,429)
    cur.execute("update nodemere_private.demo_import_attempts set window_start=now()-interval '16 minutes'")
    request("/access",dict(demo_id=snapshot,code="00000000" if code!="00000000" else "11111111"),403)

    # An empty ordinary account can scan the package without a single write.
    other=str(uuid4())
    cur.execute("insert into users(id,account_status) values(%s,'active')",(other,))
    cur.execute("insert into businesses(id,user_id,name,encryption_record_id) values(3,%s,'Empty account',gen_random_uuid())",(other,))
    cur.execute("insert into business_memberships values(%s,3,'OWNER','active')",(other,))
    empty=Tenant(other,3,other)
    blank_path="/"+request("/access",credentials,identity=empty)["review_id"]
    blank=request(blank_path,identity=empty)
    assert sum(r["state"]=="ready" for r in blank["items"] if r["category"] in ("services","staff"))==6
    assert not scalar("select count(*) from services where business_id=3")
    request(blank_path+"/cancel",{},identity=empty)

    # Existing real bio and one existing service; duplicates must never be inserted.
    binding=scalar("select encryption_record_id from businesses where id=2")
    if binding is None:
        binding=str(uuid4())
        cur.execute("update businesses set encryption_record_id=%s where id=2",(binding,))
    bio=store.encode("businesses",{"about_us":"Real existing bio"},existing={"id":2,"encryption_record_id":binding},engine=Envelope(store.database))
    cur.execute("update businesses set about_us=%s where id=2",(bio["about_us"],))
    cur.execute("insert into services(id,business_id,user_id,name,price_type,price_min,is_active) values(gen_random_uuid(),2,%s,'Haircut','fixed',99,true)",(owner,))
    opened=request("/access",credentials)
    review_id=opened["review_id"]
    path="/"+review_id
    review=request(path)
    assert scalar("select count(*) from staff where business_id=2")==1
    assert review["prospect"]=="Salon A"
    assert request(path,expected=409,identity=Tenant(str(uuid4()),2,str(uuid4()))) is not None
    request(path+"/cancel",{})
    request(path,expected=409)
    review_id=request("/access",credentials)["review_id"]
    path="/"+review_id
    review=request(path)
    assert not any(x["category"] in ("activity","settings") for x in review["items"])
    print("Review inventory:",review["counts"])
    bio_item=next(x for x in review["items"] if x["field"]=="about_us")
    assert bio_item["state"]=="conflict" and "append" in bio_item["actions"]
    price=next(x for x in review["items"] if x["field"]=="price")
    assert price["state"]=="conflict" and "append" not in price["actions"]
    assert any(x["category"]=="staff" and x["state"]=="ready" for x in review["items"])
    cur.execute("insert into services(id,business_id,user_id,name,price_type,price_min,is_active) values(gen_random_uuid(),2,%s,'haircut','fixed',70,true)",(owner,))
    duplicate=request(path)
    assert any(r["label"]=="Haircut" and "Duplicate" in r["reason"] for r in duplicate["skipped"])
    cur.execute("delete from services where business_id=2 and name='haircut'")
    cur.execute("update services set price_min=100 where business_id=2 and name='Haircut'")
    request(path+"/apply",dict(revision=review["revision"],choices={},confirm=True),409)
    review=request(path)
    choices={bio_item["id"]:"append", price["id"]:"overwrite"}
    command=dict(revision=review["revision"],choices=choices,confirm=True)
    native_compile=demo_import.compile_plan
    def corrupt(*args):
        plan,summary=native_compile(*args)
        plan["staff"].append(dict(id=str(uuid4()),insert=False,values={"role":"Invalid target"}))
        return plan,summary
    with patch("backend.demo_import.compile_plan",side_effect=corrupt):
        request(path+"/apply",command,503)
    assert scalar("select count(*) from services where business_id=2")==1
    assert scalar("select price_min from services where business_id=2 and name='Haircut'")==100
    assert scalar("select about_us from businesses where id=2")==bio["about_us"]
    with patch("backend.demo_import.refresh_knowledge",return_value="refresh requested") as refresh:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first,second=list(pool.map(lambda _:request(path+"/apply",command),range(2)))
        again=request(path+"/apply",command)
        assert first["summary"]==second["summary"]==again["summary"] and again["summary"]["failed"]==0
        assert refresh.call_count==1 and again["knowledge"]=="refresh requested"
    request("/access",credentials,409,empty)
    preview=scalar("select nodemere_private.demo_deletion_plan(s) from nodemere_private.demo_snapshots s where id=%s",(snapshot,))
    assert all(preview[key] for key in ("keep_voice","keep_portrait","keep_preview"))
    assert scalar("select count(*) from services where business_id=2")==3
    assert scalar("select count(*) from staff where business_id=2")==4
    assert scalar("select count(*) from created_receptionists where business_id=2 and status='ready'")==1
    assert scalar("select count(*) from people where business_id=2")==1
    assert scalar("select count(*) from appointments where business_id=2")==0
    assert scalar("select count(*) from services where business_id=2 and description='intentional change'")==0
    ciphertext=scalar("select about_us from businesses where id=2")
    decoded=store.decode("businesses",{"id":2,"encryption_record_id":binding,"about_us":ciphertext})["about_us"]
    assert decoded=="Real existing bio\n\nhistory: On the waterfront since 1994."
    assert scalar("select price_min from services where business_id=2 and name='Haircut'")==45
    assert scalar("select name from businesses where id=2")=="Normal"
    print("PASS: credential throttling, account boundaries, cancel, stale recheck, keep/overwrite/append, atomic import and retry")


if __name__=="__main__":
    run(lambda *args:exercise(*args,report_check=check))
