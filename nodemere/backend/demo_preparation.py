"""Private ChatGPT preparation tools. Every operation is scoped by workforce auth and SQL."""
import logging
from hashlib import sha256
import json
import re
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError

from .audit import StampedQuery
from .authorization import ScopedClient, current_tenant, tenant_scope
from .demo import PreparationStopped
from .demo_catalog import Review, build_catalog
from .demo_research import ResearchEngine, research_demo
from .demo_research_facts import FIELDS, ResearchTarget
from .demo_salon import Offering, render_salon
from .envelope import Envelope, is_encrypted
from .permissions import require_permission

BLOCKED = "Preparation unavailable. Check readiness. For an occupied demo use Settings → Account → Request Demo Reset, then wait for the owner in Locker."
PAGE = 12


class Cursor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: UUID


class Start(Cursor):
    target: ResearchTarget
    listing_only: bool = False


class Inspect(Cursor):
    offset: int = Field(ge=0, default=0)
    section: Literal["facts", "questions", "staff", "services", "assignments", "fictional",
                     "answers", "choices", "supplied"] = "questions"


class Preview(Cursor):
    review: Review


class Apply(Cursor):
    confirm: Literal[True]


class DemoContactDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phone: str = Field(min_length=8, max_length=32)
    email: EmailStr
    generation: int = Field(gt=0)
    contact_version: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    escalation_phone: str | None = Field(default=None, min_length=8, max_length=32)


class PreparationContacts(Cursor):
    phone: str = Field(min_length=8, max_length=32)
    email: EmailStr


def contact_input(model, body):
    # Avoid echoing private input in framework validation errors.
    try:
        return model.model_validate(body)
    except ValidationError:
        raise HTTPException(422, "Enter a valid outbound phone number and email address.") from None


def normalize_demo_phone(value):
    phone = re.sub(r"[\s().-]", "", str(value or ""))
    if re.fullmatch(r"[0-9]{10}", phone):
        return "+1" + phone
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", phone):
        raise HTTPException(422, "Enter a 10-digit phone number, such as (207) 555-0123.")
    return phone


def prepared_demo_people(store, user):
    """Resolve the current prepared generation and return only its People IDs."""
    if not user.is_demo or user.demo_generation is None:
        return None, []
    try:
        job = transition(store, user, "check")
    except PreparationStopped:
        return None, []
    if job.get("stage") != "prepared":
        return None, []
    business = (store.table("businesses").select("id,is_demo,demo_generation,demo_state")
                .eq("id", user.business_id).limit(1).execute().data or [])
    if (len(business) != 1 or business[0].get("is_demo") is not True
            or int(business[0].get("demo_generation") or -1) != int(user.demo_generation)
            or business[0].get("demo_state") != "active"):
        return None, []
    # Read only the binding and concurrency metadata, without decrypting People.
    people = (store.database.table("people").select("id,business_id,encryption_record_id,security_revision")
              .eq("business_id", user.business_id)
              .limit(201).execute().data or [])
    if len(people) != 200 or any(row.get("id") is None for row in people):
        raise HTTPException(409, "The prepared demo People list changed. Check demo readiness before retrying.")
    return job, people


def assigned_demo_line(store, user):
    rows = (store.table("purchased_numbers").select("phone_number")
            .eq("business_id", user.business_id).eq("kind", "assigned_line")
            .eq("is_active", True).eq("status", "active").limit(2).execute().data or [])
    return rows[0]["phone_number"] if len(rows) == 1 else None


def demo_staff_phones(store, user):
    with tenant_scope(user):
        rows = (ScopedClient(store).table("staff").select("id,phone")
                .eq("business_id", user.business_id).order("id").limit(201).execute().data)
        return list(rows or [])


def save_demo_escalation_phone(store, user, phone):
    """Only the prepared demo roster, including inactive members, receives this number."""
    roster = demo_staff_phones(store, user)
    if not roster or len(roster) > 200:
        raise HTTPException(409, "Check the demo staff list before updating the escalation number.")
    ids = [row["id"] for row in roster if row.get("phone") != phone]
    if not ids:
        return
    try:
        with tenant_scope(user):
            changed = (ScopedClient(store).table("staff").update({"phone": phone})
                       .eq("business_id", user.business_id).in_("id", ids).execute().data or [])
        verified = demo_staff_phones(store, user)
        if (len(changed) != len(ids) or [row["id"] for row in roster] != [row["id"] for row in verified]
                or any(row.get("phone") != phone for row in verified)):
            raise HTTPException(409, "The staff list changed. Refresh Settings and retry the escalation number.")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "Could not confirm all staff numbers. Refresh Settings and retry.") from None


