"""Offline salon template tests. The local stores contain synthetic records only."""
import asyncio
import json
from copy import deepcopy
from datetime import date, datetime, timedelta
from unittest.mock import patch
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest

from backend.test_phase1_security import main, OWNER, OTHER
from backend.test_drop_ins import Query
from backend.demo import PreparationStopped
from backend.demo_salon import Offering, salon_demo, link_history
from backend.drop_in_templates import TEMPLATES, STATUS_STARTERS
from backend.test_workspace import validate_custom_values

NOW = datetime.fromisoformat("2026-12-22T17:00:00+00:00")
DAY = timedelta(days=1)
DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
ZONE = ZoneInfo("America/New_York")
OFFERS = [Offering(str(UUID(int=i)), str(UUID(int=100+i)), duration)
          for i, duration in enumerate((45, 90, 60), 1)]


class Read(Query):
    def select(self, columns="*", **kw):
        self.columns = columns
        return self

    def gte(self, key, value):
        self.filters.append(lambda r: r[key] >= value)
        return self

    def lte(self, key, value):
        self.filters.append(lambda r: r[key] <= value)
        return self

    def neq(self, key, value):
        self.filters.append(lambda r: r[key] != value)
        return self

    def execute(self):
        assert self.op == "select"
        result = super().execute()
        result.count = len(result.data)
        if self.columns != "*":
            keys = self.columns.split(",")
            result.data = [{k: v for k, v in r.items() if k in keys} for r in result.data]
        return result


class Store:
    def __init__(self):
        layers = {"business": {"enabled": True, "start": 9, "end": 18},
                  "outbound": {"enabled": True, "start": 11.5, "end": 15}}
        self.days = {d: {"enabled": True, "layers": deepcopy(layers)} for d in DAYS}
        self.business = dict(id=1, user_id=OWNER, is_demo=True, demo_state="preparing",
                             demo_generation=3, business_timezone=ZONE.key,
                             business_hours={"schema_version": 1, "days": self.days})
        self.data = dict(businesses=[dict(id=2, user_id=OTHER, is_demo=False), self.business],
                         demo_resets=[], appointments=[], staff=[], services=[])
        for o, name, stylist in zip(OFFERS, ("Haircut", "Highlights", "Blowout"),
                                   ("Alex Finch", "Mila Lane", "Lee Bates")):
            self.data["services"].append(dict(id=o.service_id, name=name, is_active=True, business_id=1))
            self.data["staff"].append(dict(id=o.staff_id, business_id=1, is_active=True,
                                           full_name=stylist, staff_type="team_member",
                                           working_hours={d: dict(enabled=True, open="10:15", close="19:00")
                                                          for d in DAYS}))
        self.reads = []

    def table(self, name):
        self.reads.append(name)
        return Read(self, name)


def saved(plan):
    return {ref: dict(person, id=100+i) for i, (ref, person) in enumerate(plan["people"].items())}


def test_read_only_deterministic_plan_and_intake():
    db = Store()
    before = deepcopy(db.data)
    plan = salon_demo(db, 3, OFFERS, now=NOW)
    assert db.data == before
    assert plan == json.loads(json.dumps(salon_demo(db, 3, OFFERS, now=NOW)))
    assert plan["warnings"] == []
    assert len(plan["people"]) == 12 and len(plan["appointments"]) == 35 and len(plan["call_logs"]) == 8
    assert plan["origins"] == {k: "fictional" if k in ("people", "appointments", "call_logs")
                               else "industry preset" for k in ("people", "appointments", "call_logs",
                                                               "people_schema", "people_field_config", "drop_ins")}
    assert not {"scenarios", "services", "staff", "business_hours"} & set(plan)
    db.data["people_schema"] = plan["people_schema"]
    with patch.object(main, "supabase", db):
        intake = main.build_people_intake_fields(dict(db.business, people_field_config=plan["people_field_config"]))
    assert [r["key"] for r in intake] == ["first_name", "last_name", "phone", "custom_stylist"]
    assert intake[-1]["custom"] and intake[-1]["label"] == "Preferred stylist"
    for i, (ref, person) in enumerate(plan["people"].items()):
        validate_custom_values(person, plan["people_schema"])
        assert person["email"].endswith("@example.invalid") and person["phone"] == f"+120255501{i:02d}"
        assert person["notes"] and not person.get("consent_call_source")
        visits = [r for r in plan["appointments"] if r["person_ref"] == ref and r["status"] == "completed"]
        assert visits[-1]["date"] in person["custom_fields"]["custom_last_service"]


