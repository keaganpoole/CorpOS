"""No remote credentials, HTTP calls or workspace mutations."""
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.test_phase1_security import main, OWNER
from backend.authorization import Tenant, tenant_scope
from backend.demo_catalog import Review, build_catalog, window
from backend.demo_preparation import build_router, encode_salon_rows
from backend.demo_research_facts import Evidence, SuppliedFact

BASE = "/api/demo/preparation/"
TARGET = dict(name="Judy's Salon", website="https://judy.example", city="Portland", state="ME")


def test_salon_rows_encrypt_required_json_defaults_before_atomic_load():
    store = MagicMock()
    store.encode.side_effect = lambda table, row, **kwargs: dict(row)
    engine = object()
    plan = {"staff": [{"id": "staff"}], "appointments": [{"id": "appt"},
            {"id": "existing", "custom_fields": {"goal": "color"}}],
            "call_logs": [], "drop_ins": []}

    encode_salon_rows(store, plan, engine)

    assert plan["staff"][0]["acknowledgements"] == {}
    assert plan["appointments"][0]["custom_fields"] == {}
    assert plan["appointments"][1]["custom_fields"] == {"goal": "color"}
    store.encode.assert_any_call("staff", {"id": "staff", "acknowledgements": {}}, engine=engine)
    store.encode.assert_any_call("appointments", {"id": "appt", "custom_fields": {}}, engine=engine)


def sample_report():
    facts = Evidence()

    def add(area, field, value, entity="", variant="", origin="researched"):
        facts.add(SuppliedFact(area=area, entity=entity, variant=variant, field=field, value=value),
                  dict(origin=origin, url=TARGET["website"], quote=value))

    add("identity", "name", TARGET["name"])
    add("identity", "timezone", "America/New_York")
    add("operations", "weekly_hours", "9 AM – 6 PM", "Mon-Sat")
    add("operations", "weekly_hours", "Closed", "Sunday")
    add("operations", "closures", "Closed 2026-12-25")
    add("about", "history", "On the waterfront since 1994.")
    add("policies", "cancellation", "Call at least 12 hours ahead.")
    add("faqs", "answer", "Use the lot behind the salon.", "Where can I park?")
    for name, cost, length, stylist in (("Haircut", "$45+", 45, "Sam Hall"),
                                         ("Blowout", "$35–$55", 60, "Ana Cruz"),
                                         ("Color", "quote", 90, "Kate Lee")):
        add("services", "name", name, name)
        add("services", "price", cost, name)
        add("services", "duration", f"{length} mins", name)
        add("staff", "name", stylist, stylist)
        add("staff", "role", "Stylist", stylist)
        add("staff", "services", name, stylist)
        add("staff", "working_hours", "Mon-Sat 09:00-18:00", stylist)
    add("services", "price", "$58", "Haircut", origin="user-provided")
    return dict(status="partial", facts=facts.result(), coverage={"limitations": ["Synthetic fixture"]},
                questions=[dict(kind="missing", fields=["identity.email", "identity.phone"])], provider_usage={})


def decision(report):
    index = next(i for i, row in enumerate(report["facts"]) if row["status"] == "conflict")
    return {"choices": [{"fact": index, "option": 0}]}


def test_mini_preview_uses_real_salon_template_without_contact_details(monkeypatch):
    from backend import demo_preparation
    user = Tenant("rep", 22, "owner", is_demo=True, demo_generation=3)
    report = sample_report()
    job = {"id": str(uuid4()), "revision": str(uuid4()), "stage": "review",
           "retryable": False, "contact_details": {"_nodemere_envelope": {}}}
    data = {"report": report, "target": TARGET}
    monkeypatch.setattr(demo_preparation, "session", lambda: user)
    monkeypatch.setattr(demo_preparation, "read", lambda *args: (job, data))
    monkeypatch.setattr(demo_preparation, "read_contacts", lambda *args, **kwargs:
                        {"phone": "+12075550123", "email": "private@example.org", "escalation_phone": "+12075550199"})
    store = MagicMock()
    app = FastAPI()
    app.include_router(build_router(store))
    with TestClient(app) as client:
        response = client.post(BASE + "mini-preview", json={"revision": job["revision"], "review": decision(report)})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["template"] == "salon-v3" and body["fictional"] is True
    assert len(body["samples"]) == 2 and all(sample["notes"] for sample in body["samples"])
    assert [row["label"] for row in body["fields"]] == ["Preferred Stylist", "Allergies & Sensitivities", "Hair texture", "Hair Density", "Last keratin treatment", "Hair Goals"]
    assert "private@example.org" not in response.text and "+12075550199" not in response.text

    override = {"fields": [{"field_key": "custom_goal", "label": "Guest goals"}],
                "notes": [{"ref": "client-1", "notes": "Prefers a quiet visit."}]}
    with TestClient(app) as client:
        changed = client.post(BASE + "mini-preview", json={"revision": job["revision"],
                              "review": decision(report), "crm_overrides": override})
    assert changed.status_code == 200, changed.text
    assert next(field for field in changed.json()["fields"] if field["field_key"] == "custom_goal")["label"] == "Guest goals"
    assert changed.json()["samples"][0]["notes"] == "Prefers a quiet visit."


