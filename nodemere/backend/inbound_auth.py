"""Call-bound email and SMS verification for inbound tools.

The model never chooses the recipient, supplies authentication evidence, or
gets the link/token. The database, verified ingress, and current contact
record are the authority. This is intentionally independent of dashboard
and outbound authentication.
"""
import hashlib
import json
import logging
import os
import re
import uuid
from datetime import timedelta
from urllib.parse import urlsplit

from .inbound_payments import _verify_compatible_call, inbound_payment_claims, compatible_inbound_claims
from .outbound_payments import contact_digits
from .request_service import create_request, is_expired, now_utc, parse_datetime, load_request_by_token

PUBLIC = {"get-services", "get-staff", "get-business-info", "inbound-get-business-info",
          "check-availability", "check-staff-availability", "warm-escalation-transfer", "transfer-call"}
LOOKUP = {"identify-caller", "lookup-customer"}
PERSON_UPDATE = {"update-person", "update-record", "update-customer"}
APPOINTMENT_READ = {"get-appointments", "search-appointments"}
APPOINTMENT_WRITE = {"update-appointment", "cancel-appointment"}
DOC_REQUEST = {"request-docs", "document-request", "document-upload-request"}
DOC_STATUS = {"get-docs", "document-verify", "document-upload-verify"}
AUTH_STATUS = {"check-verification-status", "check-authentication", "verify-authentication", "auth-verify",
               "check-caller-verification"}
PERSON_CREATE = {"create-person", "create-record"}
PROTECTED = PERSON_UPDATE | APPOINTMENT_READ | APPOINTMENT_WRITE | DOC_REQUEST | DOC_STATUS | {"inbound-send-payment-link"}
PERSON_KEYS = ("person_id", "people_id", "record_id", "customer_id")
PHONE_KEYS = ("phone", "phone_number", "customer_phone", "to_phone", "person_phone",
              "caller_number", "from_number", "caller_phone", "system__caller_id", "system_caller_id", "From")
EMAIL_KEYS = ("email", "caller_email", "customer_email")
NAME_KEYS = ("name", "full_name", "customer_name")

def enabled():
    return os.getenv("NODEMERE_INBOUND_EMAIL_AUTH_ENABLED", "").lower() in {"1", "true", "yes", "on"}

def active(claims):
    return enabled() and bool(claims and (claims.get("inbound_auth_scope") or claims.get("inbound_payment_call")))

def inbound_claims(payment_claims=None):
    return {"inbound_auth_scope": True, **(payment_claims or {})}

def compatible_claims(api, payload, call_payload, business, activation_test_call):
    # Demo calls use the same verified Twilio origin. Payment itself still
    # rejects demos; email verification can only use the confirmed demo inbox.
    eligible_business = {**business, "is_demo": False} if business and business.get("is_demo") else business
    return inbound_claims(compatible_inbound_claims(api, payload, call_payload, eligible_business, activation_test_call))

def unavailable():
    return {"ok": False, "success": False, "status": "unavailable",
            "message": "Verification cannot be completed. Offer a human transfer without revealing customer information."}

def required():
    return {"ok": False, "success": False, "status": "authentication_required",
            "message": "Verify the caller using their on-file phone or email before accessing or changing existing records."}

def _first(api, payload, *keys):
    return api.first_present(payload, *keys)

def _phone(value):
    digits = contact_digits(value)
    return "1" + digits if len(digits) == 10 else digits

def _email(value):
    return str(value or "").strip().casefold()

def _fingerprint(value):
    return hashlib.sha256(_email(value).encode("utf-8")).hexdigest()

def _id(claims, channel="email"):
    # Keep the legacy email ID; reserve one separate SMS attempt per call.
    # Deterministic primary keys prevent concurrent duplicate requests.
    suffix = "" if channel == "email" else ":sms"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "nodemere-inbound-auth:v1:" +
                         str(claims["business_id"]) + ":" + str(claims["inbound_payment_call"]) + suffix))


def _sms_enabled():
    return os.getenv("NODEMERE_INBOUND_SMS_AUTH_ENABLED", "").lower() in {"1", "true", "yes", "on"}


def _service_row(api, business):
    rows = (api.supabase_admin.table("inbound_verify_services").select("*")
            .eq("business_id", business["id"]).limit(1).execute().data or [])
    return rows[0] if rows else None


def _sms_service(api, business):
    if not _sms_enabled() or business.get("is_demo"):
        return None
    row = _service_row(api, business)
    if (row and row.get("state") == "active"
            and row.get("brand") == _sms_brand(business)
            and re.fullmatch(r"VA[0-9a-fA-F]{32}", str(row.get("service_sid") or ""))):
        return row["service_sid"]
    return None


