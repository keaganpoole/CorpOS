"""Exercise the salon escalation trigger on the disposable local demo database."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

from .check_demo_postgres import run


def exercise(cur, scalar, rejected, act, owner, rep, viewer, connect):
    cur.execute("""
        alter table staff add column id uuid primary key default gen_random_uuid(),
            add column working_hours jsonb, add column escalation_hours jsonb,
            add column is_active boolean default true, add column escalations boolean;
        update businesses set industry='Hair salon',demo_state='active' where id=1;
    """)
    migration = Path(__file__).parents[1] / "sql/2026_12_25_demo_salon_escalations.sql"
    cur.execute(migration.read_text())
    ids = [str(uuid4()) for _ in range(4)]
    for member in ids:
        cur.execute("""insert into staff(id,business_id,working_hours,escalations)
                       values (%s,1,'{"Monday":{"enabled":true}}',false)""", (member,))

    def enable(member):
        db = connect()
        try:
            with db, db.cursor() as tx:
                tx.execute("update staff set escalations=true where id=%s", (member,))
            return True
        finally:
            db.close()

    enable(ids[0])
    enable(ids[1])
    assert scalar("select escalations from staff where id=%s", (ids[1],))
    assert not scalar("select escalations from staff where id=%s", (ids[0],))
    assert scalar("select escalation_hours='{}'::jsonb from staff where id=%s", (ids[0],))
    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(enable, ids)) == 4
    assert scalar("select count(*) from staff where business_id=1 and escalations") == 1
    cur.execute("""update staff set working_hours='{"Tuesday":{"enabled":true}}'
                   where business_id=1 and escalations""")
    assert scalar("select escalation_hours=working_hours from staff where escalations")
    cur.execute("update staff set is_active=false where escalations")
    assert not scalar("select count(*) from staff where escalations")
    cur.execute("""insert into staff(business_id,escalations,escalation_hours)
                   values (2,true,'{}'),(2,true,'{}')""")
    assert scalar("select count(*) from staff where business_id=2 and escalations") == 2
    print("PASS: single-choice switching, concurrent salon edits, schedule mirroring, inactive owner and regular tenant isolation")


if __name__ == "__main__":
    run(exercise)
