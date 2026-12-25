"""Narrow, rerunnable enrichment for Bei Capelli's existing presentation demo.

Dry-run by default. Writes require the exact demo generation, complete expected
record counts, and an explicit --apply flag. People are updated by their existing
primary key inside the verified tenant; this never inserts, merges, deletes,
changes phone numbers or appointment history, or starts calls. The app's
per-generation rep confirmation owns phone updates.
"""
import argparse
from collections import defaultdict
from pathlib import Path
from random import Random
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.authorization import Tenant, tenant_scope
from backend.demo_salon import FIELDS, PRODUCT_OPTIONS, SENSITIVITY_OPTIONS
from backend.demo_salon_history import DEMO_PRODUCTS, profile_rng

BUSINESS_ID = 22
GENERATION = 3
PROJECT_REF = "grpgmhhtmfiwukncucaq"
EXPECTED = {"people": 200, "appointments": 1803, "calls": 400, "services": 15, "staff": 46}
EXPECTED_HIRES = {"Kayla Rosetti", "Nora Ellis"}
NEW_FIELDS = {
    "custom_product_sensitivities": "multi_select",
    "custom_hair_density": "select",
    "custom_products_last_visit": "multi_select",
    "custom_last_keratin_treatment": "date",
}


def _rows(db, table, fields="*", *, generation=None):
    query = db.table(table).select(fields).eq("business_id", BUSINESS_ID)
    if generation is not None:
        query = query.eq("demo_generation", generation)
    rows, offset = [], 0
    while True:
        page = query.order("id").range(offset, offset + 499).execute().data or []
        rows.extend(page)
        if len(page) < 500:
            return rows
        offset += 500


def _new_field_rows(existing):
    descriptions = {key: description for key, _, description in FIELDS}
    configs = {
        "custom_product_sensitivities": ("Product sensitivities", descriptions["custom_product_sensitivities"], list(SENSITIVITY_OPTIONS)),
        "custom_hair_density": ("Hair density", descriptions["custom_hair_density"], ["Low", "Medium", "High"]),
        "custom_products_last_visit": ("Products used last visit", descriptions["custom_products_last_visit"], list(PRODUCT_OPTIONS)),
        "custom_last_keratin_treatment": ("Last keratin treatment", descriptions["custom_last_keratin_treatment"], []),
    }
    rows = []
    for position, (key, field_type) in enumerate(NEW_FIELDS.items()):
        if key in existing:
            if existing[key].get("field_type") != field_type or existing[key].get("is_active") is not True:
                raise ValueError(f"Existing schema field {key} conflicts with the requested demo field.")
            continue
        label, description, options = configs[key]
        rows.append({"business_id": BUSINESS_ID, "field_key": key, "field_type": field_type,
                     "label": label, "position": 4 + position, "is_active": True,
                     "config": {"description": description, "options": options}})
    return rows


def _additions(people, appointments, services, calls):
    by_person_visits, by_person_calls = defaultdict(list), defaultdict(list)
    service_names = {str(row["id"]): row.get("name", "service") for row in services}
    for row in appointments:
        by_person_visits[str(row.get("person_id"))].append(row)
    for row in calls:
        by_person_calls[str(row.get("person_id"))].append(row)
    changes = []
    for person in people:
        fields = dict(person.get("custom_fields") or {})
        seed = str(person["id"])
        rng = profile_rng(seed)
        values = {
            "custom_product_sensitivities": [item for item in SENSITIVITY_OPTIONS if rng.random() < 0.16],
            "custom_hair_density": rng.choice(("Low", "Medium", "Medium", "High")),
            "custom_products_last_visit": [],
            "custom_last_keratin_treatment": None,
        }
        visits = sorted(by_person_visits[seed], key=lambda row: (row.get("date") or "", row.get("time") or ""))
        completed = [row for row in visits if row.get("status") == "completed"]
        if completed:
            products_rng = Random("salon-v3:products:" + seed)
            values["custom_products_last_visit"] = products_rng.sample(
                DEMO_PRODUCTS, products_rng.choice((1, 1, 2)))
            keratin = [row for row in completed
                       if "keratin" in service_names.get(str(row.get("service_id")), "").casefold()]
            if keratin:
                values["custom_last_keratin_treatment"] = keratin[-1]["date"]
        for key, value in values.items():
            if key not in fields:
                fields[key] = value
        updates = {}
        if fields != (person.get("custom_fields") or {}):
            updates["custom_fields"] = fields
        if not str(person.get("notes") or "").strip():
            calls_for_person = sorted(by_person_calls[seed], key=lambda row: row.get("started_at") or "")
            lines = ["Fictional demo history."]
            if completed:
                latest = completed[-1]
                service = service_names.get(str(latest.get("service_id")), "salon service")
                lines.append(f"Most recent completed visit: {service} on {latest.get('date')}.")
                lines.append(f"{len(completed)} completed appointments are on file.")
            elif not visits:
                lines.append("No completed appointments are on file yet.")
            else:
                lines.append("No completed visit is on file yet; confirm timing before offering a return booking.")
            if calls_for_person:
                latest_call = calls_for_person[-1]
                detail = str(latest_call.get("summary") or latest_call.get("outcome") or "Phone interaction recorded.")
                lines.append("Most recent phone interaction: " + detail[:300])
            updates["notes"] = " ".join(lines)
        if updates:
            changes.append((person["id"], updates))
    return changes