def contact_context(user, job):
    return dict(business_id=user.business_id, resource="demo_preparations",
                record_id=job["id"], field="contact_details")


def read_contacts(store, user, job, engine=None):
    if not is_encrypted(job.get("contact_details")):
        raise HTTPException(409, "Set your demo contact details before continuing.")
    try:
        details = (engine or Envelope(store.database)).decode(job["contact_details"], **contact_context(user, job))
        if not details.get("phone") or not details.get("email"):
            raise ValueError()
        return details
    except Exception:
        raise HTTPException(503, "Demo contact details could not be verified.") from None


def set_preparation_contacts(store, user, job, details):
    if "contact_details" not in job:
        raise HTTPException(409, "Demo contact details require the database update before saving.")
    if job.get("contact_details"):
        if read_contacts(store, user, job) != details:
            raise HTTPException(409, "This preparation already has confirmed contact details.")
        return
    sealed = Envelope(store.database).encode(details, json_column=True, **contact_context(user, job))
    try:
        saved = StampedQuery(store.rpc("nodemere_set_demo_contacts", {
            "actor_id": user.actor_id, "workspace": user.business_id, "epoch": user.demo_generation,
            "token": str(job["revision"]), "sealed": sealed,
        })).execute().data
    except Exception:
        raise HTTPException(503, "Check demo readiness before retrying contact details.") from None
    if saved is not True:
        raise HTTPException(409, "The preparation changed. Check readiness before retrying.")


def contact_version(job):
    # The version identifies the randomized encrypted confirmation, never the plaintext.
    sealed = job.get("contact_details")
    return sha256(json.dumps(sealed, sort_keys=True).encode()).hexdigest() if sealed else None


def save_demo_contacts(store, user, job, people, details, version):
    """One transaction for the complete roster and the generation's encrypted confirmation."""
    if "contact_details" not in job:
        raise HTTPException(409, "Demo contact details require the database update before saving.")
    engine = Envelope(store.database)
    context = contact_context(user, job)
    if job.get("contact_details") and read_contacts(store, user, job, engine) == details:
        return 0
    if version != contact_version(job):
        raise HTTPException(409, "Demo contact details changed. Refresh Settings before saving again.")
    changes = []
    for row in people:
        if row["business_id"] != user.business_id or not row.get("encryption_record_id"):
            raise HTTPException(409, "The prepared demo People list changed.")
        encoded = store.encode("people", details, existing=row, engine=engine)
        changes.append(dict(id=row["id"], binding=row["encryption_record_id"],
                            revision=row["security_revision"], **encoded))
    args = dict(actor_id=user.actor_id, workspace=user.business_id, epoch=user.demo_generation,
                preparation=job["id"], contacts=changes, expected=job.get("contact_details"),
                sealed=engine.encode(details, json_column=True, **context))
    try:
        result = StampedQuery(store.rpc("nodemere_update_demo_contacts", args)).execute().data
    except Exception as exc:
        code = getattr(exc, "code", None)
        if code in ("PGRST202", "42883"):
            raise HTTPException(409, "Saving demo contact changes requires the database update.") from None
        if code == "42P10":
            raise HTTPException(409, "The demo contact update needs a database correction. No contacts were changed.") from None
        if code == "P0001":
            raise HTTPException(409, "The demo or its People list changed. Refresh before saving again.") from None
        logging.warning("Demo contact batch failed (%s)", code if re.fullmatch(r"[A-Z0-9]{5}", str(code)) else "unconfirmed")
        raise HTTPException(503, "Could not confirm the save. Check demo contact details before retrying.") from None
    if result != len(people):
        raise HTTPException(409, "The demo changed. Refresh contact details before retrying.")
    return result


def session():
    user = current_tenant.get()
    if not user or user.service or not user.is_demo:
        raise HTTPException(403, "Sign in to the dedicated demo workspace.")
    require_permission(user, "operations.manage")
    return user


def transition(store, user, op, revision=None, *, job=None, data=None, plan=None):
    args = dict(actor_id=user.actor_id, workspace=user.business_id, epoch=user.demo_generation,
                op=op, token=str(revision) if revision else None)
    if data is not None:
        args["sealed"] = Envelope(store.database).encode(data, json_column=True, business_id=user.business_id,
            resource="demo_preparations", record_id=job["id"], field="payload")
    if plan is not None:
        args["plan"] = plan
    try:
        result = StampedQuery(store.rpc("nodemere_prepare_demo", args)).execute().data
    except Exception:
        # PostgREST errors may contain the rejected row. Never forward them to ChatGPT.
        raise HTTPException(503, "Preparation could not be verified. Check readiness before retrying.") from None
    if not result:
        raise PreparationStopped()
    return result


