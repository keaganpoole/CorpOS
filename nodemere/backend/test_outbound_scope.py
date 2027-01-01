"""Isolated unit coverage for dispatch-bound outbound aliases."""
import copy
import json
import unittest
from types import SimpleNamespace

from . import outbound_scope as scope
from .security import issue_internal_context


class Query:
    def __init__(self, db, table):
        self.db, self.table = db, table
        self.filters = []
        self.maximum = None
        self.values = None

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, key, value):
        self.filters.append(lambda row, key=key, value=value: str(row.get(key)) == str(value))
        return self

    def in_(self, key, values):
        values = set(map(str, values))
        self.filters.append(lambda row, key=key: str(row.get(key)) in values)
        return self

    def limit(self, maximum):
        self.maximum = maximum
        return self

    def update(self, values):
        self.values = values
        return self

    def execute(self):
        rows = [row for row in self.db.rows.get(self.table, []) if all(f(row) for f in self.filters)]
        if self.maximum is not None:
            rows = rows[:self.maximum]
        if self.values:
            for row in rows:
                row.update(copy.deepcopy(self.values))
        return SimpleNamespace(data=copy.deepcopy(rows))


class DB:
    def __init__(self, rows):
        self.rows = rows

    def table(self, table):
        return Query(self, table)


class API:
    internal_tool_secret = "local-test-secret-only"

    def __init__(self):
        self.business = {"id": "business-1", "user_id": "user-1"}
        self.person = {"id": 101, "business_id": "business-1", "user_id": "user-1",
                       "phone": "+12075550101", "email": "one@example.com",
                       "first_name": "Ana", "last_name": "Smith",
                       "stripe_customer_id": "secret-financial-reference",
                       "custom_fields": {"custom_preferred": "A", "custom_old": "x"}}
        self.other = {**self.person, "id": 102, "phone": "+12075550102",
                      "first_name": "Bob", "email": "two@example.com"}
        self.log = {"id": "call-1", "business_id": self.business["id"], "user_id": "user-1",
                    "person_id": 101, "provider_call_sid": "CA-test-one",
                    "conversation_id": "conv-1", "direction": "outgoing", "raw_payload": {}}
        self.supabase_admin = DB({"people": [self.person, self.other],
                                  "call_logs": [self.log],
                                  "appointments": [{"id": "appointment-1", "person_id": 101, "business_id": "business-1"},
                                                   {"id": "appointment-2", "person_id": 102, "business_id": "business-1"}],
                                  "requests": [{"id": "request-1", "business_id": "business-1",
                                                "person_id": 101, "request_type": "document_upload"},
                                               {"id": "request-other", "business_id": "business-1",
                                                "person_id": 102, "request_type": "document_upload"},
                                               {"id": "request-wrong-type", "business_id": "business-1",
                                                "person_id": 101, "request_type": "identity_verification"}]})

    def load_business_by_id(self, business_id):
        return self.business if business_id == self.business["id"] else None

    def load_person_by_id_for_user(self, user_id, person_id):
        return next((row for row in self.supabase_admin.rows["people"]
                     if row["user_id"] == user_id and str(row["id"]) == str(person_id)), None)

    def load_people_schema_types(self, _id, *, strict=True):
        return {"custom_preferred": "text"}

    def build_people_intake_fields(self, _business):
        return [{"key": key, "required": True} for key in ("phone", "first_name", "last_name", "custom_preferred")]

    def is_present_intake_value(self, value):
        return value is not None and bool(str(value).strip())

    def build_phone_match_values(self, value):
        d = scope.contact_digits(value)
        return [d, "+" + d, d[1:]]


def history(*roles):
    return json.dumps({"x-elevenlabs-history": True,
                       "entries": [{"role": role, "message": "spoken"} for role in roles]})


READ = {"recipient_confirmed": True, "conversation_history": history("agent", "user")}
WRITE = {**READ, "confirmed": True, "conversation_history": history("agent", "user", "agent", "user")}


