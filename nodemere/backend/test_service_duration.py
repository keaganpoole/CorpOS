import unittest
import asyncio
import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import ExitStack
from uuid import UUID
from backend.test_inbound_auth import Database
from backend.service_duration import normalize_service_duration, configured_duration, slot_conflict_error
from backend import main


class ServiceDurationTests(unittest.TestCase):
    def test_validated_optional_minutes(self):
        for value, expected in ((None,None),("",None),(1,1),(1440,1440),("60",60),(90,90)):
            self.assertEqual(normalize_service_duration(value),expected)
        for invalid in (True,False,0,-1,1441,30.5,"30.5","1 hour",[],{},float("inf")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize_service_duration(invalid)
        with self.assertRaises(main.HTTPException) as exc:
            main.validated_service_duration(0)
        self.assertEqual(exc.exception.status_code,400)

    def test_catalog_duration_and_same_service_reschedule(self):
        self.assertEqual(configured_duration({"duration_minutes":90}),90)
        self.assertIsNone(configured_duration({"duration_minutes":None}))
        self.assertIsNone(configured_duration({}))
        self.assertEqual(configured_duration({"duration_minutes":90},45),45)
        self.assertEqual(configured_duration({"duration_minutes":None},75),75)
        self.assertEqual(configured_duration({"duration_minutes":60},None),60)

    def test_calendar_conflict_is_a_failure_not_booking_success(self):
        class Conflict(Exception):
            code = "23P01"
        self.assertTrue(slot_conflict_error(Conflict("exclusion constraint")))
        self.assertFalse(slot_conflict_error(ValueError("invalid duration")))
        result=main.appointment_conflict_result()
        self.assertFalse(result["ok"])
        self.assertFalse(result["available"])
        self.assertIsNone(result["appointment"])
        self.assertEqual(result["status"],"slot_unavailable")

class ServiceDurationRoutesTests(unittest.TestCase):
    service_id="11111111-1111-4111-8111-111111111111"
    staff_id="22222222-2222-4222-8222-222222222222"
    other_id="33333333-3333-4333-8333-333333333333"

    def setUp(self):
        self.service={"id":self.service_id,"business_id":21,"name":"Haircut","duration_minutes":90,"is_active":True}
        self.staff={"id":self.staff_id,"business_id":21,"full_name":"Alex","is_active":True,"staff_type":"team_member","working_hours":{}}
        self.db=Database({"services":[self.service,{"id":self.other_id,"business_id":99,"name":"Other","duration_minutes":15,"is_active":True}],"staff":[self.staff],"people":[{"id":12,"business_id":21}],"appointments":[]})
        self.business={"id":21,"business_timezone":"America/New_York","user_id":"owner"}
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        for name,value in (("supabase",self.db),("require_business_for_user",lambda *_:self.business),("business_owner_id",lambda *_:"owner"),("queue_business_knowledge_refresh",lambda *_a,**_k:None)):
            self.stack.enter_context(patch.object(main,name,value))

    def tool(self, name, payload):
        async def request_payload(_request): return payload
        with patch.object(main,"parse_request_payload",request_payload), \
             patch.object(main.inbound_auth,"active",return_value=True), \
             patch.object(main.inbound_auth,"gate",return_value=(None,payload)), \
             patch.object(main,"resolve_business_context",return_value={"business":self.business,"user_id":"owner"}), \
             patch.object(main,"gate_intercom_write",return_value=None), \
             patch.object(main,"get_staff_schedule_for_date",return_value={"start":"09:00"}), \
             patch.object(main,"is_business_available_during_hours",return_value=(True,None)), \
             patch.object(main,"is_staff_available_during_hours",return_value=(True,None)), \
             patch.object(main,"validate_appointment_schedule",return_value=(True,None,[])), \
             patch.object(main,"load_staff_record",return_value=self.staff), \
             patch.object(main,"emit_scenario_trigger"), \
             patch.object(main,"record_intercom_write_action"):
            return asyncio.run(main.legacy_server_tool(name,SimpleNamespace(state=SimpleNamespace(internal_claims={"fixture":True}))))

    def test_business_service_update_and_invalid_duration(self):
        changed=asyncio.run(main.update_sonar_service(UUID(self.service_id),{"duration_minutes":55},object()))
        self.assertEqual(changed["duration_minutes"],55)
        with self.assertRaises(main.HTTPException):
            asyncio.run(main.update_sonar_service(UUID(self.service_id),{"duration_minutes":0},object()))
        self.assertEqual(self.service["duration_minutes"],55)
        with self.assertRaises(main.HTTPException):
            asyncio.run(main.update_sonar_service(UUID(self.other_id),{"duration_minutes":60},object()))
        self.assertEqual(self.db.data["services"][1]["duration_minutes"],15)

    def test_exact_availability_uses_catalog_not_agent_guess(self):
        day="2030-01-08"
        self.db.data["appointments"]=[{"id":"busy","business_id":21,"staff_id":self.staff_id,"date":day,"time":"11:00","duration":30,"status":"confirmed"}]
        slot={"service_id":self.service_id,"staff_id":self.staff_id,"date":day,"time":"10:00","duration":30}
        result=self.tool("check-availability",slot)
        self.assertFalse(result["available"])
        self.assertEqual(result["requested"]["duration"],90)
        result=self.tool("check-availability",{**slot,"time":"09:00"})
        self.assertTrue(result["available"])
        self.assertEqual(result["available_slots"][0]["duration"],90)
        self.assertEqual(self.tool("check-availability",{**slot,"service_id":self.other_id})["status"],"unavailable")
        self.assertEqual(self.tool("check-availability",{**slot,"service_id":None})["status"],"service_required")
        self.service["duration_minutes"]=None
        self.assertEqual(self.tool("check-availability",slot)["status"],"service_duration_unconfigured")

    def test_booking_rejects_guessed_duration_and_persists_correct_length(self):
        slot={"service_id":self.service_id,"staff_id":self.staff_id,"person_id":12,"date":"2030-01-08","time":"10:00","duration":30,"status":"confirmed","confirmed":True,"conversation_history":json.dumps({"entries":[{"role":"agent","message":"Would you like me to book your Haircut with Alex on January 8, 2030 at 10 AM?"},{"role":"user","message":"Yes, please."}]})}
        result=self.tool("create-appointment",slot)
        self.assertEqual(result["status"],"duration_mismatch")
        self.assertEqual(self.db.data["appointments"],[])
        for flag in (False,None,"true",1):
            self.assertEqual(self.tool("create-appointment",{**slot,"duration":90,"confirmed":flag})["status"],"confirmation_required")
        self.assertEqual(self.db.data["appointments"],[])
        result=self.tool("create-appointment",{**slot,"duration":90})
        self.assertTrue(result["ok"],result)
        self.assertEqual(self.db.data["appointments"][0]["duration"],90)


if __name__ == '__main__':
    unittest.main()
