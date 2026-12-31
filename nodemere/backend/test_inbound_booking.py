import json
import unittest
from datetime import datetime
from backend import inbound_booking as b

class ExactBookingTests(unittest.TestCase):
    slot={"date":"2027-01-06","time":"14:00","duration":60}
    def payload(self,q="Can I book a Haircut with Kaitlyn on January 6, 2027 at 2 PM?",a="Yes, please."):
        return {"conversation_history":json.dumps({"entries":[{"role":"agent","message":q},{"role":"user","message":a}]})}
    def test_bookable_staff_excludes_escalation_only_contacts(self):
        for staff_type in ("transfer_contact","authorized_representative"):
            self.assertFalse(b.bookable_staff({"is_active":True,"staff_type":staff_type}))
        self.assertTrue(b.bookable_staff({"is_active":True,"staff_type":"team_member"}))
        self.assertTrue(b.bookable_staff({"is_active":True,"staff_type":"both"}))
        self.assertFalse(b.bookable_staff({"is_active":False,"staff_type":"team_member"}))
    def test_exact_time_and_date(self):
        self.assertTrue(b.exact_fields(self.slot))
        for patch in ({"date":"tomorrow"},{"date":"2027-02-30"},{"time":"25:00"},{"time":"2 PM"},{"duration":None},{"duration":0},{"duration":True}):
            self.assertFalse(b.exact_fields({**self.slot,**patch}))
        self.assertTrue(b.exact_fields({**self.slot,"time":None},require_time=False))
        self.assertFalse(b.exact_fields({**self.slot,"time":None}))
        self.assertTrue(b.future_slot(self.slot,datetime(2027,1,6,13,59)))
        self.assertFalse(b.future_slot(self.slot,datetime(2027,1,6,14,1)))
    def test_exact_confirmation(self):
        self.assertTrue(b.confirmed_slot(self.payload(),self.slot,"Haircut","Kaitlyn"))
        self.assertTrue(b.confirmed_slot(self.payload("Can I book a Haircut with Kaitlyn on January 6, 2027 at noon?"),{**self.slot,"time":"12:00"},"Haircut","Kaitlyn"))
        self.assertFalse(b.confirmed_slot(self.payload("Can I book a Haircut with Kaitlyn on January 6, 2027 at noon?"),self.slot,"Haircut","Kaitlyn"))
        for q in ("Can I book that appointment?","Can I book a Haircut with Kaitlyn January 6, 2026 at 2 PM?","Can I book a Haircut with Kaitlyn January 6, 2027 at 2 AM?","Can I book a Blowout with Kaitlyn on January 6, 2027 at 2 PM?","Can I book a Haircut with Alex on January 6, 2027 at 2 PM?","Can I book your Haircut with Kaitlyn January 6, 2027 at 2 PM or 3 PM?"):
            self.assertFalse(b.confirmed_slot(self.payload(q),self.slot,"Haircut","Kaitlyn"),q)
        for a in ("No.","Actually, wait.","Yes, but at 3 PM.","My friend said yes.", "Yes, not that day.","Yes please book it at 3 PM.","Yes, with Alexis.","Yes, January 7, 2027.","Yes, please. I have work by 4 though, will it fit?","Yes, if I can finish before noon."):
            self.assertFalse(b.confirmed_slot(self.payload(a=a),self.slot,"Haircut","Kaitlyn"),a)
        self.assertFalse(b.confirmed_slot({},self.slot,"Haircut","Kaitlyn"))
    def test_informational_sentence_then_exact_final_question(self):
        q="Yes, the Haircut takes sixty minutes and a 2 PM start ends at 3 PM. Would you like me to book the Haircut with Kaitlyn on January 6, 2027 at 2 PM?"
        self.assertTrue(b.confirmed_slot(self.payload(q,"Yes, please book that."),self.slot,"Haircut","Kaitlyn"))
        self.assertFalse(b.confirmed_slot(self.payload(q.replace("at 2 PM?","at 3 PM?"),"Yes, please book it."),self.slot,"Haircut","Kaitlyn"))
    def test_replacement_offer_requires_caller_to_independently_state_exact_slot(self):
        q = "There's a 2 PM opening with Kaitlyn for 60 minutes. Would you like me to book that on January 6, 2027?"
        exact = "Yes please book the 2 PM Haircut with Kaitlyn on January 6, 2027."
        self.assertTrue(b.confirmed_slot(self.payload(q,exact),self.slot,"Haircut","Kaitlyn"))
        for a in (
            "Yes, please.",
            "Yes, book it on January 6 at 2 PM.",
            "Yes, book the Haircut on January 6, 2027 at 2 PM.",
            "Yes, please book the 2 PM Haircut with Kaitlyn on January 6, 2027. How long?",
            "Yes, please book the 2 PM Haircut with Kaitlyn on January 6, 2027 if it fits.",
            "Yes, please book the 3 PM Haircut with Kaitlyn on January 6, 2027.",
            "Yes, please book the 2 PM Blowout with Kaitlyn on January 6, 2027.",
            "Yes, please book the 2 PM Haircut with Alex on January 6, 2027.",
            "Yes, please book the 2 PM Haircut with Kaitlyn on January 6, 2026.",
        ):
            with self.subTest(reply=a):
                self.assertFalse(b.confirmed_slot(self.payload(q,a),self.slot,"Haircut","Kaitlyn"))
        self.assertFalse(b.confirmed_slot(self.payload(q.replace("2 PM","3 PM"),exact),self.slot,"Haircut","Kaitlyn"))
        self.assertFalse(b.confirmed_slot(self.payload(q.replace("Kaitlyn","Alex"),exact),self.slot,"Haircut","Kaitlyn"))
        self.assertFalse(b.confirmed_slot(self.payload(q.replace("book that","check that"),exact),self.slot,"Haircut","Kaitlyn"))
    def test_duration_clarification_then_explicit_booking(self):
        def hist(reply="Yes, please book it. Haircut with Kaitlyn, January 6 at 2 PM.", follow="Does the whole haircut fit before then?",answer="The haircut is scheduled for 60 minutes and would finish by 3 PM. Would you like me to book it?"):
            return {"conversation_history":json.dumps({"entries":[{"role":"agent","message":"Can I book a Haircut with Kaitlyn on January 6, 2027 at 2 PM?"},{"role":"user","message":follow},{"role":"agent","message":answer},{"role":"user","message":reply}]})}
        self.assertTrue(b.confirmed_slot(hist(),self.slot,"Haircut","Kaitlyn"))
        self.assertTrue(b.confirmed_slot(hist(reply="Hmm, 3 o'clock is cutting it close, but I think that works. Yeah, go ahead and book it.",answer="The service is scheduled for one hour, so it would run until about 3 PM. Would that still work for you?"),self.slot,"Haircut","Kaitlyn"))
        for reply in ("Yes, 3 PM works", "Yes please book it, but with another stylist", "No, please book it", "Yes, please book it if the time changes","Yes, please book it at 3 PM.","Yes, please book it with Alexis."):
            self.assertFalse(b.confirmed_slot(hist(reply=reply),self.slot,"Haircut","Kaitlyn"))
        self.assertFalse(b.confirmed_slot(hist(follow="Can we change to a different stylist?"),self.slot,"Haircut","Kaitlyn"))

    def test_post_confirmation_caller_record_lookup(self):
        h=json.loads(self.payload()["conversation_history"])
        h["entries"].append({"role":"agent","message":"I'll quickly check the caller's booking record."})
        self.assertTrue(b.confirmed_slot({"conversation_history":json.dumps(h)},self.slot,"Haircut","Kaitlyn"))
        h["entries"][-1]["message"]="I'll look up another customer's booking record."
        self.assertFalse(b.confirmed_slot({"conversation_history":json.dumps(h)},self.slot,"Haircut","Kaitlyn"))
    def test_old_and_new_reschedule_dates(self):
        orig={"date":"2027-02-06","time":"14:00"}
        q="I found your Haircut with Kaitlyn on February 6, 2027 at 2 PM. January 6, 2027 at 2 PM is available with Kaitlyn. Would you like me to move it to that date and time?"
        self.assertTrue(b.confirmed_slot(self.payload(q,"Yes, please move it to January 6, 2027 at 2 PM with Kaitlyn."),self.slot,"Haircut","Kaitlyn",reschedule=True,original=orig))
        self.assertTrue(b.confirmed_slot(self.payload(q,"Yes, please. January 6th, 2027 at 2 PM with Kaitlyn, nothing else changed."),self.slot,"Haircut","Kaitlyn",reschedule=True,original=orig))
        self.assertFalse(b.confirmed_slot(self.payload(q,"Yes, please move it to January 7, 2027 at 2 PM."),self.slot,"Haircut","Kaitlyn",reschedule=True,original=orig))
        self.assertFalse(b.confirmed_slot(self.payload(q.replace("February 6","February 7"),"Yes, please move it to January 6, 2027 at 2 PM."),self.slot,"Haircut","Kaitlyn",reschedule=True,original=orig))
    def test_great_yes_and_harmless_reschedule_narration(self):
        self.assertTrue(b.confirmed_slot(self.payload(a="Great, yes, please book it for January 6th at 2 PM with Kaitlyn."),self.slot,"Haircut","Kaitlyn"))
        self.assertTrue(b.confirmed_slot(self.payload(a="Great, that works. Yes, please book it for January 6th at 2 PM with Kaitlyn."),self.slot,"Haircut","Kaitlyn"))
        slot={**self.slot,"staff_id":"staff","service_id":"svc"}
        original={"date":"2027-02-06","time":"14:00","staff_id":"staff","service_id":"svc"}
        h=json.loads(self.payload("I found a Haircut with Kaitlyn on January 6, 2027 at 2 PM. Would you like me to move your appointment to that time?","Yes, please move it to January 6th, 2027 at 2 PM. Nothing else should change.")["conversation_history"])
        h["entries"].append({"role":"agent","message":"I'll update your appointment to January 6th at 2 PM, keeping the service and stylist the same."})
        self.assertTrue(b.confirmed_slot({"conversation_history":json.dumps(h)},slot,"Haircut","Kaitlyn",reschedule=True,original=original))
        h["entries"][-1]["message"]=h["entries"][-1]["message"].replace("2 PM","3 PM")
        self.assertFalse(b.confirmed_slot({"conversation_history":json.dumps(h)},slot,"Haircut","Kaitlyn",reschedule=True,original=original))
    def test_inbound_availability_exclusion_requires_own_verified_record(self):
        from backend.test_inbound_auth import InboundVerificationTests
        t=InboundVerificationTests(); t.setUp()
        try:
            self.assertEqual(t.gate("check-availability",{"exclude_appointment_id":"a"})[0]["status"],"authentication_required")
            t.verify()
            self.assertIsNone(t.gate("check-availability",{"exclude_appointment_id":"a"})[0])
            self.assertEqual(t.gate("check-availability",{"exclude_appointment_id":"b"})[0]["status"],"unavailable")
        finally:t.doCleanups()

if __name__=="__main__":unittest.main()
