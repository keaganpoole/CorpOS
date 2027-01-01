"""Strict scheduling boundaries for the modern, customer-bound outbound tools.

Existing inbound and legacy integrations remain unchanged. These helpers validate
the canonical modern outbound payload and use existing calendar/DB conflict checks;
they do not authenticate the caller or reinterpret spoken consent.
"""
from datetime import date, datetime, timezone
import re
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .inbound_booking import exact_fields
from .service_duration import normalize_service_duration

SCHEDULE_FIELDS = frozenset({"date", "time", "duration", "staff_id", "service_id"})
ACTIVE_STATUSES = frozenset({"pending", "confirmed"})
TERMINAL_STATUSES = frozenset({"cancelled", "completed", "missed"})
EDITABLE_STATUS = ACTIVE_STATUSES | {"cancelled"}


def with_weekday(record):
    """Attach the English calendar weekday to the exact business-local date, for speech only."""
    if not isinstance(record, dict):
        return record
    try:
        day = date.fromisoformat(str(record.get("date") or ""))
        if day.isoformat() != record.get("date"):
            return record
    except (ValueError, TypeError):
        return record
    weekday = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")[day.weekday()]
    return {**record, "weekday": weekday}


def _error(status, reason, *, availability=False):
    result = {"ok": False, "status": status, "reason": reason, "appointment": None}
    if availability:
        result.update(available=False, available_staff=[], available_slots=[])
    return result


def exact_uuid(value):
    """Accept a complete canonical database identifier, not shorthand or a name."""
    if not isinstance(value, str):
        return False
    try:
        return str(UUID(value)) == value.lower()
    except (TypeError, ValueError, AttributeError):
        return False