def _ensure_sms_service(api, business):
    """Provision one standard-template Verify Service per real business.

    Reserve its unique business row before the provider call. An uncertain
    response leaves a provisioning record; fail closed to email instead of
    blindly creating duplicate services. A name change updates that same
    tenant service, never a shared service or another business's service.
    """
    if not _sms_enabled() or business.get("is_demo"):
        return None
    if not api.get_twilio_auth_tuple() or not api.twilio_account_sid:
        return None
    ready = _sms_service(api, business)
    if ready:
        return ready
    row = _service_row(api, business)
    brand = _sms_brand(business)
    claim = str(uuid.uuid4())
    now = now_utc().isoformat()
    table = api.supabase_admin.table("inbound_verify_services")
    existing_sid = row.get("service_sid") if row else None
    if row:
        # Only a previously active, owned service may be renamed. Concurrent
        # claims and uncertain provisioning attempts never create duplicates.
        if row.get("state") != "active" or not re.fullmatch(r"VA[0-9a-fA-F]{32}", str(existing_sid or "")):
            return None
        acquired = (table.update({"state":"provisioning","claim_id":claim,"updated_at":now})
                    .eq("business_id", business["id"]).eq("state","active")
                    .eq("service_sid", existing_sid).eq("brand",row["brand"]).execute().data or [])
    else:
        try:
            acquired = (table.insert({"business_id":business["id"],"state":"provisioning",
                         "brand":brand,"claim_id":claim,"updated_at":now}).execute().data or [])
        except Exception:
            # Duplicate primary key, request still being provisioned elsewhere.
            return _sms_service(api,business)
    if not acquired:
        return _sms_service(api,business)
    try:
        origin = "https://verify.twilio.com/v2/Services"
        url = origin + ("/" + existing_sid if existing_sid else "")
        data = {"FriendlyName": brand}
        if not existing_sid:
            data["CodeLength"] = 6
            data["DoNotShareWarningEnabled"] = True
        result = api.requests.post(url, auth=api.get_twilio_auth_tuple(), data=data,
                                   timeout=10, allow_redirects=False)
        if not result.ok:
            return None
        service = result.json()
        sid = service.get("sid")
        if (not re.fullmatch(r"VA[0-9a-fA-F]{32}", str(sid or ""))
                or service.get("account_sid") != api.twilio_account_sid
                or service.get("friendly_name") != brand or service.get("code_length") != 6
                or (existing_sid and existing_sid != sid)):
            return None
        saved = (api.supabase_admin.table("inbound_verify_services").update({
            "state":"active","service_sid":sid,"brand":brand,
            "updated_at":now_utc().isoformat()
        }).eq("business_id",business["id"]).eq("claim_id",claim).eq("state","provisioning").execute().data or [])
        return sid if saved else None
    except Exception:
        # No repeated side-effecting provider attempt on unknown outcome.
        logging.warning("Branded SMS verification service provisioning unavailable")
        return None


def _sms_destination(person):
    # Only a phone number already bound to the signed inbound call may be
    # used. Never trust a caller/model supplied destination or a demo number.
    digits = _phone(person.get("phone"))
    if not re.fullmatch(r"1[2-9][0-9]{2}[2-9][0-9]{6}", digits):
        return None  # US rollout; other destinations use the email fallback.
    if re.fullmatch(r"1[0-9]{3}55501[0-9]{2}", digits):
        return None  # Reserved fictional North American numbers.
    return "+" + digits


def _sms_brand(business):
    # Verify custom company names are limited to 30 characters. Use the
    # authorized business profile only, not model-provided message content.
    value = " ".join(str(business.get("name") or "").split())
    clean = "".join(c for c in value if c.isalnum() or c in " &'.,-")
    return clean[:30].strip() or "Nodemere"


def _verify_response(api, response, sid, to, verification_sid=None):
    return (isinstance(response, dict)
            and response.get("service_sid") == sid
            and response.get("account_sid") == api.twilio_account_sid
            and response.get("channel") == "sms"
            and response.get("to") == to
            and bool(re.fullmatch(r"VE[0-9a-fA-F]{32}", str(response.get("sid") or "")))
            and (verification_sid is None or response["sid"] == verification_sid))


def _sms_post(api, sid, path, data):
    auth = api.get_twilio_auth_tuple()
    if not re.fullmatch(r"VA[0-9a-fA-F]{32}", str(sid or "")) or not auth or not api.twilio_account_sid:
        return None
    response = api.requests.post(
        f"https://verify.twilio.com/v2/Services/{sid}/{path}",
        auth=auth, data=data, timeout=8, allow_redirects=False)
    if not response.ok:
        return None
    return response.json()


def _sms_fallback():
    return {"ok": False, "success": False, "status": "unavailable", "channel": "sms",
            "message": "Text verification is unavailable. Offer the existing email verification link with separate consent, or staff."}

def _context(api, claims):
    if not claims or not claims.get("inbound_auth_scope") or not inbound_payment_claims(
            claims.get("inbound_payment_phone"), claims.get("inbound_payment_call")):
        return None
    business = api.load_business_by_id(claims.get("business_id")) or {}
    if str(business.get("user_id")) != str(claims.get("sub")) or not business.get("id"):
        return None
    if business.get("is_demo") and business.get("demo_generation") != claims.get("demo_generation"):
        return None
    return business

def caller_policy(api, business):
    """Only business-owned, persisted settings. Missing settings retain existing defaults."""
    rows = (api.supabase_admin.table("account_settings").select("preferences")
            .eq("business_id", business["id"]).eq("user_id", business["user_id"]).limit(2).execute().data or [])
    if len(rows) > 1:
        raise ValueError("Ambiguous caller authentication preferences")
    prefs = rows[0].get("preferences") if rows else None
    if prefs is None:
        prefs = {}
    if not isinstance(prefs, dict) or not isinstance(prefs.get("calls", {}), dict):
        raise ValueError("Invalid caller authentication preferences")
    calls = prefs.get("calls", {})
    return {key: calls.get(key, False) is not False for key in ("verify_new_bookings", "verify_new_registrations")}


def _new_caller_required():
    return {"ok": False, "success": False, "status": "authentication_required",
            "message": "This business requires verification for this new customer action. Verify the calling mobile number by SMS before continuing; if unavailable, offer staff. No record was changed."}


