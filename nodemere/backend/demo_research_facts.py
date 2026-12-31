"""Evidence and location matching for a single-business research result."""
from collections import defaultdict
from decimal import Decimal
import re
from typing import Literal
from urllib.parse import urlencode

from pydantic import BaseModel, ConfigDict, Field

from .demo_research_web import SourceError, domain


class Fact(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    area: Literal["identity", "operations", "services", "staff", "about", "policies", "faqs"]
    entity: str = Field(max_length=160)
    variant: str = Field(max_length=160)
    field: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=1800)
    quote: str = Field(min_length=1, max_length=2400)
    scope: Literal["target", "shared", "other", "uncertain"]


FIELDS = {
    "identity": {"name", "industry", "subindustry", "website", "phone", "email", "street", "city", "state", "zip", "timezone"},
    "operations": {"weekly_hours", "closures", "exceptions", "location_requirements", "booking_rules",
                   "inbound_hours", "outbound_hours", "escalation_hours"},
    "services": {"name", "category", "description", "price", "duration", "unit", "requirements", "booking_guidance"},
    "staff": {"name", "role", "specialties", "bio", "services", "guidance", "working_hours", "escalation_hours"},
    "about": {"history", "founding", "identity", "ownership", "mission", "specialties", "services_overview", "customer_types", "service_area", "operations", "credentials", "experience", "accessibility", "languages", "additional_context"},
    "policies": {"cancellation", "rescheduling", "deposit", "refund", "lateness", "no_show", "payment",
                 "consultation", "restrictions", "emergency", "repeat_cancellation", "other"},
    "faqs": {"answer"},
}


class SuppliedFact(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    area: Literal["identity", "operations", "services", "staff", "about", "policies", "faqs"]
    entity: str = Field(default="", max_length=160)
    variant: str = Field(default="", max_length=160)
    field: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=1800)
    confirmed: bool = False


class ResearchTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    demo_industry: Literal["salon", "exterior"] = "salon"
    name: str = Field(min_length=1, max_length=160)
    website: str = Field(default="", max_length=2048)
    phone: str = Field(default="", max_length=50)
    street: str = Field(default="", max_length=180)
    city: str = Field(default="", max_length=100)
    state: str = Field(default="", max_length=100)
    zip: str = Field(default="", max_length=20)
    place_id: str = Field(default="", max_length=200)
    # Only set in response to a human's confirmation of the exact location.
    website_confirmed: bool = False
    single_location_confirmed: bool = False
    supplied: list[SuppliedFact] = Field(default_factory=list, max_length=500)


def folded(value):
    return " ".join(re.findall(r"\w+", str(value or "").casefold()))


def name_key(value):
    return re.sub(r"\b(?:llc|inc|corp|ltd|limited|incorporated)\b", "", folded(value)).strip()


def phone_key(value):
    digits = re.sub(r"\D", "", str(value or ""))
    return digits[1:] if len(digits) == 11 and digits.startswith("1") else digits


US_STATES = dict(zip(
    "al ak az ar ca co ct de fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm ny nc nd oh ok or pa ri sc sd tn tx ut vt va wa wv wi wy dc".split(),
    "alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming|district of columbia".split("|")))


def state_key(value):
    normalized = folded(value)
    return US_STATES.get(normalized, normalized)


def street_key(value):
    return " ".join({"street": "st", "avenue": "ave", "road": "rd", "boulevard": "blvd",
                     "drive": "dr", "lane": "ln", "suite": "ste"}.get(word, word)
                    for word in folded(value).split())


def domain_key(value):
    try:
        return domain(value if "://" in value else "https://" + value)
    except SourceError:
        return ""


def listing(row):
    if not isinstance(row, dict) or not row.get("placeId") or not row.get("title"):
        return None
    result = {
        "place_id": str(row["placeId"]), "name": str(row["title"]),
        "street": str(row.get("street") or ""), "city": str(row.get("city") or ""),
        "state": str(row.get("state") or ""), "zip": str(row.get("postalCode") or ""),
        "phone": str(row.get("phone") or row.get("phoneUnformatted") or ""),
        "website": str(row.get("website") or ""), "industry": str(row.get("categoryName") or ""),
        "timezone": str(row.get("timezone") or ""), "weekly_hours": row.get("openingHours") or [],
        "closed": bool(row.get("permanentlyClosed") or row.get("temporarilyClosed")),
    }
    result["url"] = "https://www.google.com/maps/search/?" + urlencode(
        {"api": 1, "query": result["name"], "query_place_id": result["place_id"]})
    return result


def match_listing(target, candidate):
    normalizers = {"name": name_key, "phone": phone_key, "street": street_key, "city": folded,
                   "state": state_key, "zip": lambda s: str(s).strip().split("-")[0],
                   "website": domain_key, "place_id": str}
    matches, conflicts = [], []
    for key, normalizer in normalizers.items():
        a, b = normalizer(getattr(target, key)), normalizer(candidate.get(key, ""))
        if a and b:
            (matches if a == b else conflicts).append(key)
    if candidate["closed"] or conflicts:
        return "conflict", matches, conflicts
    # A verified listing ID, full street plus locality, location-specific phone,
    # or name plus city and state/ZIP supports a candidate. Multiple candidates
    # satisfying those conditions still require user selection.
    located = ("place_id" in matches or "phone" in matches
               or ("street" in matches and any(k in matches for k in ("city", "zip")))
               or ("city" in matches and any(k in matches for k in ("state", "zip"))))
    return ("verified" if "name" in matches and located else "possible" if matches else "unrelated"), matches, conflicts


