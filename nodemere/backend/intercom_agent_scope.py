"""Intercom-only owner-assistant tool boundary and structured dispatch approval.

The existing voice agents keep their existing call authentication. This module
is only entered by signed Intercom sessions using the new versioned tool aliases.
No customer-facing authentication, and no arbitrary direct write tools.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from uuid import NAMESPACE_URL, uuid5
from collections import Counter
from datetime import date, datetime, time as wall_time, timedelta, timezone

from fastapi import HTTPException

ALIASES = {
    "intercom-lookup-customer": "lookup-customer",
    "intercom-get-appointments": "get-appointments",
    "intercom-check-availability": "check-availability",
    "intercom-get-docs": "intercom-document-status",
    "intercom-dispatch-call": "dispatch-call",
    "intercom-get-call-logs": "get-call-logs",
    "intercom-get-call-details": "get-call-details",
    "intercom-get-reports": "get-reports",
    "intercom-get-staff": "get-staff",
    "intercom-get-business-info": "get-business-info",
    "intercom-get-services": "get-services",
}

SENSITIVE = {"intercom-document-status", "get-call-logs", "get-call-details", "get-reports"}
DRAFT_FIELDS = (
    "person_id", "appointment_id", "customer_name", "mission", "to_phone",
    "scheduled_at", "scheduled_in_minutes", "task_title", "repeat",
)


def first(query):
    return (query.limit(1).execute().data or [None])[0]


def authorize(api, claims, tool, payload, tenant):
    """Honor the actual signed-in actor's business and workforce role."""
    if claims.get("channel") != "intercom" or not claims.get("intercom_id") or not claims.get("intercom_user_id") or not tenant:
        raise HTTPException(403, "An active signed-in Intercom session is required.")
    actor_id = str(claims["intercom_user_id"])
    actor = api.resolve_session_tenant(api.intercom_store(), actor_id, aal=claims.get("intercom_aal", "aal1"))
    if not actor or str(actor.business_id) != str(tenant.business_id) or str(actor.owner_id) != str(tenant.owner_id):
        raise HTTPException(403, "Intercom is unavailable for this workspace.")
    permission = "operations.manage" if tool == "dispatch-call" else "sensitive.read" if tool in SENSITIVE else "operations.read"
    api.require_permission(actor, permission)
    if tool == "get-reports":
        section = str(payload.get("section") or payload.get("report_section") or "").strip().lower().replace("-", "_")
        # A full report can include financial data. Managers can request specific
        # non-financial report sections under the existing workforce permissions.
        if section in {"", "all", "full", "payment", "payments", "revenue"}:
            api.require_permission(actor, "billing.read")
    session = first(api.intercom_store().table("intercom").select("id,status")
                    .eq("id", str(claims["intercom_id"])).eq("business_id", tenant.business_id)
                    .eq("user_id", actor_id))
    if not session or session.get("status") not in {"connecting", "active"}:
        raise HTTPException(403, "This Intercom session is no longer active.")
    return actor


def find_people(api, business_id, *, name="", email="", phone=""):
    """Use one complete business-scoped identity search for both shared reads.

    All supplied identity attributes must agree; a unique exact name wins over
    a substring, but duplicate names/contacts are never silently resolved.
    """
    from .scoped_pagination import complete_rows
    name = " ".join(str(name or "").casefold().split())
    email = str(email or "").strip().casefold()
    phone_values = set(api.build_phone_match_values(phone)) if phone else set()
    if not (name or email or phone_values):
        return [], 0, None
    def query():
        return (api.supabase.table("people")
                .select("id,first_name,last_name,phone,email", count="exact")
                .eq("business_id", business_id))
    rows = complete_rows(query, page_size=200)
    matches = []
    for row in rows:
        full_name = " ".join(" ".join(filter(None, (row.get("first_name"), row.get("last_name")))).casefold().split())
        if name and name not in full_name:
            continue
        if email and email != str(row.get("email") or "").strip().casefold():
            continue
        if phone_values and not phone_values.intersection(api.build_phone_match_values(row.get("phone"))):
            continue
        matches.append((full_name == name, row))
    matches.sort(key=lambda item: (not item[0], str(item[1].get("id"))))
    exact = [row for is_exact, row in matches if is_exact]
    chosen = exact[0] if len(exact) == 1 else matches[0][1] if len(matches) == 1 else None
    return [row for _, row in matches[:10]], len(matches), chosen