def _request_valid(row):
    """Pending codes/links expire in ten minutes. A completed proof remains
    valid within the same signed, normally 90-minute call context, not just
    the original code lifetime. Never accept a completion after expiry."""
    if not row or not row.get("expires_at"):
        return False
    if row.get("status") != "completed":
        return not is_expired(row)
    completed = parse_datetime(row.get("completed_at"))
    expires = parse_datetime(row.get("expires_at"))
    return bool(completed and completed <= expires and completed <= now_utc() < completed + timedelta(minutes=90))


def _recipient(api, business, person):
    # Demo roster addresses are synthetic. Match the established secure-link
    # routing and use only the confirmed inbox for this prepared generation.
    if business.get("is_demo"):
        return api.demo.contact_destination(api.supabase_admin, business["id"], business["demo_generation"], "email")
    return person.get("email")

def _people(api, business, phone):
    matches = []
    # Phone and email are encrypted; query by business, decrypt only this
    # small projection, check the entire bounded set so duplicates fail closed.
    for offset in range(0, 25000, 500):
        rows = (api.supabase_admin.table("people").select("id,business_id,user_id,phone,email,first_name,last_name")
                .eq("business_id", business["id"]).order("id").range(offset, offset + 499).execute().data or [])
        matches.extend(row for row in rows if _phone(row.get("phone")) == _phone(phone))
        if len(matches) > 1:
            return None, False
        if len(rows) < 500:
            return (matches[0] if matches else None), True
    return None, False

def _person(api, business, person_id):
    return (api.supabase_admin.table("people").select("id,business_id,user_id,phone,email,first_name,last_name")
            .eq("business_id", business["id"]).eq("id", person_id).limit(1).execute().data or [None])[0]

def _row(api, claims, channel="email"):
    return (api.supabase_admin.table("requests").select("*").eq("id", _id(claims, channel))
            .eq("business_id", claims["business_id"]).eq("request_type", "auth").limit(1).execute().data or [None])[0]


def _bound_person(api, claims, business, row, channel="email"):
    if not _request_valid(row):
        return None
    meta = row.get("metadata") or {}
    purpose = "inbound_caller_sms_verification" if channel == "sms" else "inbound_caller_verification"
    registration = channel == "sms" and meta.get("purpose") == "inbound_new_caller_sms_verification" and row.get("person_id") is None
    if (not registration and meta.get("purpose") != purpose or
            meta.get("call_sid") != claims.get("inbound_payment_call") or
            str(row.get("user_id")) != str(claims.get("sub")) or
            _phone(row.get("phone")) != _phone(claims["inbound_payment_phone"]) or
            meta.get("delivery_confirmed") is not True):
        return None
    if registration:
        # An unbound new-caller proof can never expose or modify a pre-existing
        # record. Recheck that the calling number is still unregistered.
        own, unique = _people(api, business, claims["inbound_payment_phone"])
        if not unique or own:
            return None
        person = {"phone": claims["inbound_payment_phone"]}
    else:
        person = _person(api, business, row.get("person_id"))
        if not person or _phone(person.get("phone")) != _phone(claims["inbound_payment_phone"]):
            return None
    if _fingerprint(person.get("email")) != meta.get("email_digest"):
        return None
    if channel == "sms":
        if (business.get("is_demo") or not _sms_service(api, business)
                or not _sms_destination(person)
                or _fingerprint(_sms_destination(person)) != meta.get("recipient_digest")
                or meta.get("verify_service_sid") != _sms_service(api, business)
                or not re.fullmatch(r"VE[0-9a-fA-F]{32}", str(meta.get("verify_sid") or ""))):
            return None
    elif not person.get("email") or _fingerprint(_recipient(api, business, person)) != meta.get("recipient_digest"):
        return None
    return person


def _completed(api, claims, business, channel):
    row = _row(api, claims, channel)
    if row and row.get("status") == "completed":
        person = _bound_person(api, claims, business, row, channel)
        return person if person and person.get("id") is not None else None
    return None


def _registration_verified(api, claims, business):
    row = _row(api, claims, "sms")
    return bool(row and row.get("status") == "completed" and
                (row.get("metadata") or {}).get("purpose") == "inbound_new_caller_sms_verification" and
                _bound_person(api, claims, business, row, "sms"))


def bind_new_registration(api, claims, business, created):
    """Bind a completed pre-registration proof only to the exact record returned
    by this call's successful INSERT. Never bind to a model-supplied ID or lookup."""
    try:
        row = _row(api, claims, "sms")
        if not row or row.get("status") != "completed" or row.get("person_id") is not None or not _request_valid(row):
            return False
        meta = row.get("metadata") or {}
        if (meta.get("purpose") != "inbound_new_caller_sms_verification" or
                meta.get("call_sid") != claims.get("inbound_payment_call") or
                str(row.get("user_id")) != str(claims.get("sub")) or
                _phone(row.get("phone")) != _phone(claims["inbound_payment_phone"]) or
                meta.get("delivery_confirmed") is not True or not created.get("id")):
            return False
        own, unique = _people(api, business, claims["inbound_payment_phone"])
        if not unique or not own or str(own["id"]) != str(created["id"]):
            return False
        # Scope the SMS to the new contact (never authenticate its email).
        changed = api.supabase_admin.table("requests").update({"person_id": own["id"], "metadata": {
            **meta, "purpose": "inbound_caller_sms_verification", "email_digest": _fingerprint(own.get("email"))
        }}).eq("id", row["id"]).eq("business_id", business["id"]).eq("status", "completed").execute()
        return bool(changed.data and _completed(api, claims, business, "sms"))
    except Exception:
        logging.warning("New caller verification binding unavailable")
        return False


