import json
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from starlette.routing import Match
from fastapi.testclient import TestClient

from backend import main
from backend import inbound_payments as payment
from backend.security import issue_internal_context, verify_internal_context


class InboundPaymentTests(unittest.TestCase):
    def setUp(self):
        self.api = MagicMock()
        self.api.demo.in_demo.return_value = False
        self.api.is_payment_test_mode.return_value = False
        self.person = dict(id=12, user_id="owner", business_id=21, phone="+12025550100",
                           email="alex@example.com", stripe_customer_id="cus_fixture")
        self.api.lookup_person_record.return_value = self.person
        self.api.load_person_by_id_for_user.return_value = self.person
        self.api.load_business_by_id.return_value = dict(user_id="owner", name="Salon")
        self.api._get_connected_stripe_request_options.return_value = {"api_key":"rk_live_fixture","stripe_account":"acct_fixture"}
        self.api.supabase.table.return_value.select.return_value.eq.return_value = self.api.supabase.table.return_value.select.return_value
        self.api.supabase.table.return_value.select.return_value.limit.return_value.execute.return_value.data = []
        self.api.stripe.Customer.retrieve.return_value = dict(id="cus_fixture", livemode=True, email="alex@example.com",
                metadata={"person_id":"12","user_id":"owner"})
        self.session = dict(id="cs_fixture", customer="cus_fixture", mode="payment", status="open",
                payment_status="unpaid", livemode=True, amount_total=2000, currency="usd",
                metadata={"person_id":"12","user_id":"owner"}, url="https://checkout.stripe.com/c/pay/fixture")
        self.api.stripe.checkout.Session.list.return_value = {"has_more":False,"data":[self.session]}
        self.api.stripe.Invoice.list.return_value = {"has_more":False,"data":[]}
        self.claims = dict(sub="owner", business_id="21", **payment.inbound_payment_claims("+12025550100","CA"+"a"*32))
        self.history = [{"role":"user","message":"My email is alex@example.com"},
                        {"role":"agent","message":"Would you like me to send a secure payment link to the email already on file?"},
                        {"role":"user","message":"Yes, please."}]
        self.mail = patch.object(payment, "send_secure_link_email", return_value={"message_id":"fixture"}).start()
        self.addCleanup(patch.stopall)

    def send(self, **kwargs):
        payload = payment.InboundPaymentLink(customer_email=kwargs.get("email","alex@example.com"),
                            confirmed=kwargs.get("confirmed",True),
                            conversation_history=json.dumps({"entries":kwargs.get("history",self.history)}))
        return payment.handle_inbound_payment(self.api,kwargs.get("claims",self.claims),payload)

    def test_real_route_requires_internal_auth_and_signed_inbound_claims(self):
        scope = {"type":"http","method":"POST","path":"/api/tools/inbound-send-payment-link","root_path":""}
        route = next(r for r in main.app.routes if r.matches(scope)[0] == Match.FULL)
        self.assertIn(main.require_internal_tool_authorization,[d.call for d in route.dependant.dependencies])
        token=issue_internal_context("test",{"id":21,"user_id":"owner"},claims=self.claims)
        self.assertEqual(verify_internal_context("test",token)["inbound_payment_phone"],"12025550100")
        self.assertEqual(self.send(claims={"sub":"owner","business_id":"21"}),payment.NEUTRAL)
        self.api.lookup_person_record.assert_not_called()
        self.mail.assert_not_called()

    def test_http_reachability_and_authentication(self):
        business = {"id":21,"user_id":"owner","is_demo":False}
        body = {"customer_email":"alex@example.com","confirmed":True,
                "conversation_history":json.dumps({"entries":self.history})}
        token = issue_internal_context("fixture",business,claims=self.claims)
        with patch.object(main,"internal_tool_secret","fixture"), \
             patch.object(main,"load_business_by_id",return_value=business), \
             patch("backend.authorization.account_active",return_value=True), \
             patch.object(main,"handle_inbound_payment",side_effect=lambda api, claims, payload:
                      payment.handle_inbound_payment(self.api,claims,payload)):
            client=TestClient(main.app)
            url="/api/tools/inbound-send-payment-link"
            denied=client.post(url,json=body)
            self.assertEqual(denied.status_code,401)
            self.mail.assert_not_called()
            allowed=client.post(url,json=body,headers={"x-nodemere-internal-secret":"fixture","x-nodemere-context":token})
            self.assertEqual(allowed.status_code,200)
            self.assertEqual(allowed.json(),payment.NEUTRAL)
            self.mail.assert_called_once()

    def test_verified_existing_link_only(self):
        self.assertEqual(self.send(),payment.NEUTRAL)
        self.mail.assert_called_once()
        self.assertEqual(self.mail.call_args.kwargs["recipient_email"],"alex@example.com")
        self.assertEqual(self.mail.call_args.kwargs["secure_link"],self.session["url"])
        key=self.mail.call_args.kwargs["idempotency_key"]
        self.send()
        self.assertEqual(self.mail.call_args.kwargs["idempotency_key"],key)
        self.api.stripe.checkout.Session.create.assert_not_called()
        self.api.stripe.Invoice.create.assert_not_called()

    def test_wrong_email_phone_tenant_and_demo_neutral(self):
        self.assertEqual(self.send(email="other@example.com"),payment.NEUTRAL)
        for field,value in (("phone","+12025550199"),("business_id",99),("user_id","other")):
            with self.subTest(field=field),patch.dict(self.person,{field:value}):
                self.assertEqual(self.send(),payment.NEUTRAL)
        self.api.demo.in_demo.return_value=True
        self.assertEqual(self.send(),payment.NEUTRAL)
        self.mail.assert_not_called()

    def test_unconfirmed_or_prior_contact_change_neutral(self):
        self.assertEqual(self.send(confirmed=False),payment.NEUTRAL)
        for name in ("update_person","update_customer","inbound_update_person","inbound-update-person","create_person","send_payment_link","inbound_send_payment_link"):
            for key in ("tool_requests","tool_results","tool_calls"):
                history=self.history[:1]+[{"role":"agent",key:[{"tool_name":name}]}]+self.history[1:]
                self.assertEqual(self.send(history=history),payment.NEUTRAL)
        self.mail.assert_not_called()

    def test_natural_payment_consent_is_not_reinterpreted(self):
        for text in (
            "Yeah, go ahead and send it. I'll take care of it right after we hang up.",
            "Yes, please send that existing payment link to my email. That's what I need so I can pay before I leave.",
            "Yes, please send the existing payment link to that email. Just the link, no charge.",
            "Yeah, please. I just want the existing one from the salon, not a new payment.",
            "Sure, yup, absolutely."
        ):
            with self.subTest(reply=text):
                before=self.mail.call_count
                self.send(history=self.history[:-1]+[{"role":"user","message":text}],confirmed=True)
                self.assertEqual(self.mail.call_count,before+1)
        # The structured false verdict must block regardless of text.
        before=self.mail.call_count
        for text in ("No, please don't send it.", "Maybe, later.", "Actually, wait.", "Yes, please."):
            self.send(history=self.history[:-1]+[{"role":"user","message":text}],confirmed=False)
        self.assertEqual(self.mail.call_count,before)

    def test_structural_history_required_and_no_recipient_override(self):
        for raw in ("", "[]", '{"entries":null}', '{"entries":["invalid"]}',
                    '{"entries":[{"tool_requests":"invalid"}]}'):
            with self.subTest(raw=raw):
                payload=payment.InboundPaymentLink(customer_email="alex@example.com",confirmed=True,conversation_history=raw)
                self.assertEqual(payment.handle_inbound_payment(self.api,self.claims,payload),payment.NEUTRAL)
        self.assertEqual(self.send(email="different@example.com",confirmed=True),payment.NEUTRAL)
        self.mail.assert_not_called()

    def test_wrong_payment_state_customer_metadata_url_or_multiple_neutral(self):
        for field,value in (("payment_status","paid"),("status","expired"),("livemode",False),
                            ("metadata",{"person_id":"13","user_id":"owner"}),("url","https://example.com/"),
                            ("customer","cus_other"),("payment_intent","pi_processing")):
            with self.subTest(field=field),patch.dict(self.session,{field:value}):
                self.assertEqual(self.send(),payment.NEUTRAL)
        self.api.stripe.checkout.Session.list.return_value["data"].append({**self.session,"id":"cs_second"})
        self.assertEqual(self.send(),payment.NEUTRAL)
        self.mail.assert_not_called()

    def test_existing_open_invoice(self):
        self.api.stripe.checkout.Session.list.return_value["data"]=[]
        self.api.stripe.Invoice.list.return_value["data"]=[dict(id="in_fixture",customer="cus_fixture",livemode=True,
            status="open",collection_method="send_invoice",amount_remaining=2000,customer_email="alex@example.com",
            metadata={"person_id":"12"},hosted_invoice_url="https://invoice.stripe.com/i/fixture")]
        self.assertEqual(self.send(),payment.NEUTRAL)
        self.mail.assert_called_once()
        self.api.stripe.Invoice.send_invoice.assert_not_called()

    def test_compatibility_webhook_requires_actual_active_twilio_call(self):
        self.api.elevenlabs_agent_id_inbound="agent_inbound"
        self.api.first_present.return_value="agent_inbound"
        self.api.get_business_forwarding_target_number.return_value="+12075550100"
        call_sid="CA"+"b"*32
        candidate=payment.compatible_inbound_claims(self.api,{"agent_id":"agent_inbound"},
             {"call_id":call_sid,"from_number":"+12025550100","to_number":"+12075550100"},
             {"id":21,"user_id":"owner"},False)
        self.assertTrue(candidate.get("inbound_payment_verify_twilio"))
        self.api.twilio_account_sid="ACfixture"
        response=self.api.requests.get.return_value
        response.json.return_value={"sid":call_sid,"account_sid":"ACfixture","direction":"inbound","status":"in-progress",
             "from":"+12025550100","to":"+12075550199"}
        claims={**self.claims,**candidate}
        self.assertEqual(self.send(claims=claims),payment.NEUTRAL)
        self.api.lookup_person_record.assert_not_called()
        self.mail.assert_not_called()
        response.json.return_value["to"]="+12075550100"
        self.assertEqual(self.send(claims=claims),payment.NEUTRAL)
        self.mail.assert_called_once()

    def test_sandbox_does_not_send_email(self):
        self.api._get_connected_stripe_request_options.return_value["api_key"]="sk_test_fixture"
        self.assertEqual(self.send(),payment.NEUTRAL)
        self.mail.assert_not_called()


if __name__ == "__main__":
    unittest.main()