def call_date_bounds(date_from, date_to, local_zone):
    """Dates mean whole business-local days; timestamps retain their instant."""
    def bound(value, upper):
        if not value:
            return None, False
        value = str(value).strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            day = date.fromisoformat(value) + (timedelta(days=1) if upper else timedelta())
            instant = datetime.combine(day, wall_time.min, tzinfo=local_zone)
            return instant.astimezone(timezone.utc), upper
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=local_zone)
        return instant.astimezone(timezone.utc), False
    start, _ = bound(date_from, False)
    end, exclusive = bound(date_to, True)
    if start and end and (start > end or (exclusive and start == end)):
        raise ValueError("Invalid call date range")
    return start, end, exclusive


def dispatch_preflight(api, business, payload):
    """Read-only target validation before asking the owner for approval."""
    def failure(code, message):
        return {"ok": False, "success": False, "call_dispatched": False,
                "confirmation_required": False, "error_code": code, "message": message}
    business_id = business["id"]
    if not str(payload.get("mission") or "").strip():
        return failure("mission_required", "Clarify what the owner wants the call to accomplish.")
    person = None
    if payload.get("person_id"):
        if not re.fullmatch(r"[1-9][0-9]*", str(payload["person_id"])):
            return failure("invalid_customer_id", "Find the exact customer first.")
        person = first(api.supabase.table("people").select("*").eq("business_id", business_id).eq("id", payload["person_id"]))
        if not person:
            return failure("customer_not_found", "Find the exact customer first.")
    if payload.get("appointment_id"):
        from .outbound_booking import exact_uuid
        if not exact_uuid(payload["appointment_id"]):
            return failure("invalid_appointment_id", "Find the exact appointment first.")
        appointment = first(api.supabase.table("appointments").select("id,person_id").eq("business_id", business_id).eq("id", payload["appointment_id"]))
        if not appointment or not person or str(appointment.get("person_id")) != str(person.get("id")):
            return failure("appointment_customer_mismatch", "Find the exact appointment belonging to this customer.")
    supplied = api.normalize_phone_number(payload.get("to_phone"))
    if payload.get("to_phone") and not supplied:
        return failure("invalid_customer_phone", "The requested number is not valid.")
    if person:
        if not api.has_documented_call_consent(person):
            return failure("customer_call_consent_disabled", "Outbound AI calling is disabled for this customer.")
        saved = api.normalize_phone_number(person.get("phone") or person.get("phone_number"))
        if not saved or (supplied and supplied != saved):
            return failure("customer_phone_mismatch", "Use the current saved customer's callable number.")
    else:
        if not supplied:
            return failure("customer_phone_missing", "A prospect needs a valid phone number.")
        try:
            _, total, _ = find_people(api, business_id, phone=supplied)
        except Exception:
            return failure("lookup_unavailable", "Could not establish whether this number belongs to an existing customer.")
        if total:
            return failure("customer_record_required", "That number belongs to a saved customer. Identify the correct record first.")
    if payload.get("scheduled_at") is not None or payload.get("scheduled_in_minutes") is not None:
        if not person:
            return failure("customer_required", "Choose an existing customer before scheduling a call.")
        try:
            from .scheduled_calls import resolve_intercom_schedule, business_zone, at_local_time, ScheduleCall
            zone = business_zone(business)
            scheduled = resolve_intercom_schedule(payload, zone)
            raw = payload.get("scheduled_at")
            if scheduled is None or (raw is not None and "T" not in str(raw) and " " not in str(raw)):
                raise ValueError
            due = scheduled.astimezone(timezone.utc) if scheduled.tzinfo else at_local_time(scheduled, zone)
            if not due or due <= datetime.now(timezone.utc):
                raise ValueError
            ScheduleCall(person_id=person["id"], title=payload.get("task_title") or "Call customer", description=payload["mission"], date=scheduled.date(), time=scheduled.time(), repeat=payload.get("repeat") or "once")
        except (HTTPException, TypeError, ValueError):
            return failure("invalid_schedule", "Choose a valid future date and time or delay.")
    return None


def canonical_dispatch(payload):
    # Ignore tool-control inputs and empty optional values. Do not normalize
    # away any actual mission, target, date, repeat rule, or other changed fact.
    return {k: payload[k] for k in DRAFT_FIELDS if k in payload and payload[k] not in (None, "")}


def fingerprint(payload):
    return hashlib.sha256(json.dumps(canonical_dispatch(payload), sort_keys=True,
                                     separators=(",", ":"), default=str).encode()).hexdigest()


def _seal(secret, claims, digest, issued):
    raw = f"intercom-dispatch-v1:{claims['business_id']}:{claims['intercom_id']}:{claims['intercom_user_id']}:{digest}:{issued}"
    return hmac.new(secret.encode(), raw.encode(), "sha256").hexdigest()


