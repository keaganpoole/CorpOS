"""Display and escalation rules used only by the salon demo template."""
from copy import deepcopy
import re

ABBREVIATIONS = {"NW", "NE", "SW", "SE", "N", "S", "W", "E", "PO", "P.O.", "US", "USA",
                 "NYC", "DC", "UK", "LLC", "LTD", "III", "II", "IV", "VI", "VII", "VIII",
                 "HQ", "CEO", "CFO", "COO", "HR", "VIP", "A+", "LGBTQ", "RN", "MD", "PhD"}


def display(value, *, state=False, lowercase=False):
    # Website CSS can make an entire staff name or address lowercase. Only
    # normalize those identified fields; mixed case and brands stay untouched.
    if value and lowercase and value.islower():
        value = value.upper()
    if not value or not value.isupper():
        return value
    if state and len(value.strip()) == 2:
        return value

    def word(match):
        token = match.group()
        if token in ABBREVIATIONS or len(token) == 1:
            return token
        if token.startswith("MC") and len(token) > 3:
            return "Mc" + token[2:].capitalize()
        return token.capitalize()
    result = re.sub(r"[^\W\d_]+", word, value)
    return re.sub(r"(?<=\w)(['’])S\b", r"\1s", result)


def display_role(value):
    if value:
        value = re.sub(r"\bLEVEL(?= \d)", "Level", display(value, lowercase=True))
    return value


def call_defaults(hours, *, inbound=True, outbound=True):
    result = deepcopy(hours)
    for day in result["days"].values():
        layers = day["layers"]
        if inbound:
            layers["inbound"] = dict(enabled=True, start=0, end=24)
        if outbound:
            layers["outbound"] = dict(enabled=True, start=8, end=20)
        day["enabled"] = any(layer["enabled"] for layer in layers.values())
    return result


def available(row):
    return row.get("is_active") is not False and any(
        shift.get("enabled") for shift in (row.get("working_hours") or {}).values())


def assign_escalations(staff):
    """Prefer an explicit selection. Only infer a unique available leadership role."""
    eligible = [row for row in staff if available(row)]
    explicit = [row for row in eligible if row.get("escalations") is True or
                (row.get("escalations") is None and any(
                    shift.get("enabled") for shift in (row.get("escalation_hours") or {}).values()))]
    owner = explicit[0] if len(explicit) == 1 else None
    if owner is None:
        for pattern in (r"\b(?:owner|manager)\b", r"\b(?:director|lead|head)\b"):
            leads = [row for row in eligible if re.search(pattern, row.get("role") or "", re.I)]
            if leads:
                owner = leads[0] if len(leads) == 1 else None
                break
    for row in staff:
        row["escalations"] = row is owner
        row["escalation_hours"] = deepcopy(row["working_hours"]) if row is owner else {}
    return owner