def verified(api, claims, channel=None):
    business = _context(api, claims)
    if not business:
        return None
    channels = (channel,) if channel else ("email", "sms")
    for method in channels:
        person = _completed(api, claims, business, method)
        if person:
            return person
    return None


def _status(status, channel, ok=True):
    result = {"ok": ok, "success": ok, "status": status, "channel": channel,
              "verified": status == "verified", "verification_state": status}
    # ElevenLabs consumes the assigned `status` field; retain an explicit
    # result so the model can reliably distinguish success from pending.
    if status == "verified":
        result["message"] = "This caller is verified for the current call. Continue ordinary protected requests without sending another verification. Contact changes still require verified existing email."
    return result


def _registration_status():
    # A verified new phone is not a customer profile. Keep the status used by
    # the existing ElevenLabs assignment, and make the narrower scope explicit.
    return {**_status("verified", "sms"), "verification_scope": "registration_phone_only",
            "message": "Only the calling number is verified. No customer record exists yet. Collect every configured required intake field before create_person; do not guess or skip fields. Reuse this proof after successful profile creation."}


def _cancel_sms(api, claims):
    api.supabase_admin.table("requests").update({"status": "cancelled", "updated_at": now_utc().isoformat()}).eq("id", _id(claims, "sms")).eq("business_id", claims["business_id"]).eq("status", "pending").execute()


def _check_channel(api, claims, business, channel, payload):
    row = _row(api, claims, channel)
    if not row:
        return _status("not_requested", channel, False)
    person = _bound_person(api, claims, business, row, channel)
    if not person:
        return _sms_fallback() if channel == "sms" else unavailable()
    if row.get("status") == "completed":
        return _status("verified", channel) if person.get("id") is not None else _registration_status()
    if row.get("status") != "pending":
        return _sms_fallback() if channel == "sms" else unavailable()
    if channel != "sms":
        return _status("pending", "email")
    code = payload.get("code")
    if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code.strip()):
        return _status("code_required", "sms", False)
    # Twilio owns the OTP and approval; Nodemere never stores it. Use its
    # verification SID, not an arbitrary number or model assertion.
    meta = row.get("metadata") or {}
    sid = meta.get("verify_sid")
    try:
        service_sid = _sms_service(api,business)
        checked = _sms_post(api, service_sid, "VerificationCheck", {"VerificationSid": sid, "Code": code.strip()})
        if not _verify_response(api, checked, service_sid, _sms_destination(person), sid):
            _cancel_sms(api, claims)
            return _sms_fallback()
        if checked.get("status") == "pending":
            return _status("incorrect_code", "sms", False)
        if checked.get("status") != "approved":
            _cancel_sms(api, claims)
            return _sms_fallback()
        completed_at = now_utc().isoformat()
        # The request must still belong to this call, be pending and unexpired.
        res = api.supabase_admin.table("requests").update({
            "status": "completed", "completed_at": completed_at, "updated_at": completed_at
        }).eq("id", _id(claims, "sms")).eq("business_id", claims["business_id"]).eq("status", "pending").gt("expires_at", completed_at).execute()
        if res.data and _completed(api, claims, business, "sms"):
            return _status("verified", "sms")
        if res.data and _registration_verified(api, claims, business):
            return _registration_status()
        return _sms_fallback()
    except Exception:
        # Do not log exception payloads: they may contain the OTP or number.
        logging.warning("SMS caller verification check unavailable")
        return _sms_fallback()


def check(api, claims, payload=None):
    payload = payload or {}
    try:
        business = _context(api, claims)
        if not business:
            return unavailable()
        method = payload.get("channel")
        if method is not None:
            if method not in {"email", "sms"}:
                return unavailable()
            return _check_channel(api, claims, business, method, payload)
        # Legacy status-only callers can still retrieve verified state. Any
        # explicit check of a text code is restricted to the SMS challenge.
        if "code" in payload:
            return _check_channel(api, claims, business, "sms", payload)
        for channel in ("email", "sms"):
            if _completed(api, claims, business, channel):
                return _status("verified", channel)
            if channel == "sms" and _registration_verified(api, claims, business):
                return _registration_status()
        for channel in ("email", "sms"):
            if _row(api, claims, channel):
                return _check_channel(api, claims, business, channel, {})
        return {"ok": False, "success": False, "status": "not_requested", "verified": False,
                "verification_state": "not_requested", "message": "No completed verification on this call."}
    except Exception:
        logging.warning("Caller verification status unavailable")
        return unavailable()

def confirmed(payload):
    """Use the receptionist's structured decision, not a vocabulary whitelist.

    The tool must attest to consent with an actual boolean. Caller identity,
    record ownership, recipient selection and rate limits are separate checks.
    """
    return payload.get("confirmed") is True

def _consent_offer(claims, channel):
    """Return a call/channel-bound, non-delivering preparation result.

    This marker is supplied in the provider's own tool-result history, not
    a token or turn number that the language model is asked to invent.
    """
    if not claims or not claims.get("business_id") or not claims.get("inbound_payment_call"):
        return unavailable()
    return {
        "ok": False, "success": False, "status": "consent_required",
        "consent_stage": "awaiting_caller_reply", "channel": channel,
        "offer_id": _id(claims, channel),
        "message": "Nothing was sent. Ask permission for this verification channel, END the speaking turn, and wait for the caller's separate clear reply. Only then call phase=send, confirmed=true. This preparation does not count as a delivery attempt.",
    }


