"""Customer conversion from approved demo evidence. All writes are scoped and atomic."""
from collections import Counter, defaultdict
from copy import deepcopy
import hashlib
import hmac
import json
import logging
import os
import re
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from .audit import StampedQuery
from .authorization import current_tenant
from .demo_research_facts import folded, phone_key
from .demo_snapshots import open_payload
from .envelope import Envelope

LOG = logging.getLogger(__name__)
REAL = {"researched", "user-provided", "user-confirmed"}
PROFILE = {"name": "name", "phone": "phone", "email": "email", "street": "address",
           "city": "city", "state": "state", "zip": "zip", "website": "website",
           "timezone": "business_timezone"}
TEXT = {"about_us", "policies", "faq", "description", "knowledge"}
PRICE = ("price_type", "price_min", "price_max")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()


def object_value(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def same(a, b):
    if a == b or a in (None, "") and b in (None, ""):
        return True
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, dict) and isinstance(b, str) and b.lstrip().startswith("{"):
        try:
            return same(a, json.loads(b))
        except ValueError:
            return False
    if isinstance(b, dict) and isinstance(a, str) and a.lstrip().startswith("{"):
        return same(b, a)
    if isinstance(a, (float, int)) or isinstance(b, (float, int)):
        if isinstance(a, bool) or isinstance(b, bool):
            return False
        try:
            from decimal import Decimal
            return Decimal(str(a)) == Decimal(str(b))
        except Exception:
            return False
    return False


def contains_demo_contact(value):
    if not isinstance(value, str):
        return False
    email = os.getenv("NODEMERE_DEMO_EMAIL", "").strip().casefold()
    line = phone_key(os.getenv("NODEMERE_DEMO_LINE", ""))
    return bool(email and email in value.casefold() or line and any(
        phone_key(match) == line for match in re.findall(r"\+?\d[\d(). -]{6,}\d", value)))