def test_plan_applies_rep_destinations_to_every_person_and_staff(monkeypatch):
    from backend import demo_preparation
    catalog = build_catalog(sample_report(), Review(**decision(sample_report())))
    user = Tenant("rep", 22, "owner", is_demo=True, demo_generation=3)
    job = {"id": str(uuid4()), "binding": str(uuid4())}
    details = {"phone": "+12075550123", "email": "rep@example.org", "escalation_phone": "+12075550199"}
    monkeypatch.setattr(demo_preparation, "read_contacts", lambda *args, **kwargs: details)
    monkeypatch.setattr(demo_preparation, "Envelope", lambda *_: object())
    store = MagicMock()
    store.encode.side_effect = lambda _table, row, **_kwargs: dict(row)
    override = {"fields": [{"field_key": "custom_goal", "label": "Guest goals"}],
                "notes": [{"ref": "client-1", "notes": "Prefers a quiet visit."}]}
    plan = demo_preparation.encode_plan(store, user, job, catalog, override)
    assert len(plan["people"]) == 200
    assert all((row["phone"], row["email"]) == (details["phone"], details["email"]) for row in plan["people"].values())
    assert all(row["phone"] == details["escalation_phone"] for row in plan["staff"])
    assert next(field for field in plan["people_schema"] if field["field_key"] == "custom_goal")["label"] == "Guest goals"
    assert plan["people"]["client-1"]["notes"] == "Prefers a quiet visit."


def test_conflict_resolved_explicitly_with_evidence_and_relationships():
    report = sample_report()
    with pytest.raises(ValueError, match="Choose"):
        build_catalog(report, Review())
    review = Review(**decision(report))
    catalog = build_catalog(report, review)
    price = next(r for r in catalog["evidence"] if r["field"] == "price" and r["entity"] == "Haircut")
    assert set(price["origins"]) == {"researched", "user-confirmed"}
    assert not catalog["fictional_fields"]
    assert len(report["facts"][price["fact"]]["options"]) == 2
    assert [s["price_type"] for s in catalog["services"]] == ["range", "quote", "starting_at"]
    assert sorted(p["minutes"] for p in catalog["offerings"]) == [45, 60, 90]
    assert catalog["closed_dates"] == ["2026-12-25"]
    assert "waterfront" in catalog["profile"]["about_us"]
    assert "behind" in catalog["profile"]["faq"]
    sunday = catalog["profile"]["business_hours"]["days"]["Sunday"]
    assert sunday["enabled"] and not sunday["layers"]["business"]["enabled"]
    assert sunday["layers"]["inbound"] == dict(enabled=True, start=0, end=24)
    assert sunday["layers"]["outbound"] == dict(enabled=True, start=8, end=20)
    review.choices[0].option = 1
    assert build_catalog(report, review)["services"][-1]["price_min"] == "58.00"


def test_fiction_requires_permission_and_remains_separate():
    r = sample_report()
    r["facts"] = [f for f in r["facts"] if f["area"] == "identity"]
    with pytest.raises(ValueError, match="missing"):
        build_catalog(r, Review())
    catalog = build_catalog(r, Review(allow_fiction=True, answers=[
        dict(area="about", field="history", value="Since 1930", fictional=True),
        dict(area="about", field="experience", value="Family business")]))
    assert len(catalog["staff"]) == 3 and len(catalog["offerings"]) == 9
    assert "cancellation policy" in catalog["fictional_fields"]
    assert [r["origins"] for r in catalog["evidence"] if r["area"] == "about" and not r.get("origin_area")] == [["fictional"], ["user-provided"]]
    assert "Since 1930" in catalog["profile"]["about_us"]
    subsequent = build_catalog(r, Review(allow_fiction=True, answers=[dict(
        area="policies", field="cancellation", confirmed=True, value=catalog["profile"]["policies"] + " Thank you.")]),
        catalog["defaults"])
    rule = next(v for v in subsequent["evidence"] if v["field"] == "cancellation")
    assert rule["origins"] == ["fictional"]