def _registration_offer(claims):
    # A successful lookup of an unregistered calling number can prepare the
    # registration-only SMS. It sends nothing and cannot authenticate an old
    # customer or authorize email; a distinct consent reply is still needed.
    return {"consent_stage": "awaiting_caller_reply", "channel": "sms",
            "purpose": "new_customer_registration", "offer_id": _id(claims, "registration-sms"),
            "message": "Nothing sent. Ask permission to text the calling number now, end the turn, and wait for a separate affirmative reply."}


def _separate_consent_turn(claims, channel, payload, *, allow_registration_offer=False):
    """Check the provider-generated turn sequence, never the caller's wording.

    The server tool binds provider_turn_history to system__conversation_history;
    the model cannot supply its own transcript as a tool argument. A genuine
    preparation result and permission question must both precede a distinct
    caller reply. The question may be immediately before the preparation in
    the same agent turn; a reply before preparation cannot authorize sending.
    The model still judges the meaning of that reply. No dialogue,
    keypad values, or raw history are retained or logged here.
    """
    def withheld(reason):
        # A category only, never transcript content or arguments. This helps
        # distinguish an integration shape mismatch from absent caller turns.
        logging.info("Inbound verification consent withheld: %s", reason)
        return False

    history = payload.get("provider_turn_history")
    try:
        if isinstance(history, str):
            history = json.loads(history)
        if not isinstance(history, dict) or history.get("x-elevenlabs-history") is not True:
            return withheld("provider_history_missing")
        entries = history.get("entries")
        if not isinstance(entries, list):
            return withheld("provider_entries_missing")
        offered = asked = replied = False
        seen_caller = False
        last_spoken_role = None
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            role = entry.get("role")
            # The provider can record a spoken question immediately before its
            # non-sending prepare result within the same assistant turn. Count
            # that question only if a caller has already spoken, and still
            # require a NEW user turn after the matching prepare result. Never
            # carry consent through a subsequent preparation/channel switch.
            if role in {"agent", "user"} and isinstance(entry.get("message"), str) and entry["message"].strip():
                if role == "agent" and offered:
                    asked = True
                elif role == "user":
                    seen_caller = True
                    if offered and asked:
                        replied = True
                last_spoken_role = role
            if role in {"tool", "agent"} and "tool_results" in entry:
                results = entry.get("tool_results")
                if not isinstance(results, list):
                    continue
                for result in results:
                    if not isinstance(result, dict):
                        continue
                    tool_name = result.get("tool_name")
                    if tool_name != "request_caller_verification" and not (allow_registration_offer and tool_name == "lookup_customer"):
                        continue
                    value = result.get("result_value")
                    try:
                        value = json.loads(value) if isinstance(value, str) else value
                    except (TypeError, ValueError):
                        continue
                    if tool_name == "lookup_customer":
                        marker = value.get("registration_verification_offer") if isinstance(value, dict) and value.get("found") is False else None
                        if isinstance(marker, dict) and marker.get("consent_stage") == "awaiting_caller_reply":
                            offered = (channel == "sms" and marker.get("channel") == "sms" and
                                       marker.get("purpose") == "new_customer_registration" and
                                       marker.get("offer_id") == _id(claims, "registration-sms"))
                            asked = bool(offered and seen_caller and last_spoken_role == "agent")
                            replied = False
                        continue
                    if isinstance(value, dict) and value.get("consent_stage") == "awaiting_caller_reply":
                        # A more recent offer (including a changed channel)
                        # supersedes all earlier permission opportunities.
                        # The provider may remove fields assigned to dynamic
                        # variables from its visible tool result (here status).
                        # The dedicated marker and call-bound offer are intact.
                        offered = (value.get("status", "consent_required") == "consent_required"
                                   and value.get("channel") == channel
                                   and bool(claims)
                                   and value.get("offer_id") == _id(claims, channel))
                        asked = bool(offered and seen_caller and last_spoken_role == "agent")
                        replied = False
        if not offered:
            return withheld("no_matching_offer_result")
        if not asked:
            return withheld("no_agent_turn_after_offer")
        if not replied:
            return withheld("no_caller_turn_after_offer")
        return True
    except (TypeError, ValueError, KeyError, AttributeError):
        return withheld("invalid_provider_history")


def _reusable_status(api, claims, business, channel):
    # SMS/routine requests may reuse either proven channel. An explicit email
    # request may be a contact-change step-up: never substitute SMS for it.
    for method in (("email", "sms") if channel == "sms" else ("email",)):
        if _completed(api, claims, business, method):
            return {**_status("verified", method), "verification_reused": True,
                    "message": "Already verified for this call. No new verification message was sent. Continue the authorized request without asking again."}
    if channel == "sms" and _registration_verified(api, claims, business):
        return {**_registration_status(), "verification_reused": True}
    return None


