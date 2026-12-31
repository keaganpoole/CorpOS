"""Business-scoped scheduling backed by durable, single-owner dispatch claims."""

import asyncio
import logging
import os
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .authorization import current_tenant, scenario_tenant, tenant_scope
from .permissions import require_permission


TABLE = "scheduled_call_tasks"
POLL_SECONDS = 15
IN_FLIGHT = {"dispatching", "in-progress", "in_progress", "queued", "ringing", "connected"}
UNANSWERED = {"no-answer", "no_answer", "busy", "declined", "voicemail"}
FAILED = {"failed", "error", "canceled", "cancelled"}
COMPLETED = {"completed", "done", "ended", "human_answered", "answered"}
FINANCIAL_RECORDS = {"payments", "invoices"}
RECORD_FIELDS = {
    "appointments": "id,date,time,status,service_id",
    "payments": "id,amount,currency,status,created_at",
    "invoices": "id,amount_due,amount_paid,currency,status,due_date,created_at",
}


class CallAttachment(BaseModel):
    kind: Literal["appointments", "payments", "invoices"]
    id: UUID


class ScheduleCall(BaseModel):
    person_id: int = Field(gt=0)
    appointment_id: UUID | None = None
    attachment: CallAttachment | None = None
    attachments: list[CallAttachment] | None = Field(default=None, max_length=50)
    title: str = Field(max_length=100)
    description: str = Field(max_length=400)
    date: date
    time: time
    repeat: Literal["once", "daily", "weekly"] = "once"


class EditCall(ScheduleCall):
    revision: int = Field(ge=0)


class TaskRevision(BaseModel):
    revision: int = Field(ge=0)


class DispatchRejected(Exception):
    """An eligibility check rejected the attempt before it reached the provider."""


def utcnow():
    return datetime.now(timezone.utc)


def business_zone(business):
    try:
        return ZoneInfo(business.get("business_timezone") or "UTC")
    except (TypeError, ZoneInfoNotFoundError):
        raise HTTPException(422, "Set a valid business time zone before scheduling calls.") from None


def business_clock_variables(business, *, now=None):
    zone = business_zone(business)
    current = (now or utcnow()).astimezone(zone)
    return {
        "business_local_now": current.isoformat(timespec="seconds"),
        "business_timezone": getattr(zone, "key", "UTC"),
    }


def inbound_calendar_variables(business, *, now=None):
    """Clock for incoming calls, with an explicit unknown fallback."""
    if business.get("business_timezone"):
        try:
            return business_clock_variables(business, now=now)
        except HTTPException:
            pass
    return {"business_local_now": "", "business_timezone": ""}


