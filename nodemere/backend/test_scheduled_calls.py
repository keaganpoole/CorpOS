import asyncio
import sys
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException

from backend.scheduled_calls import ScheduledCalls, at_local_time, business_clock_variables, inbound_calendar_variables, next_occurrence, outcome, resolve_intercom_schedule
from backend.update_intercom_scheduled_calls import IMMEDIATE, update_dispatch_prompt, update_dispatch_tool


@pytest.mark.parametrize(("flag", "expected"), [("true", True), ("false", False), ("", False)])
def test_tasks_dispatch_uses_its_own_switch(monkeypatch, flag, expected):
    service = ScheduledCalls(None, load_business=None, load_person=None, dispatch=None)
    monkeypatch.setenv("NODEMERE_SCHEDULED_CALLS", flag)
    assert service.enabled() is expected


def test_intercom_relative_schedule_uses_server_time_in_business_timezone():
    now = datetime(2026, 12, 5, 21, 41, 24, tzinfo=timezone.utc)
    scheduled = resolve_intercom_schedule({"scheduled_in_minutes": 10}, ZoneInfo("America/New_York"), now=now)
    assert scheduled == datetime(2026, 12, 5, 16, 51, 24, tzinfo=ZoneInfo("America/New_York"))


def test_intercom_schedule_rejects_both_absolute_and_relative_times():
    with pytest.raises(HTTPException, match="either a relative delay or a date and time"):
        resolve_intercom_schedule({"scheduled_in_minutes": 10, "scheduled_at": "2026-12-05T17:00:00"},
                                  ZoneInfo("America/New_York"))


@pytest.mark.parametrize("minutes", [0, -1, 10081, 1.5, True])
def test_intercom_relative_schedule_rejects_invalid_delays(minutes):
    with pytest.raises(HTTPException):
        resolve_intercom_schedule({"scheduled_in_minutes": minutes}, ZoneInfo("America/New_York"))


def test_intercom_absolute_schedule_remains_business_local():
    scheduled = resolve_intercom_schedule(
        {"scheduled_at": "2026-12-06T14:00:00-05:00"}, ZoneInfo("America/New_York"))
    assert scheduled == datetime(2026, 12, 6, 14, 0, tzinfo=ZoneInfo("America/New_York"))


def test_intercom_session_clock_uses_business_timezone_and_current_timestamp():
    now = datetime(2026, 12, 5, 21, 41, 24, tzinfo=timezone.utc)
    assert business_clock_variables({"business_timezone": "America/New_York"}, now=now) == {
        "business_local_now": "2026-12-05T16:41:24-05:00",
        "business_timezone": "America/New_York",
    }


def test_inbound_calendar_handles_year_boundary_and_missing_timezone():
    now = datetime(2027, 1, 1, 2, 0, tzinfo=timezone.utc)
    assert inbound_calendar_variables({"business_timezone": "America/New_York"}, now=now) == {
        "business_local_now": "2026-12-31T21:00:00-05:00",
        "business_timezone": "America/New_York",
    }
    assert inbound_calendar_variables({"business_timezone": "Asia/Tokyo"}, now=now)["business_local_now"] == "2027-01-01T11:00:00+09:00"
    for b in ({}, {"business_timezone": "bad-zone"}):
        assert inbound_calendar_variables(b, now=now) == {"business_local_now": "", "business_timezone": ""}


def test_recurring_calls_preserve_business_wall_time_across_daylight_saving():
    task = {"repeat_rule": "weekly", "time_zone": "America/New_York", "wall_time": "2026-03-01T09:00:00"}
    wall, due = next_occurrence(task, datetime(2026, 3, 1, 14, tzinfo=timezone.utc))
    assert wall == datetime(2026, 3, 8, 9)
    assert due == datetime(2026, 3, 8, 13, tzinfo=timezone.utc)


def test_invalid_wall_time_and_recurrence_skip_the_spring_forward_gap():
    zone = ZoneInfo("America/New_York")
    assert at_local_time(datetime(2026, 3, 8, 2, 30), zone) is None
    task = {"repeat_rule": "daily", "time_zone": zone.key, "wall_time": "2026-03-07T02:30:00"}
    assert next_occurrence(task, datetime(2026, 3, 7, 8, tzinfo=timezone.utc))[0] == datetime(2026, 3, 9, 2, 30)


def test_ambiguous_fall_back_time_selects_the_first_occurrence():
    wall = datetime(2026, 11, 1, 1, 30)
    assert at_local_time(wall, ZoneInfo("America/New_York")) == datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc)


@pytest.mark.parametrize(("provider_status", "provider_outcome", "expected"), [
    ("in-progress", None, "in_progress"),
    ("done", "human_answered", "completed"),
    ("completed", "no_answer", "unanswered"),
    ("completed", "voicemail", "unanswered"),
    ("failed", None, "failed"),
    ("dispatch-unknown", None, "unconfirmed"),
])
def test_provider_acceptance_is_separate_from_the_final_outcome(provider_status, provider_outcome, expected):
    assert outcome({"state": "starting"}, {"status": provider_status, "outcome": provider_outcome})[0] == expected