def assert_graph(db, plan):
    now = datetime.fromisoformat(plan["as_of"])
    zone = ZoneInfo(plan["timezone"])
    people = saved(plan)
    history = link_history(plan, people)
    visits = {r["id"]: r for r in history["appointments"]}
    assert len(visits) == len(plan["appointments"])
    assert len({r["id"] for r in plan["call_logs"]}) == len(plan["call_logs"])
    for r in visits.values():
        assert r["business_id"] == 1 and r["person_id"] in {p["id"] for p in people.values()}
        assert Offering(r["service_id"], r["staff_id"], r["duration"]) in OFFERS
        staff = next(s for s in db.data["staff"] if s["id"] == r["staff_id"])
        args = (r["date"], r["time"], r["duration"])
        assert main.is_business_available_during_hours(db.business, *args)[0]
        assert main.is_staff_available_during_hours(staff, *args)[0]
        start = datetime.fromisoformat(r["date"] + "T" + r["time"]).replace(tzinfo=zone)
        end = start + timedelta(minutes=r["duration"])
        assert datetime.fromisoformat(r["created_at"]) <= datetime.fromisoformat(r["updated_at"]) <= now
        assert (end <= now) == (r["status"] in ("completed", "missed"))
        for other in visits.values():
            if other == r or r["date"] != other["date"]:
                continue
            if other["person_id"] == r["person_id"] or other["staff_id"] == r["staff_id"]:
                assert not main.appointments_conflict(main.appointment_time_to_minutes(r["time"]), r["duration"],
                                                      main.appointment_time_to_minutes(other["time"]), other["duration"])
    for call in history["call_logs"]:
        assert call["business_id"] == 1 and call["demo_generation"] == plan["generation"]
        assert call["has_audio"] is False and not {"audio_storage_path", "conversation_id", "provider_call_sid"} & set(call)
        assert call["summary"] and call["outcome"] and call["caller_phone"].startswith("+120255501")
        transcript = main.stringify_transcript(call["transcript_jsonb"])
        assert transcript and not call.get("transcript_text")
        start, end = (datetime.fromisoformat(call[k]) for k in ("started_at", "ended_at"))
        assert start < end <= now and (end-start).total_seconds() == call["duration_seconds"]
        if call["appointment_id"]:
            visit = visits[call["appointment_id"]]
            assert visit["person_id"] == call["person_id"]
            assert visit["date"] in transcript and visit["time"] in call["summary"]


@pytest.mark.parametrize("day", range(7))
def test_relative_dates_every_day_and_previous_complete_weekend(day):
    db = Store()
    now = datetime(2027, 1, 4 + day, 14, tzinfo=ZONE)
    plan = salon_demo(db, 3, OFFERS, now=now)
    assert_graph(db, plan)
    dates = {(date.fromisoformat(r["date"]) - now.date()).days for r in plan["appointments"]}
    assert {-1, 0, 1, 7, 14, 21} <= dates
    assert {r["status"] for r in plan["appointments"]} == main.APPOINTMENT_ALLOWED_STATUSES
    days = {datetime.fromisoformat(r["started_at"]).astimezone(ZONE).date() for r in plan["call_logs"]}
    assert {date(2027, 1, 2), date(2027, 1, 3), now.date(), now.date()-DAY} <= days
    assert {c["direction"] for c in plan["call_logs"]} == {"inbound", "outgoing"}


def test_restore_changes_days_transcripts_and_ids_without_modifying_snapshot():
    db = Store()
    initial = salon_demo(db, 3, OFFERS, now=NOW)
    original = deepcopy(initial)
    db.business["demo_generation"] = 4
    restored = salon_demo(db, 4, OFFERS, now=NOW + 182 * DAY)
    assert_graph(db, restored)
    assert initial == original
    assert initial["people"].keys() == restored["people"].keys()
    for group in ("appointments", "call_logs"):
        assert not {r["id"] for r in initial[group]} & {r["id"] for r in restored[group]}
    assert "2026-" not in json.dumps(restored)
    assert "2027-" in json.dumps(restored["people"])


@pytest.mark.parametrize("field,value", [("is_demo", False), ("demo_generation", 4),
                                          ("demo_state", "ready"), ("demo_state", "failed"),
                                          ("demo_state", "active"), ("pending", True)])