class OutboundScopeTests(unittest.TestCase):
    def setUp(self):
        self.api = API()
        self.claims = {"business_id": self.api.business["id"], "sub": "user-1",
                       **scope.claims_for_dispatch(self.api.person, self.api.person["phone"],
                                                  business=self.api.business, dispatch_id="call-1")}

    def gate(self, tool, payload=None, claims=None):
        return scope.gate(self.api, self.claims if claims is None else claims, tool, payload or {})

    def denied(self, tool, payload=None, claims=None, status=None):
        result, safe = self.gate(tool, payload, claims)
        self.assertIsNotNone(result)
        self.assertFalse(result.get("ok"))
        self.assertEqual({}, safe)
        if status:
            self.assertEqual(status, result["status"])
        return result

    def test_aliases_do_not_change_legacy(self):
        self.assertEqual(("update-person", True), scope.route("outbound-update-person"))
        self.assertEqual(("update-person", False), scope.route("update-person"))
        self.assertEqual(("outbound-payments", False), scope.route("outbound-payments"))

    def test_signed_customer_requires_exact_owner_business_and_dial(self):
        self.assertEqual("101", self.claims["outbound_person"])
        for person, dial in ((self.api.person, self.api.other["phone"]),
                             ({**self.api.person, "business_id": "other"}, self.api.person["phone"]),
                             ({**self.api.person, "user_id": "other"}, self.api.person["phone"])):
            new = scope.claims_for_dispatch(person, dial, business=self.api.business)
            self.assertNotIn("outbound_person", new)
        self.denied("lookup-customer", READ, {"business_id": self.api.business["id"], "sub": "user-1"})
        self.denied("lookup-customer", READ, {**self.claims, "sub": "other"})

    def test_public_no_recipient_confirmation_but_scope_required(self):
        self.assertEqual((None, {"date": "2027-01-02", "service_id": "s"}),
                         self.gate("check-availability", {"date": "2027-01-02", "service_id": "s", "person_id": 102}))
        self.denied("get-services", {}, {})

    def test_pickup_without_actual_recipient_response_is_not_confirmation(self):
        for payload in ({"recipient_confirmed": True},
                        {"recipient_confirmed": "true", "conversation_history": READ["conversation_history"]},
                        {"recipient_confirmed": True, "conversation_history": history("agent", "agent")},
                        {"recipient_confirmed": True, "conversation_history": json.dumps({"entries": [{"role":"user","message":"yes"}]})}):
            self.denied("lookup-customer", payload, status="recipient_confirmation_required")

    def test_lookup_never_returns_other_or_financial_data(self):
        view, safe = self.gate("lookup-customer", READ)
        self.assertEqual(101, view["person"]["id"])
        self.assertEqual({"custom_preferred": "A"}, view["person"]["custom_fields"])
        self.assertNotIn("stripe_customer_id", view["person"])
        self.assertEqual({}, safe)
        for selector in ({"person_id": 102}, {"phone_number": self.api.other["phone"]},
                         {"name": "Bob"}, {"email": self.api.other["email"]}):
            self.denied("lookup-customer", {**READ, **selector})

    def test_existing_record_forces_appt_reads_and_exclusion(self):
        self.assertEqual((None, {"person_id": 101}),
                         self.gate("get-appointments", READ))
        self.denied("get-appointments", {**READ, "person_id": 102})
        self.denied("get-appointments", {**READ, "appointment_id": "appointment-2"})
        self.denied("check-availability", {"exclude_appointment_id": "appointment-1"})
        self.denied("check-availability", {**READ, "exclude_appointment_id": "appointment-2"})
        blocked, safe = self.gate("check-availability", {**READ, "exclude_appointment_id": "appointment-1", "date": "2027-01-02"})
        self.assertIsNone(blocked)
        self.assertEqual("appointment-1", safe["exclude_appointment_id"])

    def test_owned_move_can_retain_staff_and_service_without_copying_ids(self):
        row = self.api.supabase_admin.rows["appointments"][0]
        row.update(staff_id="staff-original", service_id="service-original")
        blocked, safe = self.gate("check-availability", {**READ, "exclude_appointment_id": "appointment-1", "date": "2027-01-02"})
        self.assertIsNone(blocked)
        self.assertEqual("staff-original", safe["staff_id"])
        self.assertEqual("service-original", safe["service_id"])
        blocked, safe = self.gate("check-availability", {**READ, "exclude_appointment_id": "appointment-1", "date": "2027-01-02", "staff_id": "staff-explicit"})
        self.assertIsNone(blocked)
        self.assertEqual("staff-explicit", safe["staff_id"])
        self.denied("check-availability", {**READ, "exclude_appointment_id": "appointment-2", "date": "2027-01-02"})

    def test_writes_need_boolean_and_distinct_action_response(self):
        for payload in ({**READ, "confirmed": True}, {**WRITE, "confirmed": "true"},
                        {**WRITE, "confirmed": False}):
            self.denied("update-person", {**payload, "first_name": "Anne"},
                        status="confirmation_required")
        self.denied("update-person", {**WRITE, "person_id": 102, "first_name": "wrong"})
        self.assertEqual((None, {"first_name": "Anne", "person_id": 101}),
                         self.gate("update-person", {**WRITE, "first_name": "Anne"}))

    def test_name_and_custom_field_updates_are_exact(self):
        self.denied("update-person", {**WRITE, "name": "Anne"}, status="explicit_name_fields_required")
        self.denied("update-person", {**WRITE, "last_name": " "})
        self.denied("update-person", {**WRITE, "custom_fields_json": '{"first_name": "Anne"}'})
        self.denied("update-person", {**WRITE, "custom_fields_json": '{"custom_missing": 1}'})
        self.denied("update-person", {**WRITE, "custom_fields_json": '{"confirmed": true}'})
        self.assertEqual((None, {"person_id": 101, "last_name": "Jones", "custom_preferred": "B"}),
                         self.gate("update-person", {**WRITE, "last_name": "Jones",
                                                    "custom_fields_json": '{"custom_preferred":"B"}'}))

    def test_contact_correction_invalidates_later_private_actions(self):
        blocked, safe = self.gate("update-person", {**WRITE, "email": "new@example.com"})
        self.assertIsNone(blocked)
        self.assertEqual({"person_id": 101, "email": "new@example.com"}, safe)
        self.api.person["email"] = safe["email"]
        self.denied("request-docs", WRITE)
        self.denied("lookup-customer", READ)
        self.assertEqual((None, {}), self.gate("get-services", {}))

    def test_opt_out_only_explicit_current_person(self):
        self.denied("update-person", {**WRITE, "do_not_call": False})
        self.denied("update-person", {**WRITE, "do_not_call": True, "person_id": 102})
        self.assertEqual((None, {"person_id": 101, "do_not_call": True}),
                         self.gate("update-person", {**WRITE, "do_not_call": True}))

    def test_direct_opt_out_does_not_allow_other_changes(self):
        direct = {**READ, "confirmed": True, "direct_request": True, "do_not_call": True}
        self.assertEqual((None, {"person_id": 101, "do_not_call": True}),
                         self.gate("update-person", direct))
        self.denied("update-person", {**direct, "first_name": "Anne"}, status="confirmation_required")

    def test_observed_person_write_checks_real_returned_fields_and_identity(self):
        saved = {"id": 101, "business_id": "business-1", "first_name": "Anne",
                 "custom_fields": {"custom_preferred": "B"}, "phone": "+12075550101"}
        expected = {"first_name": "Anne", "custom_fields": {"custom_preferred": "B"},
                    "phone": "(207) 555-0101", "updated_at": "now"}
        self.assertTrue(scope.observed_person_write([saved], expected, person_id=101, business_id="business-1"))
        for rows in ([], [{**saved, "id": 102}], [{**saved, "business_id": "other"}],
                     [{**saved, "first_name": "Ana"}], [{**saved, "custom_fields": {}}]):
            self.assertFalse(scope.observed_person_write(rows, expected, person_id=101, business_id="business-1"))

    def test_appointment_writes_bind_person_and_existing_original(self):
        blocked, safe = self.gate("create-appointment", {**WRITE, "date": "2027-01-02", "status": "confirmed"})
        self.assertIsNone(blocked)
        self.assertEqual(101, safe["person_id"])
        self.denied("create-appointment", {**WRITE, "person_id": 102})
        self.denied("update-appointment", {**WRITE, "appointment_id": "appointment-2"})
        blocked, safe = self.gate("update-appointment", {**WRITE, "appointment_id": "appointment-1", "status": "cancelled"})
        self.assertIsNone(blocked)
        self.assertEqual("cancelled", safe["status"])
        self.assertNotIn("person_id", safe)

    def test_document_context_is_established_recipient_and_idempotency(self):
        self.denied("request-docs", {**READ, "confirmed": True}, status="confirmation_required")
        self.denied("request-docs", {**WRITE, "recipient_email": "other@example.com"})
        blocked, safe = self.gate("request-docs", WRITE)
        self.assertIsNone(blocked)
        context = scope.document_context(self.api, self.claims, safe, for_create=True)
        self.assertEqual(101, context["person_id"])
        self.assertEqual("outbound", context["metadata"]["direction"])
        self.assertEqual(context["request_id"], scope.document_request_id(self.claims))
        self.assertFalse(scope.document_request_persisted(self.api, self.claims, {"request_id": context["request_id"]}))
        self.api.supabase_admin.rows["requests"].append({"id": context["request_id"],
            "business_id": self.claims["business_id"], "person_id": 101,
            "request_type": "document_upload", "metadata": context["metadata"]})
        self.assertTrue(scope.document_request_persisted(self.api, self.claims, {"request_id": context["request_id"]}))
        self.denied("request-docs", WRITE, status="already_requested")

    def test_docs_status_bound_to_customer_and_request_type(self):
        self.denied("get-docs", {**READ, "request_id": "request-other"})
        self.denied("get-docs", {**READ, "request_id": "request-wrong-type"})
        blocked, safe = self.gate("get-docs", {**READ, "request_id": "request-1"})
        self.assertIsNone(blocked)
        self.assertEqual("request-1", safe["request_id"])

    def test_missing_document_id_resolves_only_unique_owned_request(self):
        blocked, safe = self.gate("get-docs", {**READ, "request_id": ""})
        self.assertIsNone(blocked)
        self.assertEqual("request-1", safe["request_id"])
        self.denied("get-docs", {**READ, "request_id": "request-other"})
        self.denied("get-docs", {})
        self.api.supabase_admin.rows["requests"].append({"id": "request-second", "business_id": "business-1", "person_id": 101, "request_type": "document_upload"})
        self.denied("get-docs", READ)
        blocked, safe = self.gate("get-docs", {**READ, "request_id": "request-second"})
        self.assertIsNone(blocked)
        self.assertEqual("request-second", safe["request_id"])

    def test_transfer_uses_only_actual_bound_call_and_no_repeat(self):
        self.denied("transfer-call", {**WRITE, "conversation_id": "conv-other"})
        self.denied("transfer-call", {**WRITE, "twilio_call_sid": "CA-other"})
        self.denied("transfer-call", {**READ, "confirmed": True}, status="confirmation_required")
        blocked, safe = self.gate("transfer-call", {**READ, "confirmed": True, "direct_request": True})
        self.assertIsNone(blocked)
        self.assertEqual("CA-test-one", safe["twilio_call_sid"])
        self.api.log["raw_payload"]["escalation_transfer"] = {"status": "redirected"}
        self.denied("transfer-call", WRITE, status="already_requested")

    def test_dispatch_without_recipient_but_only_real_linked_log(self):
        blocked, safe = self.gate("report-dispatch-status", {"dispatch_status":"voicemail", "conversation_id":"conv-1"})
        self.assertIsNone(blocked)
        self.assertEqual("call-1", safe["call_log_id"])
        self.denied("report-dispatch-status", {"dispatch_status": "completed"})
        self.denied("report-dispatch-status", {"dispatch_status":"declined", "conversation_id":"conv-other"})
        self.api.log["person_id"] = 102
        self.denied("report-dispatch-status", {"dispatch_status":"busy"})

    def test_unreserved_log_requires_matching_signed_nonce(self):
        claims = {**self.claims}
        claims.pop("outbound_dispatch_id")
        self.denied("report-dispatch-status", {"conversation_id":"conv-1","dispatch_status":"voicemail"}, claims)
        self.api.log["conversation_initiation_data"] = {"dynamic_variables": {
            "secret__nodemere_context": issue_internal_context(self.api.internal_tool_secret,
                self.api.business, claims=claims)}}
        result, safe = self.gate("report-dispatch-status", {"conversation_id":"conv-1","dispatch_status":"voicemail"}, claims)
        self.assertIsNone(result)
        self.assertEqual("call-1", safe["call_log_id"])
        self.denied("report-dispatch-status", {"conversation_id":"conv-1","dispatch_status":"voicemail"},
                    {**claims, "outbound_call": "other"})

    def test_demo_scope_requires_current_generation(self):
        self.api.business.update(is_demo=True, demo_generation="generation-one")
        self.denied("lookup-customer", READ)
        claims = {**self.claims, "demo_generation": "generation-one"}
        view, safe = self.gate("lookup-customer", READ, claims)
        self.assertEqual(101, view["person"]["id"])
        self.denied("lookup-customer", READ, {**claims, "demo_generation": "generation-old"})

    def test_unbound_registration_not_implicitly_enabled(self):
        claims = {"business_id": self.api.business["id"], "sub":"user-1",
                  **scope.claims_for_dispatch({}, "+12075550109", business=self.api.business,
                                            dispatch_id="call-1")}
        self.denied("create-person", {**WRITE, "first_name":"N"}, claims)
        self.denied("create-person", {**WRITE, "first_name":"N"}, self.claims, status="existing_customer")

    def test_explicit_registration_required_fields_and_binding(self):
        claims = {"business_id": self.api.business["id"], "sub":"user-1",
                  **scope.claims_for_dispatch({}, "+12075550109", business=self.api.business,
                                            dispatch_id="call-1", allow_registration=True)}
        self.api.log["person_id"] = None
        missing = self.denied("create-person", {**WRITE, "first_name":"N"}, claims, status="missing_intake_fields")
        self.assertIn("last_name", missing["missing_intake_fields"])
        self.denied("create-person", {**WRITE, "phone":"+12075550102", "first_name":"N",
                                    "last_name":"M", "custom_preferred":"B"}, claims)
        blocked, safe = self.gate("create-person", {**WRITE, "first_name":"N", "last_name":"M",
                                                    "custom_preferred":"B"}, claims)
        self.assertIsNone(blocked)
        created = {**safe, "id": 109, "business_id": self.api.business["id"], "user_id":"user-1"}
        self.api.supabase_admin.rows["people"].append(created)
        self.assertTrue(scope.bind_new_registration(self.api, claims, self.api.business, created))
        result, safe = self.gate("create-appointment", WRITE, claims)
        self.assertIsNone(result)
        self.assertEqual(109, safe["person_id"])
        self.denied("create-person", WRITE, claims, status="existing_customer")


if __name__ == "__main__":
    unittest.main()
