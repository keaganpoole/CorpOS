"""Offline Intercom QA fixtures using the actual shared read handlers.

No live credentials, network calls, or dispatch execution. A captured, isolated
business snapshot supplies the records; an unsupported query fails closed.
"""
from __future__ import annotations

import asyncio
import copy
import json
from contextlib import ExitStack
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch


READ_TOOLS = {
    "lookup_customer": "intercom-lookup-customer",
    "intercom_get_appointments": "intercom-get-appointments",
    "check_availability": "intercom-check-availability",
    "get_docs": "intercom-get-docs",
    "get_call_logs": "intercom-get-call-logs",
    "get_call_details": "intercom-get-call-details",
    "get_reports": "intercom-get-reports",
    "get_staff": "intercom-get-staff",
    "get_business_info": "intercom-get-business-info",
    "get_services": "intercom-get-services",
}


def _same(a, b):
    return str(a).casefold() == str(b).casefold()


def _cmp(value):
    if isinstance(value, str) and "T" in value:
        try:
            instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return instant.astimezone(timezone.utc) if instant.tzinfo else instant.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return value


class SnapshotQuery:
    def __init__(self, rows):
        self.rows = rows
        self.filters = []
        self.orders = []
        self.fields = "*"
        self.want_count = False
        self.offset = 0
        self.maximum = 1000  # mirror PostgREST's default maximum

    def select(self, fields="*", *, count=None):
        self.fields, self.want_count = fields, count == "exact"
        return self

    def eq(self, key, value):
        self.filters.append(lambda row: _same(row.get(key), value))
        return self

    def neq(self, key, value):
        self.filters.append(lambda row: not _same(row.get(key), value))
        return self

    def in_(self, key, values):
        self.filters.append(lambda row: any(_same(row.get(key), value) for value in values))
        return self

    def ilike(self, key, value):
        needle = str(value).strip("%").casefold()
        self.filters.append(lambda row: needle in str(row.get(key) or "").casefold())
        return self

    def gte(self, key, value):
        self.filters.append(lambda row: row.get(key) is not None and _cmp(row[key]) >= _cmp(value))
        return self

    def lte(self, key, value):
        self.filters.append(lambda row: row.get(key) is not None and _cmp(row[key]) <= _cmp(value))
        return self

    def lt(self, key, value):
        self.filters.append(lambda row: row.get(key) is not None and _cmp(row[key]) < _cmp(value))
        return self

    def order(self, key, desc=False):
        self.orders.append((key, desc))
        return self

    def limit(self, number):
        self.maximum = min(int(number), 1000)
        return self

    def range(self, start, end):
        self.offset = int(start)
        self.maximum = min(int(end) - int(start) + 1, 1000)
        return self

    def execute(self):
        rows = [row for row in self.rows if all(f(row) for f in self.filters)]
        for key, desc in reversed(self.orders):
            rows.sort(key=lambda row: (row.get(key) is not None, _cmp(row.get(key)) if row.get(key) is not None else ""), reverse=desc)
        page = rows[self.offset:self.offset + self.maximum]
        if self.fields != "*":
            page = [{key: row.get(key) for key in self.fields.split(",")} for row in page]
        return SimpleNamespace(data=copy.deepcopy(page), count=len(rows) if self.want_count else None)


class SnapshotDB:
    def __init__(self, tables):
        self.tables = copy.deepcopy(tables)

    def table(self, name):
        if name not in self.tables:
            raise RuntimeError("Uncaptured QA table: " + name)
        return SnapshotQuery(self.tables[name])