def test_gate_before_any_catalog_reads(field, value):
    db = Store()
    if field == "pending":
        db.data["demo_resets"].append(dict(id=42, business_id=1, outcome="pending"))
    else:
        db.business[field] = value
    with pytest.raises(PreparationStopped):
        salon_demo(db, 3, OFFERS)
    assert set(db.reads) <= {"businesses", "demo_resets"}


def test_reset_mid_plan_discards_result():
    db = Store()
    def changed():
        db.business["demo_generation"] = 4
        yield OFFERS[0]
    with pytest.raises(PreparationStopped):
        salon_demo(db, 3, changed(), now=NOW)


@pytest.mark.parametrize("table,key,value", [
    ("services", "is_active", False), ("staff", "is_active", False),
    ("services", "business_id", 2), ("staff", "business_id", 2),
    ("staff", "staff_type", "transfer_contact"), ("staff", "staff_type", "authorized_representative"),
    ("staff", "full_name", " "), ("services", "name", None),
])
def test_only_loaded_eligible_records(table, key, value):
    db = Store()
    db.data[table][0][key] = value
    with pytest.raises(ValueError):
        salon_demo(db, 3, OFFERS, now=NOW)


@pytest.mark.parametrize("minutes", [None, -1, 0, True, 30.5, 1441])
def test_unknown_duration_requires_resolution(minutes):
    with pytest.raises(ValueError):
        Offering(OFFERS[0].service_id, OFFERS[0].staff_id, minutes)


@pytest.mark.parametrize("field,value", [("id", 101), ("id", None), ("phone", "+12025550191"),
                                          ("business_id", 2), ("user_id", OTHER), ("email", "wrong")])
def test_customer_linking_rejects_wrong_or_duplicate_record(field, value):
    plan = salon_demo(Store(), 3, OFFERS, now=NOW)
    people = saved(plan)
    people["client-1"][field] = value
    with pytest.raises(ValueError):
        link_history(plan, people)


def test_intercom_previous_weekend_to_call_details_customer_and_appointment():
    db = Store()
    plan = salon_demo(db, 3, OFFERS, now=NOW)
    people = saved(plan)
    db.data.update(link_history(plan, people), people=list(people.values()))
    db.data["call_logs"].append(dict(db.data["call_logs"][2], id="other", business_id=2))

    def tool(name, **payload):
        async def read(_request):
            return payload
        with patch.object(main, "supabase", db), patch.object(main, "parse_request_payload", read), \
                patch.object(main, "gate_intercom_write", return_value=None), \
                patch.object(main, "resolve_business_context", return_value={"business": db.business}):
            return asyncio.run(main.legacy_server_tool(name, object()))

    results = tool("get-call-logs", direction="inbound", date_from="2026-12-19T05:00:00+00:00",
                   date_to="2026-12-21T04:59:59+00:00")
    assert {r["caller_name"] for r in results["call_logs"]} == {"Maya Collins", "Eli Porter", "Hana Blake"}
    for row in results["call_logs"]:
        details = tool("get-call-details", call_log_id=row["id"])["call"]
        assert details["dialog"] and row["caller_name"] in details["transcript"]
        client = tool("lookup-customer", phone=row["caller_phone"])["person"]
        assert client["id"] == row["person_id"]
        if row["outcome"] == "Inquiry":
            continue
        visits = tool("get-appointments", person_id=client["id"], status="confirmed")["appointments"]
        assert len(visits) == 1
        booking = visits[0]
        assert booking["person"]["name"] == row["caller_name"]
        assert booking["date"] in details["transcript"] and booking["time"] in details["transcript"]
        assert next(r for r in db.data["call_logs"] if r["id"] == row["id"])["appointment_id"] == booking["id"]
        if row["outcome"] == "Rescheduled":
            old = tool("get-appointments", person_id=client["id"], status="cancelled")["appointment"]
            assert old["date"] in booking["notes"] and booking["date"] in old["notes"]
            assert old["date"] in details["transcript"]
            assert (old["staff_id"], old["service_id"]) == (booking["staff_id"], booking["service_id"])
            assert old["updated_at"] == booking["created_at"] == details["ended_at"]