def start(api, claims, payload):
    channel = payload.get("channel", "email")
    if channel not in {"email", "sms"}:
        return unavailable()
    # This is a read-only check against real call-bound proof. A repeat
    # preparation should never reset verified status or encourage another send.
    try:
        business = _context(api, claims)
        if business:
            reused = _reusable_status(api, claims, business, channel)
            if reused:
                return reused
    except Exception:
        logging.warning("Caller verification status unavailable")
        return unavailable()
    # Fail closed on old/omitted phases, false confirmations, same-turn
    # calls, and unavailable provider history. No request or provider send is
    # created until a distinct permission exchange has occurred.
    if payload.get("phase") != "send" or not confirmed(payload):
        return _consent_offer(claims, channel)
    # Registration may already have a provider-owned preparation result from
    # lookup_customer. Other actions and channels still need explicit prepare.
    explicitly_prepared = _separate_consent_turn(claims, channel, payload)
    registration_prepared = (not explicitly_prepared and channel == "sms" and
                             _separate_consent_turn(claims, channel, payload, allow_registration_offer=True))
    if not explicitly_prepared and not registration_prepared:
        return _consent_offer(claims, channel)
    try:
        if not business:
            return unavailable()
        if claims.get("inbound_payment_verify_twilio") and not _verify_compatible_call(api, claims, business):
            return unavailable()
        if channel == "sms" and _completed(api, claims, business, "email"):
            return _status("verified", "email")
        existing = _row(api, claims, channel)
        if existing:
            # A repeat invocation can retrieve the status, never send again.
            if existing.get("status") == "pending" and _bound_person(api, claims, business, existing, channel):
                return _status("pending", channel)
            return _check_channel(api, claims, business, channel, {})
        person, unique = _people(api, business, claims["inbound_payment_phone"])
        if not unique:
            return _sms_fallback() if channel == "sms" else unavailable()
        registration = not person
        # Never reuse the lookup preparation once a matching account exists,
        # or when its registration policy has changed. Email always needs its
        # own separate explicit preparation result.
        if registration_prepared and (not registration or not caller_policy(api, business)["verify_new_registrations"]):
            return _consent_offer(claims, channel)
        if registration:
            # Only the signed calling number, never a caller-provided number
            # or email. A new customer has no trusted email on file yet.
            if channel != "sms" or not any(caller_policy(api, business).values()):
                return _sms_fallback() if channel == "sms" else unavailable()
            person = {"phone": claims["inbound_payment_phone"]}
        if channel == "sms":
            if not _sms_enabled() or business.get("is_demo") or not _sms_destination(person):
                return _sms_fallback()
            recipient = _sms_destination(person)
        else:
            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", _email(person.get("email"))):
                return unavailable()
            recipient = _recipient(api, business, person)
            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", _email(recipient)):
                return unavailable()
        base = urlsplit(api.verification_base_url)
        if base.scheme != "https" or not base.netloc or base.username or base.password:
            return unavailable()
        if registration:
            # The phone column is encrypted; filter by tenant/time in SQL and
            # compare the decrypted calling number. Saturation fails closed.
            recent = (api.supabase_admin.table("requests").select("phone").eq("business_id", business["id"])
                      .eq("request_type", "auth").gte("created_at", (now_utc() - timedelta(minutes=15)).isoformat())
                      .limit(500).execute().data or [])
            if len(recent) >= 500 or sum(_phone(r.get("phone")) == _phone(claims["inbound_payment_phone"]) for r in recent) >= 3:
                return unavailable()
        else:
            recent = (api.supabase_admin.table("requests").select("id").eq("business_id", business["id"])
                      .eq("person_id", person["id"]).eq("request_type", "auth")
                      .gte("created_at", (now_utc() - timedelta(minutes=15)).isoformat()).limit(3).execute().data or [])
            if len(recent) >= 3:
                return unavailable()
        purpose = ("inbound_new_caller_sms_verification" if registration else
                   "inbound_caller_sms_verification" if channel == "sms" else "inbound_caller_verification")
        meta = {"purpose": purpose, "call_sid": claims["inbound_payment_call"],
                "email_digest": _fingerprint(person.get("email")), "recipient_digest": _fingerprint(recipient),
                "delivery_confirmed": False, "consent_confirmed_at": now_utc().isoformat(),
                "consent_notice": "inbound_one_time_verification_v1", "channel": channel}
        session_id = _id(claims, channel)
        result = create_request(api.supabase_admin, base_url=api.verification_base_url, path_prefix="verify",
                                request_type="auth", business_id=business["id"], person_id=person.get("id"),
                                phone=claims["inbound_payment_phone"], user_id=claims["sub"],
                                metadata=meta, request_id=session_id)
        if channel == "sms":
            try:
                service_sid = _ensure_sms_service(api, business)
                if not service_sid:
                    _cancel_sms(api, claims)
                    return _sms_fallback()
                sent = _sms_post(api, service_sid, "Verifications", {"To": recipient, "Channel": "sms"})
                if not _verify_response(api, sent, service_sid, recipient) or sent.get("status") != "pending":
                    _cancel_sms(api, claims)
                    return _sms_fallback()
                updated = api.supabase_admin.table("requests").update({"metadata": {
                    **meta, "delivery_confirmed": True, "verify_service_sid": service_sid,
                    "verify_sid": sent["sid"]
                }}).eq("id", session_id).eq("business_id", business["id"]).eq("status", "pending").execute()
                if not updated.data:
                    return _sms_fallback()
                return _status("pending", "sms")
            except Exception:
                _cancel_sms(api, claims)
                return _sms_fallback()
        # Legacy email link: token in URL fragment, never exposed to the model.
        link = result["verification_url"].replace("/verify/", "/verify#", 1)
        try:
            delivery = api.send_secure_link_email(kind="verification", recipient_email=recipient,
                                       business_name=business.get("name") or "your business",
                                       secure_link=link, configuration=api._system_resend_configuration(),
                                       idempotency_key="inbound-verify-" + session_id)
            if not delivery or delivery.get("success") is not True:
                raise RuntimeError("Verification email was not accepted")
        except Exception:
            api.supabase_admin.table("requests").update({"status": "cancelled"}).eq("id", session_id).eq("business_id", business["id"]).eq("status", "pending").execute()
            return unavailable()
        api.supabase_admin.table("requests").update({"metadata": {**meta, "delivery_confirmed": True}}).eq("id", session_id).eq("business_id", business["id"]).execute()
        return _check_channel(api, claims, business, "email", {})
    except Exception:
        logging.warning("Caller verification request unavailable")
        return _sms_fallback() if channel == "sms" else unavailable()

