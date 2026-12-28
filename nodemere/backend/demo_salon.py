"""Salon template v2. Produces a dated, read-only plan for a claimed demo.

The preparation worker supplies resolved service/staff pairings and durations
because those relationships aren't columns on Nodemere's service records.
Rebuild from those inputs on restore. Never shift previously rendered prose.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID, NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .demo import PreparationStopped, claimed_demo
from .demo_salon_rules import display
from . import demo_salon_history as history
from . import demo_exterior
from .drop_in_templates import STATUS_STARTERS, for_industry, starter_id_for

VERSION = "salon-v2"
NEW_VERSION = "salon-v3"
SUPPORTED_VERSIONS = frozenset((VERSION, NEW_VERSION, demo_exterior.VERSION))
DAY = timedelta(days=1)
UTC = timezone.utc

# Display names and preferences only. Contact channels are reserved examples.
CLIENTS = (
    ("Maya Collins", "Wavy", "Low maintenance", "Prefers a quiet visit and a quick care routine."),
    ("Eli Porter", "Straight", "Natural finish", "Bring the reference photo up before starting."),
    ("Nina Brooks", "Curly", "Definition", "Likes to hear the steps before trying a new look."),
    ("Jordan Park", "Coily", "Protective styling", "Allow time to discuss upkeep at home."),
    ("Clara Reyes", "Straight", "Volume", "Prefers a light finish without strong fragrance."),
    ("Avery Bell", "Wavy", "Soft layers", "Usually wears hair up for work."),
    ("Theo Ellis", "Curly", "Keep length", "Check length before finishing."),
    ("Imani Wells", "Coily", "Moisture", "Interested in a simple weekend routine."),
    ("Hana Blake", "Straight", "Glossy finish", "Bringing photos for an upcoming event."),
    ("Felix Grant", "Wavy", "Natural texture", "Avoid heavy finishing products."),
    ("Rosa Chen", "Curly", "Shape", "Ask about the results of the last home routine."),
    ("Sam Rivera", "Straight", "Easy styling", "Travels often and prefers a short routine."),
)
FIELDS = (
    ("custom_texture", "Hair texture", "Natural texture the client describes."),
    ("custom_goal", "Styling goal", "What would the client like to achieve?"),
    ("custom_stylist", "Preferred stylist", "Who would the client like to see, if anyone?"),
    ("custom_last_service", "Last service", "Most recent completed salon visit."),
    ("custom_product_sensitivities", "Product sensitivities", "Ingredients or products the client prefers to avoid."),
    ("custom_hair_density", "Hair density", "How densely the hair grows across the scalp."),
    ("custom_products_last_visit", "Products used last visit", "Products used during the most recent completed visit."),
    ("custom_last_keratin_treatment", "Last keratin treatment", "Date of the most recent completed keratin treatment."),
)

PRODUCT_OPTIONS = history.DEMO_PRODUCTS
SENSITIVITY_OPTIONS = (
    "Fragrance-free preferred", "Avoid heavy oils", "Avoid silicones", "Gentle cleanser preferred",
)


@dataclass(frozen=True)
class Offering:
    service_id: str
    staff_id: str
    minutes: int

    def __post_init__(self):
        for key in ("service_id", "staff_id"):
            object.__setattr__(self, key, str(UUID(str(getattr(self, key)))))
        if type(self.minutes) is not int or not 1 <= self.minutes <= 1440:
            raise ValueError("A resolved service duration in minutes is required")


def _people(business):
    schema = []
    config = {key: {"intakeEnabled": True} for key in ("first_name", "last_name", "phone")}
    for position, (key, label, description) in enumerate(FIELDS):
        field_type = {"custom_product_sensitivities": "multi_select",
                      "custom_hair_density": "select",
                      "custom_products_last_visit": "multi_select",
                      "custom_last_keratin_treatment": "date"}.get(key, "text")
        options = (list(SENSITIVITY_OPTIONS) if key == "custom_product_sensitivities" else
                   ["Low", "Medium", "High"] if key == "custom_hair_density" else
                   list(PRODUCT_OPTIONS) if key == "custom_products_last_visit" else [])
        schema.append(dict(business_id=business["id"], field_key=key, field_type=field_type,
                           label=label, position=position, is_active=True,
                           config={"description": description, "options": options}))
        config[key] = {"intakeEnabled": key == "custom_stylist", "description": description}
    people = {}
    for i, (name, texture, goal, note) in enumerate(history.profiles(CLIENTS)):
        first, last = name.split()
        ref = f"client-{i+1}"
        area = "202" if i < 100 else "212"
        rng = history.profile_rng(ref)
        sensitivities = [item for item in SENSITIVITY_OPTIONS if rng.random() < 0.16]
        people[ref] = dict(business_id=business["id"], user_id=business["user_id"],
                           first_name=first, last_name=last, phone=f"+1{area}55501{i%100:02d}",
                           email=f"{first}.{last}@example.invalid".lower(),
                           notes=note, custom_fields={"custom_texture": texture, "custom_goal": goal,
                               "custom_product_sensitivities": sensitivities,
                               "custom_hair_density": rng.choice(("Low", "Medium", "Medium", "High")),
                               "custom_products_last_visit": [],
                               "custom_last_keratin_treatment": None})
    return schema, config, people


def _polished_people(business):
    """Salon CRM reference, kept separate from the historical v2 renderer."""
    schema, _, people = _people(business)
    by_key = {row["field_key"]: row for row in schema}
    labels = (
        ("custom_stylist", "Preferred Stylist", "180px"),
        ("custom_product_sensitivities", "Allergies & Sensitivities", "220px"),
        ("custom_texture", "Hair texture", None),
        ("custom_hair_density", "Hair Density", "140px"),
        ("custom_last_keratin_treatment", "Last keratin treatment", None),
        ("custom_goal", "Hair Goals", "180px"),
    )
    schema = []
    config = {key: {"intakeEnabled": True} for key in ("first_name", "last_name", "phone")}
    config["email"] = {"intakeEnabled": False}
    for index, (key, label, width) in enumerate(labels):
        row = by_key[key]
        row.update(label=label, position=index)
        if key == "custom_product_sensitivities":
            row["config"]["options"] = ["Fragrance Free Preferred", "Avoid Heavy Oils",
                                        "Avoid Silicones", "Gentle Cleanser Preferred"]
        if width:
            row["config"]["tableWidth"] = width
        config[key] = {"name": label, "description": row["config"]["description"],
                       "intakeEnabled": key == "custom_stylist"}
        if row["config"]["options"]:
            config[key]["options"] = row["config"]["options"]
        schema.append(row)
    config["source"] = {"name": "Referral Source", "icon": "compass", "intakeEnabled": True,
                        "options": ["Instagram", "Facebook", "Google", "Tiktok", "Referral",
                                    "Walk In", "Website", "Phone", "Email", "Manual"],
                        "optionColors": {"Google": "#f59e0b", "Facebook": "#3b82f6", "Instagram": "#d946ef"}}
    config["custom_hair_density"]["optionColors"] = {v: "#ec4899" for v in ("Low", "Medium", "High")}
    config["__zones"] = [{"id": "salon-hair-details", "color": "#d946ef",
                          "startColumnId": "custom_texture", "endColumnId": "custom_last_keratin_treatment"}]
    return schema, config, people


def _drop_ins(business_id):
    # Keep native starters, including their identities, so listing never duplicates them.
    groups = dict(STATUS_STARTERS)
    groups["missed"] = [(t["name"], t["purpose"], t["prompt"])
                        for t in for_industry("Beauty & Wellness")
                        if t["key"] in {"reschedule", "rebook"} and "missed" in t["statuses"]]
    return [dict(id=starter_id_for(business_id, status, name), business_id=business_id,
                 name=name, purpose=purpose, prompt=prompt, available_on_status=status,
                 sort_order=index, is_active=True)
            for status, starters in groups.items()
            for index, (name, purpose, prompt) in enumerate(starters)]


def _catalog(store, business, table, columns, ids):
    rows = (store.table(table).select("id,business_id,is_active," + columns)
            .eq("business_id", business["id"]).eq("is_active", True).in_("id", sorted(ids))
            .execute().data or [])
    index = {str(r["id"]): r for r in rows}
    if set(index) != ids:
        raise ValueError(f"Missing or inactive demo {table} reference")
    return index


def _busy(store, business_id, today):
    # Include even completed visits. A historical slot cannot be used twice.
    blocked = {}
    for offset in range(0, 100000, 500):
        page = (store.table("appointments").select("id,date,time,duration,staff_id,status")
                .eq("business_id", business_id).gte("date", history.since(today).isoformat())
                .lte("date", (today + 28 * DAY).isoformat()).order("id")
                .range(offset, offset + 499).execute().data or [])
        for row in page:
            if row["status"] == "cancelled":
                continue
            t = time.fromisoformat(row["time"])
            start = t.hour * 60 + t.minute
            duration = int(row.get("duration") or 30)
            if duration <= 0:
                raise ValueError("Invalid existing booking duration")
            staff_id = str(row["staff_id"]) if row.get("staff_id") else None
            blocked.setdefault((row["date"], staff_id), []).append((start, start + duration))
        if len(page) < 500:
            return blocked
    raise ValueError("Incomplete appointment scan")


def _window(business, staff, day):
    # Match the actual calendar's flat and layered formats. Unknown shifts
    # are unavailable for generation, even if manual scheduling permits them.
    from .main import get_business_schedule_for_date, get_staff_schedule_for_date, appointment_time_to_minutes

    hours = get_business_schedule_for_date(business, day)
    shift = get_staff_schedule_for_date(staff.get("working_hours"), day)
    if not hours or not hours["enabled"] or not shift or shift.get("enabled") is False:
        return None
    start, end = (appointment_time_to_minutes(shift.get(k)) for k in ("open", "close"))
    if start is None or end is None:
        return None
    return max(start, hours["start_minutes"]), min(end, hours["end_minutes"])


def _valid_interval(start, minutes):
    # Wall-clock labels can't distinguish two occurrences of a folded time.
    end = start + timedelta(minutes=minutes)
    return (start.utcoffset() == end.utcoffset()
            and all(t.replace(fold=1).utcoffset() == t.utcoffset() for t in (start, end)))


class _Calendar:
    def __init__(self, business, now, services, staff, offerings, busy, closed_dates):
        self.business, self.now = business, now
        self.services, self.staff, self.offerings = services, staff, offerings
        self.busy, self.closed_dates = busy, closed_dates
        self.rows = []
        self.client_days = set()
        self.windows = {}
        self.warnings = []
        self.prefix = f"nodemere:{VERSION}:{business['id']}:{business['demo_generation']}"

    def identifier(self, key):
        return str(uuid5(NAMESPACE_URL, f"{self.prefix}:{key}"))

    def slots(self, day, offer):
        if day in self.closed_dates:
            return []
        key = (day, offer.staff_id)
        if key not in self.windows:
            self.windows[key] = _window(self.business, self.staff[offer.staff_id], day)
        window = self.windows[key]
        if not window:
            return []
        intervals = self.busy.get((day, offer.staff_id), []) + self.busy.get((day, None), [])
        midnight = datetime.combine(date.fromisoformat(day), time.min, self.now.tzinfo)
        slots = []
        for minute in range(window[0], window[1] - offer.minutes + 1, 15):
            if any(minute < end and minute + offer.minutes > start for start, end in intervals):
                continue
            start = midnight + timedelta(minutes=minute)
            if _valid_interval(start, offer.minutes):
                slots.append(start)
        return slots

    def leave_opening(self):
        # Hold one usable slot out of the fictional calendar. This is only
        # a planning constraint, never an appointment or a real reservation.
        for offset in range(29):
            day = (self.now.date() + offset * DAY).isoformat()
            for offer in self.offerings:
                slots = self.slots(day, offer)
                if slots and slots[-1] > self.now:
                    start = slots[-1].hour * 60 + slots[-1].minute
                    self.busy.setdefault((day, offer.staff_id), []).append((start, start + offer.minutes))
                    return
        self.warnings.append("No opening for a live booking in the next four weeks.")

    def book(self, key, ref, offsets, *, status=None, only=None, preferred=None, optional=False):
        # Rotate through approved pairings and visit times. A rehearsal should
        # leave room for a new booking, especially on today's calendar.
        index = len(self.rows)
        first = index % len(self.offerings)
        choices = [only] if only else self.offerings[first:] + self.offerings[:first]
        if preferred:
            choices = [preferred] + [o for o in choices if o != preferred]
        for offset in offsets:
            day = (self.now.date() + offset * DAY).isoformat()
            if (day, ref) in self.client_days:
                continue
            for offer in choices:
                slots = self.slots(day, offer)
                if not slots:
                    continue
                start = slots[(index * 7 + len(slots) // 3) % len(slots)]
                minute = start.hour * 60 + start.minute
                self.busy.setdefault((day, offer.staff_id), []).append((minute, minute + offer.minutes))
                end = start + timedelta(minutes=offer.minutes)
                state = status or ("completed" if end <= self.now else "confirmed")
                created = min(start - 7 * DAY, self.now - 14 * DAY)
                updated = end if state in ("completed", "missed") else created
                row = dict(id=self.identifier(key), business_id=self.business["id"], person_ref=ref,
                           service_id=offer.service_id, staff_id=offer.staff_id, duration=offer.minutes,
                           date=day, time=start.strftime("%H:%M"), status=state,
                           created_at=created.astimezone(UTC).isoformat(), updated_at=updated.astimezone(UTC).isoformat())
                self.rows.append(row)
                self.client_days.add((day, ref))
                return row
        if not optional:
            self.warnings.append(f"No available slot for {key}.")
        return None

    def description(self, row):
        service = self.services[row["service_id"]]["name"]
        stylist = display(self.staff[row["staff_id"]]["full_name"])
        return f"{service} with {stylist} on {row['date']} at {row['time']}"

    def populate(self, people):
        self.leave_opening()
        previous = self.book("original", "client-1", range(2, 9), status="cancelled")
        moved = None
        if previous:
            match = Offering(previous["service_id"], previous["staff_id"], previous["duration"])
            moved = self.book("rescheduled", "client-1", range(9, 22), only=match, status="confirmed")
        weekend = self.book("weekend booking", "client-2", range(1, 9), status="confirmed")
        cancelled = self.book("cancellation", "client-3", range(3, 11), status="cancelled")
        confirmed = self.book("confirmation", "client-4", range(4, 12), status="confirmed")
        self.book("missed visit", "client-5", range(-12, -5), status="missed")
        for i, ref in enumerate(list(people)[:len(CLIENTS)]):
            first = -35 + i * 2
            self.book(f"history {ref}", ref, range(first, first + 7))
        for i, offset in enumerate((-7, -5, -3, -2, -1, 0, 0, 0, 1, 1, 2, 4, 7, 10, 14, 18, 21)):
            span = 1 if offset in (-1, 0, 1) else 3
            self.book(f"visit {i+1} (day {offset:+})", f"client-{5+i%8}", range(offset, offset + span),
                      status="pending" if offset > 0 and i % 2 == 0 else None)
        self.archive, self.moves = history.schedule(self, people, len(CLIENTS))
        if not self.rows:
            raise ValueError("No bookable times. Check opening hours, closures and staff shifts.")
        self.rows.sort(key=lambda r: (r["date"], r["time"]))
        for row in self.rows:
            person = people[row["person_ref"]]
            fields = person["custom_fields"]
            row.setdefault("notes", f"Goal: {fields['custom_goal']}. {person['notes']}")
            if row["status"] == "completed":
                fields["custom_last_service"] = self.description(row)
                fields["custom_stylist"] = display(self.staff[row["staff_id"]]["full_name"])
        if moved:
            previous["notes"] = f"Rescheduled to {self.description(moved)}."
            moved["notes"] = f"Moved from {previous['date']} at {previous['time']}. " + moved["notes"]
        return previous, moved, weekend, cancelled, confirmed


def _calls(calendar, people, previous, moved, weekend, cancelled, confirmed):
    now = calendar.now
    business = calendar.business
    today = now.date()
    last_monday = today - (today.weekday() + 7) * DAY
    describe = calendar.description
    calls = []

    def add(key, day, hour, minute, ref, outcome, summary, question, answer, *,
            booking=None, outgoing=False, seconds=42, exchange=(), closing="Perfect, thank you!"):
        client = people[ref]
        name = f"{client['first_name']} {client['last_name']}"
        start = datetime.combine(day, time(hour, minute), now.tzinfo).astimezone(UTC)
        end = start + timedelta(seconds=seconds)
        if end > now.astimezone(UTC):
            # Don't invent a future call when preparing early this morning.
            end = now.astimezone(UTC)
            start = end - timedelta(seconds=seconds)
            if start.astimezone(now.tzinfo).date() != day:
                calendar.warnings.append("Too early for a completed call today.")
                return None
        if outgoing:
            messages = (("agent", f"Hi {client['first_name']}, I'm calling from the salon. {question}"),
                        ("user", answer), ("agent", "Thanks for taking the call. I'll make a note of that."))
        else:
            messages = (
                ("agent", "Thanks for calling the salon. How can I help?"),
                ("user", f"Hi, this is {name}. {question}"),
                *exchange,
                ("agent", answer),
                ("user", closing),
            )
        turns = [dict(role=role, message=message, time_in_call_secs=i * seconds // len(messages))
                 for i, (role, message) in enumerate(messages)]
        calls.append(dict(
            id=calendar.identifier(f"call:{key}"), source="demo", business_id=business["id"],
            user_id=business["user_id"], demo_generation=business["demo_generation"],
            caller_name=name, caller_phone=client["phone"], person_ref=ref,
            direction="outgoing" if outgoing else "inbound",
            appointment_id=booking["id"] if booking else None, status="completed",
            started_at=start.isoformat(), ended_at=end.isoformat(), created_at=start.isoformat(),
            duration_seconds=seconds, summary=f"{name}: {summary}", outcome=outcome,
            transcript_jsonb=turns,
            has_audio=False, has_user_audio=False, has_response_audio=False,
        ))
        return end.isoformat()

    if previous:
        old = describe(previous)
        new = describe(moved) if moved else None
        stamp = add("move", last_monday + 5 * DAY, 10, 18, "client-1",
                    "Rescheduled" if moved else "Cancelled",
                    f"Moved {old} to {new}." if moved else f"Cancelled {old}.",
                    f"I have {old}. Could we move it to a later date?" if moved else f"Could I cancel {old}?",
                    f"I've moved your visit to {new}." if moved else "I've cancelled that appointment.",
                    exchange=(("agent", f"I can offer {new}. Would that work?"),
                              ("user", "Yes, that gives me enough time. Let's do that.")) if moved else (),
                    booking=moved or previous, seconds=74)
        previous["updated_at"] = stamp
        if moved:
            moved["created_at"] = moved["updated_at"] = stamp
    if weekend:
        visit = describe(weekend)
        stamp = add("book", last_monday + 6 * DAY, 14, 35, "client-2", "Booked",
                    f"Booked {visit}. Will bring a reference photo.",
                    "Can I book a visit? I have a photo of the look I want.",
                    f"You're booked for {visit}. Bring the photo along.",
                    exchange=(("agent", "Of course. Which service did you have in mind?"),
                              ("user", calendar.services[weekend["service_id"]]["name"] + ", please."),
                              ("agent", f"I have an opening for {visit}. Shall I book it?"),
                              ("user", "Yes, please. That works for me.")),
                    booking=weekend, seconds=65)
        weekend["created_at"] = weekend["updated_at"] = stamp
    else:
        add("weekend inquiry", last_monday + 6 * DAY, 14, 35, "client-2", "Inquiry",
            "Asked about availability. No appointment was made.",
            "Do you have any openings in the next few days?",
            "I couldn't find a time that works. Would you like to check back later?")
    if cancelled:
        cancelled["updated_at"] = add("cancel", last_monday + 2 * DAY, 11, 52, "client-3",
                                      "Cancelled", f"Cancelled {describe(cancelled)} due to travel.",
                                      "I'll be out of town. Can I cancel my visit?",
                                      f"Of course. I've cancelled {describe(cancelled)}.", booking=cancelled)
        cancelled["notes"] = "Travelling. Will call to rebook."
    if confirmed:
        confirmed["updated_at"] = add("confirm", today - DAY, 16, 12, "client-4",
                                      "Confirmed", f"Confirmed {describe(confirmed)}.",
                                      "Could you remind me when I'm coming in?",
                                      f"You're confirmed for {describe(confirmed)}.", booking=confirmed)
    add("preference", last_monday + DAY, 13, 24, "client-5", "Preference noted",
        "Requested a light finish without strong fragrance.", "Could you note that I avoid strong scents?",
        "I've added that preference to your profile.")
    add("photos", today - 3 * DAY, 15, 26, "client-9", "Inquiry",
        "Asked about bringing inspiration photos for an event.",
        "Can I bring a few pictures for my event look?", "Yes, feel free to bring them for your stylist.")
    add("routine", today, 9, 7, "client-12", "Preference noted",
        "Requested a short styling routine for travel.", "Could you note that I travel and need an easy routine?",
        "I've made a note for your stylist.", seconds=33)

    # Pick a prior completed visit and respect the configured outbound layer.
    from .main import get_business_schedule_for_date
    for offset in range(2, 15):
        day = today - offset * DAY
        hours = get_business_schedule_for_date(business, day.isoformat(), layer="outbound")
        if (hours and not hours["enabled"]) or day.isoformat() in calendar.closed_dates:
            continue
        minute = max(600, hours["start_minutes"]) if hours else 660
        if minute >= (hours["end_minutes"] if hours else 1020) or minute >= 1080:
            continue
        visit = next((r for r in reversed(calendar.rows) if r["status"] == "completed"
                      and 1 <= (day - date.fromisoformat(r["date"])).days <= 7), None)
        if visit:
            add("check-in", day, minute // 60, minute % 60, visit["person_ref"],
                "Follow-up", f"Happy with {describe(visit)}.",
                f"How did your visit for {describe(visit)} go?",
                "Really well. I'd like the same stylist next time.", booking=visit, outgoing=True)
            break
    history.annotate(calendar, people, calls, add)
    return sorted(calls, key=lambda r: r["started_at"], reverse=True)


def salon_demo(store, generation, offerings, *, closed_dates=(), now=None):
    """Render a JSON-safe plan after claim. The caller must recheck before writing.

    Pass the same resolved offerings on restore, remapped to current catalog IDs.
    People are keyed by local reference until their database IDs are issued.
    """
    business = claimed_demo(store, generation, fields=(
        "id,user_id,demo_generation,demo_state,business_timezone,business_hours"))
    return render_salon(business, offerings, closed_dates=closed_dates, now=now, store=store)


def render_salon(business, offerings, *, closed_dates=(), now=None, store=None,
                 services=None, staff=None, template=VERSION):
    """Render against a claimed catalog or a staged catalog for an atomic empty-workspace load."""
    if template not in SUPPORTED_VERSIONS:
        raise ValueError("The requested demo template version is unavailable")
    generation = business["demo_generation"]
    try:
        zone = ZoneInfo(business["business_timezone"])
    except (KeyError, TypeError, ZoneInfoNotFoundError, ValueError):
        raise ValueError("Resolve the business timezone first") from None
    now = now or datetime.now(UTC)
    if now.utcoffset() is None:
        raise ValueError("Use a timezone-aware presentation time")
    now = now.astimezone(zone)
    offerings = list(dict.fromkeys(offerings))
    if not offerings:
        raise ValueError("Provide at least one resolved service and team member")
    if store is not None:
        services = _catalog(store, business, "services", "name", {o.service_id for o in offerings})
        staff = _catalog(store, business, "staff", "full_name,working_hours,staff_type",
                         {o.staff_id for o in offerings})
    if any(not str(r.get("name") or "").strip() for r in services.values()):
        raise ValueError("Every service needs a name")
    if any(not str(r.get("full_name") or "").strip() or r.get("staff_type") not in ("team_member", "both")
           for r in staff.values()):
        raise ValueError("Every provider must be a named, bookable team member")
    exterior = template == demo_exterior.VERSION
    if exterior:
        schema, config, people = demo_exterior.people_data(business, offerings, services)
    else:
        schema, config, people = (_polished_people(business) if template == NEW_VERSION else _people(business))
    if template == NEW_VERSION:
        # Appointment and call narratives must use the same reference notes
        # that will be shown in the People table.
        for index, person in enumerate(people.values()):
            person["notes"] = history.polished_note(index)
    calendar = _Calendar(business, now, services, staff, offerings,
                         _busy(store, business["id"], now.date()) if store is not None else {},
                         {date.fromisoformat(d).isoformat() for d in closed_dates})
    if exterior:
        calendar.prefix = f"nodemere:{template}:{business['id']}:{generation}"
        bookings = demo_exterior.schedule(calendar, people)
        calls = demo_exterior.call_history(calendar, people, bookings)
    else:
        visits = calendar.populate(people)
        calls = _calls(calendar, people, *visits)
    if template == NEW_VERSION:
        for index, person in enumerate(people.values()):
            person["notes"] = history.polished_note(index)
            values = {old: new for old, new in zip(SENSITIVITY_OPTIONS,
                ("Fragrance Free Preferred", "Avoid Heavy Oils", "Avoid Silicones", "Gentle Cleanser Preferred"))}
            person["custom_fields"]["custom_product_sensitivities"] = [
                values[value] for value in person["custom_fields"]["custom_product_sensitivities"]]
            for key in ("custom_last_service", "custom_products_last_visit"):
                person["custom_fields"].pop(key, None)
    if store is not None and claimed_demo(store, generation, workspace=business["id"])["id"] != business["id"]:
        raise PreparationStopped("Demo workspace changed")
    return dict(template=template, business_id=business["id"], generation=generation,
                as_of=now.isoformat(), timezone=zone.key, warnings=calendar.warnings,
                origins={"people_schema": "industry preset", "people_field_config": "industry preset",
                         "drop_ins": "industry preset", "people": "fictional",
                         "appointments": "fictional", "call_logs": "fictional"},
                people_schema=schema, people_field_config=config, people=people,
                appointments=calendar.rows, call_logs=calls, drop_ins=_drop_ins(business["id"]))


def link_history(plan, saved_people):
    """Resolve local references using the actual returned People rows, in any order."""
    ids = {}
    for ref, expected in plan["people"].items():
        row = saved_people.get(ref, {})
        person_id = row.get("id")
        if (type(person_id) is not int or person_id < 1 or person_id in ids.values()
                or any(row.get(k) != expected[k] for k in ("business_id", "user_id", "email", "phone"))):
            raise ValueError(f"Unconfirmed demo customer: {ref}")
        ids[ref] = person_id

    def linked(record):
        row = record.copy()
        row["person_id"] = ids[row.pop("person_ref")]
        return row

    return {key: [linked(r) for r in plan[key]] for key in ("appointments", "call_logs")}