def test_drop_ins_native_catalog_and_dashboard_reopening():
    from backend.test_drop_ins import DropInTests
    test = DropInTests()
    test.setUp()
    rows = salon_demo(Store(), 3, OFFERS, now=NOW)["drop_ins"]
    test.db.data["drop_ins"] = deepcopy(rows)
    assert len({r["id"] for r in rows}) == len(rows) == sum(map(len, STATUS_STARTERS.values())) + 2
    assert {r["available_on_status"] for r in rows} == main.APPOINTMENT_ALLOWED_STATUSES
    for r in rows:
        item = next(t for t in TEMPLATES if t["name"] == r["name"])
        assert item["prompt"] == r["prompt"] and item["purpose"] == r["purpose"]
        assert r["available_on_status"] in item["statuses"]
    for _ in range(2):
        response = test.client.get("/api/sonar/drop-ins")
        assert response.status_code == 200
        assert {r["id"] for r in response.json()["items"]} == {r["id"] for r in rows}
    assert test.db.data["drop_ins"] == rows
    test.executor._call_customer.assert_not_called()


def test_business_and_staff_closures_busy_intervals_and_preserved_openings():
    db = Store()
    db.days["Monday"]["enabled"] = False
    db.days["Sunday"]["layers"]["business"]["enabled"] = False
    for row in db.data["staff"]:
        row["working_hours"]["Thursday"]["enabled"] = False
        row["working_hours"]["Friday"]["close"] = "13:15"
    db.data["appointments"] = [dict(id=str(i), date="2026-12-22", time="10:15:00", duration=120,
                                    status="confirmed", staff_id=o.staff_id, business_id=1)
                               for i, o in enumerate(OFFERS)]
    db.data["appointments"].append(dict(id="4", date="2026-12-23", time="09:00", duration=600,
                                        status="confirmed", staff_id=None, business_id=1))
    plan = salon_demo(db, 3, OFFERS, now=NOW, closed_dates=["2026-12-25"])
    assert_graph(db, plan)
    assert plan["warnings"]
    visits = plan["appointments"]
    assert all(date.fromisoformat(r["date"]).weekday() not in (0, 3, 6) for r in visits)
    assert all(r["date"] not in ("2026-12-25", "2026-12-23") for r in visits)
    assert any(r["date"] == "2026-12-22" for r in visits)
    for r in visits:
        if r["date"] == "2026-12-22":
            assert "12:15" <= r["time"]
            if r["staff_id"] == OFFERS[0].staff_id:
                assert main.appointment_time_to_minutes(r["time"]) + r["duration"] <= 17 * 60 + 15


def test_scarce_opening_stays_free_and_weekend_inquiry_does_not_invent_a_booking():
    db = Store()
    for day in DAYS:
        db.data["staff"][0]["working_hours"][day].update(open="10:00", close="10:45")
    closed = [(NOW.date() + i * DAY).isoformat() for i in range(2, 15)]
    plan = salon_demo(db, 3, OFFERS[:1], closed_dates=closed, now=NOW)
    assert_graph(db, plan)
    assert not any(r["date"] == "2026-12-23" for r in plan["appointments"])
    call = next(c for c in plan["call_logs"] if c["caller_name"] == "Eli Porter" and c["direction"] == "inbound")
    assert call["outcome"] == "Inquiry" and call["appointment_id"] is None
    assert any("weekend booking" in w for w in plan["warnings"])


def test_flat_business_hours_single_stylist_fully_booked_day_and_off_shift():
    db = Store()
    db.business["business_hours"] = {day: {"open": "10:00", "close": "14:30"} for day in DAYS}
    db.data["staff"][0]["working_hours"].pop("Saturday")
    db.data["appointments"] = [dict(id="test", date="2026-12-22", time="10:00", duration=270,
                                    status="confirmed", staff_id=OFFERS[0].staff_id, business_id=1)]
    plan = salon_demo(db, 3, [OFFERS[0]], now=NOW)
    assert_graph(db, plan)
    assert all(r["date"] != "2026-12-22" and date.fromisoformat(r["date"]).weekday() != 5
               for r in plan["appointments"])
    assert any("day +0" in w for w in plan["warnings"])


def test_paged_existing_bookings_and_other_business_do_not_leak():
    db = Store()
    db.data["appointments"] = [
        dict(id=str(i).zfill(4), business_id=1, date="2026-12-22", time="09:00", duration=600,
             status="cancelled" if i < 500 else "confirmed", staff_id=OFFERS[0].staff_id)
        for i in range(501)]
    db.data["appointments"].append(dict(db.data["appointments"][-1], business_id=2, date="2026-12-23"))
    plan = salon_demo(db, 3, [OFFERS[0]], now=NOW)
    assert "2026-12-22" not in {r["date"] for r in plan["appointments"]}
    assert "2026-12-23" in {r["date"] for r in plan["appointments"]}


