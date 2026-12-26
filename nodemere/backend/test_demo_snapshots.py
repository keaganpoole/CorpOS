"""Offline tests for Locker API boundaries and selective asset cleanup."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import NAMESPACE_URL, uuid5, uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.test_phase1_security import main, OWNER
from backend.authorization import Tenant, tenant_scope
from backend import demo_snapshot_cleanup as cleanup
from backend.demo_snapshots import build_router

BASE="/api/demo/snapshots"


@pytest.mark.parametrize("tenant", [None,Tenant(OWNER,1,OWNER,service=True),Tenant(OWNER,1,OWNER,is_demo=True)])
def test_locker_blocks_non_locker_sessions_before_db(tenant):
    store=MagicMock()
    app=FastAPI()
    app.include_router(build_router(store))
    with tenant_scope(tenant):
        client=TestClient(app)
        assert client.get(BASE).status_code==403
        assert client.post(BASE,json={"action":"delete","generation":1,"snapshot_id":str(uuid4()),"confirm":True}).status_code==403
    if tenant and tenant.is_demo:
        store.rpc.assert_not_called()
    else:
        assert not store.mock_calls


def test_delete_requires_confirmation_and_rejects_arbitrary_asset_parameters():
    store=MagicMock()
    app=FastAPI()
    app.include_router(build_router(store))
    with tenant_scope(Tenant(OWNER,1,OWNER)):
        client=TestClient(app)
        data={"action":"delete","generation":1,"snapshot_id":str(uuid4()),"version":1}
        assert client.post(BASE,json=data).status_code==422
        assert client.post(BASE,json=dict(data,confirm=True,voice_id="foreign")).status_code==422
        assert not store.mock_calls


class Response:
    def __init__(self,status,data=None):
        self.status_code=status
        self.ok=200<=status<300
        self.data=data or {}
    def json(self): return self.data
    def raise_for_status(self):
        if not self.ok: raise RuntimeError("HTTP failure")


def test_knowledge_removal_only_exact_demo_generation_and_verify_absence():
    prefix="Nodemere business 1 demo 4 — "
    doc={"name":prefix+"profile.md","type":"text","id":"target"}
    other={"name":"Nodemere business 1 demo 40 — profile.md","type":"text","id":"other"}
    ordinary={"name":"Nodemere business 1 — profile.md","type":"text","id":"ordinary"}
    http=MagicMock()
    http.get.side_effect=[Response(200,{"documents":[doc,other,ordinary]}),Response(200,doc),Response(404),
                          Response(200,{"documents":[other,ordinary]})]
    http.delete.return_value=Response(200)
    with patch.object(cleanup,"provider_headers",return_value={"xi-api-key":"fake"}):
        cleanup.remove_knowledge(1,4,http=http)
    http.delete.assert_called_once()
    assert http.delete.call_args.args[0].endswith("/target")
    assert http.delete.call_args.kwargs["params"]=={"force":True}


def test_knowledge_removal_refuses_changed_identity_and_incomplete_listing():
    prefix="Nodemere business 1 demo 4 — "
    doc={"name":prefix+"profile.md","type":"text","id":"target"}
    for values in ([Response(200,{"documents":[doc],"has_more":True})],
                   [Response(200,{"documents":[doc]}),Response(200,dict(doc,name="ordinary"))]):
        http=MagicMock()
        http.get.side_effect=values
        with patch.object(cleanup,"provider_headers",return_value={}):
            with pytest.raises(HTTPException):
                cleanup.remove_knowledge(1,4,http=http)
        http.delete.assert_not_called()


def test_provider_deletion_checks_actual_absence_and_can_retry():
    http=MagicMock()
    http.get.side_effect=[Response(200),Response(200)]
    http.delete.return_value=Response(200)
    with patch.object(cleanup,"provider_headers",return_value={}):
        with pytest.raises(HTTPException):
            cleanup.provider_absent("https://example.invalid/voice",http=http)
        http.get.side_effect=[Response(404)]
        cleanup.provider_absent("https://example.invalid/voice",http=http)
    assert http.delete.call_count==1


def test_conversation_deletion_requires_signed_exact_demo_generation():
    from backend.security import issue_internal_context
    secret="offline-only-context"
    def response(bid,generation):
        ticket=issue_internal_context(secret,{"id":bid,"user_id":OWNER,"is_demo":True,"demo_generation":generation})
        return Response(200,{"conversation_initiation_client_data":{"dynamic_variables":{"secret__nodemere_context":ticket}}})
    http=MagicMock()
    with patch.object(main,"internal_tool_secret",secret),patch.object(cleanup,"provider_headers",return_value={}), \
            patch.object(cleanup,"provider_absent") as delete:
        http.get.return_value=response(9,4)
        cleanup.remove_conversation(1,4,"conversation-a",http=http)
        http.get.return_value=response(1,3)
        cleanup.remove_conversation(1,4,"conversation-a",http=http)
        delete.assert_not_called()
        http.get.return_value=response(1,4)
        cleanup.remove_conversation(1,4,"conversation-a",http=http)
        assert delete.call_args.args[0].endswith("/conversation-a")


def test_native_storage_paths_require_exact_project_and_candidate():
    assets={"candidate_id":"candidate","owner_id":OWNER}
    key=uuid5(NAMESPACE_URL,f"nodemere:voice-design:{OWNER}:candidate")
    path=f"generated-receptionists/{OWNER}/{key}.png"
    url="https://local.example/storage/v1/object/public/business-avatars/"+path
    store=MagicMock()
    store.storage.from_.return_value.get_public_url.return_value=url
    assert cleanup.audition_path(store,dict(assets,portrait=url),"portrait")==("business-avatars",path)
    with pytest.raises(HTTPException):
        cleanup.audition_path(store,dict(assets,portrait=url.replace("local.example","foreign.example")),"portrait")
    with pytest.raises(HTTPException):
        cleanup.audition_path(store,dict(assets,portrait=url.replace(str(key),"other")),"portrait")


def test_cleanup_rejects_assets_protected_by_database_safety_copy():
    store = MagicMock()
    store.rpc.return_value.execute.return_value.data = {'error':'safety_copy_unrestorable'}
    with pytest.raises(HTTPException) as error:
        cleanup.cleanup_call(store, OWNER, 'claim_delete', target=uuid4(), version=1)
    assert error.value.status_code == 409
    assert 'safety copy' in error.value.detail


def test_shared_voice_never_deleted_and_partial_failure_retry():
    store=MagicMock()
    target=str(uuid4())
    task={"lease":"worker","business_id":1,"generations":[4],"assets":{"custom_voice":"voice","portrait":"portrait","preview":"preview"},
          "keep_voice":True,"keep_portrait":False,"keep_preview":False,"keep_record":False,"logos":[]}
    with patch.object(cleanup,"cleanup_call",return_value=task) as rpc,patch.object(cleanup,"remove_knowledge"), \
            patch.object(cleanup,"provider_absent") as voice,patch.object(cleanup,"audition_path",side_effect=lambda s,a,k:("bucket",k)), \
            patch.object(cleanup,"remove_file",side_effect=RuntimeError):
        cleanup.run_delete(store,OWNER,target,task)
        voice.assert_not_called()
        assert "portrait" in rpc.call_args.kwargs["problem"]
    with patch.object(cleanup,"cleanup_call",return_value=task) as rpc,patch.object(cleanup,"remove_knowledge"), \
            patch.object(cleanup,"provider_absent") as voice,patch.object(cleanup,"audition_path",side_effect=lambda s,a,k:("bucket",k)), \
            patch.object(cleanup,"remove_file") as remove:
        cleanup.run_delete(store,OWNER,target,task)
        voice.assert_not_called()
        assert remove.call_count==2 and rpc.call_args.kwargs["problem"] is None


def test_reset_cleanup_never_deletes_other_workspace_file():
    task={"generation":4,"business_id":1,"lease":"worker","files":[{"bucket":"call_recordings","path":"business/99/secret.mp3"}]}
    with patch.object(cleanup,"cleanup_call") as rpc,patch.object(cleanup,"remove_knowledge"),patch.object(cleanup,"remove_file") as remove:
        cleanup.run_reset_cleanup(MagicMock(),OWNER,task)
        remove.assert_not_called()
        assert rpc.call_args.kwargs["problem"] is not None

@pytest.mark.parametrize("template", ["salon-v2", "salon-v3"])
def test_restore_remaps_escalation_owner_and_preserves_evidence(monkeypatch, template):
    from copy import deepcopy
    from unittest.mock import MagicMock
    from backend import demo_snapshots as snapshots
    from backend.demo_catalog import Review, build_catalog
    from backend.test_demo_preparation import sample_report, decision

    report = sample_report()
    catalog = build_catalog(report, Review(**decision(report), answers=[
        dict(area="staff", field="escalation_hours", entity="Sam Hall", value="Mon 09:00-17:00")
    ]))
    owner = next(row for row in catalog["staff"] if row["escalations"])
    owner["full_name"] = "SAM HALL"
    owner["working_hours"]["Monday"]["open"] = "10:00"
    catalog["staff_photos"] = {"matches": {owner["id"]: {"name": "Sam Hall"}}}
    snapshot = dict(template=template, draft=dict(catalog=catalog, summary={}, report=report),
                    config=dict(staff=catalog["staff"], services=catalog["services"], drop_ins=[]),
                    baseline={"as_of": "2026-12-25T00:00:00+00:00"}, receptionist={}, assets={})
    previous = deepcopy(snapshot)

    def render(catalog, config, *args, **kwargs):
        assert kwargs["template"] == template
        return dict(catalog, people={}, people_schema=[], appointments=[], call_logs=[], drop_ins=[],
                    as_of="2026-12-25T00:00:00+00:00", warnings=[])

    monkeypatch.setattr(snapshots, "selection", lambda data: {})
    monkeypatch.setattr(snapshots, "render_saved", render)
    monkeypatch.setattr(snapshots, "encode_salon_rows", lambda *args: None)
    monkeypatch.setattr(snapshots, "seal", lambda engine, data, *args: data)
    store = MagicMock()
    context = dict(business_id=22, generation=4, binding="binding", owner_id="owner")
    restored = snapshots.restore_plan(store, context, snapshot, MagicMock())
    staff = restored["plan"]["staff"]
    assert sum(row["escalations"] for row in staff) == 1
    selected = next(row for row in staff if row["escalations"])
    assert selected["id"] != owner["id"]
    assert selected["full_name"] == "Sam Hall"
    assert selected["escalation_hours"] == selected["working_hours"]
    assert selected["id"] in restored["draft"]["catalog"]["staff_photos"]["matches"]
    assert snapshot == previous
