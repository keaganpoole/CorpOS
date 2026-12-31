"""Exact inbound scheduling inputs; consent is a structured tool flag."""
from datetime import date, datetime
import re

def bookable_staff(row):
    """Escalation-only contacts, including the legacy role, do not own slots."""
    return bool(row and row.get("is_active") is True and row.get("staff_type") not in {"transfer_contact", "authorized_representative"})

def exact_fields(values, *, require_time=True):
    d = str(values.get("date") or "")
    t = str(values.get("time") or "")
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            return False
        date.fromisoformat(d)
        if require_time or t:
            if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", t):
                return False
        duration = values.get("duration")
        return not isinstance(duration, bool) and float(duration).is_integer() and 1 <= int(duration) <= 1440
    except (TypeError, ValueError, OverflowError):
        return False

def future_slot(values, now):
    try:
        d = date.fromisoformat(str(values["date"]))
        if not values.get("time"):
            return d >= now.date()
        return datetime.fromisoformat(f"{values['date']}T{values['time']}") > now.replace(tzinfo=None)
    except (ValueError, KeyError, TypeError):
        return False
