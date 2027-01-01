"""Modern outbound scheduling guard regressions (no provider/DB I/O)."""
import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from backend import outbound_booking as b

SERVICE = "11111111-1111-4111-8111-111111111111"
STAFF = "22222222-2222-4222-8222-222222222222"
APPT = "33333333-3333-4333-8333-333333333333"
OTHER = "44444444-4444-4444-8444-444444444444"
SLOT = {"date": "2030-01-08", "time": "14:00", "duration": 90}
NEW = {**SLOT, "person_id": 7, "service_id": SERVICE, "staff_id": STAFF,
       "status": "confirmed"}
EXISTING = {**NEW, "id": APPT, "business_id": 21}


class OutboundBookingTests(unittest.TestCase):
    def test_weekday_is_derived_from_exact_local_date(self):
        self.assertEqual("Tuesday", b.with_weekday({"date": "2027-03-09"})["weekday"])
        self.assertEqual("Monday", b.with_weekday({"date": "2027-03-15", "weekday": "Saturday"})["weekday"])
        self.assertNotIn("weekday", b.with_weekday({"date": "2027-02-30"}))

    def test_availability_catalog_identifier_and_optional_exact_time(self):
        self.assertIsNone(b.availability_error({**SLOT, "service_id": SERVICE}))
        self.assertIsNone(b.availability_error({"date": SLOT["date"], "service_id": SERVICE}))
        for patch in ({"service_id": None}, {"service_id": "Haircut"},
                      {"staff_id": "Alex"}, {"exclude_appointment_id": APPT[:-1]},
                      {"date": "tomorrow"}, {"date": "2030-02-30"},
                      {"time": "2 PM"}, {"time": "25:00"},
                      {"duration": True}, {"duration": "60.5"}):
            with self.subTest(patch=patch):
                self.assertFalse(b.availability_error({**SLOT, "service_id": SERVICE, **patch})["ok"])

    def test_create_requires_exact_customer_service_staff_status_and_slot(self):
        self.assertIsNone(b.create_error(NEW))
        for patch in ({"person_id": "7"}, {"person_id": True}, {"person_id": None},
                      {"service_id": "Haircut"}, {"service_id": None},
                      {"staff_id": STAFF[:-1]}, {"staff_id": "Kaitlyn"},
                      {"status": "completed"}, {"status": None}, {"status": "cancelled"},
                      {"date": "January 8"}, {"time": "2p"}, {"duration": False},
                      {"duration": 0}, {"duration": "60.0"}, {"business_id": 99},
                      {"receptionist_id": 7}, {"service_name": "Other"}):
            with self.subTest(patch=patch):
                self.assertFalse(b.create_error({**NEW, **patch})["ok"])
        self.assertIsNone(b.create_error({**NEW, "status": "pending"}))

    def test_update_cancellation_does_not_require_future_slot(self):
        self.assertIsNone(b.update_error({"appointment_id": APPT, "status": "cancelled"}, EXISTING))
        for patch in ({"status": "missed"}, {"status": "completed"}, {"status": "cancel"},
                      {"date": "2030-01-08"}, {"person_id": 19}, {"staff_id": OTHER}):
            with self.subTest(patch=patch):
                self.assertFalse(b.update_error({"appointment_id": APPT, "status": "cancelled", **patch}, EXISTING)["ok"])
        self.assertIsNone(b.update_error({"appointment_id": APPT, "notes": "Client requests quiet appointment."}, EXISTING))
        self.assertFalse(b.update_error({"appointment_id": APPT, "notes": "   "}, EXISTING)["ok"])
        self.assertTrue(b.observed_write([{**EXISTING, "notes": "Client requests quiet appointment."}], {"notes": "Client requests quiet appointment.", "status": "confirmed"}, appointment_id=APPT))
        self.assertFalse(b.observed_write([{**EXISTING, "notes": "cancel"}], {"status": "cancelled"}, appointment_id=APPT))

    def test_update_uses_exact_existing_id_and_rejects_ownership_changes(self):
        for patch in ({"appointment_id": APPT[:-1]}, {"appointment_id": OTHER},
                      {"appointment_id": None}, {"staff_id": "Alex"}, {"service_id": SERVICE[:-1]},
                      {"time": "tomorrow"}, {"date": "2030-02-30"}, {"duration": True},
                      {"person_id": 7}, {"receptionist_id": 43}):
            with self.subTest(patch=patch):
                self.assertFalse(b.update_error({"appointment_id": APPT, "time": "15:30", **patch}, EXISTING)["ok"])
        self.assertIsNone(b.update_error({"appointment_id": APPT, "date": "2030-01-09", "time": "15:30"}, EXISTING))

    def test_terminal_records_cannot_be_reactivated(self):
        for status in ("cancelled", "completed", "missed", ""):
            self.assertFalse(b.update_error({"appointment_id": APPT, "status": "confirmed"}, {**EXISTING, "status": status})["ok"])
        self.assertIsNone(b.update_error({"appointment_id": APPT, "status": "confirmed"}, {**EXISTING, "status": "pending"}))
        self.assertTrue(b.needs_schedule_recheck("pending", "confirmed", False))
        self.assertTrue(b.needs_schedule_recheck("confirmed", "confirmed", True))
        self.assertFalse(b.needs_schedule_recheck("confirmed", "cancelled", False))
        self.assertFalse(b.needs_schedule_recheck("confirmed", "confirmed", False))
        self.assertFalse(b.update_error({"appointment_id": APPT, "status": "pending"}, EXISTING)["ok"])

    def test_exclusion_must_match_live_appointment_owner(self):
        self.assertTrue(b.owns_exclusion(APPT, EXISTING, business_id=21, person_id=7))
        for record, business, person in [(EXISTING, 21, 8), (EXISTING, 99, 7),
                                         ({**EXISTING, "status": "cancelled"}, 21, 7),
                                         ({**EXISTING, "id": OTHER}, 21, 7)]:
            self.assertFalse(b.owns_exclusion(APPT, record, business_id=business, person_id=person))
        self.assertFalse(b.owns_exclusion(APPT, EXISTING, business_id=21, person_id=None))

    def test_business_timezone_and_year_rollover(self):
        utcnow = datetime(2027, 1, 1, 2, 0, tzinfo=timezone.utc)
        now = b.business_now({"business_timezone": "America/New_York"}, now=utcnow)
        self.assertEqual(now.date().isoformat(), "2026-12-31")
        self.assertTrue(b.future_slot({"date": "2027-01-01", "time": "00:00", "duration": 30}, now))
        self.assertTrue(b.future_slot({"date": "2026-12-31", "time": "22:00", "duration": 30}, now))
        self.assertFalse(b.future_slot({"date": "2026-12-31", "time": "20:59", "duration": 30}, now))
        self.assertFalse(b.future_slot({"date": "2026-12-30", "time": None, "duration": 30}, now))
        self.assertIsNone(b.business_now({}))
        self.assertIsNone(b.business_now({"business_timezone": "invalid/location"}))
        self.assertFalse(b.future_slot(SLOT, None))

    def test_dst_impossible_ambiguous_and_duration_mismatch(self):
        zone = ZoneInfo("America/New_York")
        now = datetime(2027, 3, 13, 12, tzinfo=zone)
        self.assertFalse(b.future_slot({"date": "2027-03-14", "time": "02:15", "duration": 30}, now))
        self.assertFalse(b.future_slot({"date": "2027-03-14", "time": "01:30", "duration": 90}, now))
        self.assertTrue(b.future_slot({"date": "2027-03-14", "time": "03:15", "duration": 30}, now))
        now = datetime(2027, 11, 6, 12, tzinfo=zone)
        self.assertFalse(b.future_slot({"date": "2027-11-07", "time": "01:15", "duration": 30}, now))
        self.assertTrue(b.future_slot({"date": "2027-11-07", "time": "02:15", "duration": 30}, now))

    def test_cancellation_notice_is_actual_elapsed_time_not_a_guessed_fee(self):
        business = {"business_timezone": "America/New_York"}
        now = datetime(2026, 12, 31, 12, tzinfo=ZoneInfo("America/New_York"))
        settings = {"cancellation_window_hours": 24}
        long_notice = b.notice_until_appointment({"date": "2027-01-14", "time": "12:00:00"}, business, settings, now=now)
        self.assertEqual(long_notice["seconds_until_start"], 14 * 24 * 3600)
        self.assertFalse(long_notice["within_notice_window"])
        self.assertNotIn("fee", long_notice)
        self.assertTrue(b.notice_until_appointment({"date": "2027-01-01", "time": "11:59"}, business, settings, now=now)["within_notice_window"])
        self.assertFalse(b.notice_until_appointment({"date": "2027-01-01", "time": "12:00"}, business, settings, now=now)["within_notice_window"])
        unknown = b.notice_until_appointment(SLOT, business, now=now)
        self.assertNotIn("within_notice_window", unknown)
        self.assertNotIn("within_notice_window", b.notice_until_appointment(SLOT, business, {"cancellation_window_hours": "bad"}, now=now))
        self.assertIsNone(b.notice_until_appointment(SLOT, {}, now=now))
        self.assertTrue(b.notice_until_appointment({"date": "2026-12-31", "time": "11:59"}, business, settings, now=now)["past_or_started"])

    def test_staff_and_business_hours_must_be_known(self):
        self.assertTrue(b.staff_window_known({"enabled": True, "open": "09:00", "close": "17:00"}))
        self.assertTrue(b.staff_window_known({"open": "16:00", "close": "24:00"}))
        for window in (None, {}, {"open": "09:00", "close": "abc"}, {"open": "17:00", "close": "09:00"},
                       {"enabled": False, "open": "09:00", "close": "17:00"}):
            self.assertFalse(b.staff_window_known(window))
        self.assertTrue(b.business_window_known({"enabled": True, "start_minutes": 540, "end_minutes": 1020}))
        for window in (None, {}, {"enabled": True, "start_minutes": None, "end_minutes": 90},
                       {"enabled": False, "start_minutes": 540, "end_minutes": 1020}):
            self.assertFalse(b.business_window_known(window))

    def test_optional_explicit_business_policy(self):
        self.assertEqual(b.policy_error("confirmed", {"auto_confirm_appointments": False}, creation=True)["status"], "approval_required")
        self.assertIsNone(b.policy_error("pending", {"auto_confirm_appointments": False}, creation=True))
        self.assertIsNone(b.policy_error("confirmed", {"auto_confirm_appointments": False}, creation=False))
        self.assertIsNone(b.policy_error("confirmed", {}, creation=True))
        self.assertFalse(b.policy_error("cancelled", {"allow_cancellations": False})["ok"])

    def test_write_result_requires_matching_observed_row(self):
        self.assertTrue(b.observed_write([{**EXISTING, "time": "14:00:00"}], NEW, appointment_id=APPT))
        self.assertTrue(b.observed_write([{**EXISTING, "status": "cancelled"}], {"status": "cancelled"}, appointment_id=APPT))
        for rows in (None, [], [EXISTING, EXISTING], [{**EXISTING, "id": OTHER}],
                     [{**EXISTING, "time": "14:30"}], [{**EXISTING, "staff_id": OTHER}],
                     [{**EXISTING, "duration": 60}], [{**EXISTING, "status": "pending"}]):
            self.assertFalse(b.observed_write(rows, NEW, appointment_id=APPT))
        self.assertFalse(b.observed_write([EXISTING], {"status": "cancelled"}, appointment_id=APPT))


