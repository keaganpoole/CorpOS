"""Exercise Phase 7 with the preceding full snapshot fixture and real RPCs."""
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from pypdf import PdfReader

from .authorization import Tenant, tenant_scope
from .check_demo_postgres import run
from .check_demo_snapshots_postgres import exercise
from .demo_reports import build_router

ATTEST={"reviewed_information":True,"evaluated_receptionists":True,"tested_demo":True}


def report_check(stage,cur,scalar,rejected,store,app,client,owner,rep,viewer,snapshot):
    if stage=="deleted":
        return
    if stage=="saved":
        cur.execute((Path(__file__).parents[1]/"sql/2026_12_23_demo_reports.sql").read_text())
        app.include_router(build_router(store))
    report_id=scalar("select report_id from nodemere_private.demo_snapshots where id=%s",(snapshot,))
    version=scalar("select version from nodemere_private.demo_snapshots where id=%s",(snapshot,))
    owner_tenant=Tenant(owner,2,owner)
    rep_tenant=Tenant(rep,1,rep,is_demo=True,demo_generation=4 if stage!="restored" else 6)
    viewer_tenant=Tenant(viewer,2,owner)
    url=f"/api/demo/reports/{report_id}"
    def read(tenant=owner_tenant):
        with tenant_scope(tenant):
            response=client.get(url,params={"version":version})
        assert response.status_code==200,response.text[:300]
        return response.json()
    def approve(tenant=owner_tenant,expected=200):
        with tenant_scope(tenant):
            response=client.post(url+"/approve",json=dict(ATTEST,version=version))
        assert response.status_code==expected,response.text[:300]
        return response.json()
    def presented(expected):
        with tenant_scope(owner_tenant):
            response=client.post("/api/demo/snapshots",json={"action":"presented","generation":4 if stage!="restored" else 6,
               "snapshot_id":snapshot,"version":version,"confirm":True})
        assert response.status_code==expected,response.text[:300]
    if stage=="saved":
        for role in ("anon","authenticated"):
            rejected(role,f"select nodemere_demo_report('{owner}','read','{report_id}',1)")
        assert read()["approval_state"]=="draft"
        assert read(rep_tenant)["role"]=="rep"
        assert read(viewer_tenant)["role"]=="viewer"
        with tenant_scope(Tenant(str(uuid4()),2,str(uuid4()))):
            assert client.get(url,params={"version":version}).status_code==409
        approve(viewer_tenant,409)
        cur.execute("update business_memberships set role='STAFF' where business_id=1 and user_id=%s",(rep,))
        assert read(rep_tenant)["can_approve"] is False
        approve(rep_tenant,409)
        cur.execute("update business_memberships set role='OWNER' where business_id=1 and user_id=%s",(rep,))
        presented(409)
        with tenant_scope(owner_tenant):
            pdf=client.get(url+"/pdf", params={"version":version})
            assert pdf.status_code==200 and pdf.headers["content-type"]=="application/pdf"
            assert pdf.headers["cache-control"]=="private, no-store"
        full="\n".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
        assert "Salon A" in full and "Draft" in full and "Services and pricing" in full
        assert approve(rep_tenant)["approval_state"]=="approved"
        assert scalar("select approved_by from nodemere_private.demo_snapshots where id=%s",(snapshot,))==rep
        presented(200)
    elif stage=="changed":
        result=read()
        assert result["approval_state"]=="approved" and not result["current_ready"]
        approve(expected=409)
        presented(409)
    elif stage=="restored":
        assert version==2 and read()["approval_state"]=="draft"
        assert read()["current_ready"] is True
        with tenant_scope(owner_tenant):
            assert client.get(url,params={"version":1}).status_code==409
        with tenant_scope(rep_tenant):
            current=client.get("/api/demo/reports/current")
            assert current.status_code==200 and current.json()["version"]==2
        # Changing the active voice selection after save also invalidates approval.
        cur.execute("update hired_receptionists set direction='none' where business_id=1 and direction='all'")
        assert not read()["can_approve"]
        approve(expected=409)
        cur.execute("update hired_receptionists set direction='all' where business_id=1 and catalog_id is null and is_active")
        assert approve()["approved_version"]==2
        presented(200)
        print("PASS: report permissions, same saved PDF, human approval, stale versions, edited setup and default voice guards")


if __name__=="__main__":
    run(lambda *args:exercise(*args,report_check=report_check))