def read(store, user, command, *stages):
    try:
        job = transition(store, user, "read", command.revision)
    except PreparationStopped:
        raise HTTPException(409, BLOCKED) from None
    if stages and job["stage"] not in stages:
        raise HTTPException(409, "Check the current preparation stage before continuing.")
    if job["stage"] == "ready":
        return job, {}
    if not is_encrypted(job["payload"]):
        raise HTTPException(503, "Draft unavailable.")
    return job, Envelope(store.database).decode(job["payload"], business_id=user.business_id,
        resource="demo_preparations", record_id=job["id"], field="payload")


def advance(store, user, job, op, data, plan=None):
    try:
        return transition(store, user, op, job["revision"], job=job, data=data, plan=plan)
    except PreparationStopped:
        raise HTTPException(409, BLOCKED) from None


def state(job):
    return {**{key: job[key] for key in ("revision", "stage", "retryable")},
            "contact_details_ready": is_encrypted(job.get("contact_details"))}


def research_worker(store, user, job, data):
    """A lost worker is reclaimable after the research deadline and provider grace period."""
    with tenant_scope(user):
        def guard():
            transition(store, user, "guard", job["revision"])
        try:
            guard()
            report = research_demo(store, user.demo_generation, ResearchTarget.model_validate(data["target"]),
                                   build_engine=lambda **_: ResearchEngine(guard=guard))
            needs_identity = report["status"] == "needs_identity" or any(
                q["kind"] == "identity" for q in report["questions"])
            transition(store, user, "identity" if needs_identity else "review", job["revision"],
                       job=job, data={**data, "report": report})
        except PreparationStopped:
            return
        except Exception:
            logging.warning("demo.research.incomplete")
            try:
                transition(store, user, "failed", job["revision"], job=job, data=data)
            except (PreparationStopped, HTTPException):
                logging.warning("demo.research.check_readiness")


def can_use_listing(report):
    return (report["status"] == "partial"
            and any(q["kind"] == "identity" for q in report["questions"])
            and len([c for c in report.get("candidates", []) if c["match"] == "verified"]) == 1)


def inspect_draft(job, data, command):
    result = state(job)
    if job["stage"] == "ready":
        return result
    result["target"] = {k: v for k, v in data["target"].items() if v and k != "supplied"}
    if command.section == "supplied":
        supplied = data["target"]["supplied"]
        end = command.offset + PAGE
        return dict(result, section="supplied", items=supplied[command.offset:end],
                    next_offset=end if end < len(supplied) else None)
    if job["stage"] in ("researching", "failed"):
        return result
    report = data["report"]
    from .demo_staff_photos import review_photos
    result["staff_photos"] = data.get("catalog", {}).get("staff_photos") or review_photos(report)
    result.update(coverage=report["coverage"]["limitations"][:12], usage=report["provider_usage"])
    facts = report["facts"]
    questions = [dict(kind="conflict", fact=i, entity=r["entity"], field=r["field"], variant=r["variant"],
                      options=[o["value"] for o in r["options"]]) for i, r in enumerate(facts) if r["status"] == "conflict"]
    questions.extend(q for q in report["questions"] if q["kind"] != "conflict")
    if job["stage"] == "identity":
        result["can_use_listing"] = can_use_listing(report)
        questions = [q for q in questions if q["kind"] == "identity"]
    catalog = data.get("catalog", {})
    review = data.get("review", {})
    sections = dict(questions=questions, facts=facts, services=catalog.get("services", []),
                    answers=review.get("answers", []), choices=review.get("choices", []),
                    staff=catalog.get("staff", []), assignments=catalog.get("offerings", []),
                    fictional=catalog.get("fictional_fields", []))
    result["totals"] = {k: len(v) for k, v in sections.items()}
    if catalog:
        result.update(profile=catalog["profile"], warnings=catalog["warnings"], closed_dates=catalog["closed_dates"],
                      escalation_contact=catalog.get("escalation_contact"),
                      allow_fiction=review["allow_fiction"], preset_fields=catalog["preset_fields"])
    if "summary" in data:
        result["summary"] = data["summary"]
    rows = sections[command.section]
    start = command.offset
    # Preserve evidence privately, expose only bounded excerpts in the conversational review.
    page = []
    for i, row in enumerate(rows[start:start + PAGE], start):
        if command.section == "facts":
            options = [dict(value=o["value"], sources=[dict(origin=s["origin"], url=s.get("url"),
                       quote=s.get("quote", "")[:180]) for s in o["sources"][:3]]) for o in row["options"]]
            row = dict(row, fact=i, options=options)
        page.append(row)
    result.update(section=command.section, items=page, next_offset=start+PAGE if start+PAGE < len(rows) else None)
    return result


