"""Dispatch-bound outbound receptionist scope (no caller-code authentication).

Only modern /api/tools/outbound-* aliases opt in. Existing inbound,
Intercom and older outbound endpoints retain their current contracts.
The signed call context binds a customer; the provider-injected history
and strict booleans attest to real recipient/permission turns. We do not
try to infer the semantics of a caller's speech from static words.
"""
import hashlib
import hmac
import json
import re
from uuid import NAMESPACE_URL, uuid4, uuid5

from .request_service import load_request_by_token
from .security import verify_internal_context

ALIASES = {
    "outbound-lookup-customer": "lookup-customer",
    "outbound-identify-caller": "lookup-customer",
    "outbound-create-person": "create-person",
    "outbound-update-person": "update-person",
    "outbound-get-appointments": "get-appointments",
    "outbound-create-appointment": "create-appointment",
    "outbound-update-appointment": "update-appointment",
    "outbound-cancel-appointment": "cancel-appointment",
    "outbound-check-availability": "check-availability",
    "outbound-get-services": "get-services",
    "outbound-get-staff": "get-staff",
    "outbound-get-business-info": "get-business-info",
    "outbound-request-docs": "request-docs",
    "outbound-get-docs": "get-docs",
    "outbound-transfer-call": "transfer-call",
    "outbound-warm-escalation-transfer": "transfer-call",
    "outbound-report-dispatch-status": "report-dispatch-status",
}
PUBLIC = {"get-services", "get-staff", "get-business-info", "check-availability"}
PERSON_KEYS = ("person_id", "people_id", "record_id", "customer_id")
PHONE_KEYS = ("phone", "phone_number", "customer_phone", "to_phone", "person_phone",
              "caller_number", "from_number", "caller_phone", "system__caller_id",
              "system_caller_id", "From")
EMAIL_KEYS = ("email", "caller_email", "customer_email", "recipient_email", "to_email")
NAME_KEYS = ("name", "full_name", "customer_name")
CONTACT_WRITE_KEYS = frozenset(PHONE_KEYS + EMAIL_KEYS)
WRITABLE = {
    "first_name", "last_name", "street_address", "city", "state", "zip_code",
    "preferred_contact_method", "preferred_language", "best_time_to_contact",
    "consent_sms", "do_not_call", "do_not_text", "source", "lead_source_detail",
    "special_instructions", "notes", "status", "tags",
}
READ_FIELDS = WRITABLE | {"id", "phone", "email", "custom_fields"}
WRITE_TOOLS = {"create-person", "update-person", "create-appointment",
               "update-appointment", "cancel-appointment", "request-docs", "transfer-call"}
SAFE_APPOINTMENT_FIELDS = {
    "appointment_id", "date", "time", "duration", "staff_id", "service_id",
    "notes", "status", "confirmed", "receptionist_id",
}
APPOINTMENT_READ_FIELDS = {
    "appointment_id", "date", "status", "limit", "date_from", "date_to",
    "created_from", "created_to", "include_cancelled", "offset", "sort_by",
    "sort_order", "service_id", "staff_id", "receptionist_id", "source",
}
PUBLIC_FIELDS = {
    "get-services": set(), "get-business-info": set(),
    "get-staff": {"query", "search", "specialty", "service", "service_name",
                  "role", "date", "time", "duration", "is_active", "active_only"},
    "check-availability": {"date", "time", "duration", "service_id", "staff_id",
                           "exclude_appointment_id", "receptionist_id"},
}


def route(tool):
    return (ALIASES[tool], True) if tool in ALIASES else (tool, False)


def contact_digits(value):
    digits = "".join(c for c in str(value or "") if c.isascii() and c.isdigit())
    return "1" + digits if len(digits) == 10 else digits


def _email(value):
    return str(value or "").strip().casefold()


def _contact_fingerprint(person):
    return hashlib.sha256((contact_digits(person.get("phone")) + "|" +
                           _email(person.get("email"))).encode()).hexdigest()


def _same(a, b):
    return a is not None and b is not None and str(a) == str(b)


def _present(value):
    return value is not None and value != ""