def _same_target(api, payload, person, claims):
    target = _first(api, payload, *PERSON_KEYS)
    phone = _first(api, payload, *PHONE_KEYS)
    email = _first(api, payload, *EMAIL_KEYS)
    name = _first(api, payload, *NAME_KEYS)
    full_name = " ".join(filter(None, [person.get("first_name"), person.get("last_name")])).casefold()
    return (not target or str(target) == str(person["id"])) and (
        not phone or _phone(phone) == _phone(claims["inbound_payment_phone"])) and (
        not email or _email(email) == _email(person.get("email"))) and (
        not name or str(name).strip().casefold() in {full_name, str(person.get("first_name") or "").casefold()})

def _confirmation_required():
    return {"ok": False, "success": False, "status": "confirmation_required",
            "message": "State the exact intended change as a question, wait for a separate explicit affirmative caller response, then retry once. No change was made."}


def gate(api, claims, tool, payload):
    """Return (immediate result, safe payload). Never resolve model-supplied
    record references before the caller-specific policy has run."""
    if not active(claims):
        return None, payload
    if tool in AUTH_STATUS:
        return check(api, claims, payload), payload
    if tool == "request-caller-verification":
        return start(api, claims, payload), payload
    if tool in {"transfer-call", "warm-escalation-transfer"}:
        sid = claims.get("inbound_payment_call")
        if not sid:
            return unavailable(), payload
        if not confirmed(payload):
            return {"ok": False, "status": "consent_required", "message": "Ask whether the caller would like a human transfer and wait for a separate clear yes. No transfer was initiated."}, payload
        return None, {**payload, "twilio_call_sid": sid}
    if tool == "check-availability" and payload.get("exclude_appointment_id"):
        try:
            business = _context(api, claims); person = verified(api, claims)
            if not business or not person:
                return required(), payload
            rows = api.supabase_admin.table("appointments").select("id").eq("business_id", business["id"]).eq("person_id", person["id"]).eq("id", payload["exclude_appointment_id"]).limit(1).execute().data or []
            if not rows:
                return unavailable(), payload
        except Exception:
            return unavailable(), payload
    if tool in PUBLIC:
        return None, payload
    try:
        business = _context(api, claims)
        if not business:
            return unavailable(), payload
        person = verified(api, claims)
        if tool in LOOKUP:
            policy = caller_policy(api, business)
            if person:
                if not _same_target(api, payload, person, claims):
                    return unavailable(), payload
                view = {k: person.get(k) for k in ("id", "first_name", "last_name", "phone", "email")}
                view["name"] = " ".join(filter(None, [view["first_name"], view["last_name"]]))
                return {"ok": True, "found": True, "customer": view, "person": view,
                        "matches": [view], "count": 1, "status": "verified", "caller_verification": policy}, payload
            # No name, email, notes, appointment or custom fields before auth.
            # The agent may use a caller-bound ID for an ordinary NEW booking.
            own, unique = _people(api, business, claims["inbound_payment_phone"])
            if not unique or (own and not _same_target(api, payload, own, claims)):
                return required(), payload
            if not own:
                if (_first(api, payload, *PERSON_KEYS, *EMAIL_KEYS, *NAME_KEYS) or
                        (_first(api, payload, *PHONE_KEYS) and _phone(_first(api, payload, *PHONE_KEYS)) != _phone(claims["inbound_payment_phone"]))):
                    return required(), payload
                registration_verified = _registration_verified(api, claims, business)
                result = {"ok": True, "found": False, "customer": None, "person": None,
                          "matches": [], "count": 0, "caller_verification": policy,
                          "registration_phone_verified": registration_verified}
                if policy["verify_new_registrations"] and not registration_verified:
                    result["registration_verification_offer"] = _registration_offer(claims)
                return result, payload
            view = {"id": own["id"]}
            return {"ok": True, "found": True, "person": view, "customer": view, "matches": [view],
                    "count": 1, "status": "authentication_required", "new_booking_only": not policy["verify_new_bookings"],
                    "caller_verification": policy}, payload
        if tool in PERSON_CREATE or tool == "create-appointment":
            policy = caller_policy(api, business)
            own, unique = _people(api, business, claims["inbound_payment_phone"])
            if not unique:
                return unavailable(), payload
            # Intake is flattened by the legacy handler; enforce exactly the
            # same effective fields before allowing it to run.
            intake = payload.get("intake_values") or {}
            if not isinstance(intake, dict):
                return unavailable(), payload
            if payload.get("intake_values_json"):
                extra = json.loads(payload["intake_values_json"])
                if not isinstance(extra, dict):
                    return unavailable(), payload
                intake = {**intake, **extra}
            merged = {**intake, **payload}
            if tool in PERSON_CREATE:
                phone = _first(api, merged, "phone", "customer_phone", "caller_number")
                if own or not phone or _phone(phone) != _phone(claims["inbound_payment_phone"]):
                    return unavailable(), payload
                if policy["verify_new_registrations"] and not _registration_verified(api, claims, business):
                    return _new_caller_required(), payload
                return None, payload
            target = _first(api, merged, "person_id")
            if not own or not target or str(target) != str(own["id"]):
                return unavailable(), payload
            if policy["verify_new_bookings"] and (not person or str(person["id"]) != str(own["id"])):
                return required(), payload
            return None, {**payload, "person_id": own["id"]}
        if tool not in PROTECTED:
            return unavailable(), payload
        if not person:
            return required(), payload
        # Contact updates may contain a NEW email/phone/name. They are values
        # to write, not selectors; only the target person ID is authoritative.
        for key in PERSON_KEYS:
            target = _first(api, payload, key)
            if target and str(target) != str(person["id"]):
                return unavailable(), payload
        if tool in APPOINTMENT_READ:
            if not _same_target(api, payload, person, claims):
                return unavailable(), payload
            return None, {**payload, "person_id": person["id"]}
        if tool in PERSON_UPDATE:
            # Contact values may also be supplied through the legacy JSON field.
            values = dict(payload)
            if payload.get("custom_fields_json"):
                parsed = json.loads(payload["custom_fields_json"])
                if not isinstance(parsed, dict):
                    return unavailable(), payload
                values.update(parsed)
            # Only the top-level structured consent flag is authoritative.
            # Intake/custom JSON cannot supply or overwrite it.
            writable = {"name", "full_name", "customer_name", "first_name", "last_name", "phone", "email", "customer_email", "customer_phone",
                        "street_address", "city", "state", "zip_code", "preferred_contact_method", "preferred_language", "best_time_to_contact",
                        "consent_sms", "do_not_call", "do_not_text", "source", "lead_source_detail", "special_instructions", "notes", "status", "tags"}
            if not any(k in writable or str(k).startswith("custom_") for k in values if k != "custom_fields_json"):
                return {"ok": False, "success": False, "status": "no_changes", "message": "No changes supplied. Do not use an update tool to look up records. No change was made."}, payload
            if not confirmed(payload):
                return _confirmation_required(), payload
            # Inbound now supplies exact first_name and/or last_name fields.
            # Preserve the legacy full-name input for existing callers, but a
            # single token is ambiguous and must never silently become a first name.
            aliases = [values[key] for key in NAME_KEYS if key in values and values[key] not in (None, "")]
            explicit = [values[key] for key in ("first_name", "last_name") if key in values]
            if (any(not isinstance(value, str) or not value.strip() for value in explicit) or
                    (aliases and (explicit or any(not isinstance(value, str) or len(value.split()) < 2 for value in aliases)
                                  or len(set(aliases)) > 1))):
                return {"ok": False, "success": False, "status": "explicit_name_fields_required",
                        "message": "No change was made. Use first_name for an exact first name change, last_name for an exact surname change, or both for a full name change. Omit unchanged fields. Confirm the exact fields and values before retrying."}, payload
            # SMS possession is insufficient to change an authentication or
            # recovery channel. Demand verification at the existing email,
            # even if this call has already passed SMS verification.
            if any(k in values for k in ("phone", "customer_phone", "email", "customer_email")) and not _completed(api, claims, business, "email"):
                return {"ok": False, "success": False, "status": "email_verification_required",
                        "message": "Changing a phone or email requires verification at the existing email address. No change was made."}, payload
            custom_keys = [k for k in values if str(k).startswith("custom_") and k != "custom_fields_json"]
            if custom_keys:
                schema = (api.supabase_admin.table("people_schema").select("field_key,label").eq("business_id", business["id"]).eq("is_active", True).execute().data or [])
                labels = {row.get("field_key") for row in schema}
                if any(k not in labels for k in custom_keys):
                    return {"ok": False, "success": False, "status": "invalid_fields", "message": "An unconfigured custom field was requested. No change was made."}, payload
            return None, {**payload, "people_id": person["id"], "person_id": person["id"]}
        if tool in APPOINTMENT_WRITE:
            aid = _first(api, payload, "appointment_id", "id")
            rows = (api.supabase_admin.table("appointments").select("id,date,time").eq("business_id", business["id"])
                    .eq("person_id", person["id"]).eq("id", aid).limit(1).execute().data or []) if aid else []
            if not rows:
                return unavailable(), payload
            if re.search(r"\bcancel(?:led|lation|ling)?\b", str(payload.get("notes") or "").lower()) and str(payload.get("status") or "").lower() != "cancelled":
                return {"ok": False, "status": "cancellation_status_required", "message": "Cancellation requires status=cancelled. No appointment was changed."}, payload
            if not confirmed(payload):
                return _confirmation_required(), payload
            return None, payload
        if tool in DOC_REQUEST:
            return None, {**payload, "person_id": person["id"], "phone": person["phone"]}
        if tool in DOC_STATUS:
            token = _first(api, payload, "token", "document_token", "request_token")
            rid = _first(api, payload, "request_id", "document_request_id", "session_id")
            row = load_request_by_token(api.supabase_admin, token, "document_upload") if token else None
            if not token and rid:
                row = (api.supabase_admin.table("requests").select("*").eq("id", rid)
                       .eq("business_id", business["id"]).eq("request_type", "document_upload").limit(1).execute().data or [None])[0]
            if not row or str(row.get("person_id")) != str(person["id"]) or str(row.get("business_id")) != str(business["id"]):
                return unavailable(), payload
            return None, payload
        if tool == "inbound-send-payment-link":
            if _email(payload.get("customer_email")) != _email(person.get("email")):
                return unavailable(), payload
            return None, payload
    except Exception:
        logging.warning("Inbound caller authorization unavailable")
    return unavailable(), payload
