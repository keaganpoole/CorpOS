"""Provider-isolated verification tests; no real SMS or email."""
import copy
import json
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
        return auth.start(self.api, self.claims, {**self.t.consent(channel), **kw})
    def check(self, code=None, channel="sms", **kw):
        payload = {"channel": channel, **kw}
        if code is not None:
            payload["code"] = code
        return auth.check(self.api, self.claims, payload)
    def approve(self):
        self.assertEqual(self.start()["status"], "pending")
        self.api.requests.post.return_value = self.reply(status="approved")
        self.assertEqual(self.check("012345")["status"], "verified")
    def set_policy(self, bookings=False, registrations=False):
        self.t.db.data["account_settings"] = [{"business_id":21,"user_id":"owner", "preferences":{"calls":{
            "verify_new_bookings":bookings,"verify_new_registrations":registrations}}}]

    def gate(self, tool, body=None, claims=None):
        return auth.gate(self.api, claims or self.claims, tool, body or {})[0]

    def test_name_corrections_use_exact_fields_in_actual_update_handler(self):
        import asyncio
        from contextlib import ExitStack
        from types import SimpleNamespace
        from backend import main
        before=copy.deepcopy(self.t.person)
        req=SimpleNamespace(state=SimpleNamespace(internal_claims=self.claims))
        body={"person_id":12,"name":"Bennett","confirmed":True}
        async def parsed(_): return body
        with ExitStack() as st:
            for key,val in {"supabase":self.t.db,"supabase_admin":self.t.db,"load_business_by_id":self.api.load_business_by_id,
                        "resolve_business_context":lambda *_:{"business":self.t.business,"user_id":"owner","receptionist":None},
                        "parse_request_payload":parsed,"gate_intercom_write":lambda *_:None,
                        "load_people_schema_rows":lambda *_:[], "schedule_backend_scenario_execution":Mock(),"record_intercom_write_action":Mock(),
                        "get_twilio_auth_tuple":self.api.get_twilio_auth_tuple,"twilio_account_sid":self.api.twilio_account_sid,"requests":self.api.requests}.items():
                st.enter_context(patch.object(main,key,val))
            def update(): return asyncio.run(main.legacy_server_tool("update_person",req))
            self.assertEqual(update()["status"],"authentication_required")
            self.approve()
            self.assertEqual(update()["status"],"explicit_name_fields_required")
            self.assertEqual(self.t.db.data["people"][0],before)
            # Explicit last name is the exact historical correction; first name
            # must stay unchanged. Verify compound names and first-name changes.
            body={"person_id":12,"last_name":"Bennett","confirmed":True}
            result=update();self.assertTrue(result["updated"]);self.assertEqual(result["person"]["first_name"],before["first_name"]);self.assertEqual(result["person"]["last_name"],"Bennett")
            body={"person_id":12,"last_name":"de la Cruz","confirmed":True}
            result=update();self.assertEqual(result["person"]["first_name"],before["first_name"]);self.assertEqual(result["person"]["last_name"],"de la Cruz")
            body={"person_id":12,"first_name":"Alexandra","confirmed":True}
            result=update();self.assertEqual(result["person"]["first_name"],"Alexandra");self.assertEqual(result["person"]["last_name"],"de la Cruz")
            body={"person_id":12,"first_name":"Avery Lee","last_name":"Smith-Jones","confirmed":True}
            result=update();self.assertEqual(result["person"]["first_name"],"Avery Lee");self.assertEqual(result["person"]["last_name"],"Smith-Jones")
            saved=copy.deepcopy(self.t.db.data["people"][0]);other=copy.deepcopy(self.t.db.data["people"][1]);
            for invalid in ({"first_name":""},{"last_name":"   "},{"name":"Bennett","last_name":"Bennett"},{"custom_fields_json":json.dumps({"name":"Bennett"})}):
                body={"person_id":12,"confirmed":True,**invalid};self.assertEqual(update()["status"],"explicit_name_fields_required");self.assertEqual(self.t.db.data["people"][0],saved)
            body={"person_id":12,"last_name":"Not Confirmed","confirmed":False}
            self.assertEqual(update()["status"],"confirmation_required");self.assertEqual(self.t.db.data["people"][0],saved)
            body={"person_id":13,"last_name":"Wrong Customer","confirmed":True}
            self.assertEqual(update()["status"],"unavailable");self.assertEqual(self.t.db.data["people"][1],other)
            # Legacy unambiguous full names still work for in-flight requests.
            body={"person_id":12,"name":"Alex Example","confirmed":True}
            result=update();self.assertEqual(result["person"]["first_name"],"Alex");self.assertEqual(result["person"]["last_name"],"Example")
            self.assertEqual(result["person"]["phone"],before["phone"]);self.assertEqual(result["person"]["email"],before["email"])
    def test_new_booking_settings_independent_of_mandatory_authentication(self):
        for bookings in (False, True):
            for registrations in (False, True):
                self.set_policy(bookings, registrations)
                result=self.gate("lookup-customer", {"phone":self.t.person["phone"]})
                self.assertEqual(result["caller_verification"], {"verify_new_bookings":bookings,"verify_new_registrations":registrations})
                self.assertEqual(result["person"],{"id":12})
                blocked=self.gate("create-appointment", {"person_id":12})
                self.assertEqual(blocked is not None, bookings)
                if blocked: self.assertEqual(blocked["status"],"authentication_required")
                for tool in ("get-appointments","update-person","update-appointment","inbound-send-payment-link","request-docs"):
                    self.assertEqual(self.gate(tool)["status"],"authentication_required")
                self.assertIsNotNone(self.gate("create-appointment", {"person_id":13}))
        self.approve()
        self.assertIsNone(self.gate("create-appointment", {"person_id":12}))
        self.assertIsNone(self.gate("get-appointments", {"person_id":12}))
        self.assertEqual(self.gate("update-person", {"person_id":12,"email":"new@example.com","confirmed":True})["status"],"email_verification_required")

    def test_new_registration_policy_and_same_call_binding(self):
        self.t.db.data["people"]=[self.t.other]
        body={"first_name":"New","last_name":"Caller","phone":self.t.person["phone"],"email":"new@example.com"}
        for bookings in (False, True):
            for registrations in (False, True):
                self.set_policy(bookings, registrations)
                self.assertEqual(self.gate("create-person", body) is not None, registrations)
        self.set_policy(True, True)
        self.assertEqual(self.gate("lookup-customer")["found"],False)
        self.assertEqual(self.start()["status"],"pending")
        self.assertIsNone(self.t.db.data["requests"][0]["person_id"])
        self.api.requests.post.return_value=self.reply(status="approved")
        checked=self.check("012345")
        self.assertEqual(checked["status"],"verified")
        self.assertEqual(checked["verification_scope"],"registration_phone_only")
        self.assertEqual(auth.check(self.api,self.claims)["verification_scope"],"registration_phone_only")
        self.assertIsNone(auth.verified(self.api,self.claims))
        self.assertEqual(self.gate("get-appointments")["status"],"authentication_required")
        self.assertIsNone(self.gate("create-person",body))
        self.assertIsNotNone(self.gate("create-person",{**body,"phone":self.t.other["phone"]}))
        other_call={**self.claims,"inbound_payment_call":"CA"+"b"*32}
        self.assertIsNotNone(self.gate("create-person",body,other_call))
        created={**body,"id":14,"business_id":21,"user_id":"owner"}
        self.t.db.data["people"].append(created)
        # Unbound proof cannot unlock an existing record even if the number matches.
        self.assertIsNone(auth.verified(self.api,self.claims))
        self.assertIsNotNone(self.gate("create-appointment", {"person_id":14}))
        self.assertTrue(auth.bind_new_registration(self.api,self.claims,self.t.business,created))
        self.assertEqual(auth.verified(self.api,self.claims)["id"],14)
        self.assertNotIn("verification_scope",auth.check(self.api,self.claims))
        self.assertIsNone(self.gate("create-appointment",{"person_id":14}))
        self.assertIsNotNone(self.gate("create-appointment",{"person_id":13}))
        self.assertIsNotNone(self.gate("create-appointment",{"person_id":14},other_call))
        self.assertFalse(auth.bind_new_registration(self.api,self.claims,self.t.business,created))
        self.assertEqual(self.api.requests.post.call_count,2) # one send and one code check

    def test_registration_lookup_prepares_only_sms_and_still_requires_separate_caller_reply(self):
        self.t.db.data["people"]=[self.t.other]
        self.set_policy(registrations=True)
        lookup=self.gate("lookup-customer",{"phone":self.t.person["phone"]})
        self.assertEqual(lookup["registration_verification_offer"]["purpose"],"new_customer_registration")
        hist={"x-elevenlabs-history":True,"entries":[{"role":"user","message":"I'd like to register."},
              {"role":"tool","tool_results":[{"tool_name":"lookup_customer","result_value":json.dumps(lookup)}]}]}
        def payload(entries,channel="sms",confirmed=True):
            return {"phase":"send","confirmed":confirmed,"channel":channel,"provider_turn_history":json.dumps({**hist,"entries":entries})}
        agent={"role":"agent","message":"Can I text the number you're calling from?"};reply={"role":"user","message":"Sure, that's fine."}
        for entries in (hist["entries"],hist["entries"]+[agent]):
            self.assertEqual(auth.start(self.api,self.claims,payload(entries))["status"],"consent_required")
        approved=hist["entries"]+[agent,reply]
        self.assertEqual(auth.start(self.api,self.claims,payload(approved,confirmed=False))["status"],"consent_required")
        self.assertEqual(auth.start(self.api,self.claims,payload(approved,channel="email"))["status"],"consent_required")
        other={**self.claims,"inbound_payment_call":"CA"+"c"*32}
        self.assertEqual(auth.start(self.api,other,payload(approved))["status"],"consent_required")
        self.set_policy(registrations=False)
        self.assertEqual(auth.start(self.api,self.claims,payload(approved))["status"],"consent_required")
        self.set_policy(registrations=True)
        self.t.db.data["people"].append(self.t.person)
        self.assertEqual(auth.start(self.api,self.claims,payload(approved))["status"],"consent_required")
        self.t.db.data["people"].pop()
        self.api.requests.post.assert_not_called()
        self.assertEqual(auth.start(self.api,self.claims,payload(approved))["status"],"pending")
        self.api.requests.post.assert_called_once()
        self.assertIsNone(self.t.db.data["requests"][0]["person_id"])

    def test_new_registration_real_create_handler_binds_before_booking(self):
        import asyncio
        from contextlib import ExitStack
        from types import SimpleNamespace
        from backend import main
        from backend.test_inbound_auth import Query
        self.t.db.data["people"]=[self.t.other]
        self.set_policy(True,True)
        body={"first_name":"New","last_name":"Caller","phone":self.t.person["phone"],"email":"new@example.com"}
        async def parsed(_): return body
        original_insert=Query.insert
        def insert(q,row):
            return original_insert(q,{**row,"id":14} if q.name=="people" else row)
        req=SimpleNamespace(state=SimpleNamespace(internal_claims=self.claims))
        with ExitStack() as st:
            for key,val in {"supabase":self.t.db,"supabase_admin":self.t.db,"load_business_by_id":self.api.load_business_by_id,
                        "resolve_business_context":lambda *_:{"business":self.t.business,"user_id":"owner","receptionist":None},
                        "parse_request_payload":parsed,"gate_intercom_write":lambda *_:None,
                        "build_people_intake_fields":lambda *_:[],"normalize_people_payload_custom_fields":lambda row,*_:row,
                        "schedule_backend_scenario_execution":Mock(),"record_intercom_write_action":Mock()}.items():
                st.enter_context(patch.object(main,key,val))
            st.enter_context(patch.object(Query,"insert",insert))
            rejected=asyncio.run(main.legacy_server_tool("create_person",req))
            self.assertEqual(rejected["status"],"authentication_required")
            self.assertEqual(len(self.t.db.data["people"]),1)
            self.assertEqual(self.start()["status"],"pending")
            self.api.requests.post.return_value=self.reply(status="approved")
            self.assertEqual(self.check("012345")["status"],"verified")
            with patch.object(auth,"_sms_service",return_value=self.service):
                created=asyncio.run(main.legacy_server_tool("create_person",req))
            self.assertTrue(created["ok"])
            self.assertTrue(created["caller_verified"])
            self.assertEqual(created["person_id"],14)
            self.assertEqual(len(self.t.db.data["people"]),2)
            self.assertIsNone(self.gate("create-appointment",{"person_id":14}))
            self.assertEqual(asyncio.run(main.legacy_server_tool("create_person",req))["status"],"unavailable")
            self.assertEqual(len(self.t.db.data["people"]),2)

    def test_unknown_call_delivery_requires_enabled_policy_and_safe_recipient(self):
        self.t.db.data["people"]=[self.t.other]
        self.set_policy()
        self.assertEqual(self.start()["status"],"unavailable")
        self.set_policy(registrations=True)
        self.assertEqual(self.start(channel="email")["status"],"unavailable")
        self.api.send_secure_link_email.assert_not_called()
        self.api.requests.post.assert_not_called()
        self.assertEqual(auth.start(self.api,self.claims,{"phase":"send","confirmed":True,"channel":"sms"})["status"],"consent_required")
        self.api.requests.post.assert_not_called()
        self.t.db.data["requests"]=[{"id":str(i),"phone":self.t.person["phone"],"business_id":21,"request_type":"auth","created_at":request_service.now_utc().isoformat()} for i in range(3)]
        self.assertEqual(self.start()["status"],"unavailable")
        self.api.requests.post.assert_not_called()

    def test_policy_uses_only_tenant_preferences_and_rejects_ambiguous_settings(self):
        self.set_policy(True,True)
        self.t.db.data["account_settings"][0]["business_id"]=99
        self.assertIsNone(self.gate("create-appointment",{"person_id":12}))
        self.set_policy(True,True)
        self.t.db.data["account_settings"]*=2
        self.assertEqual(self.gate("create-appointment",{"person_id":12})["status"],"unavailable")

    def test_completed_verification_survives_code_expiry_but_not_other_call_or_session_limit(self):
        self.approve()
        r=self.t.db.data["requests"][0]
        r["completed_at"]=(request_service.now_utc()-timedelta(minutes=12)).isoformat()
        r["expires_at"]=(request_service.now_utc()-timedelta(minutes=2)).isoformat()
        self.assertEqual(auth.check(self.api,self.claims)["status"],"verified")
        self.assertIsNone(self.gate("get-appointments",{"person_id":12}))
        r["completed_at"]=(request_service.now_utc()-timedelta(minutes=91)).isoformat()
        self.assertIsNone(auth.verified(self.api,self.claims))

    def test_early_true_without_preparation_or_caller_reply_never_sends(self):
        # Reproduces BC-0475: the initial appointment question was not permission.
        history={"x-elevenlabs-history":True,"entries":[
            {"role":"agent","message":"Thank you for calling."},
            {"role":"user","message":"I'm calling about my appointment."}]}
        initial={"phase":"send","confirmed":True,"channel":"sms","provider_turn_history":json.dumps(history)}
        early=auth.start(self.api,self.claims,initial)
        self.assertEqual(early["status"],"consent_required")
        self.assertEqual(early["consent_stage"],"awaiting_caller_reply")
        self.assertEqual(self.t.db.data["requests"],[])
        self.api.requests.post.assert_not_called()

        history["entries"].append({"role":"tool","tool_results":[{"tool_name":"request_caller_verification","result_value":json.dumps(early)}]})
        # Same turn, or an agent utterance without a later caller response, is
        # not permission even when the model marks confirmed=true.
        for entries in (history["entries"],history["entries"]+[{"role":"agent","message":"May I text a code?"}]):
            self.assertEqual(auth.start(self.api,self.claims,{**initial,"provider_turn_history":json.dumps({**history,"entries":entries})})["status"],"consent_required")
        self.assertEqual(self.t.db.data["requests"],[])
        self.api.requests.post.assert_not_called()

        history["entries"].extend([{"role":"agent","message":"May I text a code? Standard message rates may apply."},
                                   {"role":"user","message":"Yep, go for it. I'm at work but that's fine."},
                                   {"role":"agent","message":"One moment while I send it."}])
        valid={**initial,"provider_turn_history":json.dumps(history)}
        self.assertEqual(auth.start(self.api,self.claims,valid)["status"],"pending")
        self.assertEqual(auth.start(self.api,self.claims,valid)["status"],"pending")
        self.api.requests.post.assert_called_once()

    def test_permission_question_before_prepare_same_agent_turn_requires_later_reply(self):
        # Reproduces a real provider ordering from the booking scenario: the
        # spoken permission question precedes the non-sending prepare result.
        offer=auth.start(self.api,self.claims,{"phase":"prepare","confirmed":False,"channel":"sms"})
        caller={"role":"user","message":"I'd like to make an appointment."}
        question={"role":"agent","message":"May I text your calling number a code?"}
        marker={"role":"tool","tool_results":[{"tool_name":"request_caller_verification","result_value":json.dumps(offer)}]}
        reply={"role":"user","message":"Yep, go ahead."}
        def send(history, channel="sms", **kw):
            return auth.start(self.api,self.claims,{"phase":"send","confirmed":True,"channel":channel,"provider_turn_history":json.dumps({"x-elevenlabs-history":True,"entries":history}),**kw})
        # No offer, no later caller reply, and a caller reply before preparation
        # all remain blocked, even if the model marks confirmed true.
        for invalid in ([caller,question,reply],[caller,question,marker],[caller,question,reply,marker],[caller,marker,question]):
            self.assertEqual(send(invalid)["status"],"consent_required")
        # A mere greeting before preparation is not the new caller's consent.
        self.assertEqual(send([question,marker,reply])["status"],"consent_required")
        email_offer=auth.start(self.api,self.claims,{"phase":"prepare","confirmed":False,"channel":"email"})
        email_marker={"role":"tool","tool_results":[{"tool_name":"request_caller_verification","result_value":json.dumps(email_offer)}]}
        self.assertEqual(send([caller,question,marker,reply,email_marker],channel="email")["status"],"consent_required")
        self.assertEqual(send([caller,question,marker,reply,email_marker])["status"],"consent_required")
        self.api.requests.post.assert_not_called()
        self.assertEqual(self.t.db.data["requests"],[])
        self.assertEqual(send([caller,question,marker,reply])["status"],"pending")
        self.api.requests.post.assert_called_once()

    def test_verified_call_reused_before_preparation_and_step_up_remains_required(self):
        # A status-only check must never send anything or treat pending as verified.
        status=auth.check(self.api,self.claims,{})
        self.assertFalse(status["verified"])
        self.assertEqual(status["verification_state"],"not_requested")
        self.api.requests.post.assert_not_called()
        self.approve()
        status=auth.check(self.api,self.claims,{})
        self.assertTrue(status["verified"]);self.assertEqual(status["verification_state"],"verified")
        before=self.api.requests.post.call_count
        for phase in ("prepare","send"):
            result=auth.start(self.api,self.claims,{"phase":phase,"confirmed":phase=="send","channel":"sms"})
            self.assertTrue(result["verified"]);self.assertTrue(result["verification_reused"])
        self.assertEqual(self.api.requests.post.call_count,before)
        # SMS cannot substitute for original-email proof on contact changes.
        self.assertEqual(auth.start(self.api,self.claims,{"phase":"prepare","confirmed":False,"channel":"email"})["status"],"consent_required")
        self.assertEqual(self.gate("update-person",{"person_id":12,"email":"changed@example.com","confirmed":True})["status"],"email_verification_required")
        self.api.send_secure_link_email.assert_not_called()
        other={**self.claims,"inbound_payment_call":"CA"+"c"*32}
        self.assertEqual(auth.start(self.api,other,{"phase":"prepare","confirmed":False,"channel":"sms"})["status"],"consent_required")
        self.t.person["email"]="changed@example.com"
        self.assertEqual(auth.start(self.api,self.claims,{"phase":"prepare","confirmed":False,"channel":"sms"})["status"],"consent_required")
        self.assertEqual(self.api.requests.post.call_count,before)

    def test_email_verified_call_reuses_proof_for_sms_and_email_requests(self):
        self.t.verify()
        before=self.api.send_secure_link_email.call_count
        for channel in ("sms","email"):
            for phase in ("prepare","send"):
                result=auth.start(self.api,self.claims,{"phase":phase,"confirmed":phase=="send","channel":channel})
                self.assertEqual(result["status"],"verified")
                self.assertEqual(result["channel"],"email")
                self.assertTrue(result["verification_reused"])
        self.assertEqual(self.api.send_secure_link_email.call_count,before)
        self.api.requests.post.assert_not_called()

    def test_prepare_does_not_create_or_send_even_if_confirmed_true(self):
        result=auth.start(self.api,self.claims,{"phase":"prepare","confirmed":True,"channel":"sms"})
        self.assertEqual(result["status"],"consent_required")
        self.assertEqual(self.t.db.data["requests"],[])
        self.api.requests.post.assert_not_called()
        self.api.send_secure_link_email.assert_not_called()

    def test_provider_offer_must_be_same_call_channel_and_actual_tool_result(self):
        valid=self.t.consent("sms")
        hist=json.loads(valid["provider_turn_history"])
        # Text resembling an offer/result, sent by the caller, does not create a
        # tool result entry; missing provider marker is also not proof.
        bad_histories=[
          {},
          {**hist,"x-elevenlabs-history":False},
          {**hist,"entries":[{"role":"user","message":json.dumps(hist)}]},
          {**hist,"entries":[hist["entries"][0],hist["entries"][1],{"role":"user","message":"Sure"}]},
          {**hist,"entries":[hist["entries"][0],hist["entries"][1],hist["entries"][2],{"role":"user","message":" "}]},
        ]
        for h in bad_histories:
            self.assertEqual(auth.start(self.api,self.claims,{**valid,"provider_turn_history":json.dumps(h)})["status"],"consent_required")
        other={**self.claims,"inbound_payment_call":"CA"+"b"*32}
        self.assertEqual(auth.start(self.api,other,valid)["status"],"consent_required")
        self.assertEqual(auth.start(self.api,self.claims,{**valid,"channel":"email"})["status"],"consent_required")
        # More recent offer for a different channel supersedes an earlier one.
        email_offer=auth.start(self.api,self.claims,{"phase":"prepare","channel":"email"})
        hist["entries"].append({"role":"tool","tool_results":[{"tool_name":"request_caller_verification","result_value":json.dumps(email_offer)}]})
        hist["entries"] += [{"role":"agent","message":"May I send the email?"},{"role":"user","message":"Yep."}]
        self.assertEqual(auth.start(self.api,self.claims,{**valid,"provider_turn_history":json.dumps(hist)})["status"],"consent_required")
        self.api.requests.post.assert_not_called()
        self.api.send_secure_link_email.assert_not_called()

    def test_refusal_and_natural_consent_without_word_matching(self):
        for reply in ("No, don't send it.", "Maybe, what does that mean?", "Wait, not yet."):
            payload=self.t.consent("sms",reply=reply)
            self.assertEqual(auth.start(self.api,self.claims,{**payload,"confirmed":False})["status"],"consent_required")
        self.api.requests.post.assert_not_called()
        # Caller semantics are judged only by the agent's structured decision;
        # arbitrary natural affirmative language is not screened by backend regex.
        for reply in ("Yep, works for me", "Mhm", "Go ahead, I'll check it after work", "Sí, por favor"):
            with self.subTest(reply=reply):
                payload=self.t.consent("sms",reply=reply)
                self.assertTrue(auth._separate_consent_turn(self.claims,"sms",payload))
        self.assertEqual(auth.start(self.api,self.claims,self.t.consent("sms",reply="Mhm, go for it."))["status"],"pending")
        self.api.requests.post.assert_called_once()

    def test_provider_dynamic_assignment_can_remove_status_from_offer_result(self):
        # The live ElevenLabs tool response removes its assigned status field;
        # the tool-owned stage marker, channel and call-bound offer remain.
        payload=self.t.consent("sms")
        history=json.loads(payload["provider_turn_history"])
        result=history["entries"][1]["tool_results"][0]
        offer=json.loads(result["result_value"])
        offer.pop("status")
        result["result_value"]=json.dumps(offer)
        self.assertEqual(auth.start(self.api,self.claims,{**payload,"provider_turn_history":json.dumps(history)})["status"],"pending")
        self.api.requests.post.assert_called_once()

    def test_email_requires_separate_offer_then_reply_and_no_send_on_old_schema(self):
        for old in ({"confirmed":True},{"confirmed":True,"channel":"email"},{"phase":"send","confirmed":True,"channel":"email"}):
            self.assertEqual(auth.start(self.api,self.claims,old)["status"],"consent_required")
        self.api.send_secure_link_email.assert_not_called()
        self.assertEqual(auth.start(self.api,self.claims,self.t.consent("email",reply="Sure, email is easier."))["status"],"pending")
        self.api.send_secure_link_email.assert_called_once()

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
            self.assertEqual(client.post(url,headers=headers,json=self.t.consent("sms")).json()["status"],"pending")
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
        self.assertEqual(auth.start(self.api,other,self.t.consent("sms",claims=other))["status"],"unavailable")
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
    def test_unregistered_sms_token_cannot_be_completed_by_public_email_page(self):
        from backend import main
        from fastapi.testclient import TestClient
        self.t.db.data["people"]=[self.t.other]
        self.set_policy(registrations=True)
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
        self.assertEqual(self.t.db.data["requests"][0]["status"],"pending")
        self.assertIsNotNone(self.gate("create-person",{"phone":self.t.person["phone"]}))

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