class OutboundBookingRouteTests(unittest.TestCase):
    """Exercise shared server-tool calendar routes with a fake DB.

    Scope/recipient/consent tests are separate; stub only the scope gate here so
    failures in slot validation, status, exact IDs and readback are isolated.
    """
    def setUp(self):
        from backend import main
        from backend.test_inbound_auth import Database, Query
        from copy import deepcopy
        from unittest.mock import patch
        from contextlib import ExitStack

        self.main = main
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)

        class AppointmentQuery(Query):
            def insert(self, row):
                row = deepcopy(row)
                if self.name == "appointments":
                    row.setdefault("id", APPT)
                return super().insert(row)

        class BookingDB(Database):
            def table(self, name):
                return AppointmentQuery(self, name)

        days = {day: {"enabled": True, "open": "09:00", "close": "17:00"}
                for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")}
        self.business = {"id": 21, "user_id": "owner", "business_timezone": "America/New_York",
                         "business_hours": deepcopy(days)}
        self.service = {"id": SERVICE, "business_id": 21, "duration_minutes": 90, "name": "Haircut", "is_active": True}
        self.staff = {"id": STAFF, "business_id": 21, "full_name": "Alex", "is_active": True,
                      "staff_type": "team_member", "working_hours": days}
        self.db = BookingDB({"people": [{"id": 7, "business_id": 21}], "staff": [self.staff],
                             "services": [self.service], "appointments": [], "account_settings": []})
        for name, value in (("supabase", self.db), ("supabase_admin", self.db),
                            ("outbound_scope", __import__("backend.outbound_scope", fromlist=["gate"])),
                            ("resolve_business_context", lambda *_a, **_k: {"business": self.business, "user_id": "owner"}),
                            ("gate_intercom_write", lambda *_a, **_k: None),
                            ("emit_scenario_trigger", lambda *_a, **_k: None),
                            ("emit_appointment_change_triggers", lambda *_a, **_k: None),
                            ("record_intercom_write_action", lambda *_a, **_k: None)):
            self.stack.enter_context(patch.object(main, name, value, create=True))

    def tool(self, name, body):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import patch
        from backend import outbound_scope
        async def payload(_request):
            return {**body, "confirmed": True, "recipient_confirmed": True}
        def gate(_api, _claims, _name, data):
            return None, data
        claims = {"outbound_scope": True, "outbound_call": "55555555-5555-4555-8555-555555555555", "sub": "owner", "business_id": "21", "outbound_person": 7}
        with patch.object(self.main, "parse_request_payload", payload), \
             patch.object(outbound_scope, "gate", gate):
            return asyncio.run(self.main.legacy_server_tool(
                f"outbound-{name}", SimpleNamespace(state=SimpleNamespace(internal_claims=claims))))

    def test_exact_availability_and_booking_use_catalog_duration(self):
        # 90-minute haircut at 14:00 overlaps an existing 15:00 appointment.
        self.db.data["appointments"].append({**EXISTING, "id": OTHER, "person_id": 8,
                                             "time": "15:00", "duration": 30})
        availability = {"service_id": SERVICE, "staff_id": STAFF, **SLOT}
        result = self.tool("check-availability", {**availability, "duration": 15})
        self.assertFalse(result["available"], result)
        self.assertEqual(result["requested"]["duration"], 90)
        self.assertFalse(self.tool("create-appointment", {**NEW, "duration": 15})["ok"])
        self.assertFalse(self.tool("create-appointment", NEW)["ok"])
        self.assertEqual(len(self.db.data["appointments"]), 1)
        result = self.tool("create-appointment", {**NEW, "time": "13:00", "status": "pending"})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["appointment"]["time"], "13:00")
        self.assertEqual(result["appointment"]["duration"], 90)
        self.assertEqual(result["appointment"]["staff_id"], STAFF)
        self.assertEqual(result["appointment"]["status"], "pending")

    def test_confirmation_rechecks_existing_slot_and_cancellation_is_status_change(self):
        self.db.data["appointments"].extend([{**EXISTING, "status": "pending"},
                                             {**EXISTING, "id": OTHER, "person_id": 8}])
        result = self.tool("update-appointment", {"appointment_id": APPT, "status": "confirmed"})
        self.assertFalse(result["ok"], result)
        self.assertEqual(self.db.data["appointments"][0]["status"], "pending")
        # Real cancellation changes status regardless of overlap; no other row changes.
        result = self.tool("update-appointment", {"appointment_id": APPT, "status": "cancelled"})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["appointment"]["status"], "cancelled")
        self.assertEqual(self.db.data["appointments"][0]["status"], "cancelled")
        self.assertEqual(self.db.data["appointments"][1]["status"], "confirmed")
        self.assertFalse(self.tool("update-appointment", {"appointment_id": APPT, "status": "confirmed"})["ok"])

    def test_reschedule_wrong_identifier_fails_and_valid_id_excludes_self(self):
        self.db.data["appointments"].append(dict(EXISTING))
        for bad in (APPT[:-1], OTHER):
            result = self.tool("update-appointment", {"appointment_id": bad, "time": "14:30"})
            self.assertFalse(result["ok"], result)
        result = self.tool("update-appointment", {"appointment_id": APPT, "time": "14:30"})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["appointment"]["time"], "14:30")
        self.assertEqual(result["appointment"]["duration"], 90)

    def test_missing_staff_hours_and_wrong_staff_fail(self):
        self.staff["working_hours"] = {}
        self.assertFalse(self.tool("check-availability", {"service_id": SERVICE, "staff_id": STAFF, **SLOT})["available"])
        self.assertFalse(self.tool("create-appointment", NEW)["ok"])
        self.assertFalse(self.tool("create-appointment", {**NEW, "staff_id": OTHER})["ok"])
        self.assertEqual(self.db.data["appointments"], [])


if __name__ == "__main__":
    unittest.main()