def claims_for_dispatch(person, dialed, *, business, dispatch_id=None, appointment=None,
                        allow_registration=False):
    """Issue claims only from server-resolved dispatch context, before demo reroute.

    In demos the provider dials the safely configured demo destination; the
    synthetic subject still comes from the same tenant and generation. The
    signed context issuer supplies demo_generation independently.
    Unknown recipients cannot be granted arbitrary customer access.
    """
    dial = contact_digits(dialed)
    result = {"outbound_scope": True, "outbound_call": str(uuid4()), "outbound_phone": dial}
    if dispatch_id:
        result["outbound_dispatch_id"] = str(dispatch_id)
    person = person or {}
    valid_phone = 7 <= len(dial) <= 15
    if (valid_phone and person.get("id") is not None and
            _same(person.get("business_id"), business.get("id")) and
            _same(person.get("user_id"), business.get("user_id")) and
            contact_digits(person.get("phone")) == dial):
        result.update(outbound_person=str(person["id"]),
                      outbound_contact=_contact_fingerprint(person))
        if appointment and _same(appointment.get("person_id"), person["id"]) and appointment.get("id"):
            result["outbound_appointment"] = str(appointment["id"])
    # Registration needs a specifically supported trusted dispatch type;
    # a model/freeform mission cannot opt in. Current regular dispatchers
    # should leave this False until they support a real unbound mission.
    elif valid_phone and allow_registration is True and not person.get("id") and dispatch_id:
        result["outbound_allow_registration"] = True
    return result


def active(claims):
    return bool(claims and claims.get("outbound_scope") is True and
                claims.get("outbound_call") and claims.get("business_id") and claims.get("sub")
                and not claims.get("inbound_auth_scope") and not claims.get("inbound_payment_call"))


def _withheld(status="unavailable", message=None):
    return {"ok": False, "success": False, "status": status,
            "message": message or "That customer action is unavailable on this call. No change was made."}


def _recipient_required():
    return _withheld("recipient_confirmation_required",
                     "Confirm you are speaking with the intended customer; do not disclose private information before their response.")


def _consent_required():
    return _withheld("confirmation_required",
                     "Confirm the exact requested action and wait for a real affirmative customer response. No action was taken.")


def _history(payload):
    raw = payload.get("conversation_history", payload.get("provider_turn_history"))
    if hasattr(raw, "get_secret_value"):
        raw = raw.get_secret_value()
    try:
        if isinstance(raw, str):
            if len(raw) > 512000:
                return ()
            raw = json.loads(raw)
        if not isinstance(raw, dict) or raw.get("x-elevenlabs-history") is not True:
            return ()
        if not isinstance(raw.get("entries"), list):
            return ()
        spoken = []
        for entry in raw["entries"]:
            if not isinstance(entry, dict):
                continue
            role = entry.get("role")
            if role in {"agent", "user"} and isinstance(entry.get("message"), str) and entry["message"].strip():
                # Adjacent same-speaker fragments are one spoken turn.
                if not spoken or spoken[-1] != role:
                    spoken.append(role)
        return tuple(spoken)
    except (ValueError, TypeError):
        return ()


def recipient_confirmed(payload):
    """The tool declares semantic recipient confirmation; provider history
    must show a real caller response after agent speech. No OTP or phrase list.
    """
    spoken = _history(payload)
    return payload.get("recipient_confirmed") is True and any(
        spoken[i:i + 2] == ("agent", "user") for i in range(len(spoken) - 1)
    )


def confirmed_action(payload):
    """Require a distinct caller turn after an additional agent question.
    The model remains responsible for directed, exact, affirmative consent.
    This structural proof cannot independently distinguish all side speech.
    """
    if payload.get("confirmed") is not True or not recipient_confirmed(payload):
        return False
    spoken = _history(payload)
    return any(spoken[i:i + 4] == ("agent", "user", "agent", "user")
               for i in range(len(spoken) - 3))


def _business(api, claims):
    if not active(claims):
        return None
    business = api.load_business_by_id(claims["business_id"])
    if not business or not _same(business.get("id"), claims["business_id"]) or not _same(business.get("user_id"), claims["sub"]):
        return None
    if business.get("is_demo") and (not business.get("demo_generation") or
                                  not _same(business.get("demo_generation"), claims.get("demo_generation"))):
        return None
    if not business.get("is_demo") and claims.get("demo_generation") is not None:
        return None
    return business


