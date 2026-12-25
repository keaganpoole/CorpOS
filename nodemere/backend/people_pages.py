"""Read only one People page. Protected fields are compared after decryption."""
import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, Field, field_validator


SEARCH_FIELDS = (
    "first_name", "last_name", "phone", "email", "street_address", "city", "state", "zip_code",
    "preferred_contact_method", "preferred_language", "best_time_to_contact", "source",
    "lead_source_detail", "updated_at", "last_inbound_call_at", "last_outbound_call_at",
    "last_call_status", "missed_call_count", "callback_due_at", "payment_status", "balance_due",
    "special_instructions", "stripe_customer_id", "stripe_payment_method_id",
)
SORT_FIELDS = set(SEARCH_FIELDS) | {"notes", "do_not_call", "created_at"}


class PeopleSort(BaseModel):
    field: str = Field(max_length=128)
    direction: Literal["asc", "desc"]

    @field_validator("field")
    @classmethod
    def known_field(cls, value):
        if value not in SORT_FIELDS and not re.fullmatch(r"custom_[a-zA-Z0-9_-]+", value):
            raise ValueError("Unsupported People sort")
        return value


class PeoplePage(BaseModel):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=200)
    search: str = Field(default="", max_length=500)
    source: str = Field(default="All", max_length=64)
    contact: Literal["all", "callable", "do-not-call"] = "all"
    sort: list[PeopleSort] = Field(default_factory=list, max_length=32)


def _source(value):
    return re.sub(r"[_\s-]+", " ", str(value or "").strip()).lower()


def _sort_key(row, field):
    value = (row.get("custom_fields") or {}).get(field) if field.startswith("custom_") else row.get(field)
    if value is None or value == "":
        return (2, "")
    if isinstance(value, list):
        return (1, ",".join(map(str, value)).lower())
    text = str(value)
    numeric = re.match(r"^\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)", text)
    if numeric:
        return (0, float(numeric.group()))
    return (1, "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c)))


def people_page(db, business_id, options):
    def people(columns, **kwargs):
        return db.table("people").select(columns, **kwargs).eq("business_id", business_id)

    start, end = options.offset, options.offset + options.limit
    search = options.search.lower()
    source = _source(options.source) if options.source != "All" else None
    contact = options.contact != "all"
    if not search and not source and not options.sort:
        query = people("*", count="exact")
        if contact:
            query = query.eq("do_not_call", options.contact == "do-not-call")
        page = query.order("created_at", desc=True).order("id", desc=True).range(start, end - 1).execute()
        total = people("id", count="exact").limit(1).execute().count if contact else page.count
        return {"rows": page.data or [], "count": page.count, "total": total}

    # Scan only fields required by this query, then hydrate just the requested IDs.
    columns = {"id", "created_at"}
    if search:
        columns.update(SEARCH_FIELDS)
    if source:
        columns.add("source")
    for rule in options.sort:
        columns.add("custom_fields" if rule.field.startswith("custom_") else rule.field)
    query = people(",".join(sorted(columns)), count="exact").order("created_at", desc=True).order("id", desc=True)
    if contact:
        query = query.eq("do_not_call", options.contact == "do-not-call")
    matches = []
    offset = 0
    while True:
        batch = query.range(offset, offset + 499).execute()
        for row in batch.data or []:
            if source and _source(row.get("source")) != source:
                continue
            if search and search not in " ".join(str(row[key]) for key in SEARCH_FIELDS if row.get(key)).lower():
                continue
            matches.append(row)
        offset += len(batch.data or [])
        if not batch.data or offset >= batch.count:
            break
    for rule in reversed(options.sort):
        matches.sort(key=lambda row: _sort_key(row, rule.field), reverse=rule.direction == "desc")
    ids = [row["id"] for row in matches[start:end]]
    records = people("*").in_("id", ids).execute().data if ids else []
    by_id = {row["id"]: row for row in records}
    total = people("id", count="exact").limit(1).execute().count if contact else batch.count
    return {"rows": [by_id[key] for key in ids if key in by_id], "count": len(matches), "total": total}