@pytest.mark.parametrize("answer", [
    dict(area="staff", field="name", value="Sam"),
    dict(area="identity", field="is_demo", value="false"),
    dict(area="about", field="history", value="1990", fictional=True, confirmed=True),
    dict(area="identity", field="phone", value="555", origins=["researched"]),
])
def test_invalid_answers(answer):
    with pytest.raises(ValidationError):
        Review(answers=[answer])


@pytest.mark.parametrize("raw", ["9-5", "23:00-08:00", "1pm-6pm and 7pm-8pm", "25:30-26:30", "00:00-00:00"])
def test_no_inferred_ambiguous_shifts(raw):
    assert window(raw) is None


@pytest.mark.parametrize("choice", [{"fact": 2000, "option": 1}, {"fact": 0, "option": 333}])
def test_no_invalid_selection(choice):
    with pytest.raises(ValueError):
        build_catalog(sample_report(), Review(choices=[choice]))


@pytest.mark.parametrize("args", [dict(is_demo=False), dict(is_demo=True, service=True),
                                   dict(is_demo=True, role="STAFF"), dict(is_demo=True, mfa_required=True)])
def test_access_denied_before_store(args):
    store = MagicMock()
    app = FastAPI()
    app.include_router(build_router(store))
    client = TestClient(app)
    cmd = {"revision": str(uuid4())}
    with tenant_scope(Tenant(OWNER, 1, OWNER, **args)):
        for path, payload in (("readiness", {}), ("research", dict(cmd, target=TARGET)),
                              ("inspect", cmd), ("preview", dict(cmd, review={})), ("apply", dict(cmd, confirm=True))):
            assert client.post(BASE + path, json=payload).status_code == 403
    assert not store.mock_calls


def test_separate_hours_and_preserve_mixed_fiction_on_revision():
    r = sample_report()
    fictional = dict(area="policies", field="deposit", value="A small deposit on Fridays", fictional=True)
    review = Review(**decision(r), answers=[
        fictional,
        dict(area="operations", field="inbound_hours", entity="Monday", value="08:00-20:00"),
        dict(area="operations", field="outbound_hours", entity="Monday", value="11:00-15:00"),
        dict(area="staff", field="escalation_hours", entity="Sam Hall", value="Mon 12:00-13:00"),
    ])
    catalog = build_catalog(r, review)
    hours = catalog["profile"]["business_hours"]["days"]["Monday"]["layers"]
    assert [hours[k]["start"] for k in ("inbound", "business", "outbound")] == [8, 9, 11]
    sam = next(row for row in catalog["staff"] if row["full_name"] == "Sam Hall")
    assert sam["working_hours"]["Monday"]["open"] == "09:00"
    assert sam["escalation_hours"] == sam["working_hours"]
    assert catalog["escalation_contact"] == "Sam Hall"
    assert sum(row["escalations"] for row in catalog["staff"]) == 1
    updated = Review(**decision(r), answers=[dict(fictional, fictional=False, confirmed=True,
                                                value="A small deposit on Fridays. Call to book.")])
    draft = build_catalog(r, updated, [fictional])
    deposit = next(f for f in draft["evidence"] if f["field"] == "deposit")
    assert deposit["origins"] == ["fictional"]


def test_service_variant_repeating_its_name_is_shown_once():
    report = sample_report()
    review = Review(**decision(report), allow_fiction=True, answers=[
        dict(area="services", entity="Gua Sha (eye area)", variant="Gua Sha (eye area)",
             field="name", value="Gua Sha (eye area)"),
        dict(area="services", entity="Gua Sha (eye area)", variant="Gua Sha (eye area)",
             field="price", value="$40"),
        dict(area="services", entity="Gua Sha (eye area)", variant="Gua Sha (eye area)",
             field="duration", value="15 min"),
        dict(area="staff", entity="Sam Hall", field="services", value="Haircut, Gua Sha (eye area)", confirmed=True),
    ])
    catalog = build_catalog(report, review)
    names = [s["name"] for s in catalog["services"]]
    assert names.count("Gua Sha (eye area)") == 1
    assert len(names) == 4


