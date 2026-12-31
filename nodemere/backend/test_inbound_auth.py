import copy
import json
import os
import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend import inbound_auth as auth
from backend import request_service

class Query:
    def __init__(self, db, name):
        self.db, self.name = db, name
        self.filters, self.values, self.op, self.slice, self.max = [], None, "select", (0, None), None
    def select(self, *a, **kw): return self
    def order(self, *a, **kw): return self
    def eq(self, key, value):
        self.filters.append(lambda r: str(r.get(key)) == str(value)); return self
    def gte(self, key, value):
        self.filters.append(lambda r: str(r.get(key)) >= str(value)); return self
    def gt(self, key, value):
        self.filters.append(lambda r: str(r.get(key)) > str(value)); return self
    def limit(self, n): self.max=n; return self
    def range(self, a, b): self.slice=(a,b+1); return self
    def insert(self, row): self.op="insert";self.values=copy.deepcopy(row);return self
    def update(self, vals): self.op="update";self.values=copy.deepcopy(vals);return self
    def execute(self):
        rows=self.db.data.setdefault(self.name, [])
        if self.op=="insert":
            if any(str(r.get("id"))==str(self.values.get("id")) for r in rows): raise RuntimeError("duplicate")
            rows.append(self.values); return SimpleNamespace(data=[copy.deepcopy(self.values)])
        selected=[r for r in rows if all(f(r) for f in self.filters)][slice(*self.slice)]
        if self.max is not None: selected=selected[:self.max]
        if self.op=="update":
            for r in selected:r.update(self.values)
        return SimpleNamespace(data=copy.deepcopy(selected))
class Database:
    def __init__(self, rows): self.data=rows
    def table(self,name): return Query(self,name)