def test_crash_after_claim_is_unconfirmed_and_cannot_be_retried():
    task = {"state": "starting", "claim_time": "2026-12-05T15:00:00+00:00"}
    assert outcome(task, now=datetime(2026, 12, 5, 15, 3, tzinfo=timezone.utc))[0] == "unconfirmed"


def test_intercom_change_preserves_immediate_inputs_and_unrelated_prompt_text():
    tool = {"name": "dispatch_call", "api_schema": {
        "url": "https://example.test/api/tools/dispatch_call", "request_body_schema": {
            "required": ["mission", "to_phone"],
            "properties": {"mission": {"type": "string"}, "to_phone": {"type": "string"}},
        },
    }}
    changed = update_dispatch_tool(tool)
    schema = changed["api_schema"]["request_body_schema"]
    assert schema["required"] == ["mission", "to_phone"]
    assert set(schema["properties"]) == {"mission", "to_phone", "scheduled_at", "scheduled_in_minutes", "repeat", "task_title"}
    assert schema["properties"]["scheduled_in_minutes"]["type"] == "integer"
    assert "scheduled_at" not in tool["api_schema"]["request_body_schema"]["properties"]
    prompt = update_dispatch_prompt("Start.\n" + IMMEDIATE + "\nEnd.")
    assert prompt.startswith("Start.\n") and prompt.endswith("\nEnd.")
    assert update_dispatch_prompt(prompt) == prompt


@pytest.mark.parametrize(("status", "accepted", "unknown"), [
    (200, True, False),
    (400, False, False),
    (408, False, True),
    (503, False, True),
    (None, False, True),
])
def test_outbound_executor_calls_provider_once_and_preserves_the_attempt_binding(monkeypatch, status, accepted, unknown):
    from backend import scenario_engine

    database = MagicMock()
    executor = scenario_engine.ScenarioActionExecutor(database, {}, "http://127.0.0.1")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "synthetic-key")
    monkeypatch.setenv("ELEVENLABS_AGENT_ID_OUTBOUND", "synthetic-agent")
    monkeypatch.setitem(sys.modules, "backend.config", SimpleNamespace(internal_tool_secret="synthetic-token-secret"))
    monkeypatch.setattr(executor, "_find_elevenlabs_phone_number_id_for_business", lambda _: "synthetic-caller-id")
    monkeypatch.setattr(executor, "_add_person_custom_dynamic_variables", lambda *_: None)
    monkeypatch.setattr(executor, "_get_receptionist_personality_type", lambda _: "")

    def provider(*_, **kwargs):
        variables = kwargs["json"]["conversation_initiation_client_data"]["dynamic_variables"]
        assert variables["scheduled_call"] is True
        assert variables["call_log_id"] == "test-attempt"
        assert kwargs["json"]["to_number"] == "+16125550148"
        if status is None:
            raise scenario_engine.requests.Timeout
        return SimpleNamespace(ok=status == 200, status_code=status, text="synthetic",
                               json=lambda: {"conversation_id": "synthetic-conversation", "callSid": "synthetic-sid"})

    mock_provider = MagicMock(side_effect=provider)
    monkeypatch.setattr(scenario_engine.requests, "post", mock_provider)
    result = asyncio.run(executor._call_customer(
        {"id": "scheduled-call", "actionConfig": {"main_content": "Return the customer's inquiry."}},
        {"business": {"id": 1, "user_id": "test-owner"}, "customer": {"phone": "+16125550148"},
         "_scheduled_call_log_id": "test-attempt"},
    ))
    assert result["success"] is accepted
    assert bool(result.get("dispatch_unknown")) is unknown
    mock_provider.assert_called_once()
    if accepted:
        database.table.return_value.update.return_value.eq.return_value.eq.assert_called_with("status", "dispatching")
        database.table.return_value.insert.assert_not_called()


@pytest.mark.parametrize("frequency", ["once", "weekly"])
def test_failed_scenario_occurrence_is_never_rescheduled_for_the_same_time(frequency):
    from backend.scenario_engine import ScenarioEngine

    database = MagicMock()
    engine = ScenarioEngine(database, {}, "http://127.0.0.1")
    table = database.table.return_value
    config = {"frequency": frequency}
    table.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
        {"id": "scenario", "status": "active", "schedule_config": config},
    ]
    engine._scenario_has_no_trigger = lambda _: True
    next_week = datetime(2030, 1, 8, 12, tzinfo=timezone.utc)
    engine._calculate_next_run_at = lambda *args, **kwargs: next_week
    captured = {}

    async def fail_run(*args, **kwargs):
        captured.update(kwargs)
        return {"ok": True, "result": {"success": False, "error": "Step failed"}}

    engine.trigger_scenario = fail_run
    current_run = "2030-01-01T12:00:00+00:00"
    result = asyncio.run(engine._run_scheduled_job({
        "id": "job", "scenario_id": "scenario", "next_run_at": current_run, "schedule_config": config,
    }))
    assert not result["ok"]
    assert captured["event_key"] == f"scheduled:job:{current_run}"
    patch = table.update.call_args.args[0]
    assert patch["last_error"] == "Step failed"
    assert patch["status"] == ("active" if frequency == "weekly" else "failed")
    if frequency == "weekly":
        assert patch["next_run_at"] == next_week.isoformat()
