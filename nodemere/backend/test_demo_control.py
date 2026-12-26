"""Offline demo tests. All network and payment boundaries are replaced."""
import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.test_phase1_security import FakeDatabase, OWNER, OTHER, main
from backend import demo
from backend.authorization import Tenant, tenant_scope, authorize_account_closure
from backend.security import issue_internal_context, verify_internal_context
from backend.scenario_engine import ScenarioActionExecutor

REP = Tenant(OWNER, 1, OWNER, is_demo=True, demo_generation=7)
ADMIN = Tenant(OTHER, 2, OTHER)
BUSINESS = {"id": 1, "user_id": OWNER, "is_demo": True, "prospect_demo": False, "demo_generation": 7, "name": "Salon"}
VIEWER = "33333333-3333-4333-8333-333333333333"


def test_preparation_rejects_ambiguous_demo_workspaces():
    db = FakeDatabase()
    db.rows['demo_resets'] = []
    db.rows['businesses'] = [
        {'id': 1, 'is_demo': True, 'demo_generation': 7, 'demo_state': 'preparing'},
        {'id': 2, 'is_demo': True, 'demo_generation': 7, 'demo_state': 'preparing'},
    ]
    with pytest.raises(demo.PreparationStopped):
        demo.claimed_demo(db, 7)
    assert demo.claimed_demo(db, 7, workspace=2)['id'] == 2
    with pytest.raises(demo.PreparationStopped):
        demo.claimed_demo(db, 7, workspace=3)


def test_handoff_uses_authenticated_workspace_and_sends_only_to_recipient():
    db = FakeDatabase()
    db.rows['demo_locker'] = [{'owner_id': OTHER}]
    db.rpc = MagicMock()
    db.rpc.return_value.execute.return_value.data = VIEWER
    app = FastAPI()
    app.include_router(demo.build_router(db))
    client = TestClient(app)
    payload = {'email': 'jack@example.org'}
    with patch('backend.email_delivery_service.send_secure_link_email') as send:
        with tenant_scope(Tenant(OWNER, 1, OWNER, role='MANAGER', is_demo=True)):
            assert client.post('/api/demo/handoff', json=payload).status_code == 403
        with tenant_scope(REP):
            assert client.post('/api/demo/handoff', json={**payload, 'workspace': 2}).status_code == 422
            assert client.post('/api/demo/handoff', json=payload).status_code == 200
        db.rpc.assert_called_once_with('nodemere_invite_demo_owner', {
            'actor': OWNER, 'workspace': 1, 'recipient': payload['email']
        })
        send.assert_called_once()
        assert send.call_args.kwargs['secure_link'].endswith('/invite/' + VIEWER)
        assert send.call_args.kwargs['recipient_email'] == payload['email']


def test_reset_reports_unrestorable_safety_copy_without_starting_cleanup():
    db = FakeDatabase()
    db.rows['demo_locker'] = [{'owner_id': OTHER, 'viewers': []}]
    db.rpc = MagicMock()
    db.rpc.return_value.execute.return_value.data = 'safety_copy_unrestorable'
    app = FastAPI()
    app.include_router(demo.build_router(db))
    with tenant_scope(ADMIN), patch('backend.demo_snapshot_cleanup.run_reset_cleanup') as cleanup:
        response = TestClient(app).post('/api/demo/control', json={'action':'reset','generation':7})
        assert response.status_code == 409
        assert 'cannot yet be fully restored' in response.json()['detail']
        cleanup.assert_not_called()


