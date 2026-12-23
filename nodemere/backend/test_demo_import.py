"""Phase 8 evidence boundary and comparison tests; no provider or customer writes."""
from copy import deepcopy
import hashlib
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

from .demo_catalog import Review, build_catalog
from .demo_import import eligible, make_review, verify_code, destination_profile, refresh_knowledge
from .test_demo_preparation import sample_report, decision


def fixture(answers=()):
    report = sample_report()
    original = build_catalog(report, Review(**decision(report), allow_fiction=True, answers=answers))
    return {"draft": {"research_catalog": original, "catalog": deepcopy(original)}}


def context(profile=None, services=(), staff=()):
    return {"config": {"profile":profile or {}, "services":list(services), "staff":list(staff)},
            "fingerprint":"saved-state", "creations": [], "creation": {"voice_id":"test", "full_name":"Maya Reed"}}


def test_verified_data_and_no_fiction_or_activity():
    snapshot = fixture([
        dict(area="identity",field="email",value="fictional@example.org",fictional=True),
        dict(area="about",field="experience",value="A fictional award",fictional=True),
        dict(area="staff",field="bio",entity="Ana Cruz",value="Real biography"),
        dict(area="staff",field="specialties",entity="Ana Cruz",value="Fictional specialty",fictional=True),
        dict(area="services",field="description",entity="Haircut",value="Real description"),
        dict(area="services",field="requirements",entity="Haircut",value="Made-up requirement",fictional=True)])
    snapshot["baseline"] = {"people":[{"name":"Fictional Person"}],"appointments":[{"id":"fake"}]}
    result, skipped = eligible(snapshot)
    assert result["profile"]["name"] == "Judy's Salon"
    assert "email" not in result["profile"] and "about_us" not in result["profile"]
    assert "policies" in result["profile"] and "faq" in result["profile"]
    assert len(result["services"]) == len(result["staff"]) == 3
    assert "description" not in next(r for r in result["services"] if r["name"]=="Haircut")
    assert "knowledge" not in next(r for r in result["staff"] if r["full_name"]=="Ana Cruz")
    assert "people" not in result and "appointments" not in result
    assert any(r["label"]=="People, appointments and call history" for r in skipped)


def test_manual_changes_and_invented_price_do_not_transfer():
    snapshot = fixture([dict(area="services",entity="Haircut",field="price",value="$99",fictional=True)])
    catalog = snapshot["draft"]["catalog"]
    catalog["profile"]["faq"] += "\nUnverified detail"
    catalog["manual_changes"] = [dict(area="profile",entity="",field="faq")]
    service = next(r for r in catalog["services"] if r["name"]=="Blowout")
    service["price_min"] = "600"
    result, skipped = eligible(snapshot)
    assert "faq" not in result["profile"]
    assert [r["name"] for r in result["services"] if "price_type" in r]==["Color"]
    assert not any(r["label"] in ("Haircut","Blowout") for r in make_review(snapshot,context())["items"])
    assert any(r["label"]=="Haircut" for r in skipped)


def test_empty_and_duplicate_destination():
    snapshot = fixture()
    fresh = make_review(snapshot, context())
    assert all(r["state"]=="ready" for r in fresh["items"])
    existing = [{"name":"Haircut","id":str(uuid4()),"price_type":"fixed","price_min":10},
                {"name":"haircut","id":str(uuid4()),"price_type":"fixed","price_min":20}]
    result = make_review(snapshot, context({"about_us":"Partial bio"},existing))
    assert not any(r["label"]=="Haircut" for r in result["items"])
    assert any(r["label"]=="Haircut" and "Duplicate" in r["reason"] for r in result["skipped"])
    bio = next(r for r in result["items"] if r["field"]=="about_us")
    assert bio["state"]=="conflict" and bio["actions"]==["keep","overwrite","append"]
    changed = make_review(snapshot, context({"about_us":"Edited bio"},existing))
    assert next(r for r in changed["items"] if r["field"]=="about_us")["revision"]!=bio["revision"]
    assert changed["revision"]!=result["revision"]


def test_hours_only_transfer_verified_business_layer_and_preserve_call_layers():
    result, _ = eligible(fixture())
    proposed = result["profile"]
    existing = deepcopy(proposed["business_hours"])
    for d in existing["days"].values():
        d["layers"]["inbound"]={"enabled":False,"start":8,"end":20}
        d["layers"]["outbound"]={"enabled":True,"start":10,"end":12}
    updated = destination_profile(proposed, {"business_hours":existing})["business_hours"]
    assert updated["days"]["Monday"]["layers"]["inbound"]==existing["days"]["Monday"]["layers"]["inbound"]
    assert updated["days"]["Monday"]["layers"]["outbound"]==existing["days"]["Monday"]["layers"]["outbound"]


def test_partial_hours_and_dedicated_demo_contacts(monkeypatch):
    monkeypatch.setenv("NODEMERE_DEMO_LINE", "+12025550123")
    monkeypatch.setenv("NODEMERE_DEMO_EMAIL", "demo@example.org")
    snapshot = fixture([dict(area="identity",field="email",value="demo@example.org"),
                        dict(area="about",field="experience",value="Call (202) 555-0123 for questions.")])
    original=snapshot["draft"]["research_catalog"]
    original["evidence"]=[r for r in original["evidence"] if not (r["area"]=="operations" and r["entity"]=="Sunday")]
    result, _=eligible(snapshot)
    assert "email" not in result["profile"] and "about_us" not in result["profile"]
    assert "Sunday" not in result["profile"]["business_hours"]["days"]
    assert not any(r["field"]=="business_hours" for r in make_review(snapshot,context())["items"])
    current=deepcopy(original["profile"]["business_hours"])
    current["days"]["Sunday"]["layers"]["business"]={"enabled":True,"start":9,"end":12}
    merged=destination_profile(result["profile"],{"business_hours":current})["business_hours"]
    assert merged["days"]["Sunday"]==current["days"]["Sunday"]


def test_legacy_industry_is_reviewable():
    candidate={"industry":{"industry":"Beauty & Wellness","sub_industry":"Salon"}}
    assert destination_profile(candidate,{"industry":"Retail"})==candidate
    old={"industry":"Retail","appointment_settings":{"buffer":15}}
    updated=destination_profile(candidate,{"industry":old})
    assert updated["industry"]["appointment_settings"]=={"buffer":15}


def test_code_leading_zero_and_invalid_hash():
    salt=bytes.fromhex("1234567890abcdef"*2)
    key=hashlib.scrypt(b"00001234",salt=salt,n=2**14,r=8,p=1).hex()
    assert verify_code("00001234",f"scrypt:{salt.hex()}:{key}")
    assert not verify_code("00001235",f"scrypt:{salt.hex()}:{key}")
    assert not verify_code("00001234",None)


def test_knowledge_refresh_is_bound_to_customer():
    store=MagicMock()
    query=store.table.return_value.select.return_value
    query.eq.return_value=query
    query.limit.return_value=query
    business={"id":42,"is_demo":False}
    query.execute.return_value.data=[business]
    with patch("backend.main.queue_business_knowledge_refresh") as enqueue:
        assert refresh_knowledge(store,SimpleNamespace(business_id=42))=="refresh requested"
    query.eq.assert_any_call("id",42)
    query.eq.assert_any_call("is_demo",False)
    enqueue.assert_called_once_with(business,reason="approved demo customer import")