def encode_plan(store, user, job, catalog):
    business = dict(id=user.business_id, user_id=user.owner_id, demo_generation=user.demo_generation,
                    **catalog["profile"])
    services, staff = ({row["id"]: dict(row, business_id=user.business_id) for row in catalog[key]}
                       for key in ("services", "staff"))
    plan = render_salon(business, [Offering(**row) for row in catalog["offerings"]],
                        services=services, staff=staff, closed_dates=catalog["closed_dates"])
    engine = Envelope(store.database)
    binding = dict(id=user.business_id, encryption_record_id=job["binding"])
    plan["profile"] = store.encode("businesses", {**binding, **catalog["profile"]}, existing=binding, engine=engine)
    plan["services"] = list(services.values())
    plan["staff"] = list(staff.values())
    details = read_contacts(store, user, job, engine)
    plan["people"] = {ref: store.encode("people", {**row, **details}, engine=engine)
                      for ref, row in plan["people"].items()}
    encode_salon_rows(store, plan, engine)
    return plan


def encode_salon_rows(store, plan, engine):
    # The atomic SQL loader cannot rely on plaintext JSON defaults for protected fields.
    for row in plan["staff"]:
        row.setdefault("acknowledgements", {})
    for row in plan["appointments"]:
        row.setdefault("custom_fields", {})
    for table in ("staff", "appointments", "call_logs", "drop_ins"):
        plan[table] = [store.encode(table, row, engine=engine) for row in plan[table]]


def refresh_knowledge(store, user):
    from .main import queue_business_knowledge_refresh
    try:
        rows = (store.table("businesses").select("*").eq("id", user.business_id).eq("is_demo", True)
                .eq("demo_generation", user.demo_generation).eq("demo_state", "active").limit(1).execute().data)
        if rows:
            queue_business_knowledge_refresh(rows[0], reason="salon demo prepared")
            return "refresh requested"
    except Exception:
        logging.warning("demo.knowledge.refresh_unconfirmed")
    return "refresh unconfirmed"