def exact_person_id(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _supplied(payload, key):
    return payload.get(key) is not None


def _slot(payload):
    return {key: payload.get(key) for key in ("date", "time", "duration")}


def _valid_duration(value):
    try:
        return normalize_service_duration(value) is not None
    except (TypeError, ValueError, OverflowError):
        return False


def availability_error(payload):
    if not _supplied(payload, "service_id"):
        return _error("service_required", "Choose the exact service from get_services.", availability=True)
    if not exact_uuid(payload["service_id"]):
        return _error("unavailable", "Service identifier is invalid.", availability=True)
    for key in ("staff_id", "exclude_appointment_id"):
        if _supplied(payload, key) and not exact_uuid(payload[key]):
            return _error("invalid_slot", "Use the exact returned staff/appointment identifier.", availability=True)
    # Duration comes from the service catalog or authorized existing appointment;
    # never use a model's guess to determine the length of a slot.
    if _supplied(payload, "duration") and not _valid_duration(payload["duration"]):
        return _error("invalid_slot", "Duration must be whole minutes.", availability=True)
    if not exact_fields({**_slot(payload), "duration": 1}, require_time=False):
        return _error("invalid_slot", "Use YYYY-MM-DD and, if requested, HH:MM.", availability=True)
    return None


def create_error(payload):
    if not exact_fields(_slot(payload)) or not _valid_duration(payload.get("duration")):
        return _error("invalid_slot", "Exact date, time and duration are required.")
    if not exact_person_id(payload.get("person_id")) or not all(exact_uuid(payload.get(k)) for k in ("service_id", "staff_id")):
        return _error("invalid_slot", "Use exact customer, service and staff identifiers returned by the tools.")
    if any(_supplied(payload, k) for k in ("receptionist_id", "hired_receptionist_id", "business_id", "user_id", "source", "service", "service_name")):
        return _error("unavailable", "Changing booking identity or selecting a guessed service is not supported.")
    if payload.get("status") not in ACTIVE_STATUSES:
        return _error("invalid_slot", "New appointments must explicitly be pending or confirmed.")
    return None


def update_error(payload, existing):
    """Reject ambiguous/unsupported state changes before writing anything."""
    if not isinstance(existing, dict) or not exact_uuid(payload.get("appointment_id")):
        return _error("unavailable", "Use the exact appointment identifier returned by get_appointments.")
    if str(existing.get("id", "")).lower() != str(payload["appointment_id"]).lower():
        return _error("unavailable", "Appointment not found.")
    old_status = str(existing.get("status") or "").strip().lower()
    if old_status not in ACTIVE_STATUSES:
        return _error("unavailable", "This appointment is no longer active. Do not reopen it; offer to book a new visit if appropriate.")
    if any(_supplied(payload, key) for key in ("person_id", "receptionist_id", "hired_receptionist_id", "business_id", "user_id", "source", "service", "service_name")):
        return _error("unavailable", "Changing appointment ownership is not supported.")
    for field in ("staff_id", "service_id"):
        if _supplied(payload, field) and not exact_uuid(payload[field]):
            return _error("unavailable", "Use exact service or staff identifiers returned by tools.")
    for field in ("date", "time"):
        if _supplied(payload, field):
            candidate = {"date": "2030-01-01", "time": "12:00", "duration": 1, field: payload[field]}
            if not exact_fields(candidate):
                return _error("invalid_slot", "Use exact YYYY-MM-DD and HH:MM for the rescheduled slot.")
    if _supplied(payload, "duration") and not _valid_duration(payload["duration"]):
        return _error("invalid_slot", "Duration must be whole minutes.")
    status = payload.get("status")
    changes = any(_supplied(payload, key) for key in SCHEDULE_FIELDS)
    if status is not None and status not in EDITABLE_STATUS:
        return _error("invalid_slot", "Use pending, confirmed or cancelled; completed/missed are not customer-facing actions.")
    if status == "cancelled" and changes:
        return _error("invalid_slot", "Cancel the selected appointment without simultaneously moving it.")
    if old_status == "confirmed" and status == "pending" and not changes:
        return _error("invalid_slot", "Do not demote a confirmed appointment without a newly agreed booking change.")
    if not changes and status is None:
        notes = payload.get("notes")
        if not isinstance(notes, str) or not notes.strip():
            return _error("invalid_slot", "Provide a specific reschedule, status or agreed note change. Cancellation requires status=cancelled, not a note.")
    return None


def needs_schedule_recheck(existing_status, candidate_status, schedule_changed):
    """Confirmation of a pending slot rechecks availability, even without edits."""
    return str(candidate_status or "").lower() in ACTIVE_STATUSES and (
        bool(schedule_changed)
        or (str(existing_status or "").lower() != "confirmed" and str(candidate_status or "").lower() == "confirmed")
    )


def owns_exclusion(appointment_id, appointment, *, business_id, person_id):
    """Defense-in-depth: no exclusion of another customer's busy appointment."""
    return bool(exact_uuid(appointment_id) and isinstance(appointment, dict)
                and person_id is not None and business_id is not None
                and str(appointment.get("id", "")).lower() == appointment_id.lower()
                and str(appointment.get("business_id")) == str(business_id)
                and str(appointment.get("person_id")) == str(person_id)
                and str(appointment.get("status", "")).lower() in ACTIVE_STATUSES)


def business_now(business, *, now=None):
    """Return an actual business-local time or None; never silently assume UTC."""
    name = (business or {}).get("business_timezone")
    if not name:
        return None
    try:
        zone = ZoneInfo(name)
    except (TypeError, ValueError, ZoneInfoNotFoundError):
        return None
    instant = now or datetime.now(timezone.utc)
    return instant.astimezone(zone) if instant.tzinfo is not None else None


def _wall_utc(wall, zone):
    instants = set()
    for fold in (0, 1):
        instant = wall.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc)
        if instant.astimezone(zone).replace(tzinfo=None) == wall:
            instants.add(instant)
    # DB stores local date/time without a UTC offset; an ambiguous fall-back
    # start or a nonexistent spring-forward start cannot identify one slot.
    return instants.pop() if len(instants) == 1 else None


