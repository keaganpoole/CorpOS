"""Exercise the appointment exclusion constraint on an EMPTY, isolated local PostgreSQL fixture.

Initialize a dedicated local PostgreSQL cluster, create the two minimal catalog/
calendar tables, apply the migration, then run this script. Never point at a real tenant.
"""
import argparse
import concurrent.futures
import time
import uuid

import psycopg2

parser = argparse.ArgumentParser()
parser.add_argument("--port", required=True, type=int)
args = parser.parse_args()
assert args.port != 5432, "Use a dedicated fixture cluster, not a default database."

def db():
    return psycopg2.connect(host="127.0.0.1", port=args.port, user="postgres", dbname="postgres", connect_timeout=3)

def row(conn, day, tm, minutes, staff, business=1, status="confirmed", id=None):
    key=id or str(uuid.uuid4())
    with conn.cursor() as cur:
        cur.execute("insert into public.appointments (id,business_id,staff_id,date,time,duration,status) values (%s,%s,%s,%s,%s,%s,%s)", (key,business,staff,day,tm,minutes,status))
    return key

def expect_conflict(fn):
    try:
        fn()
    except psycopg2.Error as e:
        assert e.pgcode == "23P01", e.pgcode
        return
    raise AssertionError("conflicting appointment was accepted")

staff = str(uuid.uuid4())
other = str(uuid.uuid4())
with db() as conn:
    with conn.cursor() as cur:
        cur.execute("select count(*) from public.appointments")
        assert cur.fetchone()[0] == 0, "refusing to test nonempty calendar"
        cur.execute("select count(*) from public.services")
        assert cur.fetchone()[0] == 0, "refusing to test nonempty service catalog"
        cur.execute("insert into public.services(id,duration_minutes) values (%s,90)", (str(uuid.uuid4()),))
        cur.execute("select duration_minutes from public.services")
        assert cur.fetchone()[0] == 90
    conn.commit()

first=db()
winner=row(first,"2030-01-07","10:00",60,staff)
def competing():
    conn=db()
    try:
        expect_conflict(lambda: row(conn,"2030-01-07","10:30",45,staff))
        conn.rollback()
        return True
    finally:
        conn.close()
with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
    future=pool.submit(competing)
    time.sleep(.3)
    assert not future.done(), "concurrent second write did not wait for first"
    first.commit()
    assert future.result(timeout=8)
first.close()

with db() as conn:
    with conn.cursor() as cur:
        cur.execute("select count(*) from public.appointments")
        assert cur.fetchone()[0] == 1
    row(conn,"2030-01-07","11:00",30,staff)
    row(conn,"2030-01-07","10:00",60,other)
    row(conn,"2030-01-07","10:00",60,staff,business=2)
    cancelled=row(conn,"2030-01-07","10:10",15,staff,status="cancelled")
    mover=row(conn,"2030-01-08","09:00",60,staff)
    conn.commit()
    with conn.cursor() as cur:
        expect_conflict(lambda: cur.execute("update public.appointments set date='2030-01-07', time='10:15' where id=%s",(mover,)))
    conn.rollback()
    with conn.cursor() as cur:
        cur.execute("select date::text,time from public.appointments where id=%s",(mover,))
        assert cur.fetchone()==("2030-01-08","09:00")
        cur.execute("update public.appointments set status='cancelled' where id=%s",(winner,))
    conn.commit()
    row(conn,"2030-01-07","10:00",60,staff)
    row(conn,"2030-01-10","23:30",60,staff)
    conn.commit()
    expect_conflict(lambda:row(conn,"2030-01-11","00:15",30,staff))
    conn.rollback()
    row(conn,"2030-01-11","00:30",30,staff)
    conn.commit()
    with conn.cursor() as cur:
        expect_conflict(lambda:cur.execute("update public.appointments set status='confirmed' where id=%s",(cancelled,)))
    conn.rollback()
print("PASS: configured duration, concurrent overlaps, adjacency, distinct staff/tenant, cancelled slots, rejected move preserves old slot, cross-midnight overlap, reactivation.")
