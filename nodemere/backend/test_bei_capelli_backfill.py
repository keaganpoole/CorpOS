"""Backfill planning safeguards; no live database access."""
from scripts.backfill_bei_capelli_demo import NEW_FIELDS, _additions


def test_in_place_plan_preserves_history_and_existing_custom_field_edits():
    people = [
        {"id": 17, "phone": "+12075550001", "notes": "Rep-authored note.",
         "custom_fields": {"custom_goal": "Keep length", "custom_hair_density": "Low"}},
        {"id": 18, "phone": "+12075550002", "notes": "", "custom_fields": {"custom_goal": "Volume"}},
    ]
    before = [{**row, "custom_fields": dict(row["custom_fields"])} for row in people]
    appointments = [
        {"id": "visit-1", "person_id": 18, "date": "2026-10-01", "time": "10:00",
         "status": "completed", "service_id": "keratin"},
        {"id": "visit-2", "person_id": 18, "date": "2026-12-01", "time": "10:00",
         "status": "confirmed", "service_id": "color"},
    ]
    services = [{"id": "keratin", "name": "Keratin Treatment"}, {"id": "color", "name": "All Over Color"}]
    calls = [{"id": "call-1", "person_id": 18, "started_at": "2026-12-02T12:00:00Z",
              "summary": "Confirmed the next visit.", "outcome": "Confirmed"}]
    changes = _additions(people, appointments, services, calls)
    assert [row[0] for row in changes] == [17, 18]
    updates = dict(changes)
    assert updates[17].get("notes", people[0]["notes"]) == "Rep-authored note."
    assert updates[17]["custom_fields"]["custom_hair_density"] == "Low"
    assert updates[18]["notes"].startswith("Fictional demo history.")
    fields = updates[18]["custom_fields"]
    assert fields["custom_last_keratin_treatment"] == "2026-10-01"
    assert fields["custom_products_last_visit"]
    assert fields["custom_hair_density"] in {"Low", "Medium", "High"}
    assert all(key in fields for key in NEW_FIELDS)
    assert all(row["phone"] != "+12075550123" for row in people)
    assert all(before_row["notes"] == after_row["notes"] for before_row, after_row in zip(before, people))
    assert "phone" not in updates[17] and "phone" not in updates[18]


def test_in_place_plan_is_idempotent_after_values_are_saved():
    people = [{"id": 41, "phone": "+12075550123", "notes": "Existing detailed note.", "custom_fields": {}}]
    first = dict(_additions(people, [], [], []))
    enriched = {**people[0], **first[41]}
    second = _additions([enriched], [], [], [])
    assert second == []