def future_slot(values, now):
    """Exact local time, rejecting impossible/ambiguous DST wall times."""
    try:
        if now is None or now.tzinfo is None or not exact_fields(values, require_time=False):
            return False
        d = date.fromisoformat(values["date"])
        if not values.get("time"):
            return d >= now.date()
        wall = datetime.fromisoformat(f"{values['date']}T{values['time']}")
        zone = now.tzinfo
        start = _wall_utc(wall, zone)
        if start is None:
            return False
        # Calendar checks operate on same-day local windows; do not claim a
        # wall-clock duration matching elapsed time across a DST transition.
        from datetime import timedelta
        end_wall = wall + timedelta(minutes=int(values["duration"]))
        end = start + timedelta(minutes=int(values["duration"]))
        if end.astimezone(zone).replace(tzinfo=None) != end_wall:
            return False
        return start > now.astimezone(timezone.utc)
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def notice_until_appointment(appointment, business, account_settings=None, *, now=None):
    """Return proven elapsed notice; do not calculate/infer a cancellation fee."""
    try:
        local_now = business_now(business, now=now)
        if local_now is None or not isinstance(appointment, dict):
            return None
        d, tm = str(appointment.get("date") or ""), str(appointment.get("time") or "")
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", d):
            return None
        if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9](?::00)?", tm):
            return None
        wall = datetime.fromisoformat(f"{d}T{tm}")
        utc = _wall_utc(wall, local_now.tzinfo)
        if utc is None:
            return None
        seconds = (utc - local_now.astimezone(timezone.utc)).total_seconds()
        result = {
            "seconds_until_start": int(seconds),
            "appointment_local_start": utc.astimezone(local_now.tzinfo).isoformat(timespec="seconds"),
            "business_local_now": local_now.isoformat(timespec="seconds"),
            "past_or_started": seconds <= 0,
        }
        configured = (account_settings or {}).get("cancellation_window_hours")
        if not isinstance(configured, bool) and configured is not None:
            from math import isfinite
            try:
                hours = float(configured)
            except (ValueError, TypeError, OverflowError):
                hours = float("nan")
            if isfinite(hours) and 0 <= hours <= 24 * 366:
                result["configured_notice_window_hours"] = hours
                result["within_notice_window"] = 0 < seconds < hours * 3600
        return result
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def staff_window_known(window):
    """Fail closed on absent/malformed staff hours, rather than unrestricted."""
    if not isinstance(window, dict) or window.get("enabled") is False:
        return False
    def minutes(value):
        if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d(?::00)?|24:00(?::00)?", value):
            return None
        h, m = map(int, value.split(":")[:2])
        return h * 60 + m
    start, end = minutes(window.get("open")), minutes(window.get("close"))
    return start is not None and end is not None and start < end


def business_window_known(window, *, appointment_time=None, duration=None):
    """A missing schedule is unknown, not proof a business is open."""
    if not isinstance(window, dict) or window.get("enabled") is not True:
        return False
    start, end = window.get("start_minutes"), window.get("end_minutes")
    if not all(isinstance(x, int) and not isinstance(x, bool) for x in (start, end)) or not 0 <= start < end <= 1440:
        return False
    return True


def policy_error(status, account_settings, *, creation=False):
    """Use an explicitly configured business policy, not a new policy default."""
    settings = account_settings or {}
    if creation and status == "confirmed" and settings.get("auto_confirm_appointments") is False:
        return _error("approval_required", "This business requires approval for new appointments. Explain pending status and obtain agreement before creating a pending booking.")
    if status == "cancelled" and settings.get("allow_cancellations") is False:
        return _error("cancellation_unavailable", "This business does not allow automated cancellation. Offer staff help.")
    return None


def observed_write(rows, expected, *, appointment_id=None):
    """A returned DB record must match the requested update before saying saved."""
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        return False
    row = rows[0]
    if not exact_uuid(str(row.get("id") or "")):
        return False
    if appointment_id is not None and str(appointment_id).lower() != str(row["id"]).lower():
        return False
    for key, value in expected.items():
        if key not in {"business_id", "person_id", "date", "time", "duration", "staff_id", "service_id", "status", "notes"}:
            continue
        actual = row.get(key)
        if key == "time" and actual is not None:
            actual = str(actual)[:5]
            value = str(value)[:5]
        elif key in {"date", "duration", "staff_id", "service_id", "person_id", "business_id"} and actual is not None and value is not None:
            actual, value = str(actual), str(value)
        if actual != value:
            return False
    return True
