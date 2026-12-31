"""Translate reviewed evidence into a business catalog without database access."""
from collections import defaultdict
from datetime import date
import re
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .demo_salon_rules import assign_escalations, call_defaults, display, display_role
from .demo_knowledge import render_knowledge
from .demo_research_facts import DAYS, FIELDS, SuppliedFact, duration_value, folded, hours_key, price_value, weekdays


class Answer(SuppliedFact):
    fictional: bool = False

    @model_validator(mode="after")
    def valid(self):
        if self.field not in FIELDS[self.area] or (self.confirmed and self.fictional):
            raise ValueError("Use a supported field and a single origin")
        if self.area in {"staff", "services", "faqs"} and not self.entity:
            raise ValueError("Provide a name or FAQ question")
        return self


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fact: int = Field(ge=0)
    option: int = Field(ge=0)


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    choices: list[Choice] = Field(default_factory=list, max_length=500)
    answers: list[Answer] = Field(default_factory=list, max_length=500)
    allow_fiction: bool = False


def window(raw):
    """Accept one unambiguous shift. Don't guess split shifts or overnight hours."""
    value = hours_key(raw).replace("to", "-")
    if value == "closed":
        return {"enabled": False, "open": "09:00", "close": "17:00"}
    times = []
    for part in value.split("-"):
        match = re.fullmatch(r"(\d{1,2}):([0-5]\d)(am|pm)?", part)
        if not match:
            return None
        hour, minute, period = match.groups()
        h = int(hour)
        if h > 23 or period and not 1 <= h <= 12:
            return None
        times.append(f"{(h % 12 + 12 * (period == 'pm') if period else h):02d}:{minute}")
    if len(times) == 2 and times[0] < times[1]:
        return {"enabled": True, "open": times[0], "close": times[1]}


def staff_hours(name, raw):
    shifts = {}
    for line in filter(str.strip, re.split(r"[;\n]", raw)):
        match = re.fullmatch(r"(.+?)[: ]+((?:\d.*)|closed)", line.strip(), re.I)
        if not match or not (shift := window(match[2])) or any(d not in DAYS for d in weekdays(match[1])):
            raise ValueError(f"Clarify {name}'s shifts as Mon-Fri 09:00-17:00, separated by semicolons.")
        for day in weekdays(match[1]):
            if day in shifts and shifts[day] != shift:
                raise ValueError(f"Clarify {name}'s {day} shift.")
            shifts[day] = shift
    return shifts


def business_hours(shifts, channels):
    def decimal(t):
        return int(t[:2]) + int(t[3:]) / 60
    days = {}
    for day, business in shifts.items():
        layers = {}
        for key, week in {"business": shifts, **channels}.items():
            shift = week.get(day, window("closed")) if week else business
            layers[key] = dict(enabled=shift["enabled"], start=decimal(shift["open"]), end=decimal(shift["close"]))
        days[day] = dict(enabled=any(v["enabled"] for v in layers.values()), layers=layers)
    return call_defaults({"schema_version": 1, "timeline": {"start": 0, "end": 24}, "days": days},
                         inbound=not channels["inbound"], outbound=not channels["outbound"])


def selected_facts(facts, review):
    """Stable, zero-based choices refer to immutable evidence. Keep *all* sources separately."""
    selections = {item.fact: item.option for item in review.choices}
    if len(selections) != len(review.choices) or any(i >= len(facts) for i in selections):
        raise ValueError("Check the research fact numbers.")
    rows = {}
    for i, fact in enumerate(facts):
        options = fact["options"]
        if i in selections:
            if selections[i] >= len(options):
                raise ValueError("Check the selected option number.")
            options = [options[selections[i]]]
        elif fact["status"] == "conflict":
            raise ValueError(f"Choose the correct value for fact {i} before previewing.")
        elif fact["selected"] is not None:
            options = [o for o in options if o["value"] == fact["selected"]]
        for opt in options:
            origins = sorted({s["origin"] for s in opt["sources"]})
            if i in selections:
                origins.append("user-confirmed")
            key = fact["area"], folded(fact["entity"]), folded(fact["variant"]), fact["field"]
            rows.setdefault(key, []).append(dict(area=key[0], entity=fact["entity"], variant=fact["variant"],
                                                  field=key[3], value=opt["value"], origins=origins, fact=i))
    for answer in review.answers:
        origin = "fictional" if answer.fictional else "user-confirmed" if answer.confirmed else "user-provided"
        entities = weekdays(answer.entity) if answer.field == "weekly_hours" else [answer.entity]
        for entity in entities:
            key = answer.area, folded(entity), folded(answer.variant), answer.field
            old = rows.get(key, [])
            if old and not answer.confirmed and not answer.fictional:
                raise ValueError("Confirm corrections to existing values explicitly.")
            if any("fictional" in v["origins"] and v["value"] == answer.value for v in old):
                origin = "fictional"
            rows[key] = [dict(area=answer.area, entity=entity, variant=answer.variant, field=answer.field,
                              value=answer.value, origins=[origin])]
    return [item for group in rows.values() for item in group]