def build_router(store):
    router = APIRouter(prefix="/api/demo/preparation", tags=["Demo preparation"])

    @router.post("/readiness")
    def readiness(response: Response):
        response.headers["Cache-Control"] = "private, no-store"
        try:
            return state(transition(store, session(), "check"))
        except PreparationStopped:
            return {"stage": "blocked", "message": BLOCKED}

    @router.post("/contacts")
    def contacts(body: dict, response: Response):
        response.headers["Cache-Control"] = "private, no-store"
        user = session()
        command = contact_input(PreparationContacts, body)
        job, _ = read(store, user, command, "ready", "identity", "failed", "review", "preview")
        details = {"phone": normalize_demo_phone(command.phone), "email": str(command.email)}
        set_preparation_contacts(store, user, job, details)
        return {**state(job), "contact_details_ready": True}

    @router.get("/outbound-destination")
    def outbound_destination(response: Response):
        response.headers["Cache-Control"] = "private, no-store"
        user = session()
        job, people = prepared_demo_people(store, user)
        if not job:
            return {"enabled": False, "complete": False}
        complete = is_encrypted(job.get("contact_details"))
        result = {"enabled": True, "complete": complete, "generation": user.demo_generation,
                  "inbound_phone": assigned_demo_line(store, user)}
        if complete:
            result.update(read_contacts(store, user, job), contact_version=contact_version(job))
        staff = demo_staff_phones(store, user)
        if staff and staff[0].get("phone") and all(row.get("phone") == staff[0]["phone"] for row in staff):
            result["escalation_phone"] = staff[0]["phone"]
        return result

    @router.post("/outbound-destination")
    def save_outbound_destination(body: dict, response: Response):
        response.headers["Cache-Control"] = "private, no-store"
        user = session()
        command = contact_input(DemoContactDetails, body)
        if command.generation != user.demo_generation:
            raise HTTPException(409, "This demo session has changed. Refresh before saving.")
        details = {"phone": normalize_demo_phone(command.phone), "email": str(command.email)}
        escalation_phone = None
        if command.escalation_phone is not None:
            escalation_phone = normalize_demo_phone(command.escalation_phone)
            if not re.fullmatch(r"\+1[0-9]{10}", escalation_phone):
                raise HTTPException(422, "Enter a 10-digit escalation manager phone number.")
        job, people = prepared_demo_people(store, user)
        if not job:
            raise HTTPException(409, "The prepared demo stage is unavailable. Check readiness before continuing.")
        updated = save_demo_contacts(store, user, job, people, details, command.contact_version)
        if escalation_phone:
            save_demo_escalation_phone(store, user, escalation_phone)
        return {"enabled": True, "complete": True, "updated": updated}

    @router.post("/research")
    def research(command: Start, tasks: BackgroundTasks):
        user = session()
        job, previous = read(store, user, command, "ready", "identity", "researching", "failed")
        read_contacts(store, user, job)
        for fact in command.target.supplied:
            if fact.field not in FIELDS[fact.area] or (fact.area in {"staff", "services", "faqs"} and not fact.entity):
                raise HTTPException(422, "Check the supplied fields and entity names before research.")
        target = command.target.model_dump(mode="json")
        if command.listing_only:
            if (job["stage"] != "identity" or target != previous["target"]
                    or not can_use_listing(previous["report"])):
                raise HTTPException(409, "Confirm the exact location before using a listing alone.")
            report = previous["report"]
            previous["clarifications"].append(dict(target=target, listing_only=True, questions=report["questions"]))
            report["questions"] = [q for q in report["questions"] if q["kind"] != "identity"]
            report["coverage"]["limitations"].append("No confirmed official website. Listing and supplied details only.")
            report["facts"] = [f for f in report["facts"] if (f["area"], f["field"]) != ("identity", "website")]
            return state(advance(store, user, job, "review", previous))
        if job["stage"] in ("researching", "failed"):
            if not job["retryable"] or target != previous["target"]:
                raise HTTPException(409, "Check readiness. Only the interrupted research can be retried.")
        if job["stage"] == "identity" and target["name"] != previous["target"]["name"]:
            raise HTTPException(409, "Changing prospect requires an owner reset.")
        data = {"target": target, "clarifications": previous.get("clarifications", [])}
        if job["stage"] == "identity":
            data["clarifications"].append(dict(target=previous["target"], questions=previous["report"]["questions"]))
        job = advance(store, user, job, "start", data)
        tasks.add_task(research_worker, store, user, job, data)
        return state(job)

    @router.post("/inspect")
    def inspect(command: Inspect):
        job, data = read(store, session(), command)
        return inspect_draft(job, data, command)

    @router.post("/preview")
    def preview(command: Preview):
        user = session()
        job, data = read(store, user, command, "review", "preview")
        try:
            previous = data.get("fictional_answers", [])
            catalog = build_catalog(data["report"], command.review, previous)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        for row in catalog["evidence"] + catalog["defaults"]:
            if "fictional" in row["origins"] and row not in previous:
                previous.append(row)
        from .demo_staff_photos import review_photos
        catalog["staff_photos"] = review_photos(data["report"], catalog)
        data.update(review=command.review.model_dump(), catalog=catalog, fictional_answers=previous)
        job = advance(store, user, job, "preview", data)
        return inspect_draft(job, data, Inspect(revision=job["revision"], section="fictional"))

    @router.post("/apply")
    def apply(command: Apply):
        user = session()
        job, data = read(store, user, command, "preview")
        if not is_encrypted(job.get("contact_details")):
            raise HTTPException(409, "Set your demo contact details before applying.")
        if not data["catalog"].get("escalation_contact"):
            raise HTTPException(422, "Choose an available escalation contact in the preview before applying.")
        try:
            plan = encode_plan(store, user, job, data["catalog"])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        counts = {key: len(plan[key]) for key in ("services", "staff", "people_schema", "people",
                                                   "appointments", "call_logs", "drop_ins")}
        summary = dict(counts=counts, template=plan["template"], origins=plan["origins"], as_of=plan["as_of"],
                       warnings=plan["warnings"][:15], warning_count=len(plan["warnings"]), human_review_required=True)
        job = advance(store, user, job, "apply", {**data, "summary": summary}, plan)
        from .demo_staff_photos import apply_photos
        summary["staff_photos"] = apply_photos(store, user, data["catalog"])
        return {**state(job), "summary": summary, "knowledge": refresh_knowledge(store, user)}

    return router
