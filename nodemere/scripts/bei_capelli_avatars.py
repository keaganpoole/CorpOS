"""Scoped, dry-run-first staff avatar enrichment for the existing Bei Capelli demo."""
from pathlib import Path
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.backfill_bei_capelli_demo import BUSINESS_ID, GENERATION, PROJECT_REF, EXPECTED_HIRES, _rows
from backend.authorization import Tenant, tenant_scope, ScopedClient
from backend.protected_data import ProtectedClient


def verify(db):
    business = db.table("businesses").select("id,user_id,name,is_demo,demo_generation,demo_state,address,city,state,zip").eq("id", BUSINESS_ID).single().execute().data
    if (business["name"] != "Bei Capelli" or business["is_demo"] is not True
            or business["demo_generation"] != GENERATION or business["demo_state"] != "active"
            or business["address"].casefold() != "300 roundwood drive"
            or business["city"].casefold() != "scarborough" or business["state"].upper() != "ME"
            or str(business["zip"]) != "04074"):
        raise ValueError("Demo identity mismatch")
    return business["user_id"]


def roster(db):
    verify(db)
    staff = _rows(db, "staff", "id,full_name,avatar")
    people = _rows(db, "people", "id")
    hires = _rows(db, "hired_receptionists", "id,full_name,status,is_active")
    if (len(staff) != 46 or len(people) != 200
            or EXPECTED_HIRES != {row["full_name"] for row in hires}
            or {row["id"] for row in hires} != {56, 57}):
        raise ValueError("Roster or hire mismatch")
    print("Verified demo 22 generation 3, 46 staff, 200 People, both hires")
    return staff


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
        staff = roster(db)
        from backend.demo_staff_photos import candidates, match, download, upload
        from backend.demo_research_web import PublicWeb, domain
        web = PublicWeb()
        page = web.fetch("https://www.beicapelli.com/artist/", lambda url: domain(url) == "beicapelli.com")
        evidence = list(candidates(page))
        photos, counts = match(staff, evidence)
        if sys.argv[1:] == ["--verify"]:
            from hashlib import sha256
            from json import dumps
            eligible = [dict(row, avatar=None) for row in staff]
            expected, totals = match(eligible, evidence)
            if totals["matched"] != 36 or totals["missing"] != 10:
                raise ValueError("Unexpected match count")
            bucket = db.storage.from_("staff-avatars")
            folder = f"{owner}/{BUSINESS_ID}/"
            records = []
            for row in staff:
                photo = expected.get(row["id"])
                if not photo:
                    if row["avatar"]:
                        raise ValueError("Unexpected avatar")
                    records.append(dict(name=row["full_name"], status="missing"))
                    continue
                path = urlsplit(row["avatar"]).path.split("/staff-avatars/", 1)[1]
                if not path.startswith(folder) or bucket.get_public_url(path) != row["avatar"]:
                    raise ValueError("Unexpected avatar path")
                data = bucket.download(path)
                if data != download(web, photo):
                    raise ValueError("Image mismatch")
                records.append(dict(**photo, status="verified", sha256=sha256(data).hexdigest()))
            print(dumps(records, indent=2))
            return
        print(counts, flush=True)
        print("Skipped:", [row["full_name"] for row in staff if row["id"] not in photos], flush=True)
        print("Matched:", [row["full_name"] for row in staff if row["id"] in photos], flush=True)
        if sys.argv[1:] != ["--apply"]:
            return
        if counts != dict(matched=36, missing=10, existing=0, ambiguous=0):
            raise ValueError("Expected reviewed roster")
        from concurrent.futures import ThreadPoolExecutor

        def fetch_photo(item):
            i, photo = item
            return i, download(PublicWeb(), photo)
        with ThreadPoolExecutor(max_workers=3) as pool:
            contents = dict(pool.map(fetch_photo, photos.items()))
        if len(set(contents.values())) != len(contents):
            raise ValueError("Duplicate image content")
        if roster(db) != staff:
            raise ValueError("Staff changed")
        saved = {}
        for row in staff:
            if row["id"] in contents:
                verify(db)
                saved[row["id"]] = upload(db, tenant, row, contents[row["id"]])
                print("Verified", row["full_name"], flush=True)
        if any(row["avatar"] != saved.get(row["id"]) for row in roster(db)):
            raise ValueError("Final staff verification failed")
        print("Verified total:", len(saved))


if __name__ == "__main__":
    main()