def eligible(snapshot):
    """Admit evidence-backed fields only, even when an approved report contains fiction."""
    draft = snapshot["draft"]
    current = draft["catalog"]
    original = draft.get("research_catalog", {})
    evidence = original.get("evidence", [])
    changes = {(r["area"], folded(r["entity"]), r["field"]) for r in current.get("manual_changes", [])}
    result = {"profile": {}, "services": [], "staff": []}
    skipped = []

    def relevant(area, fields, entity=None, variant=None):
        return [r for r in evidence if r["area"] == area and r["field"] in fields
                and (entity is None or folded(r["entity"]) == entity)
                and (variant is None or folded(r.get("variant")) in ("", variant))]

    def proven(rows):
        return bool(rows) and all(set(r.get("origins", ())) and set(r["origins"]) <= REAL
                                  and not contains_demo_contact(r["value"]) for r in rows)

    def unchanged(area, entity, field, before, after):
        return same(before, after) and ((area, folded(entity), field) not in changes or before != after)

    def put(target, area, entity, key, before, after, rows):
        if proven(rows) and unchanged(area, entity, key, before, after) and before not in (None, "", {}, []) and not contains_demo_contact(before):
            target[key] = before
        elif before not in (None, "", {}, []):
            skipped.append(dict(category=area, label=f"{entity + ' · ' if entity else ''}{key.replace('_', ' ')}",
                                reason="Fictional, unverified or changed since research"))

    old = original.get("profile", {})
    new = current["profile"]
    for field, key in PROFILE.items():
        rows = relevant("identity", {field})
        put(result["profile"], "profile", "", key, old.get(key), new.get(key),
            rows if all(same(r["value"], old.get(key)) for r in rows) else [])
    for area, key in (("about", "about_us"), ("policies", "policies"), ("faqs", "faq")):
        rows = [r for r in evidence if r["area"] == area]
        if area == "policies":
            rows += [r for r in evidence if r["area"] == "operations" and r["field"] not in
                     {"weekly_hours", "inbound_hours", "outbound_hours", "closures", "exceptions"}]
        if any(r["area"] == area for r in original.get("defaults", [])):
            rows = []
        put(result["profile"], "profile", "", key, old.get(key), new.get(key), rows)
    # Genuine days may fill a complete destination schedule. Call routing layers
    # come from the destination, and unknown days never come from demo defaults.
    from .demo_research_facts import DAYS, weekdays
    hours = relevant("operations", {"weekly_hours"})
    days = {day for day in DAYS if proven([r for r in hours if day in weekdays(r["entity"])])}
    if days and unchanged("profile", "", "business_hours", old.get("business_hours"), new.get("business_hours")):
        result["profile"]["business_hours"] = deepcopy(old["business_hours"])
        result["profile"]["business_hours"]["days"] = {k:v for k,v in result["profile"]["business_hours"]["days"].items() if k in days}
        for day in result["profile"]["business_hours"]["days"].values():
            day["layers"] = {"business": day["layers"]["business"]}
            day["enabled"] = day["layers"]["business"]["enabled"]
        if days != set(DAYS):
            skipped.append(dict(category="profile", label="Unverified days", reason="Only verified business hours are transferable"))
    elif old.get("business_hours"):
        skipped.append(dict(category="profile", label="Business hours", reason="Full verified business schedule unavailable"))
    industry = relevant("identity", {"industry", "subindustry"})
    if proven(industry) and unchanged("profile", "", "industry", old.get("industry"), new.get("industry")):
        result["profile"]["industry"] = {k: v for k, v in object_value(old["industry"]).items() if k in ("industry", "sub_industry") and v}

    for area, label in (("services", "name"), ("staff", "full_name")):
        existing = {str(r["id"]): r for r in current.get(area, [])}
        for row in original.get(area, []):
            entity = row[label]
            after = existing.get(str(row["id"]), {})
            if not after or contains_demo_contact(entity) or not unchanged(area, entity, label, entity, after.get(label)) or after.get("is_active") is False:
                skipped.append(dict(category=area, label=entity, reason="Removed or unverified name"))
                continue
            matching = []
            for fact in evidence:
                if fact["area"] != area:
                    continue
                name = fact["entity"]
                names = [r["value"] for r in relevant(area, {"name"}, folded(name), folded(fact.get("variant")))] or [name]
                variant = fact.get("variant") or ""
                if any(folded(f"{n} ({variant})" if variant else n) == folded(entity) for n in names):
                    matching.append((folded(name), folded(variant)))
            groups = set(matching)
            if len(groups) != 1:
                skipped.append(dict(category=area, label=entity, reason="No unique verified identity"))
                continue
            name, variant = groups.pop()
            rows = relevant(area, {r["field"] for r in evidence if r["area"] == area}, name, variant)
            def fields(*names):
                return [r for r in rows if r["field"] in names]
            # Even when the label is taken from a price/role listing, its own
            # source must be genuine. Variant evidence cannot authorize another variant.
            if not proven(fields("name") or rows):
                skipped.append(dict(category=area, label=entity, reason="Fictional or ambiguous identity"))
                continue
            if variant and not any(proven([r]) for r in rows if folded(r.get("variant")) == variant):
                skipped.append(dict(category=area, label=entity, reason="Service variant is unverified"))
                continue
            item = {label: entity}
            if area == "services":
                prices = fields("price")
                if variant and any(folded(r.get("variant")) == variant for r in prices):
                    prices = [r for r in prices if folded(r.get("variant")) == variant]
                if not proven(prices) or any(not unchanged(area, entity, k, row.get(k), after.get(k)) for k in PRICE):
                    skipped.append(dict(category=area, label=entity, reason="Verified price unavailable"))
                else:
                    item.update({k: row.get(k) for k in PRICE})
                for key, facts in (("category", ("category",)), ("unit", ("unit",)),
                                   ("description", ("description", "requirements", "booking_guidance"))):
                    put(item, area, entity, key, row.get(key), after.get(key), fields(*facts))
            else:
                for key in ("first_name", "last_name"):
                    if unchanged(area, entity, key, row.get(key), after.get(key)):
                        item[key] = row.get(key)
                if not proven(fields("role")) or not unchanged(area, entity, "role", row.get("role"), after.get("role")):
                    skipped.append(dict(category=area, label=entity, reason="Verified staff role unavailable"))
                else:
                    item["role"] = row["role"]
                for key, facts in (("working_hours", ("working_hours",)), ("escalation_hours", ("escalation_hours",)),
                                   ("knowledge", ("bio", "specialties", "guidance", "services"))):
                    put(item, area, entity, key, row.get(key), after.get(key), fields(*facts))
            result[area].append(item)
    # The review describes excluded history without disclosing individual records.
    baseline = snapshot.get("baseline", {})
    if any(proven([r]) for r in relevant("services", {"duration"})):
        skipped.append(dict(category="services", label="Service durations", reason="Native service records have no per-service duration field"))
    if any(proven([r]) for r in relevant("operations", {"closures", "exceptions"})):
        skipped.append(dict(category="profile", label="Calendar exceptions", reason="Verified closures and exceptions need manual calendar review"))
    skipped.extend([
        dict(category="activity", label="People, appointments and call history",
             reason=f'{len(baseline.get("people", [])):,} people, {len(baseline.get("appointments", [])):,} appointments, '
                    f'{len(baseline.get("call_logs", [])):,} calls excluded'),
        dict(category="activity", label="Calendar Drop-ins and scenarios", reason="Demo-only data excluded"),
        dict(category="settings", label="Demo contact routing, billing, credentials and internal settings", reason="Demo-only data excluded"),
    ])
    return result, skipped