def test_roles_and_both_inboxes():
    db = FakeDatabase()
    db.rows["businesses"][0].update(BUSINESS)
    db.rows["demo_locker"] = [{"owner_id": OTHER, "viewers": [VIEWER]}]
    db.rows["demo_resets"] = [{"business_id": 1, "outcome": "pending"}]
    db.rpc = MagicMock()
    db.rpc.return_value.execute.return_value.data = "pending"
    app = FastAPI()
    app.include_router(demo.build_router(db))
    client = TestClient(app)
    status = "/api/demo/status"
    locker = status + "?locker=true"

    def post(action):
        return client.post("/api/demo/control", json={"action": action, "generation": 7,
                                                     "actor": OTHER, "business_id": 2})

    assert client.get(status).status_code == 403
    with tenant_scope(REP):
        assert client.get(status).json()["role"] == "rep"
        assert client.get(locker).status_code == 403
        for action in ("approve", "reset", "deny", "grant", "revoke"):
            assert post(action).status_code == 403
        db.rpc.assert_not_called()
        assert post("request").status_code == 200
        assert db.rpc.call_args.args[1]["actor"] == OWNER
    # The same verified Locker owner may enter the demo as its owner.
    with tenant_scope(Tenant(OTHER,1,OWNER,role="OWNER",is_demo=True,demo_generation=7)):
        assert client.get(locker).json()["role"] == "owner"
        assert client.get(status).json()["in_demo"] is True
        assert post("request").status_code == 403
        db.rpc.return_value.execute.return_value.data = "denied"
        assert post("deny").status_code == 200
    db.rpc.return_value.execute.return_value.data = "pending"
    with tenant_scope(ADMIN):
        for route in (status, locker):
            response = client.get(route)
            assert response.json()["history"][0]["outcome"] == "pending"
            assert "no-store" in response.headers["cache-control"]
        assert post("request").status_code == 403
        db.rpc.return_value.execute.return_value.data = "failed"
        assert post("reset").status_code == 409
        db.rows["businesses"][0]["is_demo"] = False
        assert client.get(locker).json()["business"] is None
    with tenant_scope(Tenant(VIEWER, 3, VIEWER)):
        assert client.get(locker).json()["role"] == "viewer"
        assert post("reset").status_code == 403
        db.rows["demo_locker"][0]["viewers"] = []
        assert client.get(locker).status_code == 403
        assert client.get(status).json() == {"role": None}


@pytest.mark.parametrize("path", [
    "/create-checkout-session", "/api/sonar/billing/portal", "/api/sonar/payments/test-mode",
    "/api/sonar/payments/outbound-test", "/api/sonar/cancel-subscription", "/api/sonar/scenarios",
    "/users/me/onboarding", "/api/workforce/invitations", "/api/scenarios/run-builder",
    "/api/sonar/send-email",
    "/users/me/integrations/gmail/authorize",
])
def test_demo_restrictions_do_not_change_ordinary_routes(path):
    demo.guard_route(ADMIN, path, "POST")
    with pytest.raises(HTTPException):
        demo.guard_route(REP, path, "POST")


def test_normal_reset_and_closure_cannot_clear_demo():
    db = FakeDatabase()
    db.rows["businesses"][0].update(BUSINESS)
    with pytest.raises(HTTPException):
        authorize_account_closure(db, OWNER, "aal2")
    with patch.object(main, "supabase_admin", db), pytest.raises(HTTPException):
        main._owned_business_for_reset(OWNER)


def test_simulations_are_scoped_and_do_not_change_global_stripe_mode():
    original = main.PAYMENT_TEST_MODE, main.stripe.api_key
    with tenant_scope(REP), patch.object(main, "require_payment_access"), patch.object(
        main, "load_business_by_user_id", return_value=BUSINESS
    ), patch.object(main, "insert_payment_record", side_effect=lambda row: row), patch.object(
        main.stripe.PaymentIntent, "create"
    ) as charges, patch.object(main.stripe.checkout.Session, "create") as checkout, patch.object(
        main, "handle_payment"
    ) as links:
        assert main.is_payment_test_mode() and not main.is_real_stripe_test_mode()
        assert main.outbound_customer_payment(None, None)["sent"] is False
        result = asyncio.run(main._create_payment_for_user(main.PaymentCreateRequest(
            amount=500, customer_name="Synthetic", customer_email="test@example.org"), OWNER))
        assert result["simulated"] and result["client_secret"] is None
        charges.assert_not_called()
        checkout.assert_not_called()
        links.assert_not_called()
        with pytest.raises(HTTPException):
            main._get_connected_stripe_request_options(OWNER)
    assert not demo.in_demo()
    assert original == (main.PAYMENT_TEST_MODE, main.stripe.api_key)


def test_context_claim_and_knowledge_generation_fence():
    secret = "synthetic-local-secret"
    token = issue_internal_context(secret, BUSINESS, claims={"demo_generation": 8})
    claims = verify_internal_context(secret, token)
    demo.require_generation(BUSINESS, claims)
    next_demo = dict(BUSINESS, demo_generation=8)
    for stale in (claims, {}, None):
        with pytest.raises(HTTPException):
            demo.require_generation(next_demo, stale)
    assert len({demo.knowledge_key(BUSINESS), demo.knowledge_key(next_demo), demo.knowledge_key({"id": 1})}) == 3


