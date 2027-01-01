import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Lock
from unittest.mock import MagicMock, patch

import stripe
from fastapi import HTTPException
from pydantic import ValidationError
from starlette.routing import Match

from backend import main
from backend import outbound_payments as payments
from backend.email_delivery_service import EmailDeliveryError, SystemResendConfiguration
from backend.security import issue_internal_context, verify_internal_context
from backend.test_prelaunch_fixes import Database, Query


class LockedQuery(Query):
    def execute(self):
        with self.db.lock:
            return super().execute()


class TestDatabase(Database):
    def __init__(self):
        super().__init__(payments=[], services=[])
        self.lock = Lock()

    def table(self, name):
        return LockedQuery(self, name)


class OutboundPayments(unittest.TestCase):
    def setUp(self):
        self.person = dict(id=12, business_id=21, email="alex@example.com", phone="+1 202-555-0100", balance_due="45.00")
        self.db = TestDatabase()
        self.api = MagicMock()
        self.api.supabase = self.db
        self.api.internal_tool_secret = "fixture-signing-key"
        self.api.load_person_by_id_for_user.return_value = self.person
        self.api.load_business_by_id.return_value = {"name": "Example Salon"}
        self.api.is_payment_test_mode.return_value = False
        self.api.is_real_stripe_test_mode.return_value = False
        self.options = dict(api_key="sk_test_fixture", stripe_account="acct_fixture")
        self.api._get_connected_stripe_request_options.return_value = self.options
        self.api._system_resend_configuration.return_value = SystemResendConfiguration("billing@example.com", "fixture")
        self.api.get_public_backend_base_url.return_value = "https://api.example.com"
        self.api.get_payment_frontend_base_url.return_value = "https://example.com"
        self.api.calculate_platform_application_fee.side_effect = main.calculate_platform_application_fee
        self.api.build_scenario_customer_metadata.side_effect = main.build_scenario_customer_metadata
        self.api.customer_payment_fee_metadata.side_effect = main.customer_payment_fee_metadata
        self.api.create_customer_checkout.side_effect = main.create_customer_checkout
        self.api.stripe.InvalidRequestError = stripe.InvalidRequestError
        self.session = stripe.checkout.Session.construct_from({"id": "cs_fixture", "url": "https://checkout.stripe.com/test",
                                                              "status": "open", "payment_intent": None}, None)
        self.api.stripe.checkout.Session.retrieve.return_value = self.session
        self.checkout = self.enter_patch(main.stripe.checkout.Session, "create", return_value=self.session)
        self.mail = self.enter_patch(payments, "send_secure_link_email", return_value={"message_id": "msg_fixture"})
        self.enter_patch(main, "stripe_application_fee_percent", "3")
        self.claims = dict(sub="owner", business_id="21", **payments.outbound_payment_claims(self.person, "+12025550100"))

    def enter_patch(self, *args, **kwargs):
        patcher = patch.object(*args, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def history(self, email=None):
        return json.dumps({"entries": [{"role": "user", "message": "My email is " + (email or self.person["email"])}]})

    def agreed_history(self):
        entries = json.loads(self.history())["entries"] + [
            {"role": "tool", "tool_results": [{"tool_name": "get_payments", "result_value": "{}"}]},
            {"role": "agent", "message": "May I send the $45 link to alex@example.com?"},
            {"role": "user", "message": "Yes, please email it."}]
        return json.dumps({"entries": entries})

    def lookup(self, **overrides):
        return payments.handle_payment(self.api, self.claims, payments.PaymentLookup(**{"customer_email": self.person["email"], "conversation_history": self.history(overrides.get("customer_email")), **overrides}))

    def send(self, **overrides):
        if "quote_id" not in overrides:
            quote = self.lookup(service_name=overrides.get("service_name"))["quote"]
            overrides["quote_id"] = quote["quote_id"] if quote else "unavailable"
        body = {"customer_email": self.person["email"], "conversation_history": self.agreed_history(),
                "confirmed_amount_cents": 4500, "confirmed": True, **overrides}
        return payments.handle_payment(self.api, self.claims, payments.PaymentSend(**body))

    def assert_blocked(self, code, action, **args):
        with self.assertRaises(HTTPException) as ctx:
            action(**args)
        self.assertEqual(ctx.exception.status_code, code)

    def test_routes_use_internal_authorization_before_legacy_dispatch(self):
        for name in ("get-payments", "send-payment-link"):
            scope = {"type": "http", "method": "POST", "path": "/api/tools/" + name, "root_path": ""}
            first = next(route for route in main.app.routes if route.matches(scope)[0] == Match.FULL)
            self.assertTrue(first.endpoint.__name__.startswith("outbound_"))
            self.assertIn(main.require_internal_tool_authorization, [d.call for d in first.dependant.dependencies])

    def test_signed_customer_context_and_international_number(self):
        person = {**self.person, "phone": "+44 (20) 1234 5678"}
        bound = payments.outbound_payment_claims(person, "+442012345678")
        token = issue_internal_context("fixture", {"id": 21, "user_id": "owner"}, claims=bound)
        self.assertEqual(verify_internal_context("fixture", token)["payment_person"], "12")
        self.assertEqual(payments.outbound_payment_claims(person, "+12025550101"), {})

    def test_missing_context_rejected_before_any_read(self):
        del self.claims["payment_contact"]
        self.assert_blocked(403, self.lookup)
        self.api.load_person_by_id_for_user.assert_not_called()

    def test_identity_and_contact_change(self):
        for key, value in (("business_id", 33), ("id", 14), ("phone", "+12025550177"), ("email", "other@example.com")):
            with self.subTest(key=key), patch.dict(self.person, {key: value}):
                self.assert_blocked(403, self.lookup)
        self.assert_blocked(403, self.lookup, customer_email="other@example.com")
        self.checkout.assert_not_called()

    def test_access_plan_and_checkout_mode(self):
        self.api.is_payment_test_mode.return_value = True
        self.assert_blocked(409, self.lookup)
        self.api.require_payment_access.side_effect = HTTPException(403, "Plan")
        self.assert_blocked(403, self.lookup)
        self.api._get_connected_stripe_request_options.assert_called_once_with("owner")

    def test_explicit_stripe_test_mode_allows_sandbox_only(self):
        self.api.is_payment_test_mode.return_value = True
        self.api.is_real_stripe_test_mode.return_value = True
        self.assertEqual(self.lookup()["quote"]["amount_cents"], 4500)
        self.assertEqual(self.send(), {"status": "sent"})
        self.assertEqual(self.checkout.call_args.kwargs["payment_intent_data"]["application_fee_amount"], 135)

        self.api._get_connected_stripe_request_options.return_value = {
            "api_key": "sk_live_fixture", "stripe_account": "acct_live_fixture"}
        self.assert_blocked(409, self.lookup)
        self.checkout.assert_called_once()

    def test_real_stripe_test_flag_cannot_select_live_platform_key(self):
        with patch.object(main, "STRIPE_REAL_TEST_MODE", True), \
             patch.object(main, "is_payment_test_mode", return_value=True), \
             patch.object(main, "STRIPE_TEST_SECRET_KEY", "sk_test_fixture"):
            self.assertEqual(main._stripe_platform_api_key(False), "sk_test_fixture")
            with self.assertRaises(HTTPException) as ctx:
                main._stripe_platform_api_key(True)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_stripe_oauth_is_real_only_for_explicit_test_mode(self):
        with patch.object(main, "is_payment_test_mode", return_value=True), \
             patch.object(main, "is_real_stripe_test_mode", return_value=False), \
             patch.object(main.stripe.OAuth, "token") as oauth_token:
            with self.assertRaises(HTTPException) as ctx:
                main._exchange_stripe_code("fixture-code")
            self.assertEqual(ctx.exception.status_code, 409)
            oauth_token.assert_not_called()

        with patch.object(main, "is_payment_test_mode", return_value=True), \
             patch.object(main, "is_real_stripe_test_mode", return_value=True), \
             patch.object(main, "_stripe_connect_client_id", return_value="ca_test_fixture"), \
             patch.object(main, "_stripe_platform_api_key", return_value="sk_test_fixture"), \
             patch.object(main.stripe.OAuth, "token", return_value={"stripe_user_id": "acct_test_fixture", "livemode": False}) as oauth_token:
            self.assertEqual(main._exchange_stripe_code("fixture-code")["stripe_user_id"], "acct_test_fixture")
        self.assertEqual(oauth_token.call_args.kwargs["api_key"], "sk_test_fixture")

    def test_stripe_object_conversion_uses_sdk_to_dict(self):
        class StripeTokenFixture:
            def to_dict(self):
                return {"stripe_user_id": "acct_test_fixture", "livemode": False}

            def __iter__(self):
                raise TypeError("StripeObject is not iterable; call .to_dict()")

        with patch.object(main, "is_payment_test_mode", return_value=True), \
             patch.object(main, "is_real_stripe_test_mode", return_value=True), \
             patch.object(main, "_stripe_connect_client_id", return_value="ca_test_fixture"), \
             patch.object(main, "_stripe_platform_api_key", return_value="sk_test_fixture"), \
             patch.object(main.stripe.OAuth, "token", return_value=StripeTokenFixture()):
            token = main._exchange_stripe_code("fixture-code")

        self.assertEqual(token, {"stripe_user_id": "acct_test_fixture", "livemode": False})

    def test_stripe_oauth_callback_access_logs_are_suppressed(self):
        record = main.logging.LogRecord(
            "uvicorn.access",
            main.logging.INFO,
            __file__,
            1,
            '%s - "%s %s HTTP/%s" %d',
            ("127.0.0.1", "GET", "/users/me/integrations/stripe/callback?code=one-time&state=private", "1.1", 302),
            None,
        )

        self.assertFalse(main.UvicornAccessFilter().filter(record))

    def test_connected_account_options_reject_live_account_in_test_mode(self):
        integration = {"status": "connected", "credentials": {"stripe_user_id": "acct_test_fixture", "livemode": False}}
        with patch.object(main, "_fetch_integration_row", return_value=integration), \
             patch.object(main, "is_real_stripe_test_mode", return_value=True), \
             patch.object(main, "_stripe_platform_api_key", return_value="sk_test_fixture"):
            self.assertEqual(main._get_connected_stripe_request_options("owner"),
                             {"api_key": "sk_test_fixture", "stripe_account": "acct_test_fixture"})
        integration["credentials"]["livemode"] = True
        with patch.object(main, "_fetch_integration_row", return_value=integration), \
             patch.object(main, "is_real_stripe_test_mode", return_value=True):
            with self.assertRaises(HTTPException) as ctx:
                main._get_connected_stripe_request_options("owner")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_quote_requires_positive_exact_cents_and_no_existing_invoice(self):
        for value in (0, -1, "NaN", "45.005", "", "1e100"):
            with self.subTest(value=value), patch.dict(self.person, balance_due=value):
                self.assertIsNone(self.lookup()["quote"])
        for update in ({"invoice_id": "in_external"}, {"payment_status": "paid"}):
            with patch.dict(self.person, update):
                self.assertIsNone(self.lookup()["quote"])

    def test_service_exactly_one_active_fixed_price(self):
        service = {"id": "svc", "business_id": "21", "name": "Haircut", "price_type": "fixed", "price_min": "19.00", "is_active": True}
        self.db.data["services"] = [service]
        self.assertEqual(self.lookup(service_name="Haircut")["quote"]["amount_cents"], 1900)
        for field, value in (("price_type", "range"), ("business_id", "22"), ("is_active", False)):
            with patch.dict(service, {field: value}):
                self.assertIsNone(self.lookup(service_name="Haircut")["quote"])
        self.db.data["services"].append(service.copy())
        self.assertIsNone(self.lookup(service_name="Haircut")["quote"])

    def test_requires_explicit_consent_and_authoritative_amount(self):
        self.assert_blocked(409, self.send, confirmed=False)
        self.assert_blocked(409, self.send, confirmed_amount_cents=123)
        for args in ({"confirmed_amount_cents": "4500"}, {"customer_id": "123"}, {"confirmed": "yes"}):
            with self.assertRaises(ValidationError):
                self.send(**args)
        self.assertEqual(self.db.data["payments"], [])

    def test_confirmed_checkout_scopes_amount_recipient_and_fee(self):
        self.assertEqual(self.send(), {"status": "sent"})
        args = self.checkout.call_args.kwargs
        self.assertEqual(args["stripe_account"], "acct_fixture")
        self.assertEqual(args["line_items"][0]["price_data"]["unit_amount"], 4500)
        self.assertEqual(args["payment_intent_data"]["application_fee_amount"], 135)
        self.assertEqual(args["metadata"]["person_id"], "12")
        self.assertEqual(args["customer_email"], "alex@example.com")
        self.assertEqual(args["success_url"], "https://api.example.com/payments/checkout-return")
        self.assertEqual(self.mail.call_args.kwargs["recipient_email"], "alex@example.com")
        self.assertTrue(self.db.data["payments"][0]["metadata"]["email_sent"])

    def test_repeat_request_and_new_call_reuse_same_balance(self):
        self.send()
        self.claims["payment_call"] = "second-call"
        self.assertEqual(self.send(), {"status": "sent"})
        self.checkout.assert_called_once()
        self.mail.assert_called_once()

    def test_midcall_balance_change_prevents_second_link(self):
        self.send()
        self.person["balance_due"] = "75.00"
        self.assert_blocked(409, self.send, confirmed_amount_cents=7500)
        self.checkout.assert_called_once()

    def test_concurrent_retries_have_single_reservation_and_provider_keys(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.send(), range(8)))
        self.assertEqual(results, [{"status": "sent"}] * 8)
        self.assertEqual(len(self.db.data["payments"]), 1)
        for mock in (self.checkout, self.mail):
            self.assertEqual(len({c.kwargs["idempotency_key"] for c in mock.call_args_list}), 1)

    def test_unavailable_email_or_fee(self):
        self.api._system_resend_configuration.return_value = SystemResendConfiguration(None, None)
        self.assert_blocked(503, self.send)
        self.assertEqual(self.db.data["payments"], [])
        self.api._system_resend_configuration.return_value = SystemResendConfiguration("sender@example.com", "fixture")
        self.api.calculate_platform_application_fee.side_effect = lambda amount: 0
        self.assert_blocked(409, self.send)
        self.checkout.assert_not_called()

    def test_email_failure_then_recovery_uses_same_checkout(self):
        self.mail.side_effect = [EmailDeliveryError("failed", "test"), {"message_id": "m"}]
        self.assert_blocked(503, self.send)
        self.assertEqual(self.send(), {"status": "sent"})
        self.checkout.assert_called_once()
        self.assertEqual(self.mail.call_args_list[0].kwargs["idempotency_key"], self.mail.call_args_list[1].kwargs["idempotency_key"])

    def test_missing_email_receipt_is_unknown(self):
        self.mail.return_value = {}
        self.assert_blocked(503, self.send)
        self.assertFalse(self.db.data["payments"][0]["metadata"].get("email_sent"))

    def test_lost_checkout_response_uses_same_stripe_key(self):
        self.checkout.side_effect = [TimeoutError("temporary"), self.session]
        with self.assertRaises(TimeoutError):
            self.send()
        self.assertEqual(self.send(), {"status": "sent"})
        self.assertEqual(self.checkout.call_args_list[0].kwargs, self.checkout.call_args_list[1].kwargs)

    def test_stale_reservation_after_lost_checkout_fails_closed(self):
        self.checkout.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.send()
        self.db.data["payments"][0]["created_at"] = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        self.assert_blocked(409, self.send)
        self.checkout.assert_called_once()

    def test_paid_pending_refunded_failed_and_expired(self):
        self.send()
        self.assertEqual(self.lookup()["payments"][0]["status"], "pending")
        self.session["payment_intent"] = {"status": "succeeded", "latest_charge": {}}
        self.assertEqual(self.send(), {"status": "paid"})
        for refunded, expected in ((0, "paid"), (1, "partial_refund"), (4500, "refunded")):
            self.session["payment_intent"]["latest_charge"]["amount_refunded"] = refunded
            self.assertEqual(self.lookup()["payments"][0]["status"], expected)
        self.session["payment_intent"] = {"status": "canceled"}
        self.assertEqual(self.lookup()["payments"][0]["status"], "failed")
        self.session["status"] = "expired"
        self.assertEqual(self.lookup()["payments"][0]["status"], "expired")
        self.checkout.assert_called_once()

    def test_existing_paid_checkout_cannot_be_sent_again(self):
        self.send()
        self.session["payment_intent"] = {"status": "succeeded"}
        self.assertEqual(self.send(), {"status": "paid"})
        self.mail.assert_called_once()

    def test_history_filters_person_owner_business_connect_account_and_mode(self):
        self.send()
        row = self.db.data["payments"][0]
        for key, value in (("business_id", "22"), ("user_id", "other"), ("person_id", "13")):
            self.db.data["payments"].append({**row, key: value})
        for key, value in (("voice_mode", "live"), ("account", "acct_other")):
            self.db.data["payments"].append({**row, "metadata": {**row["metadata"], key: value}})
        self.assertEqual(len(self.lookup()["payments"]), 1)
        self.assertEqual(self.api.stripe.checkout.Session.retrieve.call_count, 1)

    def test_legacy_intents_require_owner_person_and_customer(self):
        self.person["stripe_customer_id"] = "cus_A"
        intent = {"id": "pi_A", "metadata": {"user_id": "owner", "person_id": "12"}, "customer": "cus_A",
                  "amount": 1200, "currency": "usd", "created": 1000, "status": "succeeded"}
        self.api.stripe.PaymentIntent.list.return_value = {"data": [
            intent, {**intent, "customer": "cus_other"}, {**intent, "metadata": {"user_id": "owner", "person_id": "13"}},
            {**intent, "metadata": {"user_id": "other", "person_id": "12"}}]}
        self.assertEqual([r["amount_cents"] for r in self.lookup()["payments"]], [1200])

    def test_provider_outage_cannot_be_reported_as_paid(self):
        self.send()
        self.api.stripe.checkout.Session.retrieve.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.lookup()



    def test_signed_quote_cannot_be_replayed_on_another_call_or_after_price_change(self):
        quote = self.lookup()["quote"]["quote_id"]
        self.assert_blocked(409, self.send, quote_id="invented")
        with patch.dict(self.claims, payment_call="another-call"):
            self.assert_blocked(409, self.send, quote_id=quote)
        with patch.dict(self.person, balance_due="48.00"):
            self.assert_blocked(409, self.send, quote_id=quote, confirmed_amount_cents=4800)
        self.checkout.assert_not_called()

    def test_expired_link_replaced_once(self):
        self.send()
        old = self.session
        old["status"] = "expired"
        new = stripe.checkout.Session.construct_from({"id": "cs_new", "url": "https://checkout.stripe.com/new",
                                                     "status": "open", "payment_intent": None}, None)
        self.checkout.return_value = new
        self.api.stripe.checkout.Session.retrieve.side_effect = lambda key, **kw: old if key == old.id else new
        self.assertEqual(self.send(), {"status": "sent"})
        self.assertEqual(self.send(), {"status": "sent"})
        self.assertEqual(len(self.db.data["payments"]), 2)
        self.assertEqual(self.checkout.call_count, 2)
        self.assertEqual(self.mail.call_count, 2)

    def test_missing_customer_return_url_prevents_checkout(self):
        self.api.get_public_backend_base_url.return_value = None
        self.assert_blocked(503, self.send)
        self.checkout.assert_not_called()

    def test_http_flow_binds_signed_caller_and_only_accepts_returned_quote(self):
        from fastapi.testclient import TestClient
        from backend import authorization
        self.enter_patch(main, "internal_tool_secret", self.api.internal_tool_secret)
        self.enter_patch(main, "supabase", self.db)
        self.enter_patch(main, "load_business_by_id", return_value={"id": 21, "user_id": "owner", "name": "Test"})
        self.enter_patch(authorization, "account_active", return_value=True)
        for name in ("require_payment_access", "load_person_by_id_for_user", "is_payment_test_mode",
                     "_get_connected_stripe_request_options", "get_public_backend_base_url", "_system_resend_configuration"):
            self.enter_patch(main, name, getattr(self.api, name))
        client = TestClient(main.app)
        url = "/api/tools/get-payments"
        send_url = "/api/tools/send-payment-link"
        token = issue_internal_context(self.api.internal_tool_secret, {"id": 21, "user_id": "owner"}, claims=self.claims)
        headers = {"x-nodemere-internal-secret": self.api.internal_tool_secret, "x-nodemere-context": token}
        address = {"customer_email": self.person["email"], "conversation_history": self.history()}
        self.assertEqual(client.post(url, json=address).status_code, 401)
        self.assertEqual(client.post(url, json=address, headers={**headers, "x-nodemere-context": "invalid"}).status_code, 403)
        lookup = client.post(url, json=address, headers=headers)
        self.assertEqual(lookup.status_code, 200, lookup.text)
        body = {**address, "conversation_history": self.agreed_history(), "confirmed": True, "quote_id": lookup.json()["quote"]["quote_id"], "confirmed_amount_cents": 4500}
        self.assertEqual(client.post(send_url, json={**body, "quote_id": "stale"}, headers=headers).status_code, 409)
        response = client.post(send_url, json=body, headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"status": "sent"})
        self.checkout.assert_called_once()
        self.assertEqual(client.get("/payments/checkout-return").status_code, 200)

    def test_outbound_payment_test_harness_requires_test_mode_and_uses_same_handler(self):
        from types import SimpleNamespace
        person = {**self.person, "id": 12, "business_id": 21}
        self.enter_patch(main, "load_person_by_id_for_user", return_value=person)
        self.enter_patch(main, "is_real_stripe_test_mode", return_value=True)
        self.enter_patch(main, "is_payment_test_mode", return_value=True)
        self.enter_patch(main, "_get_connected_stripe_request_options", return_value=self.options)
        admin_query = MagicMock()
        admin_query.limit.return_value.execute.return_value.data = [{"stripe_session_id": "cs_test_fixture"}]
        admin_table = MagicMock()
        admin_table.select.return_value.eq.return_value.eq.return_value.eq.return_value = admin_query
        self.enter_patch(main.supabase_admin, "table", return_value=admin_table)
        self.enter_patch(main.stripe.checkout.Session, "retrieve", return_value={
            "url": "https://checkout.stripe.com/test_fixture", "status": "open"})
        calls = []

        def handle(_backend, claims, payload):
            calls.append((claims.copy(), payload))
            if isinstance(payload, payments.PaymentSend):
                return {"status": "sent"}
            if isinstance(payload, payments.PaymentLookup):
                return {"quote": {"quote_id": "quote-test", "amount_cents": 4500,
                                  "currency": "usd", "purpose": "Cut", "source": "service:7"}, "payments": []}
            raise AssertionError("Unexpected payment payload")

        self.enter_patch(main, "handle_payment", side_effect=handle)
        payload = main.OutboundPaymentTestRequest(person_id="12", service_name="Cut",
                                                   confirmed_email=self.person["email"])
        result = main.run_outbound_payment_sandbox_test(payload, SimpleNamespace(id="owner"))

        self.assertEqual(result, {
            "status": "sent", "amount_cents": 4500, "currency": "usd",
            "application_fee_cents": 135, "mode": "test", "phone_call_placed": False,
            "checkout_url": "https://checkout.stripe.com/test_fixture"})
        self.assertEqual(len(calls), 2)
        lookup_claims, lookup_payload = calls[0]
        send_claims, send_payload = calls[1]
        self.assertEqual(lookup_claims["payment_person"], "12")
        self.assertEqual(send_claims["payment_call"], lookup_claims["payment_call"])
        self.assertEqual(send_payload.confirmed_amount_cents, 4500)
        self.assertTrue(send_payload.confirmed)
        self.assertEqual(send_payload.quote_id, "quote-test")
        self.assertIn("Yes, I agree", send_payload.conversation_history.get_secret_value())

    def test_outbound_payment_test_harness_rejects_non_stripe_test_mode(self):
        from types import SimpleNamespace
        payload = main.OutboundPaymentTestRequest(person_id="12", service_name="Cut",
                                                   confirmed_email=self.person["email"])
        self.enter_patch(main, "is_real_stripe_test_mode", return_value=False)
        with patch.object(main, "handle_payment") as handler, self.assertRaises(HTTPException) as ctx:
            main.run_outbound_payment_sandbox_test(payload, SimpleNamespace(id="owner"))
        self.assertEqual(ctx.exception.status_code, 409)
        handler.assert_not_called()

    def test_generated_checkout_webhook_updates_the_reserved_payment(self):
        from backend.test_prelaunch_fixes import handlers
        self.send()
        row = self.db.data["payments"][0]
        self.assertEqual(row["status"], "pending")
        result = handlers(self.db)["upsert_payment_from_stripe"](
            session_id=self.session.id, payment_intent_id="pi_fixture", status="succeeded")
        self.assertEqual(result["id"], row["id"])
        self.assertEqual(row["stripe_payment_intent_id"], "pi_fixture")
        self.assertEqual(row["status"], "succeeded")
        self.assertEqual(len(self.db.data["payments"]), 1)


    def test_provider_amount_mismatch_blocks_paid_status(self):
        self.send()
        self.session["payment_intent"] = {"status": "succeeded", "currency": "usd", "amount_received": 100}
        self.assert_blocked(409, self.lookup)

    def test_normal_outbound_dispatch_binds_the_dialed_customer(self):
        from types import SimpleNamespace
        from backend import config
        from backend.test_drop_ins import ProviderDispatchTests
        fixture = ProviderDispatchTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        address = "outbound@example.com"
        fixture.context["person"].update(email=address, phone="+12025550100")
        fixture.context["customer"] = fixture.context["person"].copy()
        self.enter_patch(config, "internal_tool_secret", "fixture")
        response = SimpleNamespace(ok=True, json=lambda: {"conversation_id": "fixture-call", "callSid": "fixture-sid"})
        with patch("backend.scenario_engine.requests.post", return_value=response) as provider:
            result = fixture.execute()
            self.assertTrue(result["success"], result)
            variables = provider.call_args.kwargs["json"]["conversation_initiation_client_data"]["dynamic_variables"]
        decoded = verify_internal_context("fixture", variables["secret__nodemere_context"])
        self.assertEqual(decoded["payment_person"], str(fixture.context["person"]["id"]))
        self.assertEqual(decoded["payment_contact"], payments.digest("12025550100|" + address))

    def test_service_payment_reuses_open_link_across_calls_and_paid_appointment(self):
        self.db.data["services"] = [dict(id="svc", business_id="21", name="Cut", is_active=True,
                                          price_type="fixed", price_min=45)]
        appointment = {"id": "appt", "service_id": "svc", "person_id": 12}
        self.claims.update(payments.outbound_payment_claims(self.person, self.person["phone"], appointment))
        self.assertEqual(self.send(service_name="Cut"), {"status": "sent"})
        self.claims["payment_call"] = "second-call"
        self.assertEqual(self.send(service_name="Cut"), {"status": "sent"})
        self.session["payment_intent"] = {"status": "succeeded"}
        self.assertEqual(self.send(service_name="Cut"), {"status": "paid"})
        self.checkout.assert_called_once()
        self.mail.assert_called_once()

    def test_spoken_email_gate_ignores_agent_tool_and_partial_address(self):
        for transcript in (
            {"entries": [{"role": "agent", "message": "Is it alex@example.com?"}, {"role": "user", "message": "Yes."}]},
            {"entries": [{"role": "tool", "message": "alex@example.com"}]},
            {"entries": [{"role": "user", "message": "otheralex@example.com"}]},
            {"entries": [{"role": "user", "message": "alex@example.com.fake"}]},
            {"entries": [{"role": "user", "message": "alex@example.com. Actually use other@example.com."}]},
            {}, []):
            self.assert_blocked(409, self.lookup, conversation_history=json.dumps(transcript))
        self.assert_blocked(409, self.lookup, conversation_history="invalid")
        self.api.load_person_by_id_for_user.assert_not_called()

    def test_spoken_address_and_repeat_send_from_provider_transcript(self):
        entries = [{"role": "user", "message": "It is Alex at example dot com."}]
        history = json.dumps({"entries": entries})
        self.assertEqual(self.lookup(conversation_history=history)["quote"]["amount_cents"], 4500)
        entries.append({"role": "tool", "tool_results": [{"tool_name": "send_payment_link", "result_value": "timeout"}]})
        self.assert_blocked(409, self.send, conversation_history=json.dumps({"entries": entries}))
        self.checkout.assert_not_called()

    def test_a_customer_reply_must_follow_the_quote_before_sending(self):
        entries = json.loads(self.agreed_history())["entries"]
        for incomplete in (entries[:1], entries[:2], entries[:3]):
            self.assert_blocked(409, self.send, conversation_history=json.dumps({"entries": incomplete}))
        self.checkout.assert_not_called()

    def test_resolved_elevenlabs_webhook_uses_agent_role_for_tool_results(self):
        entries = json.loads(self.agreed_history())["entries"]
        entries[1]["role"] = "agent"
        def as_wire_body():
            return json.dumps({"x-elevenlabs-history": True, "entries": entries})
        self.assertEqual(self.send(conversation_history=as_wire_body()), {"status": "sent"})
        entries.append({"role": "agent", "tool_results": [{"tool_name": "send_payment_link", "result_value": "timeout"}]})
        self.assert_blocked(409, self.send, conversation_history=as_wire_body())
        self.mail.assert_called_once()


    # Modern Outbound candidate: signed known recipient, no OTP and no email
    # recital. The conversational judge attests actual identity/consent; the
    # backend independently enforces call binding, turn order and quote.
    def modern_claims(self):
        return {**self.claims, "outbound_scope": True, "outbound_person": "12",
                "outbound_call": "outbound-call-fixture"}

    @staticmethod
    def modern_entries():
        return [{"role": "agent", "message": "Hi, am I speaking with Alex?"},
                {"role": "user", "message": "Yep, that's me."}]

    @staticmethod
    def modern_history(entries):
        return json.dumps({"x-elevenlabs-history": True, "entries": entries})

    def modern_lookup(self, entries=None, **overrides):
        payload = payments.PaymentLookup(**{"recipient_confirmed": True,
                    "conversation_history": self.modern_history(self.modern_entries() if entries is None else entries),
                    **overrides})
        return payments.handle_payment(self.api, self.modern_claims(), payload)

    def modern_send(self, entries=None, quote=None, **overrides):
        if quote is None:
            quote = self.modern_lookup(service_name=overrides.get("service_name"))["quote"]
        if entries is None:
            entries = self.modern_agreed_entries(quote)
        return payments.handle_payment(self.api, self.modern_claims(), payments.PaymentSend(**{
            "recipient_confirmed": True, "confirmed": True, "confirmed_amount_cents": quote["amount_cents"],
            "quote_id": quote["quote_id"], "conversation_history": self.modern_history(entries), **overrides}))

    def modern_agreed_entries(self, quote):
        # No address recital necessary: the on-file destination comes solely
        # from the signed outbound record and the server's current read.
        return self.modern_entries() + [
            {"role": "agent", "tool_results": [{"tool_name": "get_payments", "result_value": json.dumps({"quote": quote})}]},
            {"role": "agent", "message": "It's $45. Want me to email the link to the address we have on file?"},
            {"role": "user", "message": "Yep, sounds good."},
        ]

    def test_outbound_modern_recipient_and_natural_consent_without_email(self):
        result = self.modern_lookup()
        self.assertEqual(result["quote"]["amount_cents"], 4500)
        self.assertEqual(result["payments"], [])
        quote = result["quote"]
        entries = self.modern_agreed_entries(quote)
        entries[-1]["message"] = "Yeah, sure, shoot it over. I'll do it tonight."
        self.assertEqual(self.modern_send(entries, quote), {"status": "sent"})
        self.assertEqual(self.mail.call_args.kwargs["recipient_email"], self.person["email"])
        self.assertEqual(self.checkout.call_args.kwargs["payment_intent_data"]["application_fee_amount"], 135)

    def test_outbound_modern_wrong_recipient_or_unanswered_greeting_is_blocked(self):
        self.assert_blocked(409, self.modern_lookup, recipient_confirmed=False)
        self.assert_blocked(409, self.modern_lookup, entries=self.modern_entries()[:1])
        self.assert_blocked(409, self.modern_lookup, entries=self.modern_entries()[1:])
        self.assert_blocked(409, self.modern_lookup,
                            conversation_history=json.dumps({"entries": self.modern_entries()}))
        self.api.load_person_by_id_for_user.assert_not_called()
        self.mail.assert_not_called()

    def test_outbound_modern_requires_matching_dispatch_and_disallows_legacy_downgrade(self):
        payload = payments.PaymentLookup(recipient_confirmed=True,
                                        conversation_history=self.modern_history(self.modern_entries()))
        self.assert_blocked(403, payments.handle_payment, api=self.api, claims=self.claims, payload=payload)
        for update in ({"outbound_person": "99"}, {"outbound_call": ""}, {"outbound_scope": False}):
            self.assert_blocked(403, payments.handle_payment, api=self.api, claims={**self.modern_claims(), **update}, payload=payload)
        legacy = payments.PaymentLookup(customer_email=self.person["email"], conversation_history=self.history())
        self.assert_blocked(409, payments.handle_payment, api=self.api, claims=self.modern_claims(), payload=legacy)
        self.api.load_person_by_id_for_user.assert_not_called()

    def test_outbound_modern_cannot_send_until_current_quote_offer_and_reply(self):
        quote = self.modern_lookup()["quote"]
        entries = self.modern_agreed_entries(quote)
        for prefix in (entries[:2], entries[:3], entries[:4]):
            self.assert_blocked(409, self.modern_send, entries=prefix, quote=quote)
        self.assert_blocked(409, self.modern_send, entries=entries, quote=quote, confirmed=False)
        self.assert_blocked(409, self.modern_send, entries=entries, quote=quote, recipient_confirmed=False)
        self.assert_blocked(409, self.modern_send, entries=entries, quote=quote, confirmed_amount_cents=1)
        self.assert_blocked(409, self.modern_send, entries=entries, quote=quote, quote_id="not-the-quote")
        wrong = {**quote, "quote_id": "different-quote"}
        self.assert_blocked(409, self.modern_send, entries=self.modern_agreed_entries(wrong), quote=quote)
        superseded = entries + [{"role": "tool", "tool_results": [{"tool_name": "get_payments", "result_value": json.dumps({"quote": None})}]}]
        self.assert_blocked(409, self.modern_send, entries=superseded, quote=quote)
        self.checkout.assert_not_called()
        self.mail.assert_not_called()

    def test_outbound_modern_no_redirect_or_payment_after_contact_mutation(self):
        quote = self.modern_lookup()["quote"]
        entries = self.modern_agreed_entries(quote)
        self.assert_blocked(403, self.modern_send, entries=entries, quote=quote, customer_email="other@example.com")
        for key, value in (("email", "other@example.com"), ("phone", "+12025550111")):
            with patch.dict(self.person, {key: value}):
                self.assert_blocked(403, self.modern_send, entries=entries, quote=quote)
        # Even a changed-then-restored destination is ineligible after the
        # recorded prior contact edit. A normal name correction is not.
        for params in ({"email": "other@example.com"}, {"phone": "+12025550111"}):
            mutation = {"role": "agent", "tool_requests": [{"tool_name": "outbound_update_person", "params_as_json": json.dumps(params)}]}
            self.assert_blocked(409, self.modern_send, entries=entries[:2] + [mutation] + entries[2:], quote=quote)
        self.mail.assert_not_called()
        correction = {"role": "agent", "tool_requests": [{"tool_name": "outbound_update_person", "params_as_json": json.dumps({"last_name": "Jones"})}]}
        self.assertEqual(self.modern_send(entries[:2] + [correction] + entries[2:], quote), {"status": "sent"})

    @staticmethod
    def _current_send_history_entry(quote, **overrides):
        return {"role": "agent", "tool_requests": [{"tool_name": "send_payment_link", "params_as_json": {
            "quote_id": quote["quote_id"], "confirmed_amount_cents": quote["amount_cents"],
            "recipient_confirmed": True, "confirmed": True, **overrides}}]}

    def test_outbound_modern_provider_includes_current_unresolved_send(self):
        quote = self.modern_lookup()["quote"]
        current = self._current_send_history_entry(quote)
        self.assertEqual(self.modern_send(self.modern_agreed_entries(quote) + [current], quote), {"status": "sent"})
        self.checkout.assert_called_once(); self.mail.assert_called_once()

    def test_outbound_modern_current_send_exemption_preserves_duplicate_and_consent(self):
        quote = self.modern_lookup()["quote"]
        entries = self.modern_agreed_entries(quote)
        current = self._current_send_history_entry(quote)
        bad_entries = [
            entries + [current, current],  # earlier unresolved attempt
            entries + [{**current, "tool_results": [{"tool_name": "send_payment_link", "result_value": "timeout"}]}],
            entries + [{"role": "agent", "tool_requests": current["tool_requests"] * 2}],
            entries + [self._current_send_history_entry(quote, confirmed_amount_cents=1)],
            entries + [self._current_send_history_entry(quote, recipient_confirmed=False)],
            entries[:-1] + [current],  # no separate customer consent
            entries + [{"role": "agent", "tool_requests": [{"tool_name": "send_payment_link", "params_as_json": {}}]}],
            entries + [current, {"role": "agent", "message": "I will send it again."}],
        ]
        for history in bad_entries:
            self.assert_blocked(409, self.modern_send, entries=history, quote=quote)
        self.checkout.assert_not_called(); self.mail.assert_not_called()

    def test_outbound_modern_no_same_call_retry_after_provider_attempt(self):
        quote = self.modern_lookup()["quote"]
        entries = self.modern_agreed_entries(quote)
        self.assertEqual(self.modern_send(entries, quote), {"status": "sent"})
        entries.append({"role": "agent", "tool_requests": [{"tool_name": "send_payment_link",
                        "params_as_json": json.dumps({"quote_id": quote["quote_id"]})}],
                        "tool_results": [{"tool_name": "send_payment_link", "result_value": "timeout"}]})
        self.assert_blocked(409, self.modern_send, entries=entries, quote=quote)
        self.checkout.assert_called_once()
        self.mail.assert_called_once()

    def test_outbound_modern_only_returns_history_for_explicit_inquiry(self):
        self.modern_send()
        self.api.stripe.checkout.Session.retrieve.reset_mock()
        result = self.modern_lookup()
        self.assertEqual(result["quote"]["amount_cents"], 4500)
        self.assertEqual(result["payments"], [])
        self.api.stripe.checkout.Session.retrieve.assert_not_called()
        result = self.modern_lookup(include_payment_history=True,
                                     entries=self.modern_entries() + [{"role": "user", "message": "Did the last payment go through?"}])
        self.assertEqual(len(result["payments"]), 1)
        self.api.stripe.checkout.Session.retrieve.assert_called_once()