def _read_offer(secret, claims, digest, value):
    if not isinstance(value, str):
        return False
    try:
        issued, signature = value.split(".", 1)
        age = time.time() - int(issued)
        return 0 <= age <= 120 and hmac.compare_digest(signature, _seal(secret, claims, digest, issued))
    except (TypeError, ValueError, KeyError):
        return False


def _reply_obviously_changes_or_withholds_scope(message, payload):
    """Safety backstop for obvious new instructions or withdrawals.

    Natural affirmative wording remains the model's job; no fixed yes-list.
    In particular, do not execute an old offer after an affirmative plus a
    distinct material instruction that the frozen scope cannot contain.
    """
    text = str(message or "").casefold().replace("’", "'")
    if re.search(r"\b(?:hold off|never mind|nevermind|not yet|no thanks|do not call|don't call|don't schedule|do not schedule|cancel that call)\b", text):
        return True
    if re.search(r"\b(?:actually[, ]+(?:make it|wait)|instead of|make it .{1,50} instead|rather (?:call|schedule|do it))\b", text):
        return True
    # A new directive joined to a casual approval is more than an approval
    # when it adds facts that weren't part of the offer. Ignore social
    # follow-up requests to tell ME the outcome, not instructions to the guest.
    addition = re.search(r"\b(?:and\s+(?:also\s+)?|also\s+|one more thing[:, ]+)(?:please\s+)?(?:if [^.!?]{0,100},\s*)?(?:tell|ask|remind|mention|include|add|make sure|have|offer)\s+(.+)", text)
    if not addition:
        return False
    clause = addition.group(1)
    if re.match(r"(?:me|us)\b", clause):
        return False
    stop = {"a","an","the","to","her","him","them","they","she","he","it","is","are","be","for","of","in","on","at","that","this","if","whether","would","could","can","please","still","just","and","also","about","ask","tell","remind","mention","have","make","sure","want","wants","do","does","go","ahead","call","now","too","as","well","yes","yeah","no","pressure","okay","ok","what","i","you","we","me","us","said","same","discussed","mentioned","exactly"}
    nums = {"one":"1","two":"2","three":"3","four":"4","five":"5","six":"6","seven":"7","eight":"8","nine":"9","ten":"10","fifteen":"15","twenty":"20","thirty":"30"}
    def words(value):
        return {nums.get(w,w) for w in re.findall(r"[a-z0-9]+",str(value or "").casefold()) if w not in stop}
    new = words(clause) - words(" ".join(str(x) for x in canonical_dispatch(payload).values()))
    # One paraphrasing word is common in natural assent; two new substantive
    # words, or a new amount/timing, warrant a fresh prepared scope.
    return len(new) >= 2 or any(w.isdigit() for w in new)


def _separate_reply(secret, claims, payload):
    """Require a real prepare result and subsequent distinct directed user turn.
    The webhook binds history to the provider; the model decides meaning, not
    a phrase whitelist. No actual transcript is persisted by this function.
    """
    raw = payload.get("provider_turn_history")
    try:
        if isinstance(raw, str):
            if len(raw) > 512000:
                return False
            raw = json.loads(raw)
        if not isinstance(raw, dict) or raw.get("x-elevenlabs-history") is not True or not isinstance(raw.get("entries"), list):
            return False
        digest = fingerprint(payload)
        offered = asked = replied = seen_user = False
        last_spoken = None
        last_reply = ""
        matching_offer_was_superseded = False
        for entry in raw["entries"]:
            if not isinstance(entry, dict):
                continue
            role = entry.get("role")
            if role in {"agent", "user"} and isinstance(entry.get("message"), str) and entry["message"].strip():
                if role == "agent" and offered:
                    asked, replied = True, False
                elif role == "user":
                    seen_user = True
                    if offered and asked and last_spoken == "agent":
                        replied = True
                        last_reply = entry["message"]
                        if _reply_obviously_changes_or_withholds_scope(last_reply, payload):
                            # A later prepare of the *same stale scope* cannot
                            # launder an omitted instruction into valid consent.
                            matching_offer_was_superseded = True
                last_spoken = role
            for result in entry.get("tool_results") or []:
                if not isinstance(result, dict) or result.get("tool_name") != "dispatch_call":
                    continue
                value = result.get("result_value")
                try:
                    value = json.loads(value) if isinstance(value, str) else value
                except (ValueError, TypeError):
                    continue
                if not isinstance(value, dict) or value.get("consent_stage") != "awaiting_user_reply":
                    continue
                # A newer offer, including one for a different target, replaces
                # the earlier proposed action. A matching result is server-signed.
                offered = seen_user and _read_offer(secret, claims, digest, value.get("offer_id"))
                asked = offered and last_spoken == "agent"
                replied = False
        return offered and asked and replied and last_spoken == "user" and not matching_offer_was_superseded and not _reply_obviously_changes_or_withholds_scope(last_reply, payload)
    except (ValueError, TypeError, KeyError):
        return False


