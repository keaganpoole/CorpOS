import json
import unittest
from . import intercom_agent_scope as scope


class IntercomDispatchApprovalTests(unittest.TestCase):
    def test_natural_approval_and_material_change(self):
        claims = {"business_id": 22, "intercom_id": "test", "intercom_user_id": "owner"}
        mission = {"person_id": 101, "mission": "Ask whether Jade wants to keep the haircut."}
        def attempt(reply, details=mission):
            offer = scope.dispatch_gate("test-secret", claims, {**details, "phase": "prepare", "confirmed": False})
            history = {"x-elevenlabs-history": True, "entries": [
                {"role": "user", "message": "Can you call Jade?"},
                {"role": "agent", "tool_results": [{"tool_name": "dispatch_call", "result_value": json.dumps(offer)}]},
                {"role": "agent", "message": "Want me to call Jade now?"},
                {"role": "user", "message": reply},
            ]}
            return scope.dispatch_gate("test-secret", claims, {**details, "phase": "execute", "confirmed": True, "provider_turn_history": history})
        for natural in ("Sure, go ahead.", "Sounds good.", "Yep, that works.", "Go for it and tell me what she says."):
            with self.subTest(natural=natural):
                self.assertIsNone(attempt(natural))
        for changed in ("Yeah, go ahead. And tell her to arrive ten minutes early.", "Sure, and tell her it's safe at the desk.", "Hold off.", "Actually, make it tomorrow instead."):
            with self.subTest(changed=changed):
                self.assertTrue(attempt(changed)["confirmation_required"])
        self.assertIsNone(attempt("Sounds good, and tell her to arrive ten minutes early.", {**mission, "mission": mission["mission"] + " Tell her to arrive 10 minutes early."}))

    def test_calendar_counts_complete_only(self):
        rows = [{"date": "2027-01-06"}, {"date": "2027-01-09"}, {"date": "2027-01-16"}]
        out = scope.exact_calendar_counts(rows, 3, 0, "2027-01-01", "2027-01-17")
        self.assertEqual([0, 2, 1], [w["count"] for w in out["calendar_week_counts"]])
        self.assertEqual({}, scope.exact_calendar_counts(rows[:1], 3, 0, "2027-01-01", "2027-01-17"))
        self.assertEqual({}, scope.exact_calendar_counts(rows, 3, 1, "2027-01-01", "2027-01-17"))


if __name__ == "__main__":
    unittest.main()