@pytest.mark.parametrize("kind", ["verification", "document_upload"])
@pytest.mark.parametrize("address", ["", "x@example.org,y@example.org", "demo@example.org"])
def test_document_envelope(monkeypatch, address, kind):
    monkeypatch.setenv("NODEMERE_DEMO_EMAIL", address)
    monkeypatch.setattr(demo, "contact_destination", lambda *args: demo.destination("email"))
    with tenant_scope(REP), patch.object(main, "_business_name_for_secure_link", return_value="Salon"), patch.object(
        main, "_customer_email_for_secure_link", return_value="customer@example.org"
    ), patch.object(main, "send_secure_link_email", return_value={"sent": True}) as send:
        result = main.deliver_existing_secure_link_by_email(
            kind=kind, context={"business_id": 1}, payload={},
            request_result={"request_url": "example", "verification_url": "example"})
        if address == "demo@example.org":
            assert result["success"]
            assert send.call_args.kwargs["recipient_email"] == address
        else:
            send.assert_not_called()
            assert not result["success"]


@pytest.mark.parametrize("origin", ["direct", "intercom", "scheduled", "drop_in", "scenario"])
@pytest.mark.parametrize("mode", ["ready", "missing", "stale", "cold"])
def test_outbound_envelope(monkeypatch, origin, mode):
    db = MagicMock()
    db.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
        dict(BUSINESS, demo_generation=8 if mode == "stale" else 7)]
    executor = ScenarioActionExecutor(db, {}, "http://offline.invalid")
    monkeypatch.setenv("ELEVENLABS_AGENT_ID_OUTBOUND", "synthetic-agent")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "synthetic-key")
    monkeypatch.setenv("NODEMERE_DEMO_LINE", "" if mode == "missing" else "+16125550144")
    monkeypatch.setattr(demo, "contact_destination", lambda *args: demo.destination("call"))
    monkeypatch.setattr(executor, "_find_elevenlabs_phone_number_id_for_business", lambda _: "caller")
    monkeypatch.setattr(executor, "_add_person_custom_dynamic_variables", lambda *_: None)
    monkeypatch.setattr(executor, "_get_receptionist_personality_type", lambda _: "")
    customer = {"phone": "+16125550100"}
    context = {"business": BUSINESS, "person": customer, "customer": customer,
               "knowledge_snapshot": ("wrong", [{"id": "other"}])}
    if origin == "scheduled":
        context["_scheduled_call_log_id"] = "attempt"
    if origin == "intercom":
        context["_intercom_outbound"] = {"person": customer}
    if origin == "drop_in":
        context["_drop_in"] = {"id": "drop", "name": "Thank you", "call_log_id": "attempt"}
    if origin == "scenario":
        context["_scenario"] = {"id": "scenario"}
    response = SimpleNamespace(ok=True, json=lambda: {"conversation_id": "conversation", "callSid": "sid"})
    snapshot = None if mode == "cold" else ("branch", [{"id": "current"}])
    with tenant_scope(REP), patch("backend.intercom_knowledge.cached_business_knowledge", return_value=snapshot), patch(
        "backend.scenario_engine.requests.post", return_value=response
    ) as send:
        result = asyncio.run(executor._call_customer({"id": "test", "actionConfig": {}}, context))
    if mode != "ready" or origin == "scenario":
        send.assert_not_called()
        assert not result["success"]
    else:
        send.assert_called_once()
        body = send.call_args.kwargs["json"]
        assert body["to_number"] == "+16125550144"
        data = body["conversation_initiation_client_data"]
        assert data["conversation_config_override"]["agent"]["prompt"]["knowledge_base"] == [{"id": "current"}]
        assert result["success"]