@pytest.mark.parametrize("problem", ["zone", "unknown hours", "unknown shift", "closed", "naive", "no matches"])
def test_incomplete_inputs_cannot_silently_invent_availability(problem):
    db = Store()
    if problem == "zone":
        db.business["business_timezone"] = "Unknown/Here"
    if problem == "unknown hours":
        db.business["business_hours"] = {}
    if problem == "unknown shift":
        db.data["staff"][0]["working_hours"] = {}
    if problem == "closed":
        for day in db.days.values():
            day["enabled"] = False
    with pytest.raises(ValueError):
        salon_demo(db, 3, [] if problem == "no matches" else OFFERS[:1],
                   now=NOW.replace(tzinfo=None) if problem == "naive" else NOW)


@pytest.mark.parametrize("instant", ["2026-03-08T12:00:00+00:00", "2026-11-01T12:00:00+00:00"])
def test_dst_transition_skips_ambiguous_or_nonexistent_local_visits(instant):
    db = Store()
    for day in DAYS:
        db.days[day]["layers"]["business"].update(start=0, end=6)
        db.data["staff"][0]["working_hours"][day].update(open="00:00", close="06:00")
    now = datetime.fromisoformat(instant)
    plan = salon_demo(db, 3, OFFERS[:1], now=now)
    assert_graph(db, plan)
    visits = [r for r in plan["appointments"] if r["date"] == instant[:10]]
    assert visits
    for row in visits:
        start = datetime.fromisoformat(row["date"] + "T" + row["time"]).replace(tzinfo=ZONE)
        for minutes in range(row["duration"]+1):
            t = start + timedelta(minutes=minutes)
            assert t.utcoffset() == t.replace(fold=1).utcoffset()


def test_local_midnight_and_disabled_outbound():
    db = Store()
    for day in db.days.values():
        day["layers"]["outbound"]["enabled"] = False
    now = datetime.fromisoformat("2026-12-23T05:00:01+00:00")
    plan = salon_demo(db, 3, OFFERS, now=now)
    assert_graph(db, plan)
    assert all(c["direction"] == "inbound" for c in plan["call_logs"])
    assert any("Too early" in w for w in plan["warnings"])
    local_evening = salon_demo(db, 3, OFFERS, now=now - timedelta(hours=1))
    assert local_evening["as_of"].startswith("2026-12-22")
    assert_graph(db, local_evening)


def test_scoped_record_graph_and_call_log_playback_denied():
    from fastapi import HTTPException
    from backend.authorization import ScopedClient, Tenant, tenant_scope
    from backend.test_phase1_security import FakeDatabase

    source = Store()
    plan = salon_demo(source, 3, OFFERS, now=NOW)
    db = FakeDatabase()
    db.rows.update(deepcopy(source.data), people=[], people_schema=[], call_logs=[], drop_ins=[])
    scoped = ScopedClient(db)
    with tenant_scope(Tenant(OWNER, 1, OWNER, is_demo=True, demo_generation=3)):
        for table in ("people_schema", "drop_ins"):
            for row in plan[table]:
                scoped.table(table).insert(row).execute()
        people = {ref: scoped.table("people").insert(row).execute().data[0]
                  for ref, row in saved(plan).items()}
        history = link_history(plan, people)
        for table in ("appointments", "call_logs"):
            for row in history[table]:
                scoped.table(table).insert(row).execute()
        assert db.rows["call_logs"] == history["call_logs"]
        with patch.object(main, "supabase", scoped), patch.object(main, "require_business_for_user",
                return_value=source.business), patch.object(main, "business_owner_id", return_value=OWNER), \
                patch.object(main.requests, "get") as provider:
            for row in history["call_logs"]:
                identifier = UUID(row["id"])
                details = asyncio.run(main.call_log_details(identifier, current_user={}))
                assert details["transcript_jsonb"] == row["transcript_jsonb"]
                for handler in (main.call_log_playback, main.call_log_audio):
                    with pytest.raises(HTTPException) as exc:
                        asyncio.run(handler(identifier, current_user={}))
                    assert exc.value.status_code == 404
            provider.assert_not_called()
