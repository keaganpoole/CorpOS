"""Bei Capelli generation 3 only. Read-only unless --apply is supplied."""
from pathlib import Path
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.bei_capelli_avatars import verify, roster, _rows, BUSINESS_ID, GENERATION, PROJECT_REF
from backend.authorization import Tenant, tenant_scope, ScopedClient
from backend.protected_data import ProtectedClient


def run(db):
    from copy import deepcopy
    import json
    from backend.demo_salon_rules import assign_escalations, call_defaults, display, display_role

    def read():
        roster(db)
        fields = "address,city,state,zip,business_hours,industry,business_timezone,phone"
        business = db.table("businesses").select(fields).eq("id", BUSINESS_ID).single().execute().data
        staff = _rows(db, "staff", "id,full_name,role,working_hours,escalation_hours,escalations,is_active,avatar,phone")
        if (business["industry"].get("sub_industry") != "Hair salon"
                or business["business_timezone"] != "America/New_York"
                or sum(bool(row["avatar"]) for row in staff) != 36):
            raise ValueError("Unexpected salon profile")
        return business, staff

    business, staff = read()
    original_hours = json.loads(business["business_hours"])
    schedule = call_defaults(original_hours)
    for day, entry in original_hours["days"].items():
        if entry["layers"]["business"] != schedule["days"][day]["layers"]["business"]:
            raise ValueError("Published hours changed")
        if any(entry["layers"][channel] not in (entry["layers"]["business"], schedule["days"][day]["layers"][channel])
               for channel in ("inbound", "outbound")):
            raise ValueError("Unexpected explicit channel hours")
    profile = dict(address=display(business["address"]), city=display(business["city"]),
                   business_hours=json.dumps(schedule))
    changes = {k: v for k, v in profile.items() if v != business[k]}
    expected = deepcopy(staff)
    owner = assign_escalations(expected)
    if not owner or owner["full_name"] != "Chelsea" or owner["role"] != "Salon Manager":
        raise ValueError("Expected reviewed manager Chelsea")
    updates = []
    for old, new in zip(staff, expected):
        new["role"] = display_role(new["role"])
        delta = {key: new[key] for key in ("escalations", "escalation_hours", "role") if old[key] != new[key]}
        if delta:
            updates.append((old, delta))
    print("Profile fields", sorted(changes), "staff changed", len(updates), "escalation contact", owner["full_name"])
    print("Role casing", [old["full_name"] for old, delta in updates if "role" in delta])
    print("Inbound 00:00-24:00, outbound 08:00-20:00, published hours preserved")
    if sys.argv[1:] != ["--apply"]:
        return
    if read() != (business, staff):
        raise ValueError("Demo changed during review")
    if changes:
        result = (db.table("businesses").update(changes).eq("id", BUSINESS_ID)
                  .eq("is_demo", True).eq("demo_generation", GENERATION).eq("demo_state", "active").execute())
        if len(result.data) != 1:
            raise ValueError("Profile update rejected")
    for old, delta in updates:
        verify(db)
        query = db.table("staff").update(delta).eq("id", old["id"]).eq("business_id", BUSINESS_ID)
        query = query.is_("escalations", "null") if old["escalations"] is None else query.eq("escalations", old["escalations"])
        if len(query.execute().data) != 1:
            raise ValueError("Staff update rejected")
    if read() != ({**business, **changes}, expected):
        raise ValueError("Readback mismatch")
    print("Verified all staff, schedule, address and existing avatar and phone values")


def main():
    import os
    from dotenv import dotenv_values
    env = dotenv_values("C:/Users/Keagan/.openclaw/workspace/nodemere/backend/.env")
    for key in ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "NODEMERE_KEK_RING", "NODEMERE_ACTIVE_KEK"):
        if env.get(key):
            os.environ[key] = env[key]
    from backend import config
    db = config.supabase_admin
    if (urlsplit(config.url).hostname != f"{PROJECT_REF}.supabase.co"
            or not isinstance(db, ScopedClient) or not isinstance(db.raw, ProtectedClient)):
        raise ValueError("Expected protected tenant client")
    owner = verify(db.raw)
    tenant = Tenant(actor_id=owner, business_id=BUSINESS_ID, owner_id=owner, role="OWNER",
                    service=True, is_demo=True, demo_generation=GENERATION)
    with tenant_scope(tenant):
        run(db)


if __name__ == "__main__":
    main()