def build_catalog(report, review, previous_fiction=()):
    exterior = report.get("target", {}).get("demo_industry") == "exterior"
    evidence = selected_facts(report["facts"], review)
    fictional, issues, warnings, defaults = [], [], [], []
    # A subsequent preview can repeat an answer. Retain its original fictional
    # label even if the rep accepted the prior preview or combined it with real text.
    for item in evidence:
        if "fact" in item:
            continue
        for prior in previous_fiction:
            if (prior["area"], prior["field"]) != (item["area"], item["field"]):
                continue
            if prior.get("entity") and folded(prior["entity"]) != folded(item["entity"]):
                continue
            if folded(prior["value"]) in folded(item["value"]):
                item["origins"] = ["fictional"]
                break

    def fallback(label, value, area, field, entity=""):
        if not review.allow_fiction:
            issues.append(label)
        fictional.append(label)
        defaults.append(dict(area=area, field=field, entity=entity, value=str(value), origins=["fictional"]))
        return value

    def area(key):
        return [r for r in evidence if r["area"] == key]

    identity = {r["field"]: r["value"] for r in area("identity")}
    if not identity.get("name"):
        raise ValueError("Confirm the business name.")
    profile = {k: identity[k] for k in ("name", "phone", "email", "city", "state", "zip", "website") if k in identity}
    profile["name"] = display(profile["name"], lowercase=True)
    for field in ("city", "state"):
        if field in profile:
            profile[field] = display(profile[field], state=field == "state", lowercase=True)
    profile.update(address=display(identity.get("street"), lowercase=True),
                   industry=dict(industry="Construction & Remodeling" if exterior else "Beauty & Wellness",
                                 sub_industry=("Exterior Remodeling" if exterior else
                                               identity.get("subindustry") or identity.get("industry") or "Salon"),
                                 appointment_settings={}),
                   business_timezone=identity.get("timezone") or fallback("timezone", "America/New_York", "identity", "timezone"),
                   about_us="", policies="", faq="")
    try:
        ZoneInfo(profile["business_timezone"])
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError("Supply an IANA timezone such as America/Chicago.") from None
    fallback_policy = None
    if not any(r["field"] == "cancellation" for r in area("policies")):
        fallback_policy = fallback("cancellation policy", "Please call at least 24 hours before cancelling.", "policies", "cancellation")
    hours, closed = {}, []
    channels = {"inbound": {}, "outbound": {}}
    for row in area("operations"):
        key, val = row["field"], row["value"]
        if key in ("weekly_hours", "inbound_hours", "outbound_hours"):
            target = hours if key == "weekly_hours" else channels[key.split("_")[0]]
            for day in weekdays(row["entity"]):
                if day not in DAYS or not (shift := window(val)):
                    raise ValueError(f"Clarify {row['entity']} hours using 09:00-17:00 or Closed.")
                if day in target and target[day] != shift:
                    raise ValueError(f"Clarify the conflicting {day} {key}.")
                target[day] = shift
        elif key in {"closures", "exceptions"}:
            dates = re.findall(r"\b\d{4}-\d\d-\d\d\b", val)
            if key == "closures" and dates:
                closed.extend(date.fromisoformat(d).isoformat() for d in dates)
            else:
                warnings.append(f"Review calendar exception manually: {val}")
        # Other operations rules are formatted individually in the Policies tab.
    for day in DAYS:
        if day not in hours:
            hours[day] = window(fallback(f"{day} hours", "Closed" if day == "Sunday" else "09:00-18:00",
                                         "operations", "weekly_hours", day))
    if not any(h["enabled"] for h in hours.values()):
        raise ValueError("The business needs at least one open day.")
    profile["business_hours"] = business_hours(hours, channels)

    def grouped(key):
        groups = defaultdict(dict)
        for r in area(key):
            row = groups[(folded(r["entity"]), folded(r["variant"]))]
            row.update(entity=r["entity"], variant=r["variant"])
            field = r["field"]
            row[field] = "\n".join(filter(None, (row.get(field), r["value"])))
        return groups

    catalog = grouped("services")
    if exterior and not catalog:
        raise ValueError("Confirm at least one exterior service the business offers.")
    if not catalog:
        for name, price, minutes in (("Haircut", "$55", 45), ("Blowout", "$40", 30), ("Highlights", "$135+", 90)):
            catalog[folded(name), ""] = dict(entity=name, variant="",
                name=fallback("service " + name, name, "services", "name", name),
                price=fallback(name + " price", price, "services", "price", name),
                duration=fallback(name + " duration", f"{minutes} min", "services", "duration", name))
    services, durations = [], {}
    labels = set()
    variants = {key for key, v in catalog if v}
    for (key, variant), item in catalog.items():
        if not variant and key in variants and not item.get("price"):
            continue
        row = {**catalog.get((key, ""), {}), **item}
        name = display(row.get("name", row["entity"]), lowercase=True)
        # Some menus repeat the item name in the variant column. Keep the
        # original evidence key for review, but show the label only once.
        suffix = display(row["variant"], lowercase=True) if variant else ""
        label = f"{name} ({suffix})" if suffix and folded(suffix) != folded(name) else name
        price = price_value(row.get("price") or fallback(label + " price", "quote" if exterior else "$55",
                                                         "services", "price", row["entity"]))
        kind = price["kind"]
        if kind == "unavailable":
            warnings.append(f"Excluded unavailable service: {label}")
            continue
        if folded(label) in labels:
            raise ValueError(f"Resolve the repeated service name: {label}.")
        labels.add(folded(label))
        if kind == "unspecified" or price["currency"] not in (None, "USD", "$"):
            raise ValueError(f"Resolve the USD price for {label} or specify quote.")
        minutes = duration_value(row.get("duration", ""))["minutes"] or fallback(
            label + " duration", 60 if exterior else 45, "services", "duration", row["entity"])
        if not 1 <= minutes <= 1440:
            raise ValueError(f"Check the duration for {label}.")
        service_id = str(uuid4())
        durations[service_id] = minutes
        services.append(dict(id=service_id, name=label, category=display(row.get("category", "General"), lowercase=True),
                             description="\n".join(row[k] for k in ("description", "requirements", "booking_guidance") if row.get(k)),
                             unit=row.get("unit", ""), price_type="starting_at" if kind == "starting" else kind,
                             price_min=None if kind in ("quote", "free") else price["minimum"],
                             price_max=price["maximum"] if kind == "range" else None,
                             is_active=True, sort_order=len(services)))

    team = grouped("staff")
    if not team:
        for name in (("June Reed",) if exterior else ("June Reed", "Emery Lane", "Ari Watts")):
            team[folded(name), ""] = dict(entity=name, name=fallback("staff " + name, name, "staff", "name", name))
    staff, offerings = [], []
    for row in team.values():
        source_name = row.get("name", row["entity"])
        name = display(source_name, lowercase=True)
        if (source_name.isupper() and folded(row["entity"]) == folded(source_name)
                and not row["entity"].isupper() and not row["entity"].islower()):
            name = row["entity"]
        parts = name.split(maxsplit=1)
        shifts = staff_hours(name, row.get("working_hours", ""))
        role = display_role(row.get("role")) or fallback(
            name + " role", "Project Manager" if exterior else "Stylist", "staff", "role", name)
        member = dict(id=str(uuid4()), full_name=name, first_name=parts[0], last_name=parts[1] if len(parts) > 1 else "",
                      role=role, staff_type="team_member", is_active=True, working_hours=shifts,
                      escalation_hours=staff_hours(name, row.get("escalation_hours", "")),
                      knowledge="\n".join(row[k] for k in ("bio", "specialties", "guidance", "services") if k in row))
        staff.append(member)
        if re.search(r"\b(receptionist|front desk|assistant|admin|coordinator)\b", role, re.I) and not row.get("services"):
            continue
        if not shifts:
            member["working_hours"] = fallback(name + " shifts", hours, "staff", "working_hours", name)
        offered = {folded(s) for s in re.split(r"[,;\n]", row.get("services", "")) if s.strip()}
        if not offered:
            fallback(name + " service assignments", ", ".join(s["name"] for s in services), "staff", "services", name)
        matched = set()
        for service in services:
            keys = {folded(service["name"]), folded(service["name"].split(" (")[0])}
            if offered and not keys & offered:
                continue
            matched.update(keys)
            offerings.append(dict(staff_id=member["id"], service_id=service["id"], minutes=durations[service["id"]]))
        if offered - matched:
            raise ValueError(f"Match {name}'s service assignments to exact menu names.")
    if not offerings:
        raise ValueError("Provide at least one bookable team member and service.")
    assigned = {item["service_id"] for item in offerings}
    unassigned = [s["name"] for s in services if s["id"] not in assigned]
    if unassigned:
        raise ValueError("Assign a provider for: " + ", ".join(unassigned[:10]))
    if issues:
        raise ValueError("Ask about missing details, then authorize fictional gaps only if unknown: " + ", ".join(issues[:12]))
    owner = assign_escalations(staff)
    if not owner:
        warnings.append("Choose one available escalation contact by supplying their staff escalation hours.")
    missing_brief = render_knowledge(evidence, profile, fallback_policy)
    if missing_brief:
        warnings.append("Business brief: no reviewed evidence for " + ", ".join(missing_brief) + ".")
    if not profile["faq"]:
        warnings.append("No distinct evidence-backed FAQs available. Ask for useful caller questions before adding unverified answers.")
    fictional.extend(f'{r["area"]} {r["entity"]} {r["field"]}' for r in evidence if "fictional" in r["origins"])
    preset_fields = ["industry", *(k + "_hours" for k, v in channels.items() if not v)]
    return dict(template="exterior-v1" if exterior else "salon-v3",
                profile=profile, staff=staff, services=services, offerings=offerings, closed_dates=closed,
                escalation_contact=owner["full_name"] if owner else None,
                preset_fields=preset_fields, defaults=defaults,
                evidence=evidence, fictional_fields=fictional, warnings=warnings)