def test_phase_two_site_and_booking_menu_to_salon():
    from .test_demo_research import fixture, Maps, Extractor, ResearchEngine, ResearchCache, TARGET as target
    _, _, site = fixture()
    report = ResearchEngine(maps=Maps(), extractor=Extractor(), web=site, cache=ResearchCache()).research(target)
    choices = [dict(fact=i, option=0) for i, f in enumerate(report["facts"]) if f["status"] == "conflict"]
    draft = build_catalog(report, Review(choices=choices, allow_fiction=True))
    assert len(draft["services"]) == 38
    assert draft["profile"]["city"] == "Portland"
    assert draft["profile"]["industry"]["sub_industry"] == "Hair salon"
    assert draft["staff"][0]["full_name"] == "Jane Doe"
    variants = {row["name"]: row["price_type"] for row in draft["services"] if row["name"].startswith("Color")}
    assert variants == {"Color (Junior)": "range", "Color (Senior)": "starting_at"}
    assert all(row["price_min"] != "500.00" for row in draft["services"])


def test_authentication_and_strict_shapes():
    client = TestClient(main.app)
    for op in ("readiness", "research", "inspect", "preview", "apply"):
        assert client.post(BASE + op, json={}).status_code == 401
    app = FastAPI()
    store = MagicMock()
    app.include_router(build_router(store))
    cmd = {"revision": str(uuid4())}
    with tenant_scope(Tenant(OWNER, 1, OWNER, is_demo=True)):
        for op, payload in (("apply", dict(cmd, confirm=False)), ("research", dict(cmd, target=dict(TARGET, business_id=1))),
                            ("preview", dict(cmd, review={}, actor=OWNER)), ("inspect", dict(cmd, offset=-1))):
            assert TestClient(app).post(BASE + op, json=payload).status_code == 422
    assert not store.mock_calls


def test_salon_display_and_escalation_selection_do_not_modify_source():
    from copy import deepcopy
    from backend.demo_salon_rules import assign_escalations, display
    report = sample_report()
    review = Review(**decision(report), answers=[
        dict(area="identity", field="street", value="300 ROUNDWOOD DRIVE"),
        dict(area="identity", field="city", value="SCARBOROUGH"),
        dict(area="identity", field="state", value="ME"),
        dict(area="identity", field="zip", value="04074"),
        dict(area="staff", field="name", entity="Sam Hall", value="SAM HALL", confirmed=True),
        dict(area="staff", field="role", entity="Sam Hall", value="SALON MANAGER", confirmed=True),
    ])
    original = deepcopy(report)
    catalog = build_catalog(report, review)
    assert report == original
    assert catalog["profile"]["address"] == "300 Roundwood Drive"
    assert catalog["profile"]["city"] == "Scarborough"
    assert catalog["profile"]["state"] == "ME"
    assert catalog["profile"]["zip"] == "04074"
    assert catalog["escalation_contact"] == "Sam Hall"
    assert display("MOLLY JANE") == "Molly Jane"
    assert display("DeAvawna") == "DeAvawna"
    assert display("123 NW MAIN STREET") == "123 NW Main Street"
    assert display("MCDONALD") == "McDonald"
    assert display("chelsea poole", lowercase=True) == "Chelsea Poole"
    assert display("123 nw main street", lowercase=True) == "123 NW Main Street"
    assert display("me", state=True, lowercase=True) == "ME"
    assert display("DeAvawna", lowercase=True) == "DeAvawna"
    assert display("iPhone Salon") == "iPhone Salon"
    staff = catalog["staff"]
    for row in staff:
        row.update(role="Manager", escalations=False)
    assert assign_escalations(staff) is None
    staff[0]["escalations"] = True
    assert assign_escalations(staff) is staff[0]
    staff[0]["working_hours"]["Monday"]["open"] = "10:00"
    assert assign_escalations(staff)["escalation_hours"]["Monday"]["open"] == "10:00"


def test_salon_product_metadata_uses_customer_facing_descriptions():
    from backend.demo_salon import _people
    schema, config, people = _people({"id": 1, "user_id": "owner"})
    for field in schema[-4:]:
        assert "demo" not in str(field["config"]).lower()
        assert "fictional" not in str(field["config"]).lower()
        assert config[field["field_key"]]["description"] == field["config"]["description"]