def prepare(db, *, business_id=BUSINESS_ID, generation=GENERATION, apply=False):
    if business_id != BUSINESS_ID or generation != GENERATION:
        raise ValueError("This backfill is locked to Bei Capelli business 22, generation 3.")
    business_rows = db.table("businesses").select("id,user_id,name,is_demo,demo_generation,demo_state")
    business = (business_rows.eq("id", BUSINESS_ID).limit(1).execute().data or [None])[0]
    if (not business or business.get("name") != "Bei Capelli" or business.get("is_demo") is not True
            or business.get("demo_generation") != GENERATION or business.get("demo_state") != "active"):
        raise ValueError("Bei Capelli demo identity or generation changed; no writes were made.")
    people = _rows(db, "people")
    appointments = _rows(db, "appointments", "id,person_id,date,time,status,service_id")
    calls = _rows(db, "call_logs", "id,person_id,started_at,summary,outcome", generation=GENERATION)
    services = _rows(db, "services", "id,name")
    staff = _rows(db, "staff", "id,full_name")
    schema = _rows(db, "people_schema", "id,field_key,field_type,is_active,position")
    hires = db.table("hired_receptionists").select("id,full_name,status,is_active").eq(
        "business_id", BUSINESS_ID).execute().data or []
    counts = {"people": len(people), "appointments": len(appointments), "calls": len(calls),
              "services": len(services), "staff": len(staff)}
    if counts != EXPECTED:
        raise ValueError(f"Record counts changed ({counts}); no writes were made.")
    if not EXPECTED_HIRES.issubset({row.get("full_name") for row in hires}):
        raise ValueError("The reviewed receptionist hires changed; no writes were made.")
    existing = {row["field_key"]: row for row in schema}
    schema_rows = _new_field_rows(existing)
    changes = _additions(people, appointments, services, calls)
    if not apply:
        return {"mode": "dry-run", "business": BUSINESS_ID, "generation": GENERATION,
                "counts": counts, "schema_rows_to_add": len(schema_rows),
                "people_rows_to_update": len(changes), "hire_names_preserved": sorted(EXPECTED_HIRES)}
    # Recheck at the write boundary. Schema inserts and row updates are scoped
    # to the one demo tenant; people updates are id-keyed to avoid phone merges.
    current = (db.table("businesses").select("id,name,is_demo,demo_generation,demo_state")
               .eq("id", BUSINESS_ID).limit(1).execute().data or [None])[0]
    if (not current or current.get("name") != "Bei Capelli" or current.get("is_demo") is not True
            or current.get("demo_generation") != GENERATION or current.get("demo_state") != "active"):
        raise ValueError("The demo changed before writes; no writes were made.")
    if schema_rows:
        db.table("people_schema").insert(schema_rows).execute()
    for person_id, updates in changes:
        db.table("people").update(updates).eq("id", person_id).execute()
    return {"mode": "applied", "business": BUSINESS_ID, "generation": GENERATION,
            "counts": counts, "schema_rows_added": len(schema_rows),
            "people_rows_updated": len(changes), "hires_untouched": sorted(EXPECTED_HIRES)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--business-id", type=int, default=BUSINESS_ID)
    parser.add_argument("--generation", type=int, default=GENERATION)
    parser.add_argument("--env-file", help="Optional existing project backend .env used only for Supabase connection settings")
    parser.add_argument("--apply", action="store_true", help="write after identity/count checks and interactive confirmation")
    args = parser.parse_args()
    if args.env_file:
        from dotenv import dotenv_values
        env = dotenv_values(args.env_file)
        for name in ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY",
                     "NODEMERE_KEK_RING", "NODEMERE_ACTIVE_KEK"):
            if env.get(name):
                import os
                os.environ[name] = env[name]
    from backend import config
    from backend.authorization import Tenant, tenant_scope
    url = getattr(config, "url", "") or ""
    if urlsplit(url).hostname != f"{PROJECT_REF}.supabase.co":
        raise SystemExit("Configured database is not the confirmed Nodemere project; no writes were made.")
    db = config.supabase_admin
    # Fetch only the owner binding, before entering the tenant scope.
    raw = db.raw if hasattr(db, "raw") else None
    owner_row = (raw.table("businesses").select("id,user_id,name,is_demo,demo_generation,demo_state")
                 .eq("id", BUSINESS_ID).limit(1).execute().data or [None])[0]
    if not owner_row:
        raise SystemExit("Bei Capelli was not found; no writes were made.")
    owner = owner_row["user_id"]
    tenant = Tenant(actor_id=owner, business_id=BUSINESS_ID, owner_id=owner, role="OWNER",
                    service=True, is_demo=True, demo_generation=args.generation)
    with tenant_scope(tenant):
        if args.apply:
            preview = prepare(db, business_id=args.business_id, generation=args.generation)
            print(preview)
            if input("Type APPLY to update this exact demo generation: ").strip() != "APPLY":
                raise SystemExit("Confirmation not received; no writes were made.")
            print(prepare(db, business_id=args.business_id, generation=args.generation, apply=True))
        else:
            print(prepare(db, business_id=args.business_id, generation=args.generation))


if __name__ == "__main__":
    main()