def _one(api, table, business_id, **filters):
    query = api.supabase_admin.table(table).select("*").eq("business_id", business_id)
    for key, value in filters.items():
        query = query.eq(key, value)
    return (query.limit(1).execute().data or [None])[0]


def _log_bound(api, claims, payload=None):
    """Resolve one specific outgoing call, never an arbitrary same-tenant log.
    Prefer a signed scheduled/drop-in reservation. Unreserved calls must have
    the server-issued nonce in the stored dispatch data or raw-payload marker.
    """
    payload = payload or {}
    dispatch_id = claims.get("outbound_dispatch_id")
    conversation = payload.get("conversation_id") or payload.get("system__conversation_id")
    if dispatch_id:
        row = _one(api, "call_logs", claims["business_id"], id=dispatch_id)
    elif conversation:
        row = _one(api, "call_logs", claims["business_id"], conversation_id=conversation)
    else:
        return None
    if not row or not _same(row.get("user_id"), claims["sub"]):
        return None
    if str(row.get("direction") or "").lower() not in {"outgoing", "outbound"}:
        return None
    if claims.get("demo_generation") is not None and not _same(row.get("demo_generation"), claims.get("demo_generation")):
        return None
    if claims.get("outbound_person") and row.get("person_id") is not None and not _same(row["person_id"], claims["outbound_person"]):
        return None
    if conversation and row.get("conversation_id") and not _same(row["conversation_id"], conversation):
        return None
    for key in ("call_log_id", "dispatch_id"):
        if _present(payload.get(key)) and not _same(row.get("id"), payload[key]):
            return None
    if payload.get("twilio_call_sid") and row.get("provider_call_sid") and not _same(row["provider_call_sid"], payload["twilio_call_sid"]):
        return None
    if payload.get("provider_call_sid") and row.get("provider_call_sid") and not _same(row["provider_call_sid"], payload["provider_call_sid"]):
        return None
    if not dispatch_id:
        raw = row.get("raw_payload") or {}
        data = row.get("conversation_initiation_data") or {}
        token = (data.get("dynamic_variables") or {}).get("secret__nodemere_context") if isinstance(data, dict) else None
        marker_matches = isinstance(raw, dict) and _same(raw.get("outbound_call_scope"), claims.get("outbound_call"))
        if not marker_matches:
            try:
                stored = verify_internal_context(api.internal_tool_secret, token)
            except Exception:
                return None
            if not all(_same(stored.get(key), claims.get(key))
                       for key in ("outbound_call", "business_id", "sub")):
                return None
    return row


def _person(api, claims):
    person_id = claims.get("outbound_person")
    contact = claims.get("outbound_contact")
    if not person_id and claims.get("outbound_allow_registration") is True:
        log = _log_bound(api, claims)
        marker = ((log or {}).get("raw_payload") or {}).get("outbound_registration") or {}
        if _same(marker.get("call"), claims["outbound_call"]):
            person_id, contact = marker.get("person_id"), marker.get("contact")
    if not person_id or not contact:
        return None
    person = api.load_person_by_id_for_user(claims["sub"], person_id)
    if (not person or not _same(person.get("id"), person_id)
            or not _same(person.get("business_id"), claims["business_id"])
            or not _same(person.get("user_id"), claims["sub"])
            or contact_digits(person.get("phone")) != claims.get("outbound_phone")
            or not hmac.compare_digest(str(contact), _contact_fingerprint(person))):
        return None
    return person


def _selectors_match(payload, person, *, contact=False):
    for key in PERSON_KEYS:
        if _present(payload.get(key)) and not _same(payload[key], person["id"]):
            return False
    if contact:
        for key in PHONE_KEYS:
            if _present(payload.get(key)) and contact_digits(payload[key]) != contact_digits(person.get("phone")):
                return False
        for key in EMAIL_KEYS:
            if _present(payload.get(key)) and _email(payload[key]) != _email(person.get("email")):
                return False
        names = {str(person.get("first_name") or "").strip().casefold(),
                 " ".join(filter(None, [person.get("first_name"), person.get("last_name")])).strip().casefold()}
        for key in NAME_KEYS:
            if _present(payload.get(key)) and str(payload[key]).strip().casefold() not in names:
                return False
    return True


def _pick(payload, keys):
    return {k: v for k, v in payload.items() if k in keys}


