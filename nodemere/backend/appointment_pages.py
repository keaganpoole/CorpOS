"""Tenant-scoped appointment list queries. Only explicit searches and protected
sorts need to inspect the full history, and those reads stay on the server."""
import re
from typing import Literal

from pydantic import BaseModel, Field


COLUMNS = ("id,date,time,duration,status,source,notes,person_id,service_id,"
           "staff_id,business_id,receptionist_id,created_at,updated_at")


class SortRule(BaseModel):
    field: Literal["person_id", "service_id", "date", "time", "duration", "status",
                   "source", "notes", "staff_id", "receptionist_id", "created_at", "updated_at"]
    direction: Literal["asc", "desc"]


class AppointmentPage(BaseModel):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=200)
    search: str = Field(default="", max_length=500)
    source: str = Field(default="All", max_length=64)
    status: str = Field(default="all", max_length=64)
    sort: list[SortRule] = Field(default_factory=list, max_length=32)


def _batches(query):
    offset = 0
    while True:
        rows = query.range(offset, offset + 499).execute().data or []
        yield from rows
        if len(rows) < 500:
            return
        offset += len(rows)


def _search_names(db, business_id, agents):
    people = db.table("people").select("id,first_name,last_name,phone,email").eq("business_id", business_id)
    services = db.table("services").select("id,name").eq("business_id", business_id)
    names = {}
    for person in _batches(people.order("id")):
        name = " ".join(filter(None, (person.get("first_name"), person.get("last_name")))).strip()
        names[person["id"]] = name or person.get("phone") or person.get("email") or "Untitled Person"
    return names, {s["id"]: s.get("name") for s in _batches(services.order("id"))}, {
        a["id"]: a.get("full_name") or a.get("name") for a in agents
    }


def _matches(row, search, names):
    people, services, agents = names
    values = (people.get(row.get("person_id")), services.get(row.get("service_id")),
              row.get("date"), row.get("time"), row.get("status"), row.get("source"),
              row.get("notes"), agents.get(row.get("receptionist_id")),
              row.get("created_at"), row.get("updated_at"))
    return search in " ".join(str(value) for value in values if value).lower()


def appointment_page(db, business_id, options, get_agents):
    def records(columns, **kwargs):
        return db.table("appointments").select(columns, **kwargs).eq("business_id", business_id)

    search = options.search.lower()
    filtered = search or options.source != "All" or options.status != "all"
    protected_sort = any(rule.field == "notes" for rule in options.sort)
    query = records(COLUMNS, count="exact")
    if options.status != "all":
        query = query.ilike("status", options.status)
    if options.source != "All":
        source = re.sub(r"[_\s-]+", " ", options.source.strip()).lower()
        query = query.ilike("source", source.replace(" ", "_"))
    for rule in options.sort:
        if rule.field != "notes":
            descending = rule.direction == "desc"
            query = query.order(rule.field, desc=descending, nullsfirst=descending)
    query = query.order("date").order("time").order("id")
    start, end = options.offset, options.offset + options.limit
    if search or protected_sort:
        names = _search_names(db, business_id, get_agents()) if search else None
        rows = [row for row in _batches(query) if not search or _matches(row, search, names)]
        if protected_sort:
            for rule in reversed(options.sort):
                def key(row):
                    value = row.get(rule.field)
                    return value is None or value == "", str(value or "").lower()
                rows.sort(key=key, reverse=rule.direction == "desc")
        count = len(rows)
        rows = rows[start:end]
    else:
        result = query.range(start, end - 1).execute()
        rows, count = result.data or [], result.count
    total = records("id", count="exact").limit(1).execute().count if filtered else count
    return {"rows": rows, "count": count, "total": total}