@pytest.mark.parametrize("target", ["+16125550144", "", "+16125550144,123"])
def test_twilio_transfer_final_target(target):
    transfer = {"target_number": "+16125550111", "business_id": 1, "demo_generation": 7}
    state = {"call_log": {"business_id": 1, "to_number": "+16125550112"}, "transfer": transfer}
    with patch.dict("os.environ", NODEMERE_DEMO_LINE=target), patch.object(
        main, "verify_twilio_webhook_request"
    ), patch.object(main, "load_business_by_id", return_value=BUSINESS), patch.object(
        main, "get_escalation_transfer", return_value=state
    ), patch.object(main, "get_public_backend_base_url", return_value="https://example.test"), patch.object(
        main, "append_escalation_transfer_debug"
    ), patch.object(main, "save_escalation_transfer"), patch.object(
        main.demo, "contact_destination", side_effect=lambda *_: target if target == "+16125550144" else (_ for _ in ()).throw(HTTPException(503))
    ) as confirmed:
        if target == "+16125550144":
            xml = asyncio.run(main.twilio_escalation_dial("transfer", MagicMock())).body.decode()
            assert ">+16125550144</Number>" in xml and "+16125550111" not in xml
            assert confirmed.call_args.args[1:] == (1, 7, "escalation")
        else:
            with pytest.raises(HTTPException):
                asyncio.run(main.twilio_escalation_dial("transfer", MagicMock()))
        transfer.update(demo_generation=6)
        with pytest.raises(HTTPException) as stale:
            asyncio.run(main.twilio_escalation_dial("transfer", MagicMock()))
        assert stale.value.status_code == 409


def test_only_current_calls_can_bind_late_audio():
    from backend.authorization import trusted_call_tenant
    db = FakeDatabase()
    db.rows["businesses"][0].update(BUSINESS)
    db.rows["call_logs"] = [dict(user_id=OWNER, business_id=1, conversation_id="session", demo_generation=7)]
    assert trusted_call_tenant(db, conversation_id="session").is_demo
    db.rows["businesses"][0].update(demo_generation=8)
    with pytest.raises(HTTPException):
        trusted_call_tenant(db, conversation_id="session")
    db.rows["call_logs"].clear()
    with pytest.raises(HTTPException):
        trusted_call_tenant(db, conversation_id="session")


def test_account_rows_are_scoped_and_stamped():
    from backend.authorization import ScopedClient
    db = FakeDatabase()
    db.rows["businesses"][0].update(BUSINESS)
    db.rows["call_logs"] = []
    scoped = ScopedClient(db)
    with tenant_scope(REP):
        for table in ("people", "appointments"):
            rows = scoped.table(table).select("*").execute().data
            assert len(rows) == 1 and rows[0]["business_id"] == 1
        scoped.table("people").insert({"id": 3, "business_id": 1, "first_name": "Synthetic"}).execute()
        scoped.table("appointments").insert({"id": "example", "business_id": 1, "notes": "test"}).execute()
        assert scoped.table("appointments").select("*").eq("id","example").execute().data[0]["notes"] == "test"
        scoped.table("call_logs").insert({"business_id": 1, "demo_generation": 0}).execute()
        assert db.rows["call_logs"][0]["demo_generation"] == 7
        for key in ("is_demo", "demo_state", "demo_generation", "prospect_demo"):
            with pytest.raises(HTTPException):
                scoped.table("businesses").update({key: False})
        with pytest.raises(HTTPException):
            scoped.table("people").insert({"business_id": 2, "first_name": "Forbidden"})
    with tenant_scope(ADMIN):
        assert scoped.table("appointments").select("*").eq("id","example").execute().data == []


def test_provider_error_is_not_reported_as_sent():
    with tenant_scope(REP), patch.object(demo, "contact_destination", return_value="demo@example.org"), patch.object(
        main, "_business_name_for_secure_link", return_value="Salon"
    ), patch.object(main, "_customer_email_for_secure_link", return_value="customer@example.org"), patch.object(
        main, "send_secure_link_email", side_effect=main.requests.Timeout
    ):
        result = main.deliver_existing_secure_link_by_email(
            kind="document_upload", context={"business_id": 1}, payload={}, request_result={"request_url": "link"})
        assert not result["success"]


def test_subscription_overage_not_attached_and_checkout_blocked():
    db = MagicMock()
    db.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [{"id": OWNER}]
    with patch.object(main, "supabase_admin", db), patch.object(main, "is_payment_test_mode", return_value=False), patch.object(
        main, "get_user_plan_context", return_value={"entitlements": {"overage_enabled": True}}
    ), patch.object(main, "get_usage_snapshot", return_value={"is_demo": True, "business_id": 1}), patch.object(
        main.stripe.InvoiceItem, "create"
    ) as invoice:
        main.attach_overage_to_upcoming_invoice({"id": "test", "customer": "test"})
        invoice.assert_not_called()
        assert db.table.call_count == 1
    with tenant_scope(REP), patch.object(main.stripe.checkout.Session, "create") as create:
        with pytest.raises(HTTPException):
            main.create_customer_checkout(300, "usd", {}, 0, "", {})
        create.assert_not_called()