def price_value(raw):
    """Normalize explicit prices. Keep the original wording even when unparseable."""
    text = raw.strip()
    amounts = re.findall(r"(?<![\d.])(?:USD\s*|\$\s*)?(\d+(?:,\d{3})*(?:\.\d{1,2})?)(?![\d.])", text, re.I)
    amounts = [str(Decimal(v.replace(",", "")).quantize(Decimal("0.01"))) for v in amounts]
    currency = next((code for code in ("USD", "CAD", "AUD", "GBP", "EUR") if re.search(r"\b" + code + r"\b", text, re.I)),
                    next((symbol for symbol in ("$", "£", "€") if symbol in text), None))
    if re.search(r"\b(unavailable|not offered|not available)\b", text, re.I):
        kind, low, high = "unavailable", None, None
    elif re.search(r"\b(free|complimentary)\b", text, re.I) and not amounts:
        kind, low, high = "free", "0.00", "0.00"
    elif re.search(r"\b(quote|consultation|varies|price on request|call for pricing)\b", text, re.I) and not amounts:
        kind, low, high = "quote", None, None
    elif len(amounts) == 2 and re.search(r"[-–—]|\bto\b", text):
        kind, low, high = "range", *sorted(amounts, key=Decimal)
    elif len(amounts) == 1:
        low = amounts[0]
        kind = "starting" if re.search(r"\b(from|starting|and up)\b|\+", text, re.I) else "fixed"
        high = low if kind == "fixed" else None
    else:
        kind, low, high = "unspecified", None, None
    return {"kind": kind, "minimum": low, "maximum": high, "currency": currency, "text": text}


def duration_value(raw):
    text = raw.strip()
    parts = re.findall(r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|m)\b", text, re.I)
    minutes = sum(Decimal(number) * (60 if unit.lower().startswith("h") else 1) for number, unit in parts)
    # Preserve ranges/approximations and unknown units as text for review.
    unambiguous = bool(parts) and not re.search(r"[-–—]|\b(?:to|from|varies|approx(?:imate)?|about)\b|\+", text, re.I)
    return {"minutes": int(minutes) if unambiguous and minutes == int(minutes) else None, "text": text}


DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def weekdays(value):
    parts = re.findall(r"\b(?:mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:rs?(?:day)?)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)\b",
                       value, re.I)
    numbers = [next(i for i, name in enumerate(DAYS) if name[:3].lower() == word[:3].lower()) for word in parts]
    if len(numbers) == 2 and re.search(r"[-–—]|\bto\b|\bthrough\b", value, re.I):
        a, b = numbers
        numbers = [(a + i) % 7 for i in range((b - a) % 7 + 1)]
    return [DAYS[i] for i in dict.fromkeys(numbers)] or [value]


def hours_key(value):
    text = value.casefold().replace(" ", "").replace(".", "").replace("–", "-").replace("—", "-")
    return re.sub(r"(?<![\d:])(\d{1,2})(am|pm)", r"\1:00\2", text)


def normalized_value(area, field, value):
    if area == "services" and field == "price":
        price = price_value(value)
        if price["kind"] != "unspecified":
            return (price["kind"], price["minimum"], price["maximum"], price["currency"])
    if field == "phone":
        return phone_key(value)
    if field == "website":
        return domain_key(value) or folded(value)
    if field == "state":
        return state_key(value)
    if field == "street":
        return street_key(value)
    if field == "weekly_hours":
        return hours_key(value)
    if field == "duration":
        duration = duration_value(value)
        if duration["minutes"] is not None:
            return duration["minutes"]
    return folded(value)


MULTIPLE = {"description", "specialties", "bio", "guidance", "services", "requirements",
            "booking_guidance", "history", "experience", "operations", "exceptions", "closures", "restrictions", "other"}


class Evidence:
    def __init__(self):
        self.groups = defaultdict(list)

    def add(self, fact, source):
        if fact.field not in FIELDS[fact.area]:
            return
        if fact.area in {"services", "staff", "faqs"} and not fact.entity:
            return
        if fact.area == "operations" and fact.field == "weekly_hours":
            days = weekdays(fact.entity)
            if days != [fact.entity]:
                for day in days:
                    self.add(fact.model_copy(update={"entity": day}), source)
                return
        key = (fact.area, folded(fact.entity), folded(fact.variant), fact.field)
        options = self.groups[key]
        identity = normalized_value(fact.area, fact.field, fact.value)
        option = next((o for o in options if normalized_value(fact.area, fact.field, o["value"]) == identity), None)
        if option is None:
            option = {"value": fact.value, "entity": fact.entity, "variant": fact.variant, "sources": []}
            if fact.area == "services" and fact.field == "price":
                option["price"] = price_value(fact.value)
            if fact.area == "services" and fact.field == "duration":
                option["duration"] = duration_value(fact.value)
            options.append(option)
        if source not in option["sources"]:
            option["sources"].append(source)

    def result(self):
        records = []
        for (area, entity, variant, field), options in sorted(self.groups.items()):
            confirmed = [o for o in options if any(s["origin"] == "user-confirmed" for s in o["sources"])]
            conflict = len(options) > 1 and field not in MULTIPLE
            status = ("confirmed" if len(confirmed) == 1 else "conflict") if conflict else (
                "confirmed" if confirmed else "observed")
            records.append({"area": area, "entity": options[0]["entity"], "variant": options[0]["variant"],
                            "field": field, "status": status, "options": options,
                            "selected": confirmed[0]["value"] if len(confirmed) == 1 else
                            options[0]["value"] if len(options) == 1 else None})
        return records
