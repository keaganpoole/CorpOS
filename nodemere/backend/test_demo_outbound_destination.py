"""Offline endpoint checks. Only the disposable store receives test data."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import demo_preparation, demo
from backend.authorization import Tenant, tenant_scope
from backend.protected_data import ProtectedClient

PATH = "/api/demo/preparation/outbound-destination"
DETAILS = {"generation": 3, "phone": "(207) 555-0199", "email": "rep@example.org"}


@pytest.fixture
def prepared(monkeypatch):
    user = Tenant(actor_id="rep", business_id=22, owner_id="owner", is_demo=True, demo_generation=3)
    people = [dict(id=i, business_id=22, security_revision=3, encryption_record_id=str(uuid4()),
                   notes="preserve", phone="previous", email="previous") for i in range(200)]
    job = dict(id=str(uuid4()), stage="prepared", outbound_destination_confirmed=True, contact_details=None)
    store = ProtectedClient(MagicMock())
    engine = MagicMock()
    engine.encode.side_effect = lambda value, **kwargs: ({"_nodemere_envelope": value} if kwargs.get("json_column")
                                                        else "ndmenc:v1:" + str(kwargs["record_id"]) + ":" + value)
    engine.decode.side_effect = lambda value, **kwargs: value["_nodemere_envelope"]
    monkeypatch.setattr(demo_preparation, "Envelope", lambda db: engine)
    def decode(_table, row, **kwargs):
        result = dict(row)
        for key in ("phone", "email"):
            if str(result.get(key, "")).startswith("ndmenc:v1:"):
                result[key] = result[key].split(":", 3)[-1]
        return result
    monkeypatch.setattr(store, "decode", decode)
    monkeypatch.setattr(demo_preparation, "session", lambda: user)
    monkeypatch.setattr(demo_preparation, "prepared_demo_people", lambda *_: (job, people))
    monkeypatch.setattr(demo_preparation, "assigned_demo_line", lambda *_: "+12075550123")
    store.calls = 0
    store.lost_response = False

    def rpc(name, args):
        assert name == "nodemere_update_demo_all_contacts"
        assert args["expected"] == job["contact_details"]
        assert args["workspace"] == 22 and args["epoch"] == 3 and args["preparation"] == job["id"]
        assert len(args["contacts"]) == len(people)
        store.calls += 1
        def execute():
            for old, change in zip(people, args["contacts"]):
                assert change["id"] == old["id"] and change["binding"] == old["encryption_record_id"]
                assert change["revision"] == old["security_revision"]
                if change["needs_update"]:
                    old.update(phone=change["phone"], email=change["email"])
            job["contact_details"] = args["sealed"]
            if store.lost_response:
                store.lost_response = False
                raise TimeoutError()
            return SimpleNamespace(data=sum(c["needs_update"] for c in args["contacts"]))
        return SimpleNamespace(execute=execute)

    monkeypatch.setattr(store, "rpc", rpc)
    app = FastAPI()
    app.include_router(demo_preparation.build_router(store))
    with TestClient(app) as client:
        yield client, store, job, people


@pytest.mark.parametrize("phone", ["2075550199", "(207) 555-0199", "207.555.0199", "+1 (207) 555-0199"])
def test_contact_details_save_once_for_all_people(prepared, phone):
    client, store, job, people = prepared
    assert client.get(PATH).json() == dict(enabled=True, complete=False, generation=3, inbound_phone="+12075550123")
    response = client.post(PATH, json=dict(DETAILS, phone=phone))
    assert response.json() == dict(enabled=True, complete=True, updated=200)
    assert all(row["phone"].endswith(":+12075550199") and row["email"].endswith(":rep@example.org")
               and row["notes"] == "preserve" for row in people)
    assert len({row["phone"] for row in people}) == 200
    saved = client.get(PATH)
    assert saved.headers["Cache-Control"] == "private, no-store"
    assert saved.json()["complete"]
    assert saved.json()["phone"] == "+12075550199" and saved.json()["email"] == DETAILS["email"]
    assert client.post(PATH, json=DETAILS).json()["updated"] == 0
    assert store.calls == 2


def test_contact_update_includes_people_added_since_preparation(prepared):
    client, store, job, people = prepared
    assert client.post(PATH, json=DETAILS).json()["updated"] == 200
    people.append(dict(id=200, business_id=22, security_revision=3,
                       encryption_record_id=str(uuid4()), notes="new record"))
    assert client.post(PATH, json=DETAILS).json()["updated"] == 1
    assert people[-1]["email"].endswith(":rep@example.org")
    assert people[-1]["notes"] == "new record"


@pytest.mark.parametrize("bad", [{"phone": "555-0199"}, {"phone": "207555019"}, {"phone": "20755501999"},
                                 {"phone": "207-555-019X"}, {"email": "bad"}, {"generation": 2}])
def test_invalid_or_stale_details_do_not_write(prepared, bad):
    client, store, job, people = prepared
    before = deepcopy(people)
    assert client.post(PATH, json={**DETAILS, **bad}).status_code in (409, 422)
    assert store.calls == 0 and people == before


def test_retry_after_lost_response_does_not_repeat_writes(prepared):
    client, store, job, people = prepared
    store.lost_response = True
    assert client.post(PATH, json=DETAILS).status_code == 503
    saved = client.get(PATH)
    assert saved.headers["Cache-Control"] == "private, no-store"
    assert saved.json()["complete"]
    assert saved.json()["phone"] == "+12075550199" and saved.json()["email"] == DETAILS["email"]
    assert client.post(PATH, json=DETAILS).json()["updated"] == 0
    assert client.post(PATH, json=dict(DETAILS, email="other@example.org")).status_code == 409
    assert store.calls == 2


def test_delivery_uses_only_confirmed_generation(monkeypatch):
    from backend import envelope
    store = MagicMock()
    store.rpc.return_value.execute.return_value.data = {"id": "job", "contact_details": {"_nodemere_envelope": {}}}
    monkeypatch.setattr(envelope.Envelope, "decode", lambda *args, **kwargs: DETAILS)
    with tenant_scope(Tenant("rep", 22, "owner", is_demo=True, demo_generation=3)):
        assert demo.contact_destination(store, 22, 3, "email") == DETAILS["email"]
        with pytest.raises(Exception) as missing_escalation:
            demo.contact_destination(store, 22, 3, "escalation")
        assert missing_escalation.value.status_code == 503
        with pytest.raises(Exception) as stale:
            demo.contact_destination(store, 22, 2, "email")
        assert stale.value.status_code == 409
        store.rpc.return_value.execute.return_value.data = None
        with pytest.raises(Exception) as missing:
            demo.contact_destination(store, 22, 3, "call")
        assert missing.value.status_code == 503


def test_legacy_escalation_fallback_excludes_prospect_demos(monkeypatch):
    from backend import envelope
    store = MagicMock()
    store.rpc.return_value.execute.return_value.data = {"id": "job", "contact_details": {"_nodemere_envelope": {}}}
    monkeypatch.setattr(envelope.Envelope, "decode", lambda *args, **kwargs: DETAILS)
    monkeypatch.setenv("NODEMERE_DEMO_LINE", "+12075550100")
    lookup = store.table.return_value.select.return_value.eq.return_value.eq.return_value.eq.return_value
    lookup.limit.return_value.execute.return_value.data = [{"id": 22, "prospect_demo": False}]
    assert demo.contact_destination(store, 22, 3, "escalation") == "+12075550100"
    lookup.limit.return_value.execute.return_value.data = [{"id": 22, "prospect_demo": True}]
    with pytest.raises(Exception) as missing:
        demo.contact_destination(store, 22, 3, "escalation")
    assert missing.value.status_code == 503


def test_escalation_uses_only_confirmed_valid_destination(monkeypatch):
    from backend import envelope
    store = MagicMock()
    store.rpc.return_value.execute.return_value.data = {"id": "job", "contact_details": {"_nodemere_envelope": {}}}
    details = {**DETAILS, "escalation_phone": "+12075550199"}
    monkeypatch.setattr(envelope.Envelope, "decode", lambda *args, **kwargs: details)
    with tenant_scope(Tenant("rep", 22, "owner", is_demo=True, demo_generation=3)):
        assert demo.contact_destination(store, 22, 3, "escalation") == "+12075550199"
        details["escalation_phone"] = "+12075550199,123"
        with pytest.raises(Exception) as invalid:
            demo.contact_destination(store, 22, 3, "escalation")
        assert invalid.value.status_code == 503


def test_missing_database_update_fails_before_any_write(prepared):
    client, store, job, people = prepared
    del job["contact_details"]
    assert client.get(PATH).json()["complete"] is False
    assert client.post(PATH, json=DETAILS).status_code == 409
    assert store.calls == 0


def test_unauthorized_rep_cannot_view_prepared_destinations(prepared, monkeypatch):
    client, store, job, people = prepared
    monkeypatch.setattr(demo_preparation, "prepared_demo_people", lambda *_: (None, []))
    assert client.get(PATH).json() == {"enabled": False, "complete": False}
    assert client.post(PATH, json=DETAILS).status_code == 409
    assert store.calls == 0


def test_private_contact_validation_does_not_echo_values(prepared):
    client, store, job, people = prepared
    response = client.post("/api/demo/preparation/contacts", json={
        "revision": str(uuid4()), "phone": "2075550199", "email": "invalid-private-address"})
    assert response.status_code == 422
    assert "invalid-private-address" not in response.text and "2075550199" not in response.text


def test_second_save_uses_encrypted_version_and_rejects_stale_edits(prepared):
    client, store, job, people = prepared
    assert client.post(PATH, json=DETAILS).status_code == 200
    version = client.get(PATH).json()["contact_version"]
    replacement = dict(DETAILS, phone="2075550123", email="next@example.org", contact_version=version)
    assert client.post(PATH, json=replacement).json()["updated"] == 200
    saved = client.get(PATH).json()
    assert saved["contact_version"] != version
    assert (saved["phone"], saved["email"]) == ("+12075550123", "next@example.org")
    assert all(row["phone"].endswith(":+12075550123") and row["email"].endswith(":next@example.org")
               for row in people)
    assert client.post(PATH, json=replacement).json()["updated"] == 0
    assert client.post(PATH, json=dict(DETAILS, contact_version=version)).status_code == 409
    assert store.calls == 3
