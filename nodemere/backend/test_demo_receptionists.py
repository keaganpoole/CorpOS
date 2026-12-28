"""Offline Phase 5 orchestration, provider boundary, and native call routing tests."""
from copy import deepcopy
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.test_phase1_security import main, FakeDatabase, OWNER, OTHER
from backend.authorization import Tenant, tenant_scope
from backend.demo import PreparationStopped
from backend import demo_receptionists as phase

REP = Tenant(OWNER, 1, OWNER, is_demo=True, demo_generation=4)
DRAFT = {"id": str(uuid4()), "revision": str(uuid4()), "stage": "prepared"}
DESIGN = dict(catalog_key="10", catalog_reason="Warm, calm conversation style matches the salon's personal service.",
              name="Maya Reed", age="Young adult", gender="Female", traits=["Friendly", "Calm"],
              appearance="Approachable, polished salon front desk professional with dark shoulder-length hair.",
              personality="Patient and attentive, balances a warm welcome with efficient scheduling.",
              voice_description="A conversational American voice with a light regional accent, warm mid-range pitch, measured pace and soft but clear articulation. Pleasant natural inflections and calm, attentive delivery.",
              audition_text="Thanks for calling the salon. I'd be happy to help you find a suitable appointment. What kind of service were you looking for today? We can find a time that suits your schedule.")
CATALOG = dict(id=10, full_name="Avery", is_active=True, elevenlabs_voice_id="catalog-voice", avatar="catalog.png")
BASE = "/api/demo/preparation/"


def test_step_checkpoints_and_reuses_saved_candidate():
    data = {"design": deepcopy(DESIGN)}
    store = MagicMock()
    with patch.object(main, "elevenlabs_api_key", "test-only"), patch.object(main, "openrouter_api_key", "test-only"), \
            patch.object(phase, "rpc") as guard, patch.object(phase, "catalog_choice", return_value=CATALOG), \
            patch.object(phase, "verify_voice") as verify, patch.object(phase, "reserve_generation", return_value="gen"), \
            patch.object(phase, "finish_generation") as finish, patch.object(phase, "design_voice") as design, \
            patch.object(phase, "verify_ticket"), patch.object(phase, "generate_portraits") as portraits, \
            patch.object(phase, "existing_creation") as existing, patch.object(phase, "save_voice") as save:
        design.return_value = {"voice_description":DESIGN["voice_description"],
                               "previews":[{"generated_voice_id":"candidate","ticket":"x"*50,"audio_base_64":"audio"}]}
        portraits.return_value={"model":"portrait-model","images":[{"data_url":"portrait"}]}
        job = {"stage":"design","lease":"one"}
        phase.execute_stage(store,REP,DRAFT,job,data)
        assert design.call_args.args[0].voice_description == DESIGN["voice_description"]
        assert finish.call_args.args[-1] is True and data["candidate_id"]=="candidate"
        direction = "Contemporary salon, pale wood and green, bright and airy."
        data["design"]["interior_direction"] = direction
        phase.execute_stage(store,REP,DRAFT,dict(job,stage="portrait"),data)
        assert DESIGN["appearance"] in portraits.call_args.args[0].voice_description
        assert portraits.call_args.args[0].appearance_description == (
            f"{DESIGN['appearance']}. Verified public interior art direction: {direction}")
        existing.return_value = {"status":"generating"}
        with pytest.raises(HTTPException,match="Voice save is uncertain"):
            phase.execute_stage(store,REP,DRAFT,dict(job,stage="save"),deepcopy(data))
        assert not save.called
        existing.return_value = {"status":"ready","id":42,"voice_id":"custom-voice"}
        phase.execute_stage(store,REP,DRAFT,dict(job,stage="save"),data)
        assert data["created_id"]==42 and data["custom_voice"]=="custom-voice" and not save.called
        assert not {"ticket","audio","portrait"} & data.keys()
        phase.execute_stage(store,REP,DRAFT,dict(job,stage="hire"),data)
        assert [c.args[0] for c in verify.call_args_list][-2:] == ["catalog-voice","custom-voice"]
        assert phase.selection(data)["design"]["appearance"]==DESIGN["appearance"]
        assert guard.call_count>=5