def _json_object(value):
    if value in (None, ""):
        return {}
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict):
        raise ValueError("Object required")
    return value


def _schema(api, business):
    return api.load_people_schema_types(business["id"], strict=True)


def _contact_values(payload):
    """Accept only the canonical exact corrected phone/email input. This
    intentionally invalidates the original signed contact fingerprint after
    the write: links or further protected requests cannot use a new recipient.
    """
    values = {}
    for key in CONTACT_WRITE_KEYS - {"phone", "email"}:
        if _present(payload.get(key)):
            raise ValueError("Use only the exact phone/email input")
    if _present(payload.get("phone")):
        raw = str(payload["phone"]).strip()
        digits = contact_digits(raw)
        if re.fullmatch(r"[+0-9 .()\-]+", raw) is None or not 7 <= len(digits) <= 15:
            raise ValueError("Invalid phone")
        values["phone"] = "+" + digits
    if _present(payload.get("email")):
        from email_validator import validate_email
        try:
            values["email"] = validate_email(str(payload["email"]).strip(), check_deliverability=False).normalized
        except Exception as exc:
            raise ValueError("Invalid email") from exc
    return values


def _updated_values(api, payload, business):
    custom = _json_object(payload.get("custom_fields_json"))
    custom.update(_json_object(payload.get("custom_fields")))
    for k, v in payload.items():
        if str(k).startswith("custom_") and k not in {"custom_fields_json", "custom_fields"}:
            custom[k] = v
    # JSON fields must be custom data, not another way to set selectors,
    # names, phone/email, control flags or authorization parameters.
    if custom and (not all(str(k).startswith("custom_") for k in custom)
                   or not set(custom).issubset(_schema(api, business))):
        raise ValueError("Unconfigured custom field")
    values = {**_pick(payload, WRITABLE), **custom}
    for key in ("first_name", "last_name"):
        if key in values and (not isinstance(values[key], str) or not values[key].strip()):
            raise ValueError("Explicit nonempty name field required")
    # Do not silently opt someone back in to calls or texts.
    if any(key in values and values[key] is not True for key in ("do_not_call", "do_not_text")):
        raise ValueError("Only explicit opt-out is supported")
    if "consent_sms" in values and values["consent_sms"] is not False:
        raise ValueError("SMS opt-in requires the documented consent process")
    return values


def _lookup_view(api, person, business):
    view = _pick(person, READ_FIELDS)
    types = _schema(api, business)
    if isinstance(view.get("custom_fields"), dict):
        view["custom_fields"] = {k: v for k, v in view["custom_fields"].items() if k in types}
    definitions = [{"key": k, "type": types[k]} for k in types if str(k).startswith("custom_")]
    # Definitions (not another customer's values) clarify even currently empty fields.
    try:
        rows = api.load_people_schema_rows(str(business["id"]))
        by_key = {row.get("field_key"): row for row in rows if isinstance(row, dict) and row.get("is_active") is not False}
        for item in definitions:
            row = by_key.get(item["key"], {})
            item["label"] = row.get("label") or item["key"]
            config = row.get("config") if isinstance(row.get("config"), dict) else {}
            if isinstance(config.get("options"), list):
                item["options"] = config["options"]
    except Exception:
        pass
    view["name"] = " ".join(filter(None, [person.get("first_name"), person.get("last_name")]))
    return {"ok": True, "found": True, "person": view, "customer": view,
            "matches": [view], "count": 1, "custom_field_definitions": definitions}


def _appointment_owned(api, business, person, aid):
    if not aid or not person:
        return False
    row = _one(api, "appointments", business["id"], id=aid, person_id=person["id"])
    return bool(row and _same(row.get("id"), aid) and _same(row.get("person_id"), person["id"]))


def _registration_ready(api, claims, business):
    if claims.get("outbound_allow_registration") is not True or not claims.get("outbound_dispatch_id"):
        return False
    log = _log_bound(api, claims)
    if not log or ((log.get("raw_payload") or {}).get("outbound_registration")):
        return False
    # Database lookup is scoped and must check all normalized candidates, not
    # a limited fuzzy search by model-provided name. A lookup error fails closed.
    values = api.build_phone_match_values(claims["outbound_phone"])
    if not values:
        return False
    matches = (api.supabase_admin.table("people").select("id").eq("business_id", business["id"])
               .in_("phone", values).limit(1).execute().data or [])
    return not matches


