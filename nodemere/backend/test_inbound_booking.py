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
    def test_structured_confirmation_is_not_phrase_dependent(self):
        from backend.inbound_auth import confirmed
        for reply in ("Yeah sure, that's fine.", "Yup, sounds great.", "Go for it, I'll be there."):
            self.assertTrue(confirmed({**self.payload(a=reply),"confirmed":True}))
        for flag in (False,None,"true",1,0):
            self.assertFalse(confirmed({**self.payload(),"confirmed":flag}))
        self.assertFalse(confirmed(self.payload()))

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
