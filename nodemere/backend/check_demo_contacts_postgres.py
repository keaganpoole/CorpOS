"""Test encrypted contact batch rollback and replay on a disposable loopback database."""
from pathlib import Path
from uuid import uuid4

from psycopg2 import Error
from psycopg2.extras import Json

from .check_demo_postgres import run
from .check_preparation_postgres import extend


def exercise(cur, scalar, rejected, act, owner, rep, viewer, connect):
    extend(cur)
    root = Path(__file__).parents[1] / "sql"
    cur.execute("alter table people add column security_revision bigint not null default 0, add column contacts jsonb")
    cur.execute((root / "2026_12_24_demo_outbound_destination.sql").read_text())
    cur.execute((root / "2026_12_25_demo_contact_details.sql").read_text())
    cur.execute("update businesses set demo_state='active' where id=1")
    prep = str(uuid4())
    cur.execute("""insert into nodemere_private.demo_preparations(id,business_id,generation,actor,stage,
                    outbound_destination_confirmed) values (%s,1,2,%s,'prepared',true)""", (prep, rep))
    cur.execute("""insert into people(business_id,user_id,encryption_record_id,phone,email)
                    select 1,%s,gen_random_uuid(),'ndmenc:v1:old','ndmenc:v1:old' from generate_series(1,200)""", (rep,))
    cur.execute("select id,encryption_record_id from people where business_id=1")
    batch = [dict(id=i, binding=bind, revision=0, phone="ndmenc:v1:phone", email="ndmenc:v1:email")
             for i, bind in cur.fetchall()]
    sealed = Json({"_nodemere_envelope": {"test": True}})
    def save(rows, epoch=2):
        return scalar("select nodemere_save_demo_contacts(%s,1,%s,%s,%s,%s)",
                      (rep, epoch, prep, Json(rows), sealed))

    # The production table already has a contacts column. Reproduce the failure
    # against the original function before exercising the replacement.
    try:
        save(batch)
    except Error as exc:
        assert exc.pgcode == "42P10"
    else:
        raise AssertionError("Expected the original contacts argument collision")
    assert scalar("select nodemere_demo_contact_route(1,2)") is None
    cur.execute((root / "2026_12_25_demo_contact_argument.sql").read_text())
    for rows, epoch in [(batch[:-1]+[dict(batch[-1], revision=1)], 2), (batch, 1), (batch[:-1]+[batch[0]], 2)]:
        try:
            save(rows, epoch)
        except Error:
            pass
        else:
            raise AssertionError("Invalid batch succeeded")
        assert scalar("select count(*) from people where business_id=1 and phone='ndmenc:v1:old' and email='ndmenc:v1:old'") == 200
        assert scalar("select nodemere_demo_contact_route(1,2)") is None
    assert save(batch) == 200
    assert scalar("select count(*) from people where business_id=1 and phone='ndmenc:v1:phone' and email='ndmenc:v1:email'") == 200
    assert scalar("select nodemere_demo_contact_route(1,2)")["id"] == prep
    assert scalar("select nodemere_demo_contact_route(1,3)") is None
    try:
        save(batch)
    except Error:
        pass
    else:
        raise AssertionError("Replay rewrote data")
    cur.execute((root / "2026_12_25_demo_contact_edits.sql").read_text())
    replacement = [dict(record, phone="ndmenc:v1:new-phone", email="ndmenc:v1:new-email") for record in batch]
    updated = Json({"_nodemere_envelope": {"test": "second"}})
    def edit(rows, expected):
        return scalar("select nodemere_update_demo_contacts(%s,1,2,%s,%s,%s,%s)",
                      (rep, prep, Json(rows), updated, expected))

    for rows, expected in ((replacement, None), (replacement[:-1] + [dict(replacement[-1], revision=1)], sealed)):
        try:
            edit(rows, expected)
        except Error:
            pass
        else:
            raise AssertionError("Stale or partial edit succeeded")
        assert scalar("select count(*) from people where business_id=1 and phone='ndmenc:v1:phone' and email='ndmenc:v1:email'") == 200
        assert scalar("select nodemere_demo_contact_route(1,2)")["contact_details"] == sealed.adapted
    assert edit(replacement, sealed) == 200
    assert scalar("select count(*) from people where business_id=1 and phone='ndmenc:v1:new-phone' and email='ndmenc:v1:new-email'") == 200
    assert scalar("select nodemere_demo_contact_route(1,2)")["contact_details"] == updated.adapted
    cur.execute("alter table staff add column phone text, add column security_revision bigint not null default 0")
    cur.execute((root / "2026_12_25_demo_escalation_contacts.sql").read_text())
    cur.execute("insert into staff(business_id,phone) values(1,'ndmenc:v1:staff-old') returning id")
    staff_id = cur.fetchone()[0]
    cur.execute("insert into people(business_id,user_id,encryption_record_id,phone,email) values (1,%s,gen_random_uuid(),'ndmenc:v1:old','ndmenc:v1:old') returning id,encryption_record_id", (rep,))
    new_id, binding = cur.fetchone()
    replacement.append(dict(id=new_id, binding=binding, revision=0, phone="ndmenc:v1:new-phone", email="ndmenc:v1:new-email"))
    replacement = [dict(row, needs_update=True) for row in replacement]
    staff = [dict(id=str(staff_id), revision=0, phone="ndmenc:v1:escalation", needs_update=True)]
    third = Json({"_nodemere_envelope": {"test": "third"}})
    def edit_all(rows, staff_rows):
        return scalar("select nodemere_update_demo_all_contacts(%s,1,2,%s,%s,%s,%s,%s)",
                      (rep, prep, Json(rows), third, updated, Json(staff_rows)))
    try:
        edit_all(replacement[:-1], staff)
    except Error:
        pass
    else:
        raise AssertionError("Partial roster succeeded")
    assert scalar("select phone from staff where id=%s", (staff_id,)) == "ndmenc:v1:staff-old"
    assert scalar("select nodemere_demo_contact_route(1,2)")["contact_details"] == updated.adapted
    assert edit_all(replacement, staff) == 201
    assert scalar("select phone from staff where id=%s", (staff_id,)) == "ndmenc:v1:escalation"
    assert scalar("select count(*) from people where business_id=1 and phone='ndmenc:v1:new-phone'") == 201
    unchanged = [dict(row, needs_update=False) for row in replacement]
    staff_unchanged = [dict(staff[0], needs_update=False)]
    assert scalar("select nodemere_update_demo_all_contacts(%s,1,2,%s,%s,%s,%s,%s)",
                  (rep, prep, Json(unchanged), third, third, Json(staff_unchanged))) == 0
    cur.execute("insert into people(business_id,user_id,encryption_record_id,phone,email) values (1,%s,gen_random_uuid(),'ndmenc:v1:old','ndmenc:v1:old') returning id,encryption_record_id", (rep,))
    new_id, binding = cur.fetchone()
    unchanged.append(dict(id=new_id, binding=binding, revision=0, phone="ndmenc:v1:new-phone", email="ndmenc:v1:new-email", needs_update=True))
    assert scalar("select nodemere_update_demo_all_contacts(%s,1,2,%s,%s,%s,%s,%s)",
                  (rep, prep, Json(unchanged), third, third, Json(staff_unchanged))) == 1
    # Model the installed handoff schema without broadening existing preparation privileges.
    cur.execute("alter table businesses add column prospect_demo boolean not null default false")
    cur.execute("alter table business_memberships add column if not exists locker_demo_owner boolean default false")
    cur.execute("insert into business_memberships(user_id,business_id,role,status,locker_demo_owner) values (%s,1,'OWNER','active',true)", (owner,))
    cur.execute((root.parent / "supabase/migrations/20261231003500_locker_owner_demo_contacts.sql").read_text())
    for actor in (owner, rep):
        assert scalar("select nodemere_prepared_demo_contacts(%s,1,2)", (actor,))["id"] == prep
    assert scalar("select nodemere_prepared_demo_contacts(%s,1,2)", (viewer,)) is None
    assert scalar("select nodemere_prepared_demo_contacts(%s,1,3)", (owner,)) is None
    assert scalar("select nodemere_prepared_demo_contacts(%s,2,2)", (owner,)) is None
    for role in ("anon", "authenticated"):
        rejected(role, f"select nodemere_prepared_demo_contacts('{owner}',1,2)")
    unchanged[-1]["needs_update"] = False
    fourth = Json({"_nodemere_envelope": {"test": "owner"}})
    assert scalar("select nodemere_update_demo_all_contacts(%s,1,2,%s,%s,%s,%s,%s)",
                  (owner, prep, Json(unchanged), fourth, third, Json(staff_unchanged))) == 0
    assert scalar("select nodemere_demo_contact_route(1,2)")["contact_details"] == fourth.adapted
    assert scalar("select actor from nodemere_private.demo_preparations where id=%s", (prep,)) == rep
    cur.execute("update businesses set prospect_demo=true where id=1")
    assert scalar("select nodemere_prepared_demo_contacts(%s,1,2)", (owner,)) is None
    assert scalar("select nodemere_prepared_demo_contacts(%s,1,2)", (rep,))["id"] == prep
    cur.execute("update businesses set prospect_demo=false where id=1")
    cur.execute("update business_memberships set locker_demo_owner=false where business_id=1 and user_id=%s", (owner,))
    assert scalar("select nodemere_prepared_demo_contacts(%s,1,2)", (owner,)) is None
    print("PASS: owner access and save, original rep preserved, prospect and unauthorized callers denied")
    print("PASS: stale generation, duplicate IDs, revision conflict, rollback, confirmation, replay and second save")


if __name__ == "__main__":
    run(exercise)
