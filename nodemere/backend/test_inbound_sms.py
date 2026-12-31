"""Provider-isolated verification tests; no real SMS or email."""
import copy
import os
import unittest
from datetime import timedelta
from unittest.mock import Mock, patch

from backend import inbound_auth as auth, request_service
from backend.test_inbound_auth import InboundVerificationTests as Fixture


class InboundSMSVerificationTests(unittest.TestCase):
    def setUp(self):
        self.t = Fixture()
        self.t.setUp()
        self.addCleanup(self.t.doCleanups)
        self.flag = patch.dict(os.environ, {
            "NODEMERE_INBOUND_SMS_AUTH_ENABLED": "1",
            "TWILIO_VERIFY_SERVICE_SID": "VA" + "a" * 32,
        })
        self.flag.start()
        self.addCleanup(self.flag.stop)
        self.t.person["phone"] = "+12075551234"
        self.claims = self.t.claims = {
            "sub": "owner", "business_id": "21",
            **auth.inbound_claims(auth.inbound_payment_claims(self.t.person["phone"], "CA" + "a" * 32)),
        }
        self.api = self.t.api
        self.api.twilio_account_sid = "AC" + "a" * 32
        self.api.get_twilio_auth_tuple = lambda: ("fixture", "fixture")
        self.api.requests = Mock()
        self.service = "VA" + "a" * 32
        self.sid = "VE" + "a" * 32
        self.t.db.data["inbound_verify_services"] = [{"business_id":21,"state":"active","brand":self.t.business["name"],"service_sid":self.service}]
        self.response = {"sid": self.sid, "service_sid": self.service,
                         "account_sid": self.api.twilio_account_sid,
                         "to": self.t.person["phone"], "channel": "sms", "status": "pending"}
        self.api.requests.post.return_value = self.reply()
    def reply(self, **kw):
        return Mock(ok=True, json=Mock(return_value={**self.response, **kw}))
    def start(self, channel="sms", **kw):
        return auth.start(self.api, self.claims, {"confirmed": True, "channel": channel, **kw})
    def check(self, code=None, channel="sms", **kw):
        payload = {"channel": channel, **kw}
        if code is not None:
            payload["code"] = code
        return auth.check(self.api, self.claims, payload)
    def approve(self):
        self.assertEqual(self.start()["status"], "pending")
        self.api.requests.post.return_value = self.reply(status="approved")
        self.assertEqual(self.check("012345")["status"], "verified")
    def test_separate_business_service_provisioned_once_and_branded(self):
        self.t.db.data["inbound_verify_services"]=[]
        self.api.requests.post.side_effect=[
            Mock(ok=True,json=Mock(return_value={"sid":self.service,"account_sid":self.api.twilio_account_sid,"friendly_name":self.t.business["name"],"code_length":6})),
            self.reply(), 
        ]
        self.assertEqual(self.start()["status"],"pending")
        self.assertEqual(self.api.requests.post.call_count,2)
        create,send=self.api.requests.post.call_args_list
        self.assertTrue(create.args[0].endswith("/Services"))
        self.assertEqual(create.kwargs["data"]["FriendlyName"],self.t.business["name"])
        self.assertEqual(create.kwargs["data"]["CodeLength"],6)
        self.assertTrue(send.args[0].endswith(self.service+"/Verifications"))
        self.assertEqual(self.t.db.data["inbound_verify_services"][0]["service_sid"],self.service)
        self.assertEqual(self.start()["status"],"pending")
        self.assertEqual(self.api.requests.post.call_count,2)

    def test_sms_route_requires_authorization_and_actual_provider_approval(self):
        from backend import main
        from backend.security import issue_internal_context
        from fastapi.testclient import TestClient
        from contextlib import ExitStack
        headers={"x-nodemere-internal-secret":"fixture","x-nodemere-context":issue_internal_context("fixture",self.t.business,claims=self.claims)}
        with ExitStack() as stack:
            for k,v in {"internal_tool_secret":"fixture", "supabase_admin":self.t.db,
                        "load_business_by_id":self.api.load_business_by_id,
                        "get_twilio_auth_tuple":self.api.get_twilio_auth_tuple, "twilio_account_sid":self.api.twilio_account_sid,
                        "requests":self.api.requests, "verification_base_url": self.api.verification_base_url}.items():
                stack.enter_context(patch.object(main,k,v))
            stack.enter_context(patch("backend.authorization.account_active",return_value=True))
            stack.enter_context(patch.object(main.demo,"in_demo",return_value=False))
            client=TestClient(main.app)
            url="/api/tools/request-caller-verification"
            status="/api/tools/check-caller-verification"
            self.assertEqual(client.post(url,json={"confirmed":True,"channel":"sms"}).status_code,401)
            self.assertEqual(client.post(url,headers=headers,json={"confirmed":True,"channel":"sms"}).json()["status"],"pending")
            self.assertEqual(client.post(status,headers=headers,json={"channel":"sms","check":True}).json()["status"],"code_required")
            self.api.requests.post.return_value=self.reply(status="approved")
            self.assertEqual(client.post(status,headers=headers,json={"channel":"sms","check":True,"code":"012345"}).json()["status"],"verified")
            self.assertEqual(client.post("/api/tools/lookup-customer",headers=headers,json={}).json()["status"],"verified")

    def test_renamed_business_updates_only_its_existing_service(self):
        prior=self.t.db.data["inbound_verify_services"][0]
        self.t.business["name"]="Different Salon"
        self.api.requests.post.side_effect=[
            Mock(ok=True,json=Mock(return_value={"sid":self.service,"account_sid":self.api.twilio_account_sid,"friendly_name":self.t.business["name"],"code_length":6})),
            self.reply(),
        ]
        self.assertEqual(self.start()["status"],"pending")
        rename,send=self.api.requests.post.call_args_list
        self.assertTrue(rename.args[0].endswith("/Services/"+self.service))
        self.assertEqual(rename.kwargs["data"],{"FriendlyName":"Different Salon"})
        self.assertEqual(prior["brand"],"Different Salon")

    def test_unknown_provisioning_outcome_does_not_duplicate(self):
        self.t.db.data["inbound_verify_services"]=[]
        self.api.requests.post.side_effect=TimeoutError("fixture timeout")
        self.assertEqual(self.start()["status"],"unavailable")
        self.assertEqual(self.t.db.data["inbound_verify_services"][0]["state"],"provisioning")
        other={**self.claims,"inbound_payment_call":"CA"+"c"*32}
        self.assertEqual(auth.start(self.api,other,{"channel":"sms","confirmed":True})["status"],"unavailable")
        self.api.requests.post.assert_called_once()

    def test_strict_consent_and_on_file_number_once(self):
        for flag in (False, None, "true", 1):
            self.assertEqual(self.start(confirmed=flag)["status"], "consent_required")
        self.api.requests.post.assert_not_called()
        self.assertEqual(self.start(phone="+12075556789", person_id=13)["status"], "pending")
        call = self.api.requests.post.call_args
        self.assertEqual(call.kwargs["data"], {"To": self.t.person["phone"], "Channel": "sms"})
        self.assertTrue(call.args[0].endswith("/Verifications"))
        self.assertEqual(self.start()["status"], "pending")
        self.api.requests.post.assert_called_once()
        self.api.send_secure_link_email.assert_not_called()
    def test_pending_wrong_code_correct_code_no_bypass(self):
        self.assertEqual(self.start()["status"], "pending")
        self.assertEqual(self.t.gate("get-appointments", {"caller_authenticated":True})[0]["status"], "authentication_required")
        for value in (None, "12", 123456, "1234567"):
            self.assertEqual(self.check(value)["status"], "code_required")
        self.api.requests.post.assert_called_once()
        self.api.requests.post.return_value = self.reply(status="pending")
        self.assertEqual(self.check("999999")["status"], "incorrect_code")
        self.assertEqual(self.t.gate("get-appointments", {})[0]["status"], "authentication_required")
        self.api.requests.post.return_value = self.reply(status="approved")
        self.assertEqual(self.check("012345")["status"], "verified")
        self.assertEqual(self.api.requests.post.call_args.kwargs["data"], {"VerificationSid":self.sid, "Code":"012345"})
        self.assertIsNone(self.t.gate("get-appointments", {})[0])
        self.assertEqual(self.t.gate("get-appointments", {"person_id":13})[0]["status"], "unavailable")
        self.assertNotIn("012345",str(self.t.db.data["requests"]))
        self.assertNotIn("999999",str(self.t.db.data["requests"]))
        calls=self.api.requests.post.call_count
        self.assertEqual(self.check("012345")["status"],"verified")
        self.assertEqual(self.api.requests.post.call_count,calls)
    def test_sms_allows_ordinary_actions_but_email_step_up_required(self):
        self.approve()
        self.assertEqual(auth.check(self.api,self.claims)["channel"],"sms")
        self.assertIsNone(self.t.gate("update-person", {"person_id":12,"name":"Alex Example","confirmed":True})[0])
        self.assertIsNone(self.t.gate("inbound-send-payment-link", {"customer_email":self.t.person["email"]})[0])
        for details in ({"email":"new@example.com"},{"phone":"+12075554321"},
                        {"email":""},{"custom_fields_json":'{"email":"new@example.com"}'}):
            self.assertEqual(self.t.gate("update-person", {"person_id":12,"confirmed":True,**details})[0]["status"],"email_verification_required")
        self.assertEqual(self.start("email",confirmed=False)["status"],"consent_required")
        self.api.send_secure_link_email.assert_not_called()
        self.assertEqual(self.start("email")["status"],"pending")
        email_link=self.api.send_secure_link_email.call_args.kwargs["secure_link"]
        request_service.complete_request(self.t.db,email_link.split("#")[1],"auth")
        self.assertEqual(self.check(channel="email")["status"],"verified")
        self.assertEqual(auth.check(self.api,self.claims)["channel"],"email")
        self.assertIsNone(self.t.gate("update-person", {"person_id":12,"confirmed":True,"email":"new@example.com"})[0])
        self.t.person["email"]="new@example.com"
        self.assertIsNone(auth.verified(self.api,self.claims))
    def test_demo_fictional_number_and_disabled_sms_use_email_only(self):
        self.t.business.update(is_demo=True,demo_generation=3);self.claims["demo_generation"]=3
        self.assertEqual(self.start()["status"],"unavailable")
        self.api.requests.post.assert_not_called()
        self.t.business["is_demo"]=False
        self.claims.pop("demo_generation")
        self.t.person["phone"]="+12025550100"
        self.claims["inbound_payment_phone"]="12025550100"
        self.assertEqual(self.start()["status"],"unavailable")
        self.api.requests.post.assert_not_called()
        with patch.dict(os.environ,{"NODEMERE_INBOUND_SMS_AUTH_ENABLED":"0"}):
            self.assertEqual(self.start()["status"],"unavailable")
            self.assertEqual(self.start("email")["status"],"pending")
        self.api.requests.post.assert_not_called()
        self.api.send_secure_link_email.assert_called_once()
    def test_no_email_regular_sms_is_possible_but_contact_change_requires_email(self):
        self.t.person["email"] = None
        self.approve()
        self.assertIsNone(self.t.gate("get-appointments", {})[0])
        self.assertEqual(self.t.gate("update-person",{"email":"new@example.com","confirmed":True})[0]["status"],"email_verification_required")
        self.assertEqual(self.start("email")["status"],"unavailable")
    def test_provider_failure_email_fallback_separate_consent(self):
        self.api.requests.post.return_value=Mock(ok=False)
        self.assertEqual(self.start()["status"],"unavailable")
        self.assertEqual(self.start()["status"],"unavailable")
        self.api.requests.post.assert_called_once()
        self.api.send_secure_link_email.assert_not_called()
        self.assertEqual(self.start("email",confirmed=False)["status"],"consent_required")
        self.assertEqual(self.start("email")["status"],"pending")
        self.api.send_secure_link_email.assert_called_once()
    def test_rejects_wrong_provider_sid_account_destination_and_expiry(self):
        for key,val in (("service_sid","VA"+"b"*32),("account_sid","AC"+"b"*32),("to","+12075556789"),("sid","wrong")):
            self.t.db.data["requests"].clear()
            self.api.requests.post.return_value=self.reply(**{key:val})
            self.assertEqual(self.start()["status"],"unavailable")
            self.assertIsNone(auth.verified(self.api,self.claims))
        self.t.db.data["requests"].clear()
        self.api.requests.post.return_value=self.reply()
        self.assertEqual(self.start()["status"],"pending")
        self.api.requests.post.return_value=self.reply(status="approved",sid="VE"+"b"*32)
        self.assertEqual(self.check("123456")["status"],"unavailable")
        self.assertIsNone(auth.verified(self.api,self.claims))
        self.t.db.data["requests"].clear()
        self.api.requests.post.return_value=self.reply()
        self.assertEqual(self.start()["status"],"pending")
        self.t.db.data["requests"][0]["expires_at"]=(request_service.now_utc()-timedelta(seconds=1)).isoformat()
        before=self.api.requests.post.call_count
        self.api.requests.post.return_value=self.reply(status="approved")
        self.assertEqual(self.check("123456")["status"],"unavailable")
        self.assertEqual(self.api.requests.post.call_count,before)
    def test_different_call_cannot_reuse_code(self):
        self.approve()
        other={**self.claims,"inbound_payment_call":"CA"+"b"*32}
        self.assertIsNone(auth.verified(self.api,other))
        before=self.api.requests.post.call_count
        self.assertEqual(auth.check(self.api,other,{"channel":"sms","code":"012345"})["status"],"not_requested")
        self.assertEqual(self.api.requests.post.call_count,before)
    def test_sms_token_cannot_be_completed_by_public_email_page(self):
        from backend import main
        from fastapi.testclient import TestClient
        captured=[]
        create=auth.create_request
        def capture(*a,**kw):
            r=create(*a,**kw);captured.append(r["verification_url"].rsplit("/",1)[-1]);return r
        with patch.object(auth,"create_request",side_effect=capture):
            self.assertEqual(self.start()["status"],"pending")
        with patch.object(main,"supabase_admin",self.t.db):
            client=TestClient(main.app)
            self.assertEqual(client.post("/api/verification/complete",json={"token":captured[0]}).json()["status"],"unavailable")
            self.assertEqual(client.post("/api/verification/"+captured[0]+"/complete").json()["status"],"unavailable")
        self.assertIsNone(auth.verified(self.api,self.claims))


if __name__ == "__main__":
    unittest.main()