def _registration_payload(api, claims, payload, business):
    intake = {**_json_object(payload.get("intake_values")), **_json_object(payload.get("intake_values_json"))}
    # Preserve the caller's exact values but never accept a different phone
    # or arbitrary record ownership embedded in the intake object.
    merged = {**intake, **payload}
    if any(_present(merged.get(k)) for k in PERSON_KEYS + NAME_KEYS):
        raise ValueError("Use exact first/last fields for a new customer")
    for key in PHONE_KEYS:
        if _present(merged.get(key)) and contact_digits(merged[key]) != claims["outbound_phone"]:
            raise ValueError("Phone mismatch")
    values = _updated_values(api, merged, business)
    values["phone"] = "+" + claims["outbound_phone"]
    if _present(merged.get("email")):
        values["email"] = str(merged["email"]).strip()
    missing = [f.get("key") for f in api.build_people_intake_fields(business)
               if f.get("required") is True and f.get("key")
               and not api.is_present_intake_value(values.get(f["key"]))]
    if missing:
        return _withheld("missing_intake_fields", "Collect the missing required intake fields before saving."), missing
    return None, values


def observed_person_write(rows, expected, *, person_id=None, business_id=None):
    """A mutation is successful only if its returned persisted row agrees
    with every exact expected value. The handler supplies the normalized
    payload, including merged custom_fields (not the raw model arguments).
    Auto-generated timestamps are not compared to provider representations.
    """
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        return False
    saved = rows[0]
    if not saved.get("id"):
        return False
    if person_id is not None and not _same(saved.get("id"), person_id):
        return False
    if business_id is not None and not _same(saved.get("business_id"), business_id):
        return False
    for key, expected_value in (expected or {}).items():
        if key in {"updated_at", "created_at"}:
            continue
        if key not in saved:
            return False
        actual = saved[key]
        if key in {"id", "business_id", "user_id"}:
            if not _same(actual, expected_value):
                return False
        elif key == "phone":
            if contact_digits(actual) != contact_digits(expected_value):
                return False
        elif key == "email":
            if _email(actual) != _email(expected_value):
                return False
        elif actual != expected_value:
            return False
    return True


def bind_new_registration(api, claims, business, created):
    """Bind only an actually persisted new record to its authorized dispatch.
    The unsupported/no-reservation case is intentionally unavailable."""
    if claims.get("outbound_allow_registration") is not True or claims.get("outbound_person"):
        return False
    actual = api.load_person_by_id_for_user(claims["sub"], (created or {}).get("id"))
    if (not actual or not _same(actual.get("business_id"), business.get("id"))
            or contact_digits(actual.get("phone")) != claims.get("outbound_phone")):
        return False
    log = _log_bound(api, claims)
    if not log:
        return False
    raw = dict(log.get("raw_payload") or {})
    existing = raw.get("outbound_registration")
    if existing and not _same(existing.get("person_id"), actual["id"]):
        return False
    raw["outbound_registration"] = {"call": claims["outbound_call"],
                                    "person_id": str(actual["id"]),
                                    "contact": _contact_fingerprint(actual)}
    saved = (api.supabase_admin.table("call_logs").update({"raw_payload": raw,
              "person_id": actual["id"]}).eq("business_id", business["id"])
             .eq("id", log["id"]).execute().data or [])
    return any(_same(row.get("id"), log["id"]) for row in saved)


def _request_owned(api, business, person, payload):
    rid = payload.get("request_id") or payload.get("document_request_id") or payload.get("session_id")
    token = payload.get("token") or payload.get("document_token") or payload.get("request_token")
    if token:
        row = load_request_by_token(api.supabase_admin, str(token), "document_upload")
    elif rid:
        row = _one(api, "requests", business["id"], id=rid, request_type="document_upload")
    else:
        # A blank ID is safe to resolve only if exactly one document request
        # belongs to this already-confirmed, signed outbound contact. Never
        # choose the most recent among ambiguous requests or replace a bad ID.
        rows = (api.supabase_admin.table("requests").select("*")
                .eq("business_id", business["id"]).eq("person_id", person["id"])
                .eq("request_type", "document_upload").limit(2).execute().data or [])
        if len(rows) != 1:
            return None
        row = rows[0]
    if (not row or not _same(row.get("business_id"), business["id"])
            or not _same(row.get("person_id"), person["id"])
            or row.get("request_type") != "document_upload"
            or (rid and not _same(row.get("id"), rid))):
        return None
    return row