def destination_profile(candidate, current):
    proposed = deepcopy(candidate)
    if "industry" in proposed:
        proposed["industry"] = {**object_value(current.get("industry")), **proposed["industry"]}
    if "business_hours" in proposed:
        previous = object_value(current.get("business_hours"))
        from .demo_research_facts import DAYS
        previous_days = object_value(previous.get("days"))
        if set(DAYS) - set(previous_days) - set(proposed["business_hours"]["days"]):
            proposed.pop("business_hours")
            return proposed
        hours = deepcopy(previous) if previous_days else deepcopy(proposed["business_hours"])
        hours["days"] = deepcopy(previous_days or proposed["business_hours"]["days"])
        for name, day in proposed["business_hours"]["days"].items():
            target = hours["days"][name] = object_value(hours["days"].get(name))
            layers = target["layers"] = object_value(target.get("layers"))
            layers["business"] = day["layers"]["business"]
            target["enabled"] = any(isinstance(v,dict) and v.get("enabled") for v in layers.values())
        proposed["business_hours"] = hours
    return proposed


def make_review(snapshot, context):
    candidates, skipped = eligible(snapshot)
    items = []
    config = context["config"]

    def add(category, label, field, old, new, target=None):
        if same(old, new):
            state = "retained"
        elif old is None or old == "" or old == {} or old == []:
            state = "ready"
        else:
            state = "conflict"
        actions = ["keep", "overwrite"]
        if field in TEXT and isinstance(old, str) and isinstance(new, str):
            actions.append("append")
        key = digest([category, label, field, target])[:24]
        items.append(dict(id=key, category=category, label=label, field=field, target=target, existing=old,
                          proposed=new, state=state, actions=actions if state == "conflict" else [],
                          revision=digest([old, new, state])))

    profile = destination_profile(candidates["profile"], config["profile"])
    if "business_hours" in candidates["profile"] and "business_hours" not in profile:
        skipped.append(dict(category="profile", label="Business hours", reason="Complete missing days in Settings, then recheck"))
    for field, value in profile.items():
        add("profile", field.replace("_", " "), field, config["profile"].get(field), value)
    for category, name in (("services", "name"), ("staff", "full_name")):
        index = defaultdict(list)
        for row in config[category]:
            index[folded(row.get(name))].append(row)
        seen = Counter(folded(row[name]) for row in candidates[category])
        for row in candidates[category]:
            matches = index[folded(row[name])]
            if len(matches) > 1 or seen[folded(row[name])] > 1:
                skipped.append(dict(category=category, label=row[name], reason="Duplicate identity; resolve in Settings and recheck"))
                continue
            if not matches:
                required = "price_type" if category == "services" else "role"
                if required not in row:
                    skipped.append(dict(category=category, label=row[name], reason="New record needs a verified price or staff role"))
                    continue
                add(category, row[name], "record", None, row)
                continue
            match = matches[0]
            for field, value in row.items():
                if field == name or category == "staff" and field in {"first_name", "last_name"}:
                    continue
                if category == "services" and field in PRICE:
                    if field != "price_type":
                        continue
                    add(category, row[name], "price", {k: match.get(k) for k in PRICE},
                        {k: row.get(k) for k in PRICE}, str(match["id"]))
                else:
                    add(category, row[name], field, match.get(field), value, str(match["id"]))
    asset = context.get("creation")
    if asset:
        existing = next((c for c in context["creations"] if c["voice_id"] == asset["voice_id"]), None)
        add("receptionist", asset["full_name"], "receptionist", asset["full_name"] if existing else None, asset["full_name"])
    else:
        skipped.append(dict(category="receptionist", label="Custom receptionist", reason="Saved asset is unavailable"))
    counts = defaultdict(Counter)
    for item in items:
        counts[item["category"]][item["state"]] += 1
    for item in skipped:
        counts[item["category"]]["skipped"] += 1
    return {"items": items, "skipped": skipped, "counts": {k: dict(v) for k, v in counts.items()},
            "revision": digest([context["fingerprint"], items, skipped])}


