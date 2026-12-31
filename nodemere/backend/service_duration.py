"""Strict catalog duration values used for service configuration and booking."""
import re


def normalize_service_duration(value):
    """None means not configured; never invent a value from billing units."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("Service duration must be a whole number of minutes (1–1440).")
    if isinstance(value, str):
        if not re.fullmatch(r"[0-9]{1,4}", value.strip()):
            raise ValueError("Service duration must be a whole number of minutes (1–1440).")
        value = int(value)
    if not isinstance(value, int) or not 1 <= value <= 1440:
        raise ValueError("Service duration must be a whole number of minutes (1–1440).")
    return value


def configured_duration(service, previous_duration=None):
    """A same-service reschedule can retain a previously recorded duration."""
    previous = normalize_service_duration(previous_duration)
    return previous if previous is not None else normalize_service_duration((service or {}).get("duration_minutes"))


def slot_conflict_error(exc):
    """PostgreSQL exclusion violations are ordinary availability conflicts."""
    return getattr(exc, "code", None) == "23P01" or (
        "appointments_staff_slot_exclusion" in str(exc)
        and "conflict" in str(exc).lower()
    )