def test_expired_ticket_only_regenerates_when_no_voice_exists():
    job={"stage":"save","busy":False}
    data={"design":DESIGN,"ticket":"expired","candidate_id":"original"}
    store=MagicMock()
    with patch.object(main,"elevenlabs_api_key","test"),patch.object(phase,"unpack",return_value=data), \
            patch.object(phase,"verify_ticket",side_effect=HTTPException(400,"expired")), \
            patch.object(phase,"existing_creation") as existing,patch.object(phase,"rpc") as rpc:
        for row in ({"status":"generating"}, {"status":"ready","voice_id":"voice"}):
            existing.return_value=row
            with pytest.raises(HTTPException):
                phase.expired_restart(store,REP,DRAFT,job)
        rpc.assert_not_called()
        existing.return_value=None
        phase.expired_restart(store,REP,DRAFT,job)
        assert rpc.call_args.kwargs["payload"]=={"design":DESIGN}


def test_native_save_gets_original_preview_portrait_and_guard():
    data = {"design": DESIGN, "ticket":"t"*40, "candidate_id":"candidate", "audio":"preview", "portrait":"image",
            "generation_id":"gen", "provider_description":DESIGN["voice_description"],"portrait_model":"preset"}
    with patch.object(main,"elevenlabs_api_key","test"),patch.object(phase,"rpc"),patch.object(phase,"verify_ticket"), \
            patch.object(phase,"existing_creation",return_value=None),patch.object(phase,"save_voice") as save:
        save.return_value={"created_receptionist_id":7,"voice_id":"saved"}
        phase.execute_stage(MagicMock(),REP,DRAFT,{"stage":"save","lease":"token"},data)
        command=save.call_args.args[0]
        assert command.portrait_image=="image" and command.preview_audio=="preview"
        assert command.voice_name==DESIGN["name"] and command.gender==DESIGN["gender"]
        assert callable(save.call_args.kwargs["before_provider"])


def test_failed_portrait_resumes_without_redesign_or_saving_twice():
    store = MagicMock()
    stages = ["portrait","save","hire","done"]
    data = {"design":DESIGN,"candidate_id":"candidate","generation_id":"gen",
            "created_id":7,"custom_voice":"voice","catalog_voice":"catalog",
            "provider_description":"description","portrait_model":"preset"}
    index = 0
    visited = []
    def step(*args, **kwargs):
        visited.append(args[3])
        if args[3]=="complete":
            nonlocal index
            index+=1
        return {"stage":stages[index],"lease":"token"}
    with patch.object(phase,"rpc",side_effect=step),patch.object(phase,"unpack",return_value=data), \
            patch.object(phase,"execute_stage",return_value=data) as execute,patch.object(phase,"main_refresh") as refresh:
        phase.work(store,REP,DRAFT,{"stage":"portrait","lease":"token"})
        assert [v.args[3]["stage"] for v in execute.call_args_list]==["portrait","save","hire"]
        assert visited==["complete","claim","complete","claim","complete"]
        refresh.assert_called_once()


def test_provider_not_called_when_guard_stops():
    with patch.object(phase,"rpc",side_effect=PreparationStopped),patch.object(phase,"design_voice") as provider:
        with pytest.raises(PreparationStopped):
            phase.execute_stage(MagicMock(),REP,DRAFT,{"stage":"design","lease":"expired"},{"design":DESIGN})
        provider.assert_not_called()


@pytest.mark.parametrize("voice,status", [("catalog-voice", "unavailable"), ("../invalid", "available")])
def test_unavailable_or_invalid_voice_blocks_hiring(voice,status):
    with patch.object(main,"_fetch_elevenlabs_voice",return_value=(status,{})) as fetch:
        with pytest.raises(HTTPException):
            phase.verify_voice(voice)
        assert fetch.call_count == (0 if "/" in voice else 1)


@pytest.mark.parametrize("tenant", [None,Tenant(OTHER,2,OTHER),Tenant(OWNER,1,OWNER,is_demo=True,role="STAFF"),
                                       Tenant(OWNER,1,OWNER,is_demo=True,service=True)])
