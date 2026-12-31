import json
import unittest
from datetime import datetime
from backend import inbound_booking as b

class ExactBookingTests(unittest.TestCase):
    slot={"date":"2027-01-06","time":"14:00","duration":60}
    def payload(self,q="Can I book a Haircut with Kaitlyn on January 6, 2027 at 2 PM?",a="Yes, please."):
        return {"conversation_history":json.dumps({"entries":[{"role":"agent","message":q},{"role":"user","message":a}]})}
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
        for a in ("No.","Actually, wait.","Yes, but at 3 PM.","My friend said yes.", "Yes, not that day."):
            self.assertFalse(b.confirmed_slot(self.payload(a=a),self.slot,"Haircut","Kaitlyn"),a)
        self.assertFalse(b.confirmed_slot({},self.slot,"Haircut","Kaitlyn"))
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
