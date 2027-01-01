"""Outbound dispatch regressions with a stale snapshot and mocked provider.

The actual ScenarioActionExecutor entry point is exercised against the
in-memory Drop-in database. Nothing is dialed or sent.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend import config, test_drop_ins
from backend.security import verify_internal_context


class OutboundDispatchTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_drop_ins.ProviderDispatchTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.person = self.fixture.db.data["people"][0]
        self.person.update(user_id=test_drop_ins.OWNER,
                           first_name="Test", last_name="Customer",
                           email="customer@example.invalid", phone="+12025550101",
                           do_not_call=False)
        # Dispatch context is a previously captured record, not a reference
        # to the current database row. Changes in the CRM must take effect.
        self.fixture.context["person"] = self.person.copy()
        self.fixture.context["customer"] = self.person.copy()
        self.fixture.stack.enter_context(patch.object(config, "internal_tool_secret", "synthetic-dispatch-signing-key"))
        self.fixture.stack.enter_context(patch.object(self.fixture.executor, "_get_people_custom_schema", return_value={}))

    def call(self):
        # A mock is mandatory even in the expected negative paths. Failing
        # tests cannot accidentally initiate a call to a real phone number.
        with patch("backend.scenario_engine.requests.post", return_value=SimpleNamespace(
                ok=True, json=lambda: {"conversation_id": "fixture-conversation", "callSid": "fixture-sid"})) as provider:
            result = self.fixture.execute()
        return result, provider

    def test_stale_destination_and_current_opt_out_not_dispatched(self):
        self.person.update(phone="+12025550102", do_not_call=True)
        result, provider = self.call()
        self.assertFalse(result["success"], result)
        self.assertFalse(result.get("dispatch_unknown", False))
        provider.assert_not_called()
        self.assertNotIn("conversation_id", self.fixture.db.data["call_logs"][0])

    def test_missing_current_selected_customer_not_dispatched(self):
        self.fixture.db.data["people"].clear()
        result, provider = self.call()
        self.assertFalse(result["success"], result)
        self.assertFalse(result.get("dispatch_unknown", False))
        provider.assert_not_called()

    def test_current_opt_out_blocks_matching_destination_despite_stale_snapshot(self):
        self.person["do_not_call"] = True
        result, provider = self.call()
        self.assertFalse(result["success"], result)
        self.assertIn("Do Not Call", result["error"])
        provider.assert_not_called()

    def test_positive_current_customer_binds_both_modern_and_payment_scope(self):
        self.person["first_name"] = "Current"
        result, provider = self.call()
        self.assertTrue(result["success"], result)
        provider.assert_called_once()
        wire = provider.call_args.kwargs["json"]
        self.assertEqual(wire["to_number"], self.person["phone"])
        variables = wire["conversation_initiation_client_data"]["dynamic_variables"]
        self.assertEqual(variables["customer_first_name"], "Current")
        claims = verify_internal_context("synthetic-dispatch-signing-key", variables["secret__nodemere_context"])
        self.assertIs(claims["outbound_scope"], True)
        self.assertEqual(claims["business_id"], "1")
        self.assertEqual(claims["outbound_person"], str(self.person["id"]))
        self.assertEqual(claims["payment_person"], claims["outbound_person"])
        self.assertEqual(claims["outbound_dispatch_id"], self.fixture.log_id)
        self.assertTrue(claims["outbound_call"])
        self.assertTrue(claims["payment_call"])
        self.assertEqual(self.fixture.db.data["call_logs"][0]["conversation_id"], "fixture-conversation")


if __name__ == "__main__":
    unittest.main()
