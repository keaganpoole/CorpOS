"""No-credit integration checks for the real Intercom read handlers."""
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

from .intercom_qa_snapshot import IntercomSnapshot
from .intercom_agent_scope import call_date_bounds


def identifier(n):
    return str(uuid.UUID(int=n))


class IntercomToolParityTests(unittest.TestCase):
    def setUp(self):
        people = [{"id": i, "first_name": "Guest", "last_name": str(i)} for i in range(1, 601)]
        people += [{"id": 601, "first_name": "Alex", "last_name": "Smith", "email": "a@example.test", "phone": "+12075550100"},
                   {"id": 602, "first_name": "Alex", "last_name": "Smith", "email": "b@example.test", "phone": "+12075550101"},
                   {"id": 603, "first_name": "Alex", "last_name": "Smith", "business_id": 99}]
        appointments = [{"id": identifier(1000+i), "person_id": i, "date": "2027-01-06", "time": "10:00", "status": "confirmed", "duration": 30} for i in (1, 601, 602)]
        appointments.append({"id": identifier(2000), "person_id": 601, "business_id": 99, "date": "2027-01-06", "time": "11:00", "status": "confirmed"})
        calls = [{"id": identifier(3000+i), "direction": "inbound", "started_at": "2027-01-06T17:00:00+00:00", "created_at": "2027-01-06T17:00:00+00:00", "summary": "routine", "status": "completed"} for i in range(600)]
        calls[0]["summary"] = "special entrance question"
        calls.append({"id": identifier(4000), "direction": "inbound", "started_at": "2027-01-07T04:59:59+00:00", "created_at": "2027-01-07T04:59:59+00:00", "summary": "special entrance question", "status": "completed"})
        calls.append({"id": identifier(4001), "direction": "inbound", "started_at": "2027-01-07T05:00:00+00:00", "created_at": "2027-01-07T05:00:00+00:00", "summary": "special entrance question", "status": "completed"})
        calls.append({**calls[0], "id": identifier(4002), "business_id": 99})
        snapshot = {"business": {"id": 21, "user_id": "owner", "business_timezone": "America/New_York"},
                    "meta": {"created_at": "2027-01-01T10:00:00-05:00"}, "people": people, "appointments": appointments,
                    "calls": calls, "staff": [], "services": [], "report": {"metrics": {"appointments": []}}}
        self.qa = IntercomSnapshot(snapshot)

    def test_complete_lookup_disambiguates_and_checks_combined_selectors(self):
        out = self.qa.read("lookup_customer", {"name": "Alex Smith"})
        self.assertEqual(out["count"], 2)
        self.assertIsNone(out["person"])
        self.assertTrue(out["ambiguous"])
        exact = self.qa.read("lookup_customer", {"name": "Alex Smith", "phone_number": "2075550101"})
        self.assertEqual(exact["person"]["id"], 602)
        self.assertFalse(self.qa.read("lookup_customer", {"name": "Someone Else", "email": "b@example.test"})["found"])

    def test_name_and_phone_resolve_same_person_as_explicit_id(self):
        fields = {"date": "2027-01-06"}
        exact = self.qa.read("intercom_get_appointments", {**fields, "person_id": "602"})
        using_phone = self.qa.read("intercom_get_appointments", {**fields, "phone": "2075550101"})
        using_name = self.qa.read("intercom_get_appointments", {**fields, "name": "Alex Smith", "email": "b@example.test"})
        self.assertEqual(exact["count"], 1)
        self.assertEqual([a["id"] for a in exact["appointments"]], [a["id"] for a in using_phone["appointments"]])
        self.assertEqual([a["id"] for a in exact["appointments"]], [a["id"] for a in using_name["appointments"]])

    def test_bad_or_ambiguous_selectors_never_expand_to_business_calendar(self):
        for payload in ({"name": "Unmatched"}, {"name": "Alex Smith"}, {"phone": "bad"}, {"person_id": "unknown"}, {"person_id": "0"}, {"appointment_id": "typo"}, {"person_id": "601", "phone": "2075550101"}):
            with self.subTest(payload=payload):
                out = self.qa.read("intercom_get_appointments", payload)
                self.assertEqual(out["appointments"], [])
                self.assertEqual(out["count"], 0)
        self.assertEqual(self.qa.read("intercom_get_appointments", {})["count"], 3)

    def test_call_search_complete_and_day_is_inclusive(self):
        result = self.qa.read("get_call_logs", {"query": "special entrance question", "date_from": "2027-01-06", "date_to": "2027-01-06", "direction": "incoming"})
        self.assertEqual(result["total_count"], 2)
        self.assertEqual({c["id"] for c in result["call_logs"]}, {identifier(3000), identifier(4000)})
        page = self.qa.read("get_call_logs", {"date_from": "2027-01-06", "date_to": "2027-01-06", "limit": 1})
        self.assertEqual(page["total_count"], 601)
        self.assertTrue(page["has_more"])
        self.assertFalse(self.qa.read("get_call_details", {"call_log_id": identifier(4002)})["found"])

    def test_date_bounds_dst_business_local(self):
        a,b,exclusive = call_date_bounds("2027-03-14", "2027-03-14", ZoneInfo("America/New_York"))
        self.assertTrue(exclusive)
        self.assertEqual((b-a).total_seconds(), 23*3600)
        self.assertEqual(a, datetime(2027,3,14,5,tzinfo=timezone.utc))
        with self.assertRaises(ValueError):
            call_date_bounds("2027-03-15", "2027-03-14", ZoneInfo("America/New_York"))

    def test_offline_action_execution_is_impossible(self):
        with self.assertRaises(ValueError):
            self.qa.read("dispatch_call", {"phase": "execute"})

    def test_dispatch_prepare_validates_real_shared_consent_and_identity(self):
        from . import main, intercom_agent_scope as scope
        with patch.object(main,"supabase",self.qa.db):
            body={"person_id":"601", "appointment_id":identifier(1601),"mission":"Ask about appointment"}
            self.assertIsNone(scope.dispatch_preflight(main,self.qa.business,body))
            wrong={**body,"appointment_id":identifier(1602)}
            self.assertEqual(scope.dispatch_preflight(main,self.qa.business,wrong)["error_code"],"appointment_customer_mismatch")
            self.assertEqual(scope.dispatch_preflight(main,self.qa.business,{"mission":"Call Alex","to_phone":"2075550101"})["error_code"],"customer_record_required")
            self.assertEqual(scope.dispatch_preflight(main,self.qa.business,{**body,"to_phone":"2075550101"})["error_code"],"customer_phone_mismatch")
            for person in self.qa.db.tables["people"]:
                if person["id"]==601:person["do_not_call"]=True
            self.assertEqual(scope.dispatch_preflight(main,self.qa.business,body)["error_code"],"customer_call_consent_disabled")

    def test_backend_derived_mock_rejects_unplanned_or_incorrect_result(self):
        from .intercom_qa_snapshot import compile_read_fixtures, verify_read_fixture
        n="intercom_get_appointments"; q={"person_id":"602"}; other={**q,"status":"cancelled"}
        mocks, manifest=compile_read_fixtures(self.qa,[(n,q),(n,other)])
        self.assertEqual(len(mocks[n][0]["parameter_conditions"]),2)
        self.assertIsNone(verify_read_fixture(manifest,n,q,self.qa.read(n,q)))
        self.assertEqual(verify_read_fixture(manifest,n,other,self.qa.read(n,q)),"fixture_response_mismatch")
        self.assertEqual(verify_read_fixture(manifest,n,{**q,"date":"2027-01-08"},self.qa.read(n,q)),"unplanned_arguments")

    def test_real_route_prepare_and_unapproved_execute_never_dispatch(self):
        import asyncio
        from types import SimpleNamespace
        from . import main, intercom_agent_scope as scope
        claims={"channel":"intercom","business_id":21,"intercom_id":"qa","intercom_user_id":"owner"}
        req=SimpleNamespace(state=SimpleNamespace(internal_claims=claims))
        body={"person_id":"601","appointment_id":identifier(1601),"mission":"Ask about visit","phase":"prepare","confirmed":False}
        async def run(data):
            async def parse(_):return data
            with patch.object(main,"supabase",self.qa.db), patch.object(main,"supabase_admin",self.qa.db), patch.object(main,"parse_request_payload",parse), patch.object(main,"resolve_business_context",return_value={"business":self.qa.business,"user_id":"owner"}), patch.object(scope,"authorize",return_value=SimpleNamespace(owner_id="owner")), patch.object(main,"enforce_call_minutes",side_effect=AssertionError("Must not reach execution")), patch.object(main,"internal_tool_secret","qa-only"):
                return await main.legacy_server_tool("intercom-dispatch-call",req)
        offer=asyncio.run(run(body))
        self.assertEqual(offer["consent_stage"],"awaiting_user_reply")
        self.assertFalse(offer["call_dispatched"])
        wrong=asyncio.run(run({**body,"appointment_id":identifier(1602)}))
        self.assertEqual(wrong["error_code"],"appointment_customer_mismatch")
        self.assertFalse(wrong["confirmation_required"])
        bad=asyncio.run(run({**body,"phase":"execute","confirmed":True}))
        self.assertTrue(bad["confirmation_required"])
        self.assertFalse(bad["call_dispatched"])
        bad_date=asyncio.run(run({**body,"scheduled_at":"2027-02-01"}))
        self.assertEqual(bad_date["error_code"],"invalid_schedule")