class InboundVerificationTests(unittest.TestCase):
    def setUp(self):
        self.flag=patch.dict(os.environ,{"NODEMERE_INBOUND_EMAIL_AUTH_ENABLED":"1"})
        self.flag.start(); self.addCleanup(self.flag.stop)
        self.business={"id":21,"user_id":"owner","name":"Fictional salon","is_demo":False}
        self.person={"id":12,"business_id":21,"user_id":"owner","first_name":"Alex","last_name":"Example","phone":"+12025550100","email":"alex@example.com","notes":"private"}
        self.other={**self.person,"id":13,"first_name":"Different","phone":"+12025550199","email":"other@example.com"}
        self.db=Database({"people":[self.person,self.other],"requests":[],"appointments":[{"id":"a","business_id":21,"person_id":12},{"id":"b","business_id":21,"person_id":13}]})
        self.api=SimpleNamespace(supabase_admin=self.db,load_business_by_id=lambda b:self.business,
            demo=SimpleNamespace(in_demo=lambda:False),verification_base_url="https://nodemere.example",
            _system_resend_configuration=lambda:None,send_secure_link_email=Mock(return_value={"success":True}),
            first_present=lambda p,*keys:next((p.get(k) for k in keys if p.get(k) not in (None,"")),None))
        self.claims={"sub":"owner","business_id":"21",**auth.inbound_claims(auth.inbound_payment_claims(self.person["phone"],"CA"+"a"*32))}
    def consent(self, channel="email", claims=None, reply="Yes, please."):
        claims = claims or self.claims
        offer = auth.start(self.api, claims, {"phase":"prepare","confirmed":False,"channel":channel})
        history = {"x-elevenlabs-history": True, "entries": [
            {"role":"user","message":"I need help with my account."},
            {"role":"tool","tool_results":[{"tool_name":"request_caller_verification","result_value":json.dumps(offer)}]},
            {"role":"agent","message":"May I send verification using that method?"},
            {"role":"user","message":reply}]}
        return {"phase":"send","channel":channel,"confirmed":True,"provider_turn_history":json.dumps(history)}
    def start(self, **kw):
        return auth.start(self.api,self.claims,{**self.consent(),**kw})
    def verify(self):
        self.assertEqual(self.start()["status"],"pending")
        link=self.api.send_secure_link_email.call_args.kwargs["secure_link"]
        token=link.split("#")[1]
        self.assertEqual(request_service.complete_request(self.db,token,"auth")["status"],"completed")
        self.assertEqual(auth.check(self.api,self.claims)["status"],"verified")
        return token
    def gate(self,tool,payload=None,claims=None):
        return auth.gate(self.api,claims or self.claims,tool,payload or {})
    def test_transfer_uses_explicit_structured_confirmation_and_signed_call(self):
        # Consent interpretation belongs to the model. Backend validates the
        # strict boolean and substitutes the actual signed call SID.
        for phrase in ("Yeah, if you can connect me with someone.",
                       "I'd rather not use the old email, please connect me.",
                       "Yep, that'd be awesome.", "Absolutely, thanks."):
            with self.subTest(phrase=phrase):
                block, result = self.gate("transfer-call", {
                    "confirmed": True, "twilio_call_sid": "forged-sid",
                    "conversation_history": json.dumps({"entries":[{"role":"user","message":phrase}]})})
                self.assertIsNone(block)
                self.assertEqual(result["twilio_call_sid"], self.claims["inbound_payment_call"])
        for flag in (False, None, "true", 1, 0):
            self.assertEqual(self.gate("transfer-call", {"confirmed":flag})[0]["status"], "consent_required")
        self.assertEqual(self.gate("transfer-call", {})[0]["status"], "consent_required")
        self.assertEqual(self.gate("transfer-call", {"confirmed":True}, {**self.claims,"inbound_payment_call":None})[0]["status"], "unavailable")

    def test_verification_accepts_structured_consent_independent_of_speech(self):
        for flag in (False, None, "true", 1, 0):
            self.assertEqual(self.start(confirmed=flag)["status"], "consent_required")
        self.assertEqual(auth.start(self.api,self.claims,{})["status"], "consent_required")
        self.api.send_secure_link_email.assert_not_called()
        # Benign extra context must not invalidate an affirmative decision.
        history=json.dumps({"entries":[{"role":"agent","message":"Can I send a verification link to your email on file?"},
                                      {"role":"user","message":"Yep, go for it. Just the existing payment link, no new charge."}]})
        self.assertEqual(self.start(confirmed=True,conversation_history=history)["status"], "pending")
        self.api.send_secure_link_email.assert_called_once()

    def test_preverification_no_private_data(self):
        result,_=self.gate("lookup-customer",{"phone":self.person["phone"]})
        self.assertEqual(result["person"],{"id":12})
        self.assertNotIn("Alex",str(result))
        for tool in auth.PROTECTED:
            result,_=self.gate(tool,{"person_id":13})
            self.assertEqual(result["status"],"authentication_required")
        result,_=self.gate("lookup-customer",{"name":"Different Example"})
        self.assertEqual(result["status"],"authentication_required")
        self.assertNotIn("Different",str(result))
    def test_email_only_on_file_once_and_not_returned(self):
        self.assertEqual(self.start(confirmed=False)["status"],"consent_required")
        response=self.start(email="attacker@example.com",person_id=13)
        self.assertEqual(response["status"],"pending")
        self.assertEqual(self.api.send_secure_link_email.call_args.kwargs["recipient_email"],self.person["email"])
        self.assertNotIn("example.com",str(response))
        self.assertNotIn("verification_url",response)
        self.assertEqual(self.start()["status"],"pending")
        self.api.send_secure_link_email.assert_called_once()
        self.assertEqual(len(self.db.data["requests"]),1)
    def test_custom_update_requires_nonempty_configured_fields_and_confirmation(self):
        self.verify()
        self.db.data["people_schema"]=[{"business_id":21,"is_active":True,"field_key":"custom_hair_density","label":"Hair Density"},{"business_id":21,"is_active":True,"field_key":"custom_goal","label":"Hair Goals"}]
        self.assertEqual(self.gate("update-person",{"person_id":12})[0]["status"],"no_changes")
        self.assertEqual(self.gate("update-person",{"person_id":12,"custom_fields_json":"{}"})[0]["status"],"no_changes")
        body={"person_id":12,"custom_fields_json":json.dumps({"custom_hair_density":"High","custom_goal":"Reduce frizz"})}
        self.assertIsNone(self.gate("update-person",{**body,"confirmed":True})[0])
        for flag in (False,None,"true",1):
            self.assertEqual(self.gate("update-person",{**body,"confirmed":flag})[0]["status"],"confirmation_required")
        self.assertEqual(self.gate("update-person",body)[0]["status"],"confirmation_required")
        self.assertEqual(self.gate("update-person",{"person_id":12,"custom_fields_json":json.dumps({"custom_hair_density":"High","confirmed":True})})[0]["status"],"confirmation_required")
        self.assertEqual(self.gate("update-person",{"person_id":12,"confirmed":True,"custom_fields_json":json.dumps({"custom_unknown":"High"})})[0]["status"],"invalid_fields")
        self.assertEqual(self.gate("update-person",{**body,"confirmed":True,"person_id":13})[0]["status"],"unavailable")

    def test_verified_scope_and_own_lookup(self):
        self.verify()
        result,_=self.gate("lookup-customer",{"phone":self.person["phone"]})
        self.assertEqual(result["status"],"verified")
        self.assertNotIn("notes",result["person"])
        self.assertEqual(result["person"]["first_name"],"Alex")
        result,payload=self.gate("get-appointments",{})
        self.assertIsNone(result);self.assertEqual(payload["person_id"],12)
        for tool,payload in [("get-appointments",{"person_id":13}),("update-person",{"record_id":13}),
                             ("update-appointment",{"appointment_id":"b"}),("lookup-customer",{"email":self.other["email"]})]:
            self.assertEqual(self.gate(tool,payload)[0]["status"],"unavailable")
        self.assertEqual(self.gate("update-person",{"person_id":12,"email":"new@example.com"})[0]["status"],"confirmation_required")
        self.assertIsNone(self.gate("update-person",{"person_id":12,"email":"new@example.com","confirmed":True})[0])
        self.assertEqual(self.gate("update-person",{"person_id":12,"email":"different@example.com","confirmed":False})[0]["status"],"confirmation_required")
        self.assertEqual(self.gate("update-appointment",{"appointment_id":"a","status":"cancelled"})[0]["status"],"confirmation_required")
        self.assertIsNone(self.gate("update-appointment",{"appointment_id":"a","status":"cancelled","confirmed":True})[0])

    def test_contact_and_appointment_writes_use_strict_confirmation_not_slang(self):
        self.verify()
        variants = [
            ("update-person", {"person_id":12,"phone":"+12025550111","email":"new@example.com"}),
            ("update-person", {"person_id":12,"name":"Alex Example"}),
            ("update-appointment", {"appointment_id":"a","status":"cancelled"}),
            ("update-appointment", {"appointment_id":"a","date":"2027-01-09","time":"09:00"}),
        ]
        for tool,body in variants:
            for text in ("Yeah, that's right. No other changes.", "Yup, go for it.", "Sounds good to me!"):
                history=json.dumps({"entries":[{"role":"user","message":text}]})
                self.assertIsNone(self.gate(tool,{**body,"confirmed":True,"conversation_history":history})[0])
            for flag in (False,None,"true",1):
                self.assertEqual(self.gate(tool,{**body,"confirmed":flag})[0]["status"],"confirmation_required")
            self.assertEqual(self.gate(tool,body)[0]["status"],"confirmation_required")
        self.assertEqual(self.gate("update-person",{"person_id":13,"email":"new@example.com","confirmed":True})[0]["status"],"unavailable")
        self.assertEqual(self.gate("update-appointment",{"appointment_id":"b","status":"cancelled","confirmed":True})[0]["status"],"unavailable")
        self.assertEqual(self.gate("update-appointment",{"appointment_id":"a","notes":"cancel this appointment","confirmed":True})[0]["status"],"cancellation_status_required")

    def test_different_call_expiry_contact_change_and_false_claim(self):
        self.verify()
        other_call={**self.claims,"inbound_payment_call":"CA"+"b"*32}
        self.assertNotEqual(auth.check(self.api,other_call)["status"],"verified")
        self.assertEqual(self.gate("get-appointments",{"caller_authenticated":True},other_call)[0]["status"],"authentication_required")
        self.person["email"]="changed@example.com"
        self.assertNotEqual(auth.check(self.api,self.claims)["status"],"verified")
        self.person["email"]="alex@example.com"
        self.db.data["requests"][0]["expires_at"]=(request_service.now_utc()-timedelta(seconds=1)).isoformat()
        self.assertNotEqual(auth.check(self.api,self.claims)["status"],"verified")
    def test_failed_delivery_demo_no_email_and_ambiguous_phone(self):
        self.api.send_secure_link_email.side_effect=RuntimeError("fake failure")
        self.assertEqual(self.start()["status"],"unavailable")
        self.assertEqual(self.db.data["requests"][0]["status"],"cancelled")
        self.assertEqual(self.start()["status"],"unavailable")
        self.api.send_secure_link_email.assert_called_once()
        self.db.data["requests"].clear()
        self.api.send_secure_link_email.reset_mock()
        self.business["is_demo"]=True
        self.assertEqual(self.start()["status"],"unavailable")
        self.api.send_secure_link_email.assert_not_called()
        self.business["is_demo"]=False
        self.other["phone"]=self.person["phone"]
        self.assertEqual(self.start()["status"],"unavailable")
        self.api.send_secure_link_email.assert_not_called()
    def test_new_bookings_and_public_questions(self):
        self.assertIsNone(self.gate("check-availability",{"date":"2027-01-02"})[0])
        self.assertIsNone(self.gate("create-appointment",{"person_id":12})[0])
        self.assertEqual(self.gate("create-appointment",{"person_id":13})[0]["status"],"unavailable")
        self.assertEqual(self.gate("create-person",{"phone":self.person["phone"]})[0]["status"],"unavailable")
        unknown={**self.claims,"inbound_payment_phone":"12025550150"}
        self.assertIsNone(self.gate("create-person",{"intake_values":{"phone":"+12025550150"}},unknown)[0])
        self.assertEqual(self.gate("create-person",{"phone":"+12025550151"},unknown)[0]["status"],"unavailable")
    def test_outbound_intercom_and_flag_off_unchanged(self):
        with patch.dict(os.environ,{"NODEMERE_INBOUND_EMAIL_AUTH_ENABLED":"0"}):
            self.assertEqual(self.gate("get-appointments",{"person_id":13}),(None,{"person_id":13}))
        self.assertEqual(self.gate("get-appointments",{"person_id":13},{"sub":"owner","business_id":"21"}),(None,{"person_id":13}))
    def test_candidate_twilio_must_be_verified(self):
        candidate={**self.claims,"inbound_payment_verify_twilio":True}
        with patch.object(auth,"_verify_compatible_call",return_value=False):
            self.assertEqual(auth.start(self.api,candidate,self.consent())["status"],"unavailable")
        self.api.send_secure_link_email.assert_not_called()
    def test_http_verification_workflow_and_protected_route(self):
        from contextlib import ExitStack
        from fastapi.testclient import TestClient
        from backend import main
        from backend.security import issue_internal_context
        token = issue_internal_context("fixture", self.business, claims=self.claims)
        headers={"x-nodemere-internal-secret":"fixture","x-nodemere-context":token}
        with ExitStack() as stack:
            for key,val in {
                "internal_tool_secret":"fixture","load_business_by_id":self.api.load_business_by_id,
                "supabase_admin":self.db,"verification_base_url":self.api.verification_base_url,
                "send_secure_link_email":self.api.send_secure_link_email,
                "_system_resend_configuration":self.api._system_resend_configuration
            }.items():
                stack.enter_context(patch.object(main,key,val))
            stack.enter_context(patch("backend.authorization.account_active",return_value=True))
            stack.enter_context(patch.object(main.demo,"in_demo",return_value=False))
            client=TestClient(main.app)
            url="/api/tools/request-caller-verification"
            self.assertEqual(client.post(url,json={"confirmed":True}).status_code,401)
            deny=client.post("/api/tools/get-appointments",headers=headers,json={"person_id":13})
            self.assertEqual(deny.json()["status"],"authentication_required")
            result=client.post(url,headers=headers,json=self.consent())
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.json()["status"],"pending")
            link=self.api.send_secure_link_email.call_args.kwargs["secure_link"]
            raw=link.split("#")[1]
            self.assertEqual(client.post("/api/verification/status",json={"token":raw}).json()["status"],"pending")
            # Merely loading the public page is not authentication.
            self.assertEqual(client.post("/api/tools/check-caller-verification",headers=headers,json={}).json()["status"],"pending")
            self.assertEqual(client.post("/api/verification/complete",json={"token":raw}).json()["status"],"verified")
            self.assertEqual(client.post("/api/tools/check-caller-verification",headers=headers,json={}).json()["status"],"verified")
            deny=client.post("/api/tools/get-appointments",headers=headers,json={"person_id":13})
            self.assertEqual(deny.json()["status"],"unavailable")
            own=client.post("/api/tools/lookup-customer",headers=headers,json={"phone":self.person["phone"]})
            self.assertEqual(own.json()["person"]["id"],12)
            self.assertEqual(client.post("/api/tools/get-payments",headers=headers,json={}).status_code,403)

    def test_demo_uses_only_configured_demo_inbox(self):
        self.business.update(is_demo=True,demo_generation=3)
        self.claims["demo_generation"]=3
        self.api.demo.contact_destination=Mock(return_value="demo@example.com")
        self.assertEqual(self.start()["status"],"pending")
        self.api.send_secure_link_email.assert_called_once()
        self.assertEqual(self.api.send_secure_link_email.call_args.kwargs["recipient_email"],"demo@example.com")
        link=self.api.send_secure_link_email.call_args.kwargs["secure_link"]
        request_service.complete_request(self.db,link.split("#")[1],"auth")
        self.assertEqual(auth.check(self.api,self.claims)["status"],"verified")
        self.api.demo.contact_destination.return_value="changed@example.com"
        self.assertNotEqual(auth.check(self.api,self.claims)["status"],"verified")

    def test_document_scope(self):
        self.verify()
        self.db.data["requests"].append({"id":"doc1","request_type":"document_upload","person_id":13,"business_id":21})
        self.assertEqual(self.gate("get-docs",{"request_id":"doc1"})[0]["status"],"unavailable")
        self.db.data["requests"][-1]["person_id"]=12
        self.assertIsNone(self.gate("get-docs",{"request_id":"doc1"})[0])

if __name__ == "__main__":
    unittest.main()