def test_api_rejects_unauthorized_before_store(tenant):
    app=FastAPI()
    store=MagicMock()
    app.include_router(phase.build_router(store))
    with tenant_scope(tenant):
        client=TestClient(app)
        for operation in ("catalog","status","prepare"):
            body={"revision":DRAFT["revision"]}
            if operation=="prepare": body.update(confirm=True,design=DESIGN)
            assert client.post(BASE+"receptionists_"+operation,json=body).status_code==403
    assert not store.mock_calls


def test_api_prepared_only_and_revision_only_resume():
    store=MagicMock()
    app=FastAPI()
    app.include_router(phase.build_router(store))
    with tenant_scope(REP),patch.object(phase,"read",side_effect=HTTPException(409,"Not prepared")):
        client=TestClient(app)
        response=client.post(BASE+"receptionists_prepare",json={"revision":DRAFT["revision"],"confirm":True,"design":DESIGN})
        assert response.status_code==409
    with tenant_scope(REP),patch.object(phase,"read",return_value=(DRAFT,{})), \
            patch.object(phase,"rpc",return_value={"stage":"done","busy":False,"result":{"default_id":7}}), \
            patch.object(phase,"work") as worker:
        response=TestClient(app).post(BASE+"receptionists_prepare",json={"revision":DRAFT["revision"],"confirm":True})
        assert response.json()["receptionists"]["default_id"]==7
        worker.assert_not_called()
        assert TestClient(app).post(BASE+"receptionists_prepare",json={"revision":DRAFT["revision"],"confirm":True,"business_id":2}).status_code==422


def test_presentation_ready_requires_both_hires_and_correct_default():
    db = FakeDatabase()
    job = {"stage": "done", "result": {"catalog": {"id": 1}, "custom": {"id": 2}, "default_id": 2}}
    db.rows["hired_receptionists"] = [
        dict(id=i, business_id=1, user_id=OWNER, is_active=True, direction=direction,
             avatar="portrait.png", elevenlabs_voice_id=f"voice-{i}")
        for i, direction in ((1, "none"), (2, "all"))
    ]
    assert phase.verified_status(db, REP, job)["presentation_ready"]
    db.rows["hired_receptionists"][1]["direction"] = "none"
    assert not phase.verified_status(db, REP, job)["presentation_ready"]
    db.rows["hired_receptionists"].pop()
    assert not phase.verified_status(db, REP, job)["presentation_ready"]


def test_actual_voice_selection_and_intercom_eligibility():
    db=FakeDatabase()
    custom=dict(id=2,full_name="Maya",first_name="Maya",business_id=1,user_id=OWNER,
                direction="all",status="Online",is_active=True,elevenlabs_voice_id="custom-voice",avatar="custom.png")
    premade=dict(id=1,full_name="Avery",first_name="Avery",business_id=1,user_id=OWNER,
                 direction="none",status="Idle",is_active=True,elevenlabs_voice_id="catalog-voice",avatar="catalog.png")
    db.rows["hired_receptionists"]=[premade,custom]
    with patch.object(main,"supabase",db),patch.object(main,"intercom_store",return_value=db):
        assert main.find_inbound_receptionist_for_business(1,OWNER)["elevenlabs_voice_id"]=="custom-voice"
        assert main.find_outbound_receptionist_for_business(1,OWNER)["elevenlabs_voice_id"]=="custom-voice"
        assert [row["voice_id"] for row in main.list_intercom_receptionists(user_id=OWNER,business_id=1)]==["custom-voice"]
        custom["direction"]="none"
        premade["direction"]="all"
        assert main.find_inbound_receptionist_for_business(1,OWNER)["elevenlabs_voice_id"]=="catalog-voice"
        assert main.find_outbound_receptionist_for_business(1,OWNER)["elevenlabs_voice_id"]=="catalog-voice"
        assert [row["voice_id"] for row in main.list_intercom_receptionists(user_id=OWNER,business_id=1)]==["catalog-voice"]