def compile_plan(store, context, review, decisions):
    engine = Envelope(store.database)
    bid = context["business_id"]
    config = context["raw_config"]
    plan = {"profile": {}, "services": [], "staff": [], "receptionist": False}
    counts = Counter(skipped=len(review["skipped"]), added=0, updated=0, retained=0, failed=0)
    for item in review["items"]:
        category, field = item["category"], item["field"]
        if item["state"] == "retained":
            counts["retained"] += 1
            continue
        value = item["proposed"]
        if item["state"] == "conflict":
            choice = decisions.get(item["id"], "keep")
            if choice not in item["actions"]:
                raise HTTPException(422, "Invalid conflict choice.")
            if choice == "keep":
                counts["retained"] += 1
                continue
            if choice == "append":
                old = item["existing"]
                value = old if value.strip() in old else old.rstrip() + "\n\n" + value
                if value == old:
                    counts["retained"] += 1
                    continue
        if category == "profile":
            plan["profile"][field] = value
        elif category == "receptionist":
            plan["receptionist"] = True
        else:
            target = item["target"]
            if field == "record":
                row = {"id": str(uuid4()), **value}
                if category == "staff":
                    row.update(staff_type="team_member", is_active=True)
                else:
                    row.update(is_active=True)
                if category == "staff":
                    row = store.encode("staff", row, existing={"business_id": bid}, engine=engine)
                plan[category].append({"id": row["id"], "insert": True, "values": row})
            else:
                row = value if field == "price" else {field: value}
                if category == "staff":
                    existing = next(r for r in config["staff"] if str(r["id"]) == target)
                    row = store.encode("staff", row, existing=existing, engine=engine)
                plan[category].append({"id": target, "insert": False, "values": row})
        counts["added" if item["state"] == "ready" else "updated"] += 1
    plan["profile"] = store.encode("businesses", plan["profile"], existing=config["profile"], engine=engine)
    return plan, dict(counts)


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    demo_id: UUID
    code: str = Field(pattern=r"^[0-9]{8}$")


class Apply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    choices: dict[str, Literal["keep", "overwrite", "append"]] = Field(default_factory=dict, max_length=2000)
    confirm: Literal[True]


def tenant():
    user = current_tenant.get()
    if not user or user.service or user.is_demo or user.role != "OWNER":
        raise HTTPException(403, "An authorized customer account owner is required.")
    return user


def rpc(store, op, target=None, session=None, data=None):
    user = tenant()
    try:
        result = StampedQuery(store.rpc("nodemere_demo_import", dict(actor=user.actor_id, destination=user.business_id,
            operation=op, target=str(target) if target else None, review_id=str(session) if session else None,
            input=data))).execute().data
    except Exception:
        LOG.warning("demo.import.transaction_unconfirmed")
        raise HTTPException(503, "The import could not be verified. Recheck before retrying.") from None
    if result is None:
        raise HTTPException(409, "The demo or customer account changed. Recheck or enter the credentials again.")
    return result