def document_request_id(claims):
    return str(uuid5(NAMESPACE_URL, "nodemere/outbound-document:v1:" +
                     str(claims["business_id"]) + ":" + str(claims["outbound_call"])))


def document_context(api, claims, payload, *, for_create=False):
    """Never call the inbound verification-only context for this route."""
    business = _business(api, claims)
    person = _person(api, claims)
    if not business or not person:
        raise ValueError("Outbound document recipient unavailable")
    context = {"business_id": business["id"], "person_id": person["id"],
               "phone": person.get("phone"), "user_id": claims["sub"],
               "metadata": {"source": "outbound_agent", "direction": "outbound",
                            "outbound_call": claims["outbound_call"],
                            "conversation_id": payload.get("conversation_id")}}
    if for_create:
        context["request_id"] = document_request_id(claims)
    return context


def document_request_persisted(api, claims, request_result):
    """Reject the legacy create_request fallback if no DB record was saved."""
    person = _person(api, claims)
    if not person or not _same((request_result or {}).get("request_id"), document_request_id(claims)):
        return False
    row = _one(api, "requests", claims["business_id"], id=document_request_id(claims),
               request_type="document_upload", person_id=person["id"])
    return bool(row and _same((row.get("metadata") or {}).get("outbound_call"), claims["outbound_call"]))


