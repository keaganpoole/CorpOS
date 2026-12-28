"""Exterior remodeling demo. Property and project details are synthetic."""
from datetime import timedelta
from random import Random

from .demo_salon_history import FIRST, LAST, POPULATION

VERSION = "exterior-v1"
PROPERTY_TYPES = ["Single-family home", "Townhouse", "Duplex", "Small commercial"]
STAGES = ["New inquiry", "Inspection scheduled", "Estimate requested", "Estimate review", "Follow-up"]
FIELDS = (
    ("custom_property", "Property type", "select", PROPERTY_TYPES, "Type of building to visit."),
    ("custom_site", "Project address", "text", [], "Street and unit for the site visit."),
    ("custom_project", "Project scope", "text", [], "Service requested for this property."),
    ("custom_stage", "Project stage", "select", STAGES, "Current phase of the inquiry."),
    ("custom_timing", "Preferred timing", "text", [], "When the owner hopes to start."),
    ("custom_access", "Site access", "text", [], "Parking, access or visit instructions."),
)
NOTES = (
    "The owner wants to compare repair and replacement options. Send a written breakdown after the visit.",
    "A neighbor referred them. They have photos of the affected area ready to share.",
    "The property manager will meet the crew. Confirm who can approve the estimate.",
    "They want to keep the existing exterior color if possible. Bring a few finish samples.",
    "The owner works nights. Leave a message and call back after lunch.",
    "The client would like labor and materials listed separately for budgeting.",
    "They are coordinating with another contractor. Confirm the sequence before promising a start date.",
    "The property changed hands recently. Ask whether the prior owner left project paperwork.",
    "They need to plan around a move. A rough lead time would help them book movers.",
    "The owner wants to know which parts of the project can be done in stages.",
    "The client has measurements from a previous estimate. Confirm them on site.",
    "The owner wants a walkthrough before deciding. Allow time for questions about maintenance.",
)
ACCESS = ("Call on arrival", "Use the side entrance", "Check in with the property manager",
          "Park in the driveway", "Please keep the gate closed", "Meet at the front door")
TIMING = ("Within two weeks", "This month", "Before winter", "Flexible", "Next month", "After closing")
STREETS = ("Harbor View", "Birch Hollow", "Ridgeway", "Alder Grove", "Pine Bluff", "Willow Bend")


def people_data(business, offerings, services):
    schema, config = [], {k: {"intakeEnabled": True} for k in ("first_name", "last_name", "phone")}
    for pos, (key, name, kind, options, description) in enumerate(FIELDS):
        settings = dict(description=description, options=options, tableWidth="190px")
        schema.append(dict(business_id=business["id"], field_key=key, field_type=kind, position=pos,
                           label=name, is_active=True, config=settings))
        config[key] = dict(name=name, description=description, intakeEnabled=key in ("custom_site", "custom_project"))
        if options:
            config[key]["options"] = options
    config["__zones"] = [dict(id="exterior-site", color="#0e7490", startColumnId="custom_property",
                              endColumnId="custom_access")]
    config["source"] = dict(name="Referral Source", intakeEnabled=True,
                            options=["Referral", "Website", "Phone", "Google", "Email"])
    rng = Random("exterior-v1")
    names = rng.sample([(f, l) for f in FIRST for l in LAST], POPULATION)
    projects = list(dict.fromkeys(services[o.service_id]["name"] for o in offerings))
    people = {}
    for i, (first, last) in enumerate(names):
        fields = dict(custom_property=rng.choice(PROPERTY_TYPES),
                      custom_site=f"{100+i} {rng.choice(STREETS)} Lane",
                      custom_project=projects[i % len(projects)], custom_stage="New inquiry",
                      custom_timing=rng.choice(TIMING), custom_access=rng.choice(ACCESS))
        note = f"{NOTES[i % len(NOTES)]} {fields['custom_access']}. Preferred timing: {fields['custom_timing'].lower()}."
        people[f"client-{i+1}"] = dict(business_id=business["id"], user_id=business["user_id"],
            first_name=first, last_name=last, phone=f"+1{202 if i < 100 else 212}55501{i%100:02d}",
            email=f"{first}.{last}@example.invalid".lower(), notes=note, custom_fields=fields,
            source=rng.choice(config["source"]["options"]))
    return schema, config, people