def verify_code(code, encoded):
    try:
        kind, salt, expected = encoded.split(":")
        if kind != "scrypt":
            return False
        actual = hashlib.scrypt(code.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()
        return hmac.compare_digest(actual, expected)
    except (AttributeError, ValueError):
        # Equivalent work for unknown IDs.
        hashlib.scrypt(code.encode(), salt=b"\0"*16, n=2**14, r=8, p=1)
        return False


def get_review(store, session):
    context = rpc(store, "scan", session=session)
    if context.get("summary"):
        return context, {"summary": context["summary"]}
    engine = Envelope(store.database)
    snapshot = open_payload(engine, context.pop("payload"), context["source_id"], context["snapshot_id"])
    context["raw_config"] = deepcopy(context["config"])
    for table in ("businesses", "staff"):
        if table == "businesses":
            context["config"]["profile"] = store.decode(table, context["config"]["profile"], engine=engine)
        else:
            context["config"][table] = [store.decode(table, r, engine=engine) for r in context["config"][table]]
    review = make_review(snapshot, context)
    review.update(review_id=str(session), prospect=context["prospect"])
    return context, review


def refresh_knowledge(store, user):
    from .main import queue_business_knowledge_refresh
    try:
        rows = store.table("businesses").select("*").eq("id", user.business_id).eq("is_demo", False).limit(1).execute().data
        if rows:
            queue_business_knowledge_refresh(rows[0], reason="approved demo customer import")
            return "refresh requested"
    except Exception:
        LOG.warning("demo.import.knowledge_refresh_unconfirmed")
    return "refresh unconfirmed; recheck to retry"


def request_knowledge(store, review_id):
    claim = rpc(store, "knowledge_claim", session=review_id)
    if not claim.get("lease"):
        return claim.get("knowledge", "refresh pending")
    status = refresh_knowledge(store, tenant())
    try:
        result = rpc(store, "knowledge_finish", session=review_id,
                     data={"lease": claim["lease"], "requested": status == "refresh requested"})
        return result["knowledge"]
    except HTTPException:
        return "refresh unconfirmed; recheck to retry"


def build_router(store):
    router = APIRouter(prefix="/api/demo/import")

    @router.post("/access")
    def access(command: Credentials, response: Response):
        response.headers["Cache-Control"] = "private, no-store"
        attempt = rpc(store, "attempt", target=command.demo_id)
        if attempt.get("limited"):
            raise HTTPException(429, "Too many attempts. Try again in 15 minutes.")
        if not verify_code(command.code, attempt.get("code_hash")):
            raise HTTPException(403, "The Demo ID or code is incorrect, or the demo is unavailable.")
        opened = rpc(store, "open", target=command.demo_id, data={"version": attempt["version"], "code_hash": attempt["code_hash"]})
        return {"review_id": opened["review_id"]}

    @router.get("/{review_id}")
    def scan(review_id: UUID, response: Response):
        response.headers["Cache-Control"] = "private, no-store"
        _, review = get_review(store, review_id)
        if review.get("summary"):
            review["knowledge"] = request_knowledge(store, review_id)
        return review

    @router.post("/{review_id}/apply")
    def apply(review_id: UUID, command: Apply, response: Response):
        response.headers["Cache-Control"] = "private, no-store"
        context, review = get_review(store, review_id)
        if not review.get("summary"):
            if command.revision != review["revision"]:
                raise HTTPException(409, "Customer or demo data changed. Recheck before importing.")
            valid = {item["id"] for item in review["items"] if item["state"] == "conflict"}
            if set(command.choices) - valid:
                raise HTTPException(409, "Conflict choices changed. Recheck before importing.")
            plan, summary = compile_plan(store, context, review, command.choices)
            review = rpc(store, "apply", session=review_id, data={"fingerprint": context["fingerprint"], "plan": plan, "summary": summary})
        review["knowledge"] = request_knowledge(store, review_id)
        return review

    @router.post("/{review_id}/cancel")
    def cancel(review_id: UUID):
        return rpc(store, "cancel", session=review_id)

    return router
