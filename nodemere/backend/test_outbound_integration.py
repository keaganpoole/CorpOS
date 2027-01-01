"""Combined modern Outbound gate + actual shared handler regression.
No database, phone, message, transfer or payment provider is used.
"""
import asyncio
from contextlib import ExitStack
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from backend import main, outbound_scope
from backend.test_inbound_auth import Database, Query
from backend.test_outbound_scope import READ, WRITE
from backend.test_outbound_booking import APPT, OTHER, SERVICE, STAFF, EXISTING, SLOT

REAL_DELIVERY = main.deliver_existing_secure_link_by_email


class OutboundIntegrationTests(TestCase):
    def setUp(self):
        self.stack = ExitStack(); self.addCleanup(self.stack.close)
        days = {day: {"enabled": True, "open": "09:00", "close": "17:00"}
                for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")}
        self.business = {"id": 21, "user_id": "owner", "business_timezone": "America/New_York", "business_hours": days}
        self.person = {"id": 7, "business_id": 21, "user_id": "owner", "first_name": "Maya", "last_name": "Dale", "phone": "+12075550101", "email": "maya@example.com", "custom_fields": {"custom_color": "brown"}}
        self.other = {**self.person, "id": 8, "first_name": "Alex", "phone": "+12075550102", "email": "other@example.com"}
        class Q(Query):
            def neq(self, key, value):
                self.filters.append(lambda row: str(row.get(key)) != str(value))
                return self
            def in_(self, key, values):
                self.filters.append(lambda row: str(row.get(key)) in set(map(str, values)))
                return self
            def execute(self):
                result = super().execute()
                result.count = len(result.data)
                return result
            def insert(self, row):
                row = deepcopy(row)
                if self.name == "appointments": row.setdefault("id", APPT)
                return super().insert(row)
        class DB(Database):
            def table(self, name): return Q(self, name)
        self.db = DB({"people": [self.person, self.other], "appointments": [dict(EXISTING), {**EXISTING, "id": OTHER, "person_id": 8, "time": "16:00", "duration": 30}],
                      "staff": [{"id": STAFF, "business_id": 21, "full_name": "Alex", "is_active": True, "staff_type": "team_member", "working_hours": days}],
                      "services": [{"id": SERVICE, "business_id": 21, "duration_minutes": 90, "name": "Haircut", "is_active": True}],
                      "account_settings": [], "requests": [], "call_logs": []})
        self.claims = {"sub": "owner", "business_id": "21", **outbound_scope.claims_for_dispatch(self.person, self.person["phone"], business=self.business)}
        for name, value in (("supabase", self.db),("supabase_admin", self.db),
            ("load_business_by_id", lambda id: self.business if str(id)=="21" else None),
            ("load_person_by_id_for_user", lambda uid,id: next((x for x in self.db.data["people"] if x["user_id"]==uid and str(x["id"])==str(id)),None)),
            ("load_people_schema_types", lambda *_a, **_k: {"custom_color":"text"}),
            ("load_people_schema_rows", lambda *_a, **_k: [{"field_key":"custom_color","label":"Color","is_active":True}]),
            ("resolve_business_context", lambda *_a, **_k: {"business":self.business,"user_id":"owner"}),
            ("gate_intercom_write", lambda *_a, **_k: None),
            ("emit_scenario_trigger", lambda *_a, **_k: None),
            ("emit_appointment_change_triggers", lambda *_a, **_k: None),
            ("schedule_backend_scenario_execution", lambda *_a, **_k: None),
            ("record_intercom_write_action", lambda *_a, **_k: None)):
            self.stack.enter_context(patch.object(main,name,value))
        self.delivery = self.stack.enter_context(patch.object(main,"deliver_existing_secure_link_by_email", side_effect=AssertionError("live delivery forbidden")))
        self.request = self.stack.enter_context(patch.object(main,"create_document_request", side_effect=AssertionError("unexpected doc create")))

    def tool(self, name, body, *, claims=None):
        async def payload(_request): return body
        with patch.object(main,"parse_request_payload",payload):
            return asyncio.run(main.legacy_server_tool("outbound-"+name,SimpleNamespace(state=SimpleNamespace(internal_claims=claims or self.claims))))

    def test_customer_lookup_and_wrong_person_no_access(self):
        self.assertFalse(self.tool("lookup-customer",{})["ok"])
        self.assertFalse(self.tool("lookup-customer",{**READ,"person_id":8})["ok"])
        value=self.tool("lookup-customer",READ)
        self.assertEqual(value["person"]["id"],7)
        self.assertEqual(value["custom_field_definitions"][0]["label"],"Color")

    def test_surname_change_and_distinct_consent(self):
        self.assertFalse(self.tool("update-person",{**READ,"person_id":7,"last_name":"Bennett","confirmed":True})["ok"])
        self.assertFalse(self.tool("update-person",{**WRITE,"person_id":8,"last_name":"Bennett"})["ok"])
        self.assertFalse(self.tool("update-person",{**WRITE,"person_id":7,"name":"Bennett"})["ok"])
        result=self.tool("update-person",{**WRITE,"person_id":"7","last_name":"Bennett"})
        self.assertTrue(result["ok"],result)
        self.assertEqual(self.db.data["people"][0]["first_name"],"Maya")
        self.assertEqual(self.db.data["people"][0]["last_name"],"Bennett")
        self.assertEqual(self.db.data["people"][1]["last_name"],"Dale")

    def test_move_retains_staff_service_and_reports_weekday(self):
        lookup=self.tool("get-appointments", READ)
        self.assertEqual("Tuesday", lookup["appointments"][0]["weekday"])
        result=self.tool("check-availability", {**READ, "exclude_appointment_id": APPT, "date": SLOT["date"], "time": "14:30"})
        self.assertTrue(result["available"], result)
        self.assertEqual(STAFF, result["available_slots"][0]["staff_id"])
        self.assertEqual("Tuesday", result["available_slots"][0]["weekday"])
        result=self.tool("update-appointment", {**WRITE, "appointment_id": APPT, "time": "14:30"})
        self.assertTrue(result["ok"], result)
        self.assertEqual(STAFF, result["appointment"]["staff_id"])
        self.assertEqual(SERVICE, result["appointment"]["service_id"])
        self.assertEqual("Tuesday", result["appointment"]["weekday"])

    def test_exact_own_cancellation_signed_scope(self):
        self.assertFalse(self.tool("update-appointment",{**WRITE,"appointment_id":OTHER,"status":"cancelled"})["ok"])
        self.assertFalse(self.tool("update-appointment",{**READ,"appointment_id":APPT,"status":"cancelled","confirmed":True})["ok"])
        self.assertTrue(self.tool("update-appointment",{**WRITE,"appointment_id":APPT,"time":"14:30"})["ok"])
        result=self.tool("update-appointment",{**WRITE,"appointment_id":APPT,"status":"cancelled"})
        self.assertTrue(result["ok"],result)
        self.assertEqual(self.db.data["appointments"][0]["status"],"cancelled")
        self.assertEqual(self.db.data["appointments"][1]["status"],"confirmed")
        self.assertIn("cancellation_notice",result)

    def test_contact_change_blocks_later_private_delivery(self):
        result=self.tool("update-person",{**WRITE,"person_id":"7","email":"new@example.com"})
        self.assertTrue(result["ok"],result)
        self.assertEqual(self.db.data["people"][0]["email"],"new@example.com")
        self.assertFalse(self.tool("request-docs",WRITE)["ok"])
        self.request.assert_not_called(); self.delivery.assert_not_called()

    def test_direct_opt_out_records_for_correct_recipient_only(self):
        self.assertFalse(self.tool("update-person",{**READ,"person_id":"8","confirmed":True,"direct_request":True,"do_not_call":True})["ok"])
        result=self.tool("update-person",{**READ,"person_id":"7","confirmed":True,"direct_request":True,"do_not_call":True})
        self.assertTrue(result["ok"],result)
        self.assertTrue(self.db.data["people"][0]["do_not_call"])
        self.assertFalse(self.db.data["people"][1].get("do_not_call",False))

    def test_document_delivery_boundary_rejects_concurrent_contact_change(self):
        original = self.claims["outbound_contact"]
        changed = {**self.person, "email": "changed@example.com"}
        ctx = {"person_id":7,"business_id":21,"user_id":"owner","_outbound_contact":original}
        prepared = {"request_url":"https://example.invalid/test-document","request_id":"synthetic"}
        with patch.object(main,"lookup_person_record",return_value=changed), \
             patch.object(main,"_business_name_for_secure_link",return_value="Synthetic business"), \
             patch.object(main,"send_secure_link_email",side_effect=AssertionError("must not send to changed contact")) as send:
            result=REAL_DELIVERY(request_result=prepared,context=ctx,payload={},kind="document_upload")
        self.assertFalse(result["success"],result)
        self.assertEqual(result["delivery"]["code"],"recipient_changed")
        send.assert_not_called()