def schedule(calendar, people):
    """Use actual shifts, closures and service assignments for each site visit."""
    calendar.leave_opening()
    bookings = {}
    offers = {}
    for item in calendar.offerings:
        offers.setdefault(calendar.services[item.service_id]["name"], []).append(item)
    for i, (ref, person) in enumerate(people.items()):
        fields = person["custom_fields"]
        candidates = offers[fields["custom_project"]]
        offset = -1 - (i * 17 % 180) if i % 4 else 1 + (i % 21)
        for offer in candidates:
            days = range(offset, offset + 7) if offset > 0 else range(offset, offset - 7, -1)
            row = calendar.book(f"project-{i}", ref, days,
                                only=offer, optional=True)
            if row:
                break
        if not row:
            calendar.warnings.append(f"No site visit available for {ref}.")
            continue
        fields["custom_stage"] = "Inspection scheduled" if offset > 0 else STAGES[2 + i % 3]
        row["notes"] = f"{fields['custom_project']} at {fields['custom_site']}. {person['notes']}"
        bookings[ref] = row
    if not bookings:
        raise ValueError("No available site visits. Check business hours and team shifts.")
    calendar.rows.sort(key=lambda r: (r["date"], r["time"]))
    return bookings
def call_history(calendar, people, bookings):
    """Two linked inquiries per lead, with the visit confirmed only when booked."""
    from datetime import datetime, time, timezone

    calls = []
    for index, (ref, person) in enumerate(people.items()):
        fields = person["custom_fields"]
        name = f"{person['first_name']} {person['last_name']}"
        project, site = fields["custom_project"], fields["custom_site"]
        booking = bookings.get(ref)
        day = calendar.now.date() - timedelta(days=4 + index % 90)
        if booking:
            day = min(day, datetime.fromisoformat(booking["date"]).date() - timedelta(days=2))
        for follow_up in (False, True):
            start = datetime.combine(day + timedelta(days=int(follow_up)), time(9 + index % 7, index % 60),
                                     calendar.now.tzinfo).astimezone(timezone.utc)
            if not follow_up:
                question = f"I'm calling about {project} at {site}. Can someone take a look?"
                reply = f"Let's check availability. When would you like to begin?"
                detail = fields["custom_timing"]
                summary = f"Asked about {project} at {site}. Preferred timing: {detail}."
            elif booking:
                question = "Can you confirm the site visit?"
                reply = f"You're booked for {booking['date']} at {booking['time']}."
                detail = fields["custom_access"]
                summary = f"Confirmed the {project} visit. {detail}."
            else:
                question = "Could someone call me about the estimate?"
                reply = "I'll pass the request to the project team."
                detail = fields["custom_access"]
                summary = f"Requested an estimate callback for {project}."
            turns = [dict(role=role, message=message, time_in_call_secs=i * 10)
                     for i, (role, message) in enumerate((("user", question), ("agent", reply), ("user", detail)))]
            calls.append(dict(id=calendar.identifier(f"exterior-call:{ref}:{follow_up}"), source="demo",
                business_id=calendar.business["id"], user_id=calendar.business["user_id"],
                demo_generation=calendar.business["demo_generation"], person_ref=ref,
                caller_name=name, caller_phone=person["phone"], direction="inbound", status="completed",
                appointment_id=booking["id"] if booking and follow_up else None, started_at=start.isoformat(),
                ended_at=(start + timedelta(seconds=37)).isoformat(), created_at=start.isoformat(),
                duration_seconds=37, summary=f"{name}: {summary}", outcome="Booked" if booking and follow_up else "Info Only",
                transcript_jsonb=turns, has_audio=False, has_user_audio=False, has_response_audio=False))
    return sorted(calls, key=lambda call: call["started_at"], reverse=True)