class IntercomSnapshot:
    def __init__(self, snapshot, *, now=None, extra_requests=(), extra_documents=(), extra_calls=()):
        self.business = copy.deepcopy(snapshot["business"])
        self.owner = str(self.business.get("user_id") or "qa-owner")
        self.business_id = self.business["id"]
        self.now = now or datetime.fromisoformat(snapshot["meta"]["created_at"])
        self.report = copy.deepcopy(snapshot["report"])
        def scoped(rows):
            return [{"business_id": self.business_id, "user_id": self.owner, **row} for row in rows]
        self.db = SnapshotDB({
            "people": scoped(snapshot["people"]), "appointments": scoped(snapshot["appointments"]),
            "staff": scoped(snapshot["staff"]), "services": scoped(snapshot["services"]),
            "call_logs": scoped([*snapshot["calls"], *extra_calls]),
            "requests": scoped([*snapshot.get("doc_requests", []), *extra_requests]),
            "people_docs": scoped(extra_documents),
        })
        self.cache = {}

    def read(self, name, payload):
        if name not in READ_TOOLS:
            raise ValueError("Offline fixture runner cannot execute action tools")
        cache_key = (name, json.dumps(payload, default=str, sort_keys=True))
        if cache_key not in self.cache:
            self.cache[cache_key] = asyncio.run(self._read(name, payload))
        return copy.deepcopy(self.cache[cache_key])

    async def _read(self, name, payload):
        from . import main, intercom_agent_scope, outbound_booking, request_service
        from fastapi import HTTPException
        async def parse(_):
            return copy.deepcopy(payload)
        def report(client, **kwargs):
            assert client is self.db and kwargs["complete"] and kwargs["workspace_id"] == self.business_id
            return copy.deepcopy(self.report)
        claims = {"channel": "intercom", "business_id": self.business_id, "intercom_id": "offline-qa", "intercom_user_id": self.owner}
        with ExitStack() as stack:
            for key, value in {
                "parse_request_payload": parse, "supabase": self.db, "supabase_admin": self.db,
                "resolve_business_context": lambda _: {"business": self.business, "user_id": self.owner, "receptionist": None},
                "get_business_intelligence": report,
                "business_clock_variables": lambda _: {"business_local_now": self.now.isoformat(), "business_timezone": self.business.get("business_timezone")},
            }.items():
                stack.enter_context(patch.object(main, key, value))
            stack.enter_context(patch.object(intercom_agent_scope, "authorize", return_value=SimpleNamespace(owner_id=self.owner, business_id=self.business_id)))
            stack.enter_context(patch.object(outbound_booking, "business_now", return_value=self.now))
            stack.enter_context(patch.object(request_service, "now_utc", return_value=self.now.astimezone(timezone.utc)))
            # Prevent accidental external network even if a future handler adds I/O.
            stack.enter_context(patch("requests.sessions.Session.request", side_effect=RuntimeError("Network prohibited during offline QA")))
            try:
                return await main.legacy_server_tool(READ_TOOLS[name], SimpleNamespace(state=SimpleNamespace(internal_claims=claims)))
            except HTTPException as exc:
                return {"ok": False, "status": "rejected", "http_status": exc.status_code, "message": str(exc.detail)}


def _condition_value(value):
    if isinstance(value, bool):
        return str(value).lower()
    return str(value)


def _arguments(payload):
    # Equality uses the actual provider argument names and values, not just
    # the subset that happens to match a permissive fixture rule.
    return {k: _condition_value(v) for k, v in payload.items() if v is not None and v != ""}


def compile_read_fixtures(reader, queries):
    """Compile backend-derived provider mocks and an exact verification manifest.

    The provider's conditions are partial matches, so most-specific first is
    necessary but not sufficient. Always audit the real arguments/result with
    verify_read_fixture. Never grade a broader fallback as real backend output.
    """
    by_tool = {name: [] for name in READ_TOOLS}
    exact = {name: {} for name in READ_TOOLS}
    for tool, params in queries:
        if tool not in READ_TOOLS:
            raise ValueError("Action tools require separate offline consent replay")
        key = json.dumps(_arguments(params), sort_keys=True)
        if key in exact[tool]:
            continue
        result = reader.read(tool, params)
        exact[tool][key] = result
    for tool, values in exact.items():
        for key, result in sorted(values.items(), key=lambda entry: (-len(json.loads(entry[0])), entry[0])):
            params = json.loads(key)
            by_tool[tool].append({"parameter_conditions": [{"path": k, "eval": {"type": "exact", "expected_value": v}} for k,v in params.items()],
                                  "mock_result": json.dumps(result, default=str), "is_error": False})
        # Never use live tools. A missing fixture is not a business result.
        by_tool[tool].append({"parameter_conditions": [], "mock_result": json.dumps({"ok": False, "status": "fixture_missing"}), "is_error": False})
    return by_tool, exact


def verify_read_fixture(manifest, name, payload, returned):
    expected = manifest.get(name, {}).get(json.dumps(_arguments(payload), sort_keys=True))
    if expected is None:
        return "unplanned_arguments"
    # JSON round-trip matches provider serialization; do not grade an omitted
    # status/date filter or truncated response as an agent failure alone.
    if json.loads(json.dumps(expected, default=str)) != returned:
        return "fixture_response_mismatch"
    return None


def provider_mock_bundle(reader, queries, tool_ids, dispatch_mocks):
    """Build a new case's provider payload before authorizing any paid run.

    Dispatch mocks remain deliberately separate; the actual signed-history
    dispatch gate must be independently replayed. Unexpected reads are never
    silently accepted: run verify_read_fixture against the recorded result.
    """
    if set(tool_ids) != set(READ_TOOLS) | {"dispatch_call"} or len(set(tool_ids.values())) != len(tool_ids):
        raise ValueError("Re-read the exact staged tool IDs before generating fixtures")
    fixtures, manifest = compile_read_fixtures(reader, queries)
    if not isinstance(dispatch_mocks, list) or not dispatch_mocks:
        raise ValueError("Explicit non-delivering dispatch fixtures required")
    fixtures["dispatch_call"] = dispatch_mocks
    ids = sorted(tool_ids.values())
    return {"tool_mock_config": {"mocking_strategy": "selected", "fallback_strategy": "raise_error", "mocked_tool_ids": ids},
            "tool_mock_overrides": {tool_ids[name]: rules for name, rules in fixtures.items()}}, manifest
