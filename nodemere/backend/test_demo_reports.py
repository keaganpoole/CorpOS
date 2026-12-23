"""Synthetic report model, PDF and request boundary tests."""
from copy import deepcopy
from io import BytesIO
from uuid import uuid4
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfReader

from backend.test_phase1_security import main, OWNER
from backend.test_demo_preparation import sample_report, decision
from backend.demo_catalog import build_catalog, Review
from backend.authorization import Tenant, tenant_scope
from backend.demo_reports import report_model, pdf_document, build_router


def fixture_report(long=False):
    report=sample_report()
    catalog=build_catalog(report,Review(**decision(report)))
    catalog["manual_changes"]=[{"area":"profile","field":"phone","value":"555-0101","origin":"manual-unverified"}]
    catalog["fictional_fields"]=["Cancellation example"]
    config=dict(profile=catalog["profile"],services=deepcopy(catalog["services"]),staff=catalog["staff"],
                drop_ins=[dict(name="Consultation",purpose="Test appointment",available_on_status="confirmed",prompt="Ask about the desired style.")],
                people_schema=[dict(label="Preferred stylist")])
    if long:
        config["services"].extend({"name":f"Extended salon treatment {i:03d}","price_type":"fixed","price_min":i,
                                   "description":"A personalized consultation and styling session. "*20,
                                   "is_active":True} for i in range(1,101))
    snapshot=dict(config=config,draft={"catalog":catalog,"report":report},baseline={
        "as_of":"2026-12-23T12:00:00-05:00","people":{"1":{"phone":"PRIVATE-FICTIONAL-CONTACT"}},
        "appointments":[{"date":"2026-12-23","status":"confirmed"}],"call_logs":[{"direction":"incoming","outcome":"Booked","transcript_jsonb":"PRIVATE-CALL"}]},
        receptionist={"design":{"name":"Maya Reed","catalog_reason":"Warm catalog voice","traits":["Warm"],"voice_description":"Friendly conversational voice."}},
        receptionist_hires={"catalog":{"name":"Avery","portrait":"https://example.org/avatar.png"},
                            "custom":{"name":"Maya Reed","preview":"https://example.org/preview.mp3"}},
        assets={},template="salon-v2")
    metadata=dict(report_id=str(uuid4()),snapshot_id=str(uuid4()),version=1,saved_at="2026-12-23T12:00:00Z",
                  approval_state="draft",approved_version=None,role="owner",current=True,current_ready=True,can_approve=True)
    return report_model(snapshot,metadata)


def test_report_exposes_sources_and_distinguishes_history_and_corrections():
    report=fixture_report()
    rows=[r for s in report["sections"] for r in s["rows"]]
    assert report["name"]=="Judy's Salon"
    assert any(r["label"]=="Haircut" and "From $45" in r["value"] for r in rows)
    assert any(r.get("tag")=="Manual · unverified" for r in rows)
    assert any("Fictional" in r.get("tag","") for r in rows)
    assert any("Selected: $45+" in r["value"] and "$58" in r["value"] for r in rows)
    assert any(s.get("url")=="https://judy.example" for r in rows for s in r.get("sources",[]))
    assert "PRIVATE-FICTIONAL-CONTACT" not in str(report) and "PRIVATE-CALL" not in str(report)
    assert any("Not supplied" in r["value"] for r in rows)


@pytest.mark.parametrize("long",[False,True])
def test_pdf_same_sections_and_complete_catalog(long):
    report=fixture_report(long)
    reader=PdfReader(BytesIO(pdf_document(report)))
    full="\n".join(page.extract_text() for page in reader.pages)
    for section in report["sections"]:
        assert section["title"] in full
    assert report["name"] in full and "Version 1" in full
    assert "From $45" in full and "Manual" in full and "https://judy.example" in full
    if long:
        assert "Extended salon treatment 100" in full
        assert len(reader.pages)>10
    assert any(page.get("/Annots") for page in reader.pages)


def test_invalid_approval_and_service_access():
    store=MagicMock()
    app=FastAPI()
    app.include_router(build_router(store))
    client=TestClient(app)
    rid=str(uuid4())
    with tenant_scope(Tenant(OWNER,1,OWNER)):
        assert client.post(f"/api/demo/reports/{rid}/approve",json={"version":1,"reviewed_information":True,
            "evaluated_receptionists":True,"tested_demo":False}).status_code==422
        assert client.post(f"/api/demo/reports/{rid}/approve",json={"version":1,"reviewed_information":True,
            "evaluated_receptionists":True,"tested_demo":True,"business_id":1}).status_code==422
    with tenant_scope(Tenant(OWNER,1,OWNER,service=True)):
        assert client.get("/api/demo/reports/current").status_code==403
    assert not store.mock_calls