def gate(api, claims, tool, payload):
    """Return (immediate result, sanitized handler payload).

    Call only for explicit modern endpoint aliases, never shared legacy paths.
    The API has already validated/loaded the signed internal context.
    """
    try:
        if not isinstance(payload, dict):
            return _withheld(), {}
        business = _business(api, claims)
        if not business:
            return _withheld(), {}
        if tool in PUBLIC:
            safe = _pick(payload, PUBLIC_FIELDS[tool])
            if safe.get("exclude_appointment_id"):
                person = _person(api, claims)
                if not recipient_confirmed(payload) or not person:
                    return _withheld(), {}
                owned = _one(api, "appointments", business["id"], id=safe["exclude_appointment_id"], person_id=person["id"])
                if not owned or not _same(owned.get("id"), safe["exclude_appointment_id"]) or not _same(owned.get("person_id"), person["id"]):
                    return _withheld(), {}
                # If moving or confirming the same appointment, the server can
                # retain its existing service/staff instead of asking the model
                # to copy UUIDs. Explicitly supplied different IDs stay strict.
                for key in ("service_id", "staff_id"):
                    if not _present(safe.get(key)) and _present(owned.get(key)):
                        safe[key] = owned[key]
            return None, safe
        # No recipient conversation required for a truthful voicemail,
        # busy/no-answer or wrong-recipient dispatch report.
        if tool == "report-dispatch-status":
            log = _log_bound(api, claims, payload)
            if not log:
                return _withheld("dispatch_unavailable", "The active dispatch could not be matched."), {}
            safe = _pick(payload, {"dispatch_status", "message", "answer_type", "origin"})
            if safe.get("dispatch_status") not in {"human_answered", "voicemail", "no_answer", "busy", "failed", "declined"}:
                return _withheld("invalid_dispatch_status", "Report only the actual call answer/outcome."), {}
            safe["call_log_id"] = log["id"]
            if log.get("conversation_id"):
                safe["conversation_id"] = log["conversation_id"]
            return None, safe
        if not recipient_confirmed(payload):
            return _recipient_required(), {}
        person = _person(api, claims)
        if tool == "create-person":
            if person:
                return _withheld("existing_customer", "Use the dispatched customer's existing record instead of creating a duplicate."), {}
            if not confirmed_action(payload):
                return _consent_required(), {}
            if not _registration_ready(api, claims, business):
                return _withheld(), {}
            blocked, values = _registration_payload(api, claims, payload, business)
            if blocked:
                blocked["missing_intake_fields"] = values
                return blocked, {}
            return None, values
        if tool == "lookup-customer" and not person and _registration_ready(api, claims, business):
            if any(_present(payload.get(k)) for k in PERSON_KEYS + EMAIL_KEYS + NAME_KEYS):
                return _withheld(), {}
            if any(_present(payload.get(k)) and contact_digits(payload[k]) != claims["outbound_phone"] for k in PHONE_KEYS):
                return _withheld(), {}
            return {"ok": True, "found": False, "customer": None, "person": None,
                    "matches": [], "count": 0}, {}
        if not person or not _selectors_match(payload, person, contact=tool in {"lookup-customer", "get-appointments", "request-docs", "get-docs"}):
            return _withheld(), {}
        if tool == "lookup-customer":
            return _lookup_view(api, person, business), {}
        if tool in WRITE_TOOLS and not confirmed_action(payload):
            # A clear unsolicited "please put me through" may be a direct
            # transfer request. The tool must explicitly declare direct
            # request and consent; a normal greeting reply is not consent.
            opt_out_fields = {k for k in payload if k in WRITABLE or k in CONTACT_WRITE_KEYS
                              or str(k).startswith("custom_")}
            opt_out_only = (tool == "update-person" and bool(opt_out_fields)
                            and opt_out_fields.issubset({"do_not_call", "do_not_text"})
                            and all(payload[k] is True for k in opt_out_fields))
            if not ((tool == "transfer-call" or opt_out_only)
                    and payload.get("direct_request") is True
                    and payload.get("confirmed") is True and recipient_confirmed(payload)):
                return _consent_required(), {}
        if tool == "update-person":
            if any(_present(payload.get(k)) for k in NAME_KEYS):
                return _withheld("explicit_name_fields_required", "Use first_name and/or last_name for exact name corrections."), {}
            values = {**_updated_values(api, payload, business), **_contact_values(payload)}
            if not values:
                return _withheld("no_changes", "No requested fields were supplied. Do not use update to look up a customer."), {}
            return None, {**values, "person_id": person["id"]}
        if tool == "get-appointments":
            if payload.get("appointment_id") and not _appointment_owned(api, business, person, payload["appointment_id"]):
                return _withheld(), {}
            return None, {**_pick(payload, APPOINTMENT_READ_FIELDS), "person_id": person["id"]}
        if tool == "create-appointment":
            return None, {**_pick(payload, SAFE_APPOINTMENT_FIELDS - {"appointment_id"}), "person_id": person["id"]}
        if tool in {"update-appointment", "cancel-appointment"}:
            aid = payload.get("appointment_id")
            if not _appointment_owned(api, business, person, aid):
                return _withheld(), {}
            return None, _pick(payload, SAFE_APPOINTMENT_FIELDS - {"receptionist_id"})
        if tool == "request-docs":
            if not person.get("email") and not business.get("is_demo"):
                return _withheld("customer_email_missing", "No delivery email is available. No link was sent."), {}
            if _one(api, "requests", business["id"], id=document_request_id(claims)):
                return _withheld("already_requested", "A document request was already attempted on this call. Do not resend without staff review."), {}
            return None, {"person_id": person["id"], "direction": "outbound",
                          "conversation_id": payload.get("conversation_id")}
        if tool == "get-docs":
            row = _request_owned(api, business, person, payload)
            if not row:
                return _withheld(), {}
            return None, {"person_id": person["id"], "request_id": row["id"], "direction": "outbound",
                          "conversation_id": payload.get("conversation_id")}
        if tool == "transfer-call":
            log = _log_bound(api, claims, payload)
            if not log or not log.get("provider_call_sid"):
                return _withheld("dispatch_unavailable", "The active call could not be matched for transfer. No transfer was initiated."), {}
            if (log.get("raw_payload") or {}).get("escalation_transfer"):
                return _withheld("already_requested", "A transfer was already attempted on this call. No additional transfer was initiated."), {}
            return None, {**_pick(payload, {"message", "reason"}),
                          "twilio_call_sid": log["provider_call_sid"],
                          "customer_name": " ".join(filter(None, [person.get("first_name"), person.get("last_name")]))}
        return _withheld(), {}
    except (ValueError, KeyError, TypeError):
        return _withheld("invalid_request", "The requested fields or scope were invalid. No change was made."), {}
    except Exception:
        # DB/provider context unavailable. No customer data or raw transcript
        # is disclosed in errors.
        return _withheld(), {}