def dispatch_gate(secret, claims, payload):
    phase = payload.get("phase")
    digest = fingerprint(payload)
    if phase == "prepare" and payload.get("confirmed") is False:
        issued = str(int(time.time()))
        return {"ok": False, "success": False, "call_dispatched": False,
                "confirmation_required": True, "consent_stage": "awaiting_user_reply",
                "offer_id": f"{issued}.{_seal(secret, claims, digest, issued)}",
                "message": "Nothing has been dispatched or scheduled. Confirm the exact proposed call with the user and wait for their separate clear reply. Then submit phase=execute and confirmed=true with the same details."}
    if phase != "execute" or payload.get("confirmed") is not True or not _separate_reply(secret, claims, payload):
        return {"ok": False, "success": False, "call_dispatched": False,
                "confirmation_required": True,
                "message": "No call was placed. If the owner added or changed a material instruction, include it in a fresh preparation. Ask one natural approval of the exact updated call, then wait for the separate reply. If they withdrew, stop."}
    return None


def dispatch_id(claims, payload, kind):
    """One exact approved operation per Intercom session; explicit new scope
    gets a new ID, retries remain the same operation."""
    return str(uuid5(NAMESPACE_URL, f"nodemere/intercom/{kind}/{claims['business_id']}/{claims['intercom_id']}/{fingerprint(payload)}"))


def document_request(api, business, payload):
    """Business-scoped existing requests, not Inbound/Outbound auth flows."""
    business_id = business["id"]
    person_id = payload.get("person_id")
    request_id = payload.get("request_id")
    if not person_id and not request_id:
        return {"success": False, "status": "customer_required", "message": "Look up the customer first or use their exact existing request ID."}
    if person_id and not first(api.supabase.table("people").select("id").eq("business_id", business_id).eq("id", person_id)):
        return {"success": False, "status": "unavailable", "message": "Customer could not be matched."}
    query = api.supabase_admin.table("requests").select("id,business_id,person_id,request_type,status,created_at").eq("business_id", business_id).eq("request_type", "document_upload")
    if person_id:
        query = query.eq("person_id", person_id)
    if request_id:
        query = query.eq("id", request_id)
    rows = query.order("created_at", desc=True).limit(11).execute().data or []
    if len(rows) != 1:
        return {"success": False, "status": "ambiguous" if len(rows) > 1 else "unavailable",
                "matches": [{"request_id": row["id"], "created_at": row.get("created_at"), "status": row.get("status")} for row in rows[:10]],
                "has_more": len(rows) > 10,
                "message": "Multiple requests match; ask which request using its date, then pass the selected exact ID." if len(rows) > 1 else "No matching document request was found."}
    row = rows[0]
    if str(row.get("business_id")) != str(business_id) or row.get("request_type") != "document_upload" or (person_id and str(row.get("person_id")) != str(person_id)):
        return {"success": False, "status": "unavailable"}
    result = api.get_document_request_status(api.supabase_admin, request_id=row["id"], business_id=business_id)
    if isinstance(result, dict):
        request_status = result.get("status")
        if request_status:
            result = {**result, "document_request_status": request_status,
                      "request_created_at": row.get("created_at"),
                      "request_expires_at": result.get("expires_at"),
                      "request_completed_at": result.get("completed_at"),
                      "message": "Existing document request status: " + str(request_status) + "."
                         + (" No upload is confirmed yet." if request_status == "pending" else "")}
    return result

def exact_calendar_counts(appointments, total_count, offset, date_from, date_to):
    """Compute dates and Monday-based week counts only from a complete exact page."""
    if offset or total_count != len(appointments) or not date_from or not date_to:
        return {}
    try:
        first, last = date.fromisoformat(date_from), date.fromisoformat(date_to)
        if not 0 <= (last - first).days <= 62:
            return {}
        dates = Counter(date.fromisoformat(str(row["date"])[:10]) for row in appointments)
        if any(not first <= d <= last for d in dates):
            return {}
    except (ValueError, TypeError, KeyError):
        return {}
    weeks = []
    day = first
    while day <= last:
        end = min(last, day + timedelta(days=6-day.weekday()))
        weeks.append({"date_from": day.isoformat(), "date_to": end.isoformat(), "count": sum(dates[day+timedelta(days=i)] for i in range((end-day).days+1))})
        day = end + timedelta(days=1)
    return {"calendar_counts_complete": True, "calendar_week_start": "Monday",
            "calendar_week_counts": weeks,
            "calendar_date_counts": {d.isoformat(): dates[d] for d in sorted(dates)}}