def test_real_middleware_limits_rep_before_billing_or_provider_code():
    client = TestClient(main.app)
    assert client.get("/api/demo/status").status_code == 401
    with patch.object(main, "get_current_user_for_workforce_session", return_value=SimpleNamespace(id=OWNER)), patch.object(
        main, "resolve_session_tenant", return_value=REP
    ), patch.object(main.stripe.checkout.Session, "create") as checkout:
        headers = {"Authorization": "Bearer synthetic"}
        for path in ("/api/demo/control", "/create-checkout-session", "/users/me/onboarding",
                     "/api/sonar/payments/test-mode", "/api/workforce/invitations"):
            result = client.post(path, headers=headers, json={"action": "reset", "generation": 7})
            assert result.status_code == 403, (path, result.text)
        assert client.get("/api/demo/status?locker=true", headers=headers).status_code == 403
        assert client.get("/api/sonar/payments/test-mode", headers=headers).json()["testMode"] is True
        checkout.assert_not_called()


def test_old_internal_tool_token_cannot_write_after_reset():
    client = TestClient(main.app)
    with patch.object(main, "internal_tool_secret", "offline"), patch.object(
        main, "load_business_by_id", return_value=dict(BUSINESS, demo_generation=8)
    ), patch("backend.authorization.account_active", return_value=True):
        result = client.post("/api/tools/get-services", json={"business_id": 1}, headers={
            "x-nodemere-internal-secret": "offline", "x-nodemere-context": issue_internal_context("offline", BUSINESS)})
        assert result.status_code == 409, result.text


def test_resumed_scenario_cannot_use_demo_credentials():
    db = FakeDatabase()
    db.rows["businesses"][0].update(BUSINESS)
    executor = ScenarioActionExecutor(db, {}, "http://offline.invalid")
    with patch.object(executor, "_execute_authorized") as execute:
        result = asyncio.run(executor.execute({"actionConfig": {"_key": "send_email"}},
                                              {"user_id": OWNER, "business_id": 1}))
        assert not result["success"]
        execute.assert_not_called()


@pytest.mark.parametrize("snapshot", [None, ("branch", [{"id": "current"}])])
def test_demo_inbound_override_never_inherits_shared_attachments(snapshot):
    from contextlib import ExitStack
    db = FakeDatabase()
    db.rows["businesses"][0].update(BUSINESS)
    business = db.rows["businesses"][0]
    payload = {"trigger_key": "call_received", "to_number": "+16125550144", "from_number": "+16125550100"}
    with ExitStack() as stack:
        for name, value in {
            "parse_request_payload": payload, "build_call_route_payload": payload,
            "resolve_business_context": {"business": business,"user_id": OWNER},
            "is_pending_forwarding_test_call": False, "is_activation_agent_call": False,
            "is_business_call_window_open": (True, None), "enforce_call_minutes": {},
            "find_inbound_receptionist_for_business": {"id": 1, "elevenlabs_voice_id": "voice"},
            "get_receptionist_personality_type": "", "persist_inbound_call_log": None,
            "caller_authentication_allowed": False, "push_live_event": None,
            "add_people_intake_dynamic_variables": None, "add_escalation_dynamic_variables": None,
            "lookup_person_record": None, "get_business_forwarding_target_number": "",
        }.items():
            stack.enter_context(patch.object(main, name, return_value=value))
        stack.enter_context(patch.object(main, "supabase_admin", db))
        cache = stack.enter_context(patch.object(main, "cached_business_knowledge", return_value=snapshot))
        result = asyncio.run(main.route_call_compat(MagicMock()))
        cache.assert_called_once_with("1 demo 7", main.elevenlabs_agent_id_inbound)
        override = result["conversation_config_override"]
        assert override["tts"]["voice_id"] == "voice"
        assert override["agent"]["prompt"]["knowledge_base"] == (snapshot[1] if snapshot else [])
        token = result["dynamic_variables"]["secret__nodemere_context"]
        assert verify_internal_context(main.internal_tool_secret, token)["demo_generation"] == 7


def test_shared_demo_phone_cannot_match_an_arbitrary_person():
    db = FakeDatabase()
    db.rows["people"] = [dict(id=i, business_id=1, phone="+12075550199") for i in (1, 2)]
    with patch.object(main, "supabase", db), tenant_scope(REP):
        assert main.lookup_person_record(business_id="1", phone_number="2075550199") is None
        assert main.lookup_person_record(business_id="1", person_id="2", phone_number="2075550199")["id"] == 2