def resolve_intercom_schedule(payload, zone, *, now=None):
    scheduled_at = payload.get("scheduled_at")
    relative_minutes = payload.get("scheduled_in_minutes")
    if isinstance(scheduled_at, str) and not scheduled_at.strip():
        scheduled_at = None
    if relative_minutes == "":
        relative_minutes = None
    if scheduled_at is not None and relative_minutes is not None:
        raise HTTPException(422, "Provide either a relative delay or a date and time, not both.")
    if relative_minutes is not None:
        try:
            if isinstance(relative_minutes, bool):
                raise ValueError
            minutes = int(relative_minutes)
            if str(minutes) != str(relative_minutes).strip():
                raise ValueError
        except (TypeError, ValueError):
            raise HTTPException(422, "Provide a whole number of minutes from now.") from None
        if not 1 <= minutes <= 10080:
            raise HTTPException(422, "A relative call time must be between 1 minute and 7 days from now.")
        return ((now or utcnow()) + timedelta(minutes=minutes)).astimezone(zone)
    if scheduled_at is None:
        return None
    try:
        result = datetime.fromisoformat(str(scheduled_at).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        raise HTTPException(422, "Provide a valid future date and time.") from None
    return result.astimezone(zone) if result.tzinfo else result


def at_local_time(wall, zone):
    # Pick the first occurrence on fall-back and reject nonexistent times.
    local = wall.replace(tzinfo=zone, fold=0)
    utc = local.astimezone(timezone.utc)
    if utc.astimezone(zone).replace(tzinfo=None) != wall:
        return None
    return utc


def next_occurrence(task, now):
    rule = task["repeat_rule"]
    if rule == "once":
        return None
    zone = ZoneInfo(task["time_zone"])
    wall = datetime.fromisoformat(task["wall_time"])
    step = 7 if rule == "weekly" else 1
    days = (now.astimezone(zone).date() - wall.date()).days
    wall += timedelta(days=step * max(1, days // step))
    while True:
        due = at_local_time(wall, zone)
        if due and due > now:
            return wall, due
        wall += timedelta(days=step)


def outcome(task, log=None, now=None):
    state = task["state"]
    if state != "starting":
        return state, task.get("failure_reason")
    log = log or {}
    status = str(log.get("status") or "").strip().lower()
    result = str(log.get("outcome") or "").strip().lower()
    if result in UNANSWERED or status in UNANSWERED:
        return "unanswered", "Voicemail" if "voicemail" in (result, status) else None
    if result in FAILED or status in FAILED:
        return "failed", log.get("failure_reason") or "The call could not be completed."
    if status in COMPLETED or result in COMPLETED or log.get("ended_at"):
        return "completed", None
    started = task.get("claim_time")
    if status == "dispatch-unknown" or (
        status in {"", "dispatching"} and started
        and (now or utcnow()) - datetime.fromisoformat(started) >= timedelta(minutes=2)
    ):
        return "unconfirmed", "Waiting for call confirmation."
    return ("in_progress" if status in IN_FLIGHT - {"dispatching"} else "starting"), None


def rows(query):
    return query.execute().data or []


def one(query):
    return next(iter(rows(query.limit(1))), None)


def task_attachments(details):
    if "attachments" in details:
        return details["attachments"]
    if details.get("attachment"):
        return [details["attachment"]]
    if details.get("appointment_id"):
        return [{"kind": "appointments", "id": details["appointment_id"]}]
    return []


def public_task(task, log=None):
    status, reason = outcome(task, log)
    details = task["details"]
    attachments = task_attachments(details)
    tenant = current_tenant.get()
    if not tenant or tenant.role != "OWNER":
        attachments = [record for record in attachments if record["kind"] not in FINANCIAL_RECORDS]
    return {
        "id": task["id"], "kind": "call", "source": task["source"],
        "person_id": task["person_id"], "customer_name": details.get("customer_name"),
        "appointment_id": details.get("appointment_id"),
        "attachment": attachments[0] if len(attachments) == 1 else None,
        "attachments": attachments,
        "title": details["title"], "description": details["description"],
        "due_at": task["due_at"], "wall_time": task["wall_time"], "time_zone": task["time_zone"],
        "repeat": task["repeat_rule"], "status": status, "reason": reason,
        "revision": task["revision"], "history_at": task.get("cancelled_at"),
    }


class ScheduledCalls:
    def __init__(self, db, *, load_business, load_person, dispatch):
        self.db = db
        self.load_business = load_business
        self.load_person = load_person
        self.dispatch = dispatch

    def enabled(self):
        return os.getenv("NODEMERE_SCHEDULED_CALLS", "").lower() in {"1", "true", "on"}

    def require_enabled(self):
        if not self.enabled():
            raise HTTPException(503, "Scheduled call dispatch is paused.")

    def customer_appointments(self, business_id, person_id, fields):
        return (self.db.table("appointments").select(fields)
                .eq("business_id", business_id).eq("person_id", person_id))

    def appointment_choices(self, business_id, person_id):
        appointments = rows(self.customer_appointments(
            business_id, person_id, "id,date,time,status,service_id",
        ).order("date", desc=True).order("time").order("id"))
        service_ids = list({item["service_id"] for item in appointments if item.get("service_id")})
        services = {}
        if service_ids:
            services = {item["id"]: item["name"] for item in rows(
                self.db.table("services").select("id,name")
                .eq("business_id", business_id).in_("id", service_ids)
            )}
        return [{"id": item["id"], "date": item["date"], "time": item["time"], "status": item.get("status"),
                 "service_name": services.get(item.get("service_id"))} for item in appointments]

    def record_query(self, tenant, person_id, kind, fields):
        if kind == "appointments":
            return self.customer_appointments(tenant.business_id, person_id, fields)
        query = (self.db.table(kind).select(fields)
                 .eq("user_id", tenant.owner_id).eq("person_id", person_id))
        if kind == "payments":
            query = query.eq("business_id", tenant.business_id)
        return query

    def attachment_choices(self, tenant, person_id):
        if not self.load_person(person_id, tenant.business_id):
            raise HTTPException(404, "Customer not found.")
        choices = {"appointments": self.appointment_choices(tenant.business_id, person_id)}
        if tenant.role == "OWNER":
            require_permission(tenant, "billing.read")
            for kind in ("payments", "invoices"):
                choices[kind] = rows(self.record_query(
                    tenant, person_id, kind, RECORD_FIELDS[kind],
                ).order("created_at", desc=True).order("id"))
        return {kind: records for kind, records in choices.items() if records}

    def load_attachments(self, tenant, person_id, attachments):
        ids_by_kind = {}
        for record in attachments:
            ids_by_kind.setdefault(record["kind"], set()).add(str(record["id"]))
        by_reference = {}
        for kind, ids in ids_by_kind.items():
            records = rows(self.record_query(
                tenant, person_id, kind, RECORD_FIELDS[kind],
            ).in_("id", sorted(ids)))
            by_reference.update({(kind, str(record["id"])): {"kind": kind, **record} for record in records})
        return [match for record in attachments
                if (match := by_reference.get((record["kind"], str(record["id"])))) is not None]

    def attachment_metadata(self, draft, tenant):
        inputs = {"attachments", "attachment", "appointment_id"} & draft.model_fields_set
        if len(inputs) > 1:
            raise HTTPException(422, "Use one attachment field.")
        choices = draft.attachments or []
        if draft.attachment is not None:
            choices = [draft.attachment]
        elif draft.appointment_id is not None:
            choices = [CallAttachment(kind="appointments", id=draft.appointment_id)]
        if any(record.kind in FINANCIAL_RECORDS for record in choices):
            require_permission(tenant, "billing.read")
        unique = {(record.kind, record.id): record.model_dump(mode="json") for record in choices}
        references = list(unique.values())
        if len(self.load_attachments(tenant, draft.person_id, references)) != len(references):
            raise HTTPException(422, "Choose records belonging to this customer.")
        return {"attachments": references} if references else {}

    def _fields(self, draft, business, person, metadata=None):
        zone = business_zone(business)
        title = draft.title.strip()
        description = draft.description.strip()
        if not title or not description:
            raise HTTPException(422, "Enter a title and a short description.")
        if draft.time.tzinfo is not None:
            raise HTTPException(422, "Choose a time in the business time zone.")
        wall = datetime.combine(draft.date, draft.time.replace(second=0, microsecond=0))
        due = at_local_time(wall, zone)
        if not due or due <= utcnow():
            raise HTTPException(422, "Choose a valid future date and time.")
        from .scenario_engine import format_person_display_name, has_documented_call_consent
        if not person or not (person.get("phone") or person.get("phone_number")):
            raise HTTPException(422, "Choose a customer with a phone number.")
        if not has_documented_call_consent(person):
            raise HTTPException(422, "Outbound AI calls are disabled for this customer.")
        return {
            "person_id": draft.person_id,
            "details": {"title": title, "description": description,
                        "customer_name": format_person_display_name(person), **(metadata or {})},
            "due_at": due.isoformat(), "wall_time": wall.isoformat(), "time_zone": zone.key,
            "repeat_rule": draft.repeat,
        }

    def create(self, tenant, draft, *, task_id, source="tasks", metadata=None):
        if source != "tasks":
            self.require_enabled()
        existing = one(self.db.table(TABLE).select("*").eq("id", str(task_id)))
        if existing:
            return public_task(existing, self.call_log(existing))
        business = self.load_business(tenant.business_id) or {}
        metadata = {**(metadata or {}), **self.attachment_metadata(draft, tenant)}
        fields = self._fields(draft, business, self.load_person(draft.person_id, tenant.business_id), metadata)
        values = {"id": str(task_id), "user_id": tenant.owner_id, "business_id": tenant.business_id,
                  "source": source, **fields}
        try:
            saved = rows(self.db.table(TABLE).insert(values))[0]
        except Exception:
            saved = one(self.db.table(TABLE).select("*").eq("id", str(task_id)))
            if not saved:
                raise
        return public_task(saved, self.call_log(saved))

    def get(self, task_id):
        task = one(self.db.table(TABLE).select("*").eq("id", str(task_id)))
        if not task:
            raise HTTPException(404, "Task not found.")
        return task

    def call_log(self, task):
        if not task.get("attempt_id"):
            return None
        return one(self.db.table("call_logs").select("id,business_id,status,outcome,ended_at,failure_reason")
                   .eq("id", task["attempt_id"]))

    def change(self, task, revision, changes):
        updated = rows(self.db.table(TABLE).update({**changes, "revision": revision + 1})
                       .eq("id", task["id"]).eq("state", "scheduled").eq("revision", revision))
        if not updated:
            raise HTTPException(409, "This task has changed. Refresh and try again.")
        return public_task(updated[0])

    def _claim(self, task, attempt, *, retry):
        db = self.db.raw
        successor = None
        next_run = None if retry else next_occurrence(task, utcnow())
        if next_run:
            wall, due = next_run
            new_row = db.encode(TABLE, {
                "id": str(uuid4()), "business_id": task["business_id"], "details": task["details"],
                "due_at": due.isoformat(), "wall_time": wall.isoformat(),
            })
            successor = {key: new_row[key] for key in ("id", "details", "due_at", "wall_time")}
        return db.rpc("claim_scheduled_call_task", {
            "task_id": task["id"], "business": task["business_id"], "expected_revision": task["revision"],
            "attempt": attempt, "is_retry": retry, "successor": successor,
        }).execute().data

    async def start_attempt(self, task, *, retry=False):
        attempt = str(uuid4())
        claim = self._claim(task, attempt, retry=retry)
        if claim != "starting":
            return claim
        try:
            await self.dispatch(task, attempt)
        except DispatchRejected as exc:
            self._fail(task, attempt, str(exc))
        except Exception:
            # A crash or uncertain provider response must never cause a replay.
            logging.exception("Scheduled call attempt could not be confirmed")
        return claim

    def _fail(self, task, attempt, reason):
        self.db.table(TABLE).update({"state": "failed", "failure_reason": reason or "The call could not be started."}) \
            .eq("id", task["id"]).eq("attempt_id", attempt).eq("state", "starting").execute()

    async def tick(self):
        if not self.enabled():
            return
        due = rows(self.db.table(TABLE).select("*").eq("state", "scheduled")
                   .lte("due_at", utcnow().isoformat()).order("due_at").order("id").limit(10))
        await asyncio.gather(*(self._run_due_task(task) for task in due))

    async def _run_due_task(self, task):
        if not self.enabled():
            return
        try:
            tenant = scenario_tenant(self.db.raw, task)
        except HTTPException:
            # Removed/inactive businesses are never eligible for dispatch.
            self.db.table(TABLE).update({"state": "cancelled", "revision": task["revision"] + 1,
                                         "cancelled_at": utcnow().isoformat()}) \
                .eq("id", task["id"]).eq("state", "scheduled").eq("revision", task["revision"]).execute()
            return
        try:
            with tenant_scope(tenant):
                await self.start_attempt(task)
        except Exception:
            logging.exception("Scheduled call claim failed")

    async def run(self):
        while True:
            try:
                await self.tick()
            except Exception:
                logging.exception("Scheduled call worker tick failed")
            await asyncio.sleep(POLL_SECONDS)

    def agenda(self, first, last, zone, history=False):
        if last < first or (last - first).days > 31:
            raise HTTPException(422, "Choose a date range of up to 32 days.")
        start = datetime.combine(first, time.min, tzinfo=zone).isoformat()
        end = datetime.combine(last + timedelta(days=1), time.min, tzinfo=zone).isoformat()
        calls = rows(self.db.table(TABLE).select("*").gte("due_at", start).lt("due_at", end).order("due_at"))
        if history:
            cancelled = rows(self.db.table(TABLE).select("*").gte("cancelled_at", start).lt("cancelled_at", end))
            calls = [task for task in calls if not task.get("cancelled_at")] + cancelled
        log_ids = [task["attempt_id"] for task in calls if task.get("attempt_id")]
        logs = {}
        for i in range(0, len(log_ids), 100):
            batch = rows(self.db.table("call_logs").select("id,business_id,status,outcome,ended_at,failure_reason")
                         .in_("id", log_ids[i:i+100]))
            logs.update({row["id"]: row for row in batch})
        result = [public_task(task, logs.get(task.get("attempt_id"))) for task in calls]
        result.extend(self.scenario_agenda(start, end))
        return sorted(result, key=lambda row: datetime.fromisoformat(
            (row.get("history_at") if history else None) or row["due_at"],
        ))

    def scenario_agenda(self, start, end):
        jobs = rows(self.db.table("jobs").select("id,business_id,scenario_id,status,schedule_config,next_run_at,last_run_at")
                    .eq("type", "scenario_schedule"))
        if not jobs:
            return []
        ids = {str(job["scenario_id"]) for job in jobs}
        scenarios = {}
        for offset in range(0, len(ids), 100):
            batch = sorted(ids)[offset:offset+100]
            for scenario in rows(self.db.table("scenarios")
                                 .select("id,business_id,name,description,status,is_active").in_("id", batch)):
                scenarios[str(scenario["id"])] = scenario
        job_ids = {str(job["id"]) for job in jobs}
        executions = rows(self.db.table("flow_executions")
                          .select("id,business_id,scenario_id,status,started_at,trigger_event")
                          .gte("started_at", start).lt("started_at", end).order("started_at"))
        result = []
        for job in jobs:
            scenario = scenarios.get(str(job["scenario_id"]))
            due = job.get("next_run_at")
            if not scenario or not scenario_active(scenario) or not due or job["status"] not in {"active", "running", "failed"}:
                continue
            if datetime.fromisoformat(start) <= datetime.fromisoformat(due) < datetime.fromisoformat(end):
                state = {"active": "scheduled", "running": "in_progress", "failed": "failed"}[job["status"]]
                repeat = (job.get("schedule_config") or {}).get("frequency", "once")
                result.append(scenario_task(job["id"], scenario, due, state, repeat))
        for run in executions:
            scenario = scenarios.get(str(run["scenario_id"]))
            trigger = run.get("trigger_event")
            if not scenario or not isinstance(trigger, dict) or str(trigger.get("job_id")) not in job_ids:
                continue
            state = {"failed": "failed", "completed": "completed"}.get(run["status"], "in_progress")
            result.append(scenario_task(run["id"], scenario, run["started_at"], state, history=True))
        return result


def scenario_active(scenario):
    return scenario.get("is_active") is not False and scenario.get("status") == "active"


def scenario_task(task_id, scenario, due, status, repeat="once", *, history=False):
    return {
        "id": task_id, "scenario_id": scenario["id"], "kind": "scenario", "source": "scenario",
        "title": scenario.get("name") or "Scenario run", "description": (scenario.get("description") or "")[:160],
        "due_at": due, "status": status, "repeat": repeat, "can_stop": scenario_active(scenario),
        "reason": "The Scenario run failed. See its execution details in Scenarios." if status == "failed" else None,
        "history": history,
    }


def build_tasks_router(service, get_user, stop_scenario, search_people):
    router = APIRouter(prefix="/api/sonar/tasks", tags=["Sonar Tasks"], dependencies=[Depends(get_user)])

    def scope():
        tenant = current_tenant.get()
        require_permission(tenant, "operations.manage")
        return tenant

    @router.get("")
    async def agenda(first: date, last: date, history: bool = False):
        tenant = scope()
        zone = business_zone(service.load_business(tenant.business_id) or {})
        return {"tasks": service.agenda(first, last, zone, history=history), "time_zone": zone.key,
                "today": utcnow().astimezone(zone).date().isoformat(), "dispatch_enabled": service.enabled()}

    @router.get("/customers")
    async def customers(q: str = "", user=Depends(get_user)):
        scope()
        return [{key: person.get(key) for key in ("id", "first_name", "last_name", "company_name")}
                for person in await search_people(q[:160], 25, user)]

    @router.get("/customers/{person_id}/appointments")
    def customer_appointments(person_id: int):
        return service.appointment_choices(scope().business_id, person_id)

    @router.get("/customers/{person_id}/records")
    def customer_records(person_id: int):
        return service.attachment_choices(scope(), person_id)

    @router.post("/{task_id}")
    async def create(task_id: UUID, draft: ScheduleCall):
        return service.create(scope(), draft, task_id=task_id)

    @router.put("/{task_id}")
    async def edit(task_id: UUID, draft: EditCall):
        tenant = scope()
        task = service.get(task_id)
        if any(record["kind"] in FINANCIAL_RECORDS for record in task_attachments(task["details"])):
            require_permission(tenant, "billing.read")
        business = service.load_business(tenant.business_id) or {}
        metadata = {key: task["details"][key] for key in ("intercom_id", "appointment_id", "service_id", "receptionist_id", "attachment", "attachments")
                    if key in task["details"] and (draft.person_id == task["person_id"] or key in {"intercom_id", "receptionist_id"})}
        if {"attachments", "attachment", "appointment_id"} & draft.model_fields_set:
            metadata.pop("appointment_id", None)
            metadata.pop("service_id", None)
            metadata.pop("attachment", None)
            metadata.pop("attachments", None)
            metadata.update(service.attachment_metadata(draft, tenant))
        fields = service._fields(draft, business, service.load_person(draft.person_id, tenant.business_id), metadata)
        return service.change(task, draft.revision, fields)

    @router.post("/{task_id}/cancel")
    async def cancel(task_id: UUID, draft: TaskRevision):
        scope()
        return service.change(service.get(task_id), draft.revision,
                              {"state": "cancelled", "cancelled_at": utcnow().isoformat()})

    @router.post("/{task_id}/retry")
    async def retry(task_id: UUID, draft: TaskRevision):
        tenant = scope()
        service.require_enabled()
        task = service.get(task_id)
        if any(record["kind"] in FINANCIAL_RECORDS for record in task_attachments(task["details"])):
            require_permission(tenant, "billing.read")
        if task["revision"] != draft.revision or outcome(task, service.call_log(task))[0] not in {"missed", "failed"}:
            raise HTTPException(409, "This call is no longer available to retry.")
        if not await service.start_attempt(task, retry=True):
            raise HTTPException(409, "This call has already changed.")
        current = service.get(task_id)
        return public_task(current, service.call_log(current))

    @router.post("/scenarios/{scenario_id}/stop")
    async def stop(scenario_id: UUID, user=Depends(get_user)):
        scope()
        job = one(service.db.table("jobs").select("id").eq("scenario_id", str(scenario_id)).eq("type", "scenario_schedule"))
        if not job:
            raise HTTPException(404, "Scheduled Scenario not found.")
        await stop_scenario(str(scenario_id), {"status": "disabled"}, user)
        return {"ok": True}

    return router
