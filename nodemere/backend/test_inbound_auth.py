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
    def consent(self):
        return {"confirmed": True, "conversation_history": json.dumps({"entries": [
            {"role":"agent","message":"Can I send a verification link to the email we have on file?"},
            {"role":"user","message":"Yes, please."}]})}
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
    def test_transfer_requires_direct_request_or_separate_yes(self):
        def body(*turns):
            return {"conversation_history":json.dumps({"entries":[{"role":r,"message":m} for r,m in turns]})}
        offer=("agent","I can try connecting you. Would you like me to try connecting you?")
        narration=("agent","I'll try to connect you with staff now.")
        for candidate in (body(("user","Can I talk to someone on staff who knows the exact policy?"),narration),
                          body(offer,("user","Yes, please."),narration),body(("user","Please transfer me to a staff member."))):
            self.assertIsNone(self.gate("transfer-call",candidate)[0])
        for candidate in ({},body(("user","Can someone check if your ramp is accessible?"),offer,narration),
                          body(offer,("user","Maybe, I guess."),narration),body(offer,("user","No, please don't."),narration),
                          body(("user","Can someone check if my item was found?"),narration)):
            self.assertEqual(self.gate("transfer-call",candidate)[0]["status"],"consent_required")

    def test_transfer_explicit_request_after_declining_email(self):
        def body(*turns):
            return {"conversation_history":json.dumps({"entries":[{"role":r,"message":m} for r,m in turns]})}
        offer=("agent","I can't access invoice details. I can try connecting you with staff if you'd like.")
        question=("agent","Would you like me to try connecting you with someone at the salon for help?")
        self.assertIsNone(self.gate("transfer-call",body(question,("user","Yeah, please. I have to leave soon and can't finish this today, so I need someone at the salon to help.")))[0])
        self.assertIsNotNone(self.gate("transfer-call",body(question,("user","I have to leave soon and can't finish this today, so I need someone at the salon to help.")))[0])
        for answer in (
            "Hmm, ok. Yeah, can you connect me with staff then? Maybe they can help.",
            "Yeah, I'd rather not do the email thing. Okay, connect me to someone then.",
            "Ok, fine. If staff have to handle it, then yeah, please connect me.",
            "Hmm, ok. I don't want it sent to the old email, so yeah, please connect me with staff.",
        ):
            with self.subTest(answer=answer):
                self.assertIsNone(self.gate("transfer-call",body(offer,("user",answer)))[0])
        for answer in (
            "Maybe transfer me to staff.",
            "Can someone on staff check?",
            "Don't connect me. Maybe some other time.",
            "Can you connect me with staff? Actually, no, don't transfer me.",
            "If someone is available, maybe transfer me.",
            "I can't access my email, can someone check my account?",
            "Can you connect me with staff? Wait, hold off.",
            "Can I talk to a person? Actually, wait.",
        ):
            with self.subTest(answer=answer):
                self.assertEqual(self.gate("transfer-call",body(offer,("user",answer)))[0]["status"],"consent_required")

    def test_contextual_transfer_consents_and_withdrawals(self):
        def body(question, reply):
            return {"conversation_history":json.dumps({"entries":[
                {"role":"agent","message":question},{"role":"user","message":reply}]})}
        offer="I can try connecting you with a staff member. Would you like me to try?"
        for reply in (
            "Yeah, a person would be better. I just want to know if the payment can be reversed.",
            "Hmm, ok. So you can't send it to her at all? Yeah, I guess connecting me to someone is fine then.",
            "Oh, ok. Yeah, connecting me to someone at the salon would be great, thank you.",
            "Yeah, connecting me with someone would be great. I don't want the link going to my old email.",
            "Sure, a human person would be helpful.",
        ):
            with self.subTest(reply=reply):
                self.assertIsNone(self.gate("transfer-call",body(offer,reply))[0])
        for reply in (
            "Could someone on staff answer that?",
            "Maybe a person would be better.",
            "Yeah, a person would be better. Actually, no.",
            "Yes, connecting me to someone would be great. No, don't.",
            "Yeah, a person would be better, only if they're available.",
            "Yeah, connecting me to someone would be fine. Hold off.",
            "Yeah, a person would be better. Not now.",
        ):
            with self.subTest(reply=reply):
                self.assertEqual(self.gate("transfer-call",body(offer,reply))[0]["status"],"consent_required")
        self.assertIsNotNone(self.gate("transfer-call",body("The salon has staff who may help.","Yeah, a person would be better."))[0])

    def test_verification_affirmative_with_existing_payment_purpose(self):
        def payload(reply):
            return {"confirmed":True,"conversation_history":json.dumps({"entries":[
                {"role":"agent","message":"If you'd like an existing secure payment link, can I send a verification link to the email we have on file?"},
                {"role":"user","message":reply}]})}
        self.assertTrue(auth._consented(payload("Ok, fair enough. Yeah, you can send the verification link, and I just want an existing payment link, not a new one.")))
        for reply in (
            "No, don't send the verification link, I just want an existing payment link, not a new one.",
            "Yeah, you can send the verification link to a different email, and I just want an existing payment link, not a new one.",
            "Yeah, you can send the verification link, and I just want an existing payment link, not a new one. Actually wait.",
            "I'd like an existing payment link, not a new one.",
        ):
            self.assertFalse(auth._consented(payload(reply)))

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
        self.assertEqual(self.start(conversation_history="")["status"],"consent_required")
        self.assertEqual(self.start(conversation_history=json.dumps({"entries":[
            {"role":"user","message":"I need to change my contact details."}]}))["status"],"consent_required")
        response=self.start(email="attacker@example.com",person_id=13)
        self.assertEqual(response["status"],"pending")
        self.assertEqual(self.api.send_secure_link_email.call_args.kwargs["recipient_email"],self.person["email"])
        self.assertNotIn("example.com",str(response))
        self.assertNotIn("verification_url",response)
        self.assertEqual(self.start()["status"],"pending")
        self.api.send_secure_link_email.assert_called_once()
        self.assertEqual(len(self.db.data["requests"]),1)
    def test_natural_consent_from_actual_simulated_turns(self):
        for reply in (
            "Yeah, that's fine. I can still get into my old email, so go ahead and send it.",
            "Yeah, sure, that works. Go ahead and send it.",
            "Uh, ok, sure. Go ahead and send it.",
            "Yes, that's fine. Send it to the email on file. I've got a schedule conflict, so I can't make it.",
        ):
            body=self.consent(); history=json.loads(body["conversation_history"])
            history["entries"][-1]["message"]=reply; body["conversation_history"]=json.dumps(history)
            self.assertTrue(auth._consented(body),reply)
        for reply in ("No thanks", "Yes, but send it to my new email", "I didn't say go ahead", "My friend said go ahead"):
            body=self.consent(); history=json.loads(body["conversation_history"])
            history["entries"][-1]["message"]=reply; body["conversation_history"]=json.dumps(history)
            self.assertFalse(auth._consented(body),reply)

    def test_consent_survives_only_one_exact_send_acknowledgement(self):
        def body(reply, tail):
            consent=self.consent(); h=json.loads(consent["conversation_history"])
            h["entries"][-1]["message"]=reply
            h["entries"].extend({"role":r,"message":m} for r,m in tail)
            consent["conversation_history"]=json.dumps(h)
            return consent
        bridges=("Sure, I’ll send the verification link to the email on file now.",
                 "Sure, I’ll send the verification link now. Let me know once you’ve confirmed it.",
                 "I’ll send the verification link to your email on file now.")
        for bridge in bridges:
            self.assertTrue(auth._consented(body("Yeah, sure, that's fine. Go ahead and send it.",[("agent",bridge)])))
        for reply,tail in (
            ("No, thanks.",[("agent",bridges[0])]),
            ("Yes, but use my new email.",[("agent",bridges[0])]),
            ("Yes.",[("agent","I'll send the verification link to your friend's email now.")]),
            ("Yes.",[("agent","I'll send the verification link to the email on file now, right?")]),
            ("Yes.",[("agent",bridges[0]),("agent",bridges[1])]),
            ("Yes.",[("agent",bridges[0]),("user","Actually, wait.")]),
        ):
            self.assertFalse(auth._consented(body(reply,tail)))

    def test_consent_on_file_with_separate_new_email_update_value(self):
        def body(reply):
            payload=self.consent();h=json.loads(payload["conversation_history"])
            h["entries"][-1]["message"]=reply;payload["conversation_history"]=json.dumps(h);return payload
        self.assertTrue(auth._consented(body("Yes, go ahead and send it. The new email is qa.1312bce@example.com.")))
        for reply in ("Yes, but send it to my new email instead.","Yes, send it to my new email qa@example.com.","Yes, go ahead and send it. The new email is qa@example.com. Send the link there.","No, please send it to my new email.","Yes, the new email is qa@example.com."):
            self.assertFalse(auth._consented(body(reply)))

    def test_custom_update_requires_nonempty_exact_separately_confirmed_values(self):
        self.verify()
        self.db.data["people_schema"]=[{"business_id":21,"is_active":True,"field_key":"custom_hair_density","label":"Hair Density"},{"business_id":21,"is_active":True,"field_key":"custom_goal","label":"Hair Goals"}]
        self.assertEqual(self.gate("update-person",{"person_id":12})[0]["status"],"no_changes")
        self.assertEqual(self.gate("update-person",{"person_id":12,"custom_fields_json":"{}"})[0]["status"],"no_changes")
        def body(q="Can I update your hair density to High and hair goal to Reduce frizz?",a="Yes, that's correct.",**custom):
            return {"person_id":12,"custom_fields_json":json.dumps(custom or {"custom_hair_density":"High","custom_goal":"Reduce frizz"}),"conversation_history":json.dumps({"entries":[{"role":"agent","message":q},{"role":"user","message":a}]})}
        self.assertIsNone(self.gate("update-person",body())[0])
        self.assertIsNone(self.gate("update-person",body(a="Yes, that's right. With no other changes."))[0])
        self.assertEqual(self.gate("update-person",body(a="No, wait. No other changes."))[0]["status"],"confirmation_required")
        for candidate in (body("Can I update your questionnaire?"),body(a="No, wait."),body(custom_hair_density="Low",custom_goal="Reduce frizz"),body(custom_unknown="High"),body("Can I read your hair density and hair goal?")):
            self.assertEqual(self.gate("update-person",candidate)[0]["status"],"confirmation_required")
        self.assertEqual(self.gate("update-person",{**body(),"person_id":13})[0]["status"],"unavailable")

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
        history=json.dumps({"entries":[{"role":"agent","message":"Can I update your email to new@example.com?"},{"role":"user","message":"Yes, please."}]})
        self.assertIsNone(self.gate("update-person",{"person_id":12,"email":"new@example.com","conversation_history":history})[0])
        self.assertEqual(self.gate("update-person",{"person_id":12,"email":"different@example.com","conversation_history":history})[0]["status"],"confirmation_required")
        self.assertEqual(self.gate("update-appointment",{"appointment_id":"a","status":"cancelled"})[0]["status"],"confirmation_required")
        cancel_history=json.dumps({"entries":[{"role":"agent","message":"Would you like me to cancel that appointment?"},{"role":"user","message":"Yes, please cancel it."}]})
        self.assertIsNone(self.gate("update-appointment",{"appointment_id":"a","status":"cancelled","conversation_history":cancel_history})[0])
        self.assertIsNone(self.gate("update-appointment",{"appointment_id":"a"})[0])
    def test_confirmation_survives_only_one_read_only_narration(self):
        self.verify()
        phone="+12025550111"
        def history(q, a, tail=()):
            return json.dumps({"entries":[
                {"role":"agent","message":q},{"role":"user","message":a},
                *[{"role":role,"message":message} for role,message in tail]]})
        q="Just to confirm, you want to update your phone number to 202-555-0111, correct?"
        for narration in ("I'll pull up your customer record so I can update the phone number you confirmed.",
                          "I’ll pull up your customer record so I can make sure I update the right one.",
                          "I'll look up your account."):
            self.assertIsNone(self.gate("update-person",{"phone":phone,"conversation_history":history(q,"Yes, that's correct.",[("agent",narration)])})[0])
        mail=history("Can I update your email to new@example.com?","Yes, that's correct.",[("agent","I’ll pull up your customer record so I can make that email update.")])
        self.assertIsNone(self.gate("update-person",{"email":"new@example.com","conversation_history":mail})[0])
        for value, reply, tail in [
            (phone,"No, don't change it.",[("agent","I'll look up your account.")]),
            (phone,"Yes.",[("agent","Should I update your phone instead?")]),
            (phone,"Yes.",[("user","Actually wait.")]),
            (phone,"Yes.",[("agent","I'll look up your account."),("agent","I'll look up your account.")]),
            (phone,"Yes.",[("agent","I'll update a different customer's record.")]),
            ("+12025550199","Yes.",[("agent","I'll look up your account.")]),
        ]:
            self.assertEqual(self.gate("update-person",{"phone":value,"conversation_history":history(q,reply,tail)})[0]["status"],"confirmation_required")
        wrong=self.gate("update-person",{"person_id":13,"email":"new@example.com","conversation_history":mail})[0]
        self.assertEqual(wrong["status"],"unavailable")

    def test_combined_contact_updates_after_lookup_narration(self):
        self.verify()
        q="Can I update your email to new@example.com and your phone to 202-555-0111?"
        bridge="I'll locate your customer record so I can apply those confirmed updates."
        def body(question=q, reply="Yes, that's correct.", tail=None, **changes):
            return {"email":"new@example.com","phone":"+12025550111",**changes,"conversation_history":json.dumps({"entries":[
                {"role":"agent","message":question},{"role":"user","message":reply},
                *(tail if tail is not None else [{"role":"agent","message":bridge}])]})}
        self.assertIsNone(self.gate("update-person",body())[0])
        self.assertIsNone(self.gate("update-person",body(tail=[{"role":"agent","message":"I'll pull up your verified account so I can make those contact updates."}]))[0])
        for narration in ("I’ll pull up your verified account so I can make those two updates.", "I will look up your profile so I can make both updates."):
            self.assertIsNone(self.gate("update-person",body(tail=[{"role":"agent","message":narration}]))[0])
            self.assertEqual(self.gate("update-person",body(phone="+12025550199",tail=[{"role":"agent","message":narration}]))[0]["status"],"confirmation_required")
            self.assertEqual(self.gate("update-person",body(reply="No, wait.",tail=[{"role":"agent","message":narration}]))[0]["status"],"confirmation_required")
        for candidate in (body(email="other@example.com"),body(phone="+12025550199"),
                          body(question="Can I update your email to new@example.com?"),
                          body(reply="No, wait."),body(tail=[{"role":"agent","message":bridge},{"role":"user","message":"Actually wait."}]),
                          body(tail=[{"role":"agent","message":bridge}]*2),
                          body(tail=[{"role":"agent","message":"I'll locate your friend's customer record so I can apply those confirmed updates."}])):
            self.assertEqual(self.gate("update-person",candidate)[0]["status"],"confirmation_required")
        self.assertEqual(self.gate("update-person",body(person_id=13))[0]["status"],"unavailable")

    def test_pronoun_cancellation_requires_exact_identified_slot(self):
        self.verify()
        self.db.data["appointments"][0].update(date="2027-01-09",time="09:00:00")
        base="I found your confirmed Keratin Treatment with Natalie on January 9th, 2027, at 9 AM. Would you like me to cancel it?"
        def body(q, reply="Yes, please cancel that one. Just that appointment, nothing else.", aid="a"):
            return {"appointment_id":aid,"status":"cancelled","conversation_history":json.dumps({"entries":[{"role":"agent","message":q},{"role":"user","message":reply}]})}
        self.assertIsNone(self.gate("update-appointment",body(base))[0])
        self.assertIsNone(self.gate("update-appointment",body(base,"Yes, please cancel that one. I won\'t need to rebook right now."))[0])
        self.assertIsNone(self.gate("update-appointment",body(base,"Yes, please cancel that one. I don\'t need to rebook anything."))[0])
        self.assertEqual(self.gate("update-appointment",body(base,"No, I won\'t need to rebook right now."))[0]["status"],"confirmation_required")
        for q in (base.replace("2027","2026"),base.replace("9 AM","9 PM"),base.replace("9th","8th"),"Would you like me to cancel it?",base.replace("Would you like", "You also have one on January 10th, 2027, at 10 AM. Would you like")):
            self.assertEqual(self.gate("update-appointment",body(q))[0]["status"],"confirmation_required")
        self.assertEqual(self.gate("update-appointment",body(base,"No, please keep it."))[0]["status"],"confirmation_required")
        self.assertEqual(self.gate("update-appointment",body(base,aid="b"))[0]["status"],"unavailable")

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
