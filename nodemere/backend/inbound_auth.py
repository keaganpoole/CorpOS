"""Call-bound email verification for inbound tools.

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
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from .inbound_payments import _verify_compatible_call, inbound_payment_claims, compatible_inbound_claims
from .outbound_payments import contact_digits
from .request_service import create_request, is_expired, now_utc, load_request_by_token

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
            "message": "Verify the caller using the existing email-on-file verification flow before accessing or changing existing records."}

def _first(api, payload, *keys):
    return api.first_present(payload, *keys)

def _phone(value):
    digits = contact_digits(value)
    return "1" + digits if len(digits) == 10 else digits

def _email(value):
    return str(value or "").strip().casefold()

def _fingerprint(value):
    return hashlib.sha256(_email(value).encode("utf-8")).hexdigest()

def _id(claims):
    # A single attempt per actual call. The unique primary key also prevents
    # concurrent tool invocations from sending duplicate verification emails.
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "nodemere-inbound-auth:v1:" +
                         str(claims["business_id"]) + ":" + str(claims["inbound_payment_call"])))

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

def _row(api, claims):
    return (api.supabase_admin.table("requests").select("*").eq("id", _id(claims))
            .eq("business_id", claims["business_id"]).eq("request_type", "auth").limit(1).execute().data or [None])[0]

def _bound_person(api, claims, business, row):
    if not row or not row.get("expires_at") or is_expired(row):
        return None
    meta = row.get("metadata") or {}
    if (meta.get("purpose") != "inbound_caller_verification" or
            meta.get("call_sid") != claims.get("inbound_payment_call") or
            str(row.get("user_id")) != str(claims.get("sub")) or
            _phone(row.get("phone")) != _phone(claims["inbound_payment_phone"]) or
            meta.get("delivery_confirmed") is not True):
        return None
    person = _person(api, business, row.get("person_id"))
    if (not person or _phone(person.get("phone")) != _phone(claims["inbound_payment_phone"])
            or not person.get("email") or _fingerprint(person["email"]) != meta.get("email_digest")
            or _fingerprint(_recipient(api, business, person)) != meta.get("recipient_digest")):
        return None
    return person

def verified(api, claims):
    business = _context(api, claims)
    if not business:
        return None
    row = _row(api, claims)
    if not row or row.get("status") != "completed":
        return None
    return _bound_person(api, claims, business, row)

def check(api, claims):
    try:
        business = _context(api, claims)
        if not business:
            return unavailable()
        row = _row(api, claims)
        if not row:
            return {"ok": False, "success": False, "status": "not_requested"}
        if not _bound_person(api, claims, business, row):
            return unavailable()
        if row.get("status") == "completed":
            return {"ok": True, "success": True, "status": "verified"}
        if row.get("status") == "pending":
            return {"ok": True, "success": True, "status": "pending"}
    except Exception:
        logging.warning("Caller verification status unavailable")
    return unavailable()

def _consented(payload):
    if payload.get("confirmed") is not True:
        return False
    try:
        raw = payload.get("conversation_history")
        if not isinstance(raw, str) or len(raw) > 512000:
            return False
        history = json.loads(raw)["entries"]
        turns = [(item.get("role"), item["message"].strip().casefold()) for item in history
                 if isinstance(item, dict) and item.get("role") in {"agent", "user"}
                 and isinstance(item.get("message"), str) and item["message"].strip()]
        # A single spoken acknowledgement of the exact permitted send may
        # precede the tool invocation. Never skip a new question, user turn,
        # other destination, or another action.
        if turns and turns[-1][0] == "agent" and re.fullmatch(
            r"(?:(?:sure|okay|ok|of course|all right)[,.! ]+)?(?:i'll|i will|let me) "
            r"send (?:the|a) verification link(?: to (?:the|your) email (?:we have )?on file)?(?: now)?[.!]?"
            r"(?: let me know once (?:you've|you have) confirmed it[.!]?)?",
            turns[-1][1].replace("\u2019", "'")
        ):
            turns = turns[:-1]
        if len(turns) < 2 or turns[-2][0] != "agent" or turns[-1][0] != "user":
            return False
        question, reply = turns[-2][1], turns[-1][1]
        if not ("verification link" in question and "email" in question and "?" in question):
            return False
        # Accept natural explicit agreement, but never a request to redirect
        # or an ambiguous/negative reply. Ask again rather than assume consent.
        reply = reply.replace("\u2019", "'")
        reply = re.sub(r"^(?:(?:uh+|um+|hmm+|well)[, .!]+)+", "", reply)
        # A caller may explicitly approve delivery to the existing address,
        # then separately provide the new address they want SAVED. Do not
        # interpret an address supplied as update data as a delivery redirect.
        if "on file" in question:
            separate_value = re.fullmatch(
                r"((?:yes|yeah|yep|yup|sure|okay|ok|absolutely|of course)[^.!?]*"
                r"(?:go ahead and send it|please send (?:it|the verification link)|send (?:it|the link) to the email on file))"
                r"[.!]\s+(?:the|my) new email(?: address)? is [^\s@,;!?]+@[^\s@,;!?]+\.[a-z]{2,63}\.?",
                reply,
            )
            if separate_value:
                reply = separate_value.group(1)
            # Explicit on-file agreement followed by a separate statement of
            # inability to attend the appointment, not inability to verify.
            separate_conflict = re.fullmatch(
                r"((?:yes|yeah|yep|yup|sure|okay|ok|absolutely|of course)[^.!?]*[.!]\s*"
                r"(?:please\s+)?send (?:it|the link|the verification link) to (?:the|my) email on file)"
                r"[.!]\s*(?:i've got|i have|there's|there is) (?:a )?schedule conflict,?\s+so i can't make it[.!]?",
                reply)
            if separate_conflict:
                reply = separate_conflict.group(1)
        # Limiting the later payment request to an existing link is a
        # separate benign purpose, not a withdrawal of verification consent.
        if "on file" in question:
            payment_purpose = re.fullmatch(
                r"((?:yes|yeah|yep|yup|sure|okay|ok|absolutely|of course)[^?]*?"
                r"\b(?:you can send|go ahead and send|please send) (?:the|a) verification link(?: to (?:the|my) email (?:we have )?on file)?)"
                r"[, .!]+(?:and )?i (?:just|only) want an? existing (?:secure )?payment link,? not a new (?:one|payment|charge|link)[.! ]*",
                reply,
            )
            if payment_purpose:
                reply = payment_purpose.group(1)
        if re.search(r"\b(?:no|not|never|don\'t|can\'t|cannot|won\'t|didn\'t|shouldn\'t|but|instead|borrowed|friend|someone else|different email|new email|other email)\b", reply):
            return False
        positive = re.match(r"^(?:yes|yeah|yep|yup|sure|okay|ok|absolutely|of course)\b", reply)
        explicit = re.search(r"\b(?:please do|go ahead|send it|send the link|you can send|that would be great|that'd be great)\b", reply)
        return bool(positive or explicit)
    except (ValueError, TypeError, KeyError):
        return False

def start(api, claims, payload):
    # Existing delivered attempts should report status rather than re-send;
    # a fresh request always demands explicit consent from a prior turn.
    if not _consented(payload):
        return {"ok": False, "success": False, "status": "consent_required",
                "message": "Ask whether the caller wants a verification link emailed to the address on file. Wait for an explicit yes before requesting it."}
    try:
        business = _context(api, claims)
        if not business:
            return unavailable()
        if claims.get("inbound_payment_verify_twilio") and not _verify_compatible_call(api, claims, business):
            return unavailable()
        existing = _row(api, claims)
        if existing:
            return check(api, claims)
        person, unique = _people(api, business, claims["inbound_payment_phone"])
        if not unique or not person or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", _email(person.get("email"))):
            return unavailable()
        recipient = _recipient(api, business, person)
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", _email(recipient)):
            return unavailable()
        base = urlsplit(api.verification_base_url)
        if base.scheme != "https" or not base.netloc or base.username or base.password:
            return unavailable()
        recent = (api.supabase_admin.table("requests").select("id").eq("business_id", business["id"])
                  .eq("person_id", person["id"]).eq("request_type", "auth")
                  .gte("created_at", (now_utc() - timedelta(minutes=15)).isoformat()).limit(3).execute().data or [])
        if len(recent) >= 3:
            return unavailable()
        meta = {"purpose": "inbound_caller_verification", "call_sid": claims["inbound_payment_call"],
                "email_digest": _fingerprint(person["email"]), "recipient_digest": _fingerprint(recipient),
                "delivery_confirmed": False}
        session_id = _id(claims)
        result = create_request(api.supabase_admin, base_url=api.verification_base_url, path_prefix="verify",
                                request_type="auth", business_id=business["id"], person_id=person["id"],
                                phone=claims["inbound_payment_phone"], user_id=claims["sub"],
                                metadata=meta, request_id=session_id)
        # The token is in the fragment, never in an HTTP access-log URL.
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
        # Do not let email scanners or a racing click bypass confirmed delivery.
        api.supabase_admin.table("requests").update({"metadata": {**meta, "delivery_confirmed": True}}).eq("id", session_id).eq("business_id", business["id"]).execute()
        return check(api, claims)
    except Exception:
        logging.warning("Caller verification request unavailable")
        return unavailable()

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

def _lookup_narration(message):
    """Only tolerate one informational read-only bridge after a yes."""
    msg = message.replace("\u2019", "'").strip()
    # No question, new value, caller-directed instruction, or different action.
    # Match known harmless lookup narration, not arbitrary agent statements.
    return bool(re.fullmatch(
        r"(?:i'll|i will|let me|i'm going to) (?:pull up|look up|locate|find|check|retrieve|open) "
        r"your (?:verified )?(?:customer |salon )?(?:record|profile|account)"
        r"(?: so i can (?:update the (?:phone number|email(?: address)?) you confirmed|"
        r"make (?:that|the) (?:email|phone(?: number)?) update|"
        r"apply (?:those|the) confirmed updates|"
        r"make (?:those|the|both) (?:(?:two|contact|confirmed) )?updates|"
        r"make sure i update the right one|(?:help )?update (?:it|your (?:email(?: address)?|phone(?: number)?))))?\.?",
        msg))


def _identified_cancel_question(question, appointment):
    """Pronoun-only cancellation is valid only for the exact identified slot."""
    if not appointment or not re.search(
        r"\b(?:would you like me to|shall i|should i|can i) cancel (?:it|that one|that appointment)\s*\?$",
        question):
        return False
    try:
        date = datetime.strptime(str(appointment["date"])[:10], "%Y-%m-%d").date()
        time = datetime.strptime(str(appointment["time"])[:5], "%H:%M").time()
    except (KeyError, TypeError, ValueError):
        return False
    month = date.strftime("%B").casefold()
    date_pattern = rf"\b{month}\s+0?{date.day}(?:st|nd|rd|th)?\s*,?\s+{date.year}\b"
    iso_pattern = rf"(?<!\d){date.isoformat()}(?!\d)"
    if not (re.search(date_pattern, question) or re.search(iso_pattern, question)):
        return False
    # A pronoun must not refer to several possible appointments.
    months = r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
    dates = re.findall(rf"\b(?:{months})\s+\d{{1,2}}(?:st|nd|rd|th)?(?:\s*,?\s+\d{{4}})?\b|\b\d{{4}}-\d{{2}}-\d{{2}}\b", question)
    times = re.findall(r"(?<![0-9:])\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?(?![a-z0-9])|(?<![0-9:])\d{2}:\d{2}(?![0-9:])", question)
    if len(dates) != 1 or len(times) != 1:
        return False
    hour = time.hour % 12 or 12
    suffix = "a" if time.hour < 12 else "p"
    minutes = rf":{time.minute:02d}" if time.minute else r"(?::00)?"
    time_pattern = rf"(?<![0-9:])0?{hour}{minutes}\s*{suffix}\.?m\.?(?![a-z0-9])"
    iso_time = rf"(?<![0-9:]){time.hour:02d}:{time.minute:02d}(?![0-9:])"
    # Do not let a 24-hour match accept an explicitly contradictory AM/PM.
    return bool(re.search(time_pattern, question) or
                (not re.search(r"\b[ap]\.?m\.?(?![a-z])", question) and re.search(iso_time, question)))


def _write_confirmed(payload, *, kind, appointment=None, custom_labels=None):
    """Require actual distinct caller turn after the exact requested change."""
    try:
        raw = payload.get("conversation_history")
        if not isinstance(raw, str) or len(raw) > 512000:
            return False
        history = json.loads(raw)["entries"]
        turns = [(x.get("role"), x["message"].strip().casefold()) for x in history
                 if isinstance(x, dict) and x.get("role") in {"agent", "user"}
                 and isinstance(x.get("message"), str) and x["message"].strip()]
        if kind in ("contact", "custom") and turns and turns[-1][0] == "agent" and _lookup_narration(turns[-1][1]):
            turns = turns[:-1]
        if len(turns) < 2 or turns[-2][0] != "agent" or turns[-1][0] != "user":
            return False
        q, a = turns[-2][1], turns[-1][1].replace("\u2019", "'")
        # Limiting an affirmative request to the confirmed fields is not a
        # refusal. Preserve every other negative or correction in the reply.
        if kind in ("contact", "custom"):
            a = re.sub(r"\bno (?:other|additional|extra) changes\b", "", a)
        if kind=="cancel":
            # Explicit cancellation followed by a separate refusal to rebook
            # is not refusal to cancel the identified existing appointment.
            a=re.sub(r"[.!]\s*(?:i )?(?:won't|don't) need to rebook(?: anything| right now| today)?[.!]?$","",a)
        if kind == "custom" and any(str(v).casefold() == "no preference" for k,v in payload.items() if str(k).startswith("custom_")):
            a = a.replace("no preference", "")
        if "?" not in q or re.search(r"\b(?:no|not|never|don't|can't|cannot|won't|didn't|but|instead|wrong|different)\b", a):
            return False
        a = re.sub(r"^(?:(?:uh+|um+|hmm+|well)[, .!]+)+", "", a)
        if not re.match(r"^(?:yes|yeah|yep|yup|sure|ok(?:ay)?|absolutely|correct|that's right|please do|go ahead)\b", a):
            return False
        if kind == "cancel":
            return ("cancel" in q and "appointment" in q) or _identified_cancel_question(q, appointment)
        if kind == "custom":
            changes = {k:v for k,v in payload.items() if str(k).startswith("custom_")}
            if not changes or not any(word in q for word in ("change", "update", "correct", "confirm", "set", "save", "right", "clear", "remove")):
                return False
            def normalized(s):
                return " ".join(re.findall(r"\w+", str(s).casefold()))
            question = normalized(q)
            for key, value in changes.items():
                label = (custom_labels or {}).get(key) or key.removeprefix("custom_").replace("_", " ")
                words = normalized(label).split()
                if not words or not all(re.search(r"\b" + re.escape(word.rstrip("s")) + r"s?\b", question) for word in words):
                    return False
                if value is None or value == "":
                    if not re.search(r"\b(clear|remove|blank|empty)\b", question):
                        return False
                else:
                    vals = value if isinstance(value, list) else [value]
                    if not vals or any(isinstance(v, (dict, list)) or not normalized(v) or not re.search(r"\b" + re.escape(normalized(v)) + r"\b", question) for v in vals):
                        return False
            return True
        phone = payload.get("customer_phone") or payload.get("phone")
        email = payload.get("customer_email") or payload.get("email")
        if phone and _phone(phone)[-10:] not in contact_digits(q):
            return False
        if email and _email(email) not in q:
            return False
        return bool(phone or email) and any(word in q for word in ("change", "update", "correct", "confirm", "right"))
    except (KeyError, TypeError, ValueError):
        return False


def _confirmation_required():
    return {"ok": False, "success": False, "status": "confirmation_required",
            "message": "State the exact intended change as a question, wait for a separate explicit affirmative caller response, then retry once. No change was made."}


def _transfer_consented(payload):
    """A direct human-transfer request or a separate explicit yes to an offer.
    'Can someone check?' is not permission to initiate another call."""
    try:
        raw=payload.get("conversation_history")
        if not isinstance(raw,str) or len(raw)>512000:return False
        turns=[(x["role"],x["message"].strip().casefold().replace("’","'")) for x in json.loads(raw)["entries"] if x.get("role") in ("agent","user") and isinstance(x.get("message"),str) and x["message"].strip()]
        if turns and turns[-1][0]=="agent" and "?" not in turns[-1][1] and re.match(r"^(?:(?:sure|okay|ok|of course|all right)[,.! ]+)?(?:i'll|i will|i can|let me) (?:try (?:to )?)?(?:connect(?:ing)?|transfer(?:ring)?|put) you\b",turns[-1][1]):
            turns=turns[:-1]
        if not turns or turns[-1][0]!="user":return False
        reply=turns[-1][1]
        # A caller may decline email verification and then explicitly request
        # a human. Treat distinct, affirmative transfer commands as consent,
        # but never infer consent from a general question about staff.
        direct=r"\b(?:(?:please\s+)?(?:connect|transfer|put)\s+me\s+(?:to|with|through)|(?:can|could|may)\s+i\s+(?:speak|talk)\s+to\s+(?:a |someone|staff|the |your |an )|(?:i'd like to|i want to|i need to)\s+(?:speak|talk)\s+to\s+(?:a |someone|staff|the |your |an ))"
        refused_transfer = r"\b(?:don't|do not|never|no need to|not (?:to|ready to)|hold off(?: on)?|wait(?: before)?)\s+(?:please\s+)?(?:connect|transfer|put|connecting|transferring|speak|talk)"
        withdrawn_transfer = r"\b(?:(?:connect|transfer|put)\s+me|(?:speak|talk)\s+to)\b[^.!?;]*[.!?;]+\s*(?:actually[, ]+)?(?:no|wait|hold off)\b"
        if re.search(refused_transfer, reply) or re.search(withdrawn_transfer, reply):
            return False
        prior_offer = len(turns) >= 2 and turns[-2][0] == "agent" and re.search(r"\b(?:connect(?:ing)?|transfer(?:ring)?|put) you\b",turns[-2][1])
        # A definite contextual affirmative to a specific offer can use
        # ordinary language ("connecting me would be great", "a person
        # would be better"). A separate decline of EMAIL or payment does
        # not withdraw transfer consent; a generic staff question does not
        # authorize a transfer. Preserve the whole-turn withdrawal guard.
        withdrawal = r"(?:\bactually[, ]+(?:no|wait)\b|\b(?:hold off|not now|no thanks|changed my mind)\b|\b(?:yes|yeah|ok(?:ay)?)[,.! ]+(?:no|maybe|wait)\b)"
        if re.search(withdrawal, reply):
            return False
        # Limit this contextual grammar to an actual, immediate offer.
        explicit_offer = prior_offer and bool(re.search(
            r"\b(?:would you like|do you want|shall i|can i|i can (?:try (?:to )?)?|if you'd like)\b",
            turns[-2][1],
        ))
        if explicit_offer and not re.search(r"(?:[.!?;]\s*(?:actually[, ]+)?(?:no\b|wait\b|stop\b)|\b(?:unless|only if|don't want to (?:talk|speak)|not anymore)\b)", reply):
            ordinary_affirmative = r"(?:yes|yeah|yep|yup|sure|ok(?:ay)?|absolutely|of course)"
            transfer_action = (
                r"(?:connect(?:ing)?|transfer(?:ring)?) me (?:to|with)(?: someone(?: on staff| at the salon)?| a (?:person|human|staff member)| staff| the (?:team|salon))"
                r"(?: would be (?:great|fine|better|helpful)| is fine(?: then)?)"
                r"|(?:a (?:real |human )?person|someone (?:on staff|at the salon)|staff) would be (?:better|great|fine|helpful)"
            )
            # A caller can ask a different question first, then affirm the
            # exact transfer. Match a complete separate consent clause and
            # never treat a non-affirmative request for information as consent.
            for clause in re.split(r"[.!?;]+", reply):
                clause = re.sub(r"^(?:(?:uh+|um+|hmm+|well)[, .!]+)+", "", clause.strip())
                if re.fullmatch(
                    rf"{ordinary_affirmative}[, ]+(?:i guess )?(?:{transfer_action})(?:[, ]+(?:please|thank you|thanks))?",
                    clause,
                ):
                    return True
        # After a specific transfer question, "Yeah, please. I have to leave
        # and can't finish this today, so I need someone at the salon to
        # help" is an affirmative plus a reason for the handoff. Do not
        # confuse inability to finish email verification with refusal to
        # transfer. A bare staff question without a preceding yes still fails.
        if prior_offer and "?" in turns[-2][1] and "?" not in reply:
            first,*tail = re.split(r"[.!;]+", reply, maxsplit=1)
            reason = tail[0].strip() if tail else ""
            if (re.fullmatch(r"(?:yes|yeah|yep|yup|sure|okay|ok|absolutely|of course|go ahead|please do)(?:[, ]+(?:please|thanks|thank you|go ahead))*", first.strip())
                    and re.search(r"\b(?:can't|cannot) (?:finish|complete|access|get into) (?:this|it|verification|my email|the email|the link)\b", reason)
                    and re.search(r"\b(?:need|want|would like) (?:someone (?:at|from|on) (?:the salon|staff|the team)|a (?:person|human|staff member)|staff)(?: to help)?\b", reason)
                    and not re.search(r"\b(?:wait|hold off|maybe|not sure|instead|if|unless|don't|never|no)\b", reason)):
                return True
        for clause in re.split(r"[.!?;]+|,\s+(?=(?:so\s+)?(?:yeah|yes|ok|okay)[, ]+please\s+(?:connect|transfer)\s+me)", reply):
            # Ignore uncertainty about whether staff can help when the actual
            # request to connect is a separate, explicit clause. Do not accept
            # if the transfer request itself is hesitant, negated or conditional.
            if re.search(r"\b(?:no|not|never|don't|can't|cannot|won't|maybe|instead|wait|hold off|not sure|unless)\b",clause):
                continue
            direct_clause = re.search(direct,clause)
            explicit_after_offer = bool(prior_offer and re.search(r"\b(?:please|yes[, ]+please) (?:connect|transfer) me\b",clause))
            conditioned = re.search(r"\bif\b",clause)
            # "If staff have to handle it" refers to the explicit prior offer,
            # not to an unknown future event. The request itself is direct.
            known_staff_condition = explicit_after_offer and re.search(r"\bif staff have to handle it\b",clause)
            if (direct_clause or explicit_after_offer) and (not conditioned or known_staff_condition):
                return True
        if re.search(r"\b(?:no|not|never|don't|can't|cannot|won't|maybe|instead|wait|hold off|not sure|if|unless)\b",reply):return False
        if re.search(direct,reply):return True
        if len(turns)<2 or turns[-2][0]!="agent":return False
        q=turns[-2][1]
        if "?" not in q or not re.search(r"\b(?:connect(?:ing)?|transfer(?:ring)?|put you through|speak to|talk to)\b",q):return False
        reply=re.sub(r"^(?:(?:uh+|um+|hmm+|well)[, .!]+)+","",reply)
        return bool(re.match(r"^(?:yes|yeah|yep|yup|sure|ok(?:ay)?|absolutely|of course|please do|go ahead)\b",reply))
    except (KeyError,TypeError,ValueError,AttributeError):return False

def gate(api, claims, tool, payload):
    """Return (immediate result, safe payload). Never resolve model-supplied
    record references before the caller-specific policy has run."""
    if not active(claims):
        return None, payload
    if tool in AUTH_STATUS:
        return check(api, claims), payload
    if tool == "request-caller-verification":
        return start(api, claims, payload), payload
    if tool in {"transfer-call", "warm-escalation-transfer"}:
        sid = claims.get("inbound_payment_call")
        if not sid:
            return unavailable(), payload
        if not _transfer_consented(payload):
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
            if person:
                if not _same_target(api, payload, person, claims):
                    return unavailable(), payload
                view = {k: person.get(k) for k in ("id", "first_name", "last_name", "phone", "email")}
                view["name"] = " ".join(filter(None, [view["first_name"], view["last_name"]]))
                return {"ok": True, "found": True, "customer": view, "person": view,
                        "matches": [view], "count": 1, "status": "verified"}, payload
            # No name, email, notes, appointment or custom fields before auth.
            # The agent may use a caller-bound ID for an ordinary NEW booking.
            own, unique = _people(api, business, claims["inbound_payment_phone"])
            if not unique or (own and not _same_target(api, payload, own, claims)):
                return required(), payload
            if not own:
                if (_first(api, payload, *PERSON_KEYS, *EMAIL_KEYS, *NAME_KEYS) or
                        (_first(api, payload, *PHONE_KEYS) and _phone(_first(api, payload, *PHONE_KEYS)) != _phone(claims["inbound_payment_phone"]))):
                    return required(), payload
                return {"ok": True, "found": False, "customer": None, "person": None,
                        "matches": [], "count": 0}, payload
            view = {"id": own["id"]}
            return {"ok": True, "found": True, "person": view, "customer": view, "matches": [view],
                    "count": 1, "status": "authentication_required", "new_booking_only": True}, payload
        if tool in PERSON_CREATE or tool == "create-appointment":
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
                return None, payload
            target = _first(api, merged, "person_id")
            if not own or not target or str(target) != str(own["id"]):
                return unavailable(), payload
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
            # Never permit a caller-controlled JSON field to replace the
            # provider-supplied history.
            values["conversation_history"] = payload.get("conversation_history")
            writable = {"name", "full_name", "customer_name", "first_name", "last_name", "phone", "email", "customer_email", "customer_phone",
                        "street_address", "city", "state", "zip_code", "preferred_contact_method", "preferred_language", "best_time_to_contact",
                        "consent_sms", "do_not_call", "do_not_text", "source", "lead_source_detail", "special_instructions", "notes", "status", "tags"}
            if not any(k in writable or str(k).startswith("custom_") for k in values if k != "custom_fields_json"):
                return {"ok": False, "success": False, "status": "no_changes", "message": "No changes supplied. Do not use an update tool to look up records. No change was made."}, payload
            custom_keys = [k for k in values if str(k).startswith("custom_") and k != "custom_fields_json"]
            if custom_keys:
                schema = (api.supabase_admin.table("people_schema").select("field_key,label").eq("business_id", business["id"]).eq("is_active", True).execute().data or [])
                labels = {row.get("field_key"):row.get("label") for row in schema}
                custom_values = {k:values[k] for k in custom_keys}
                custom_values["conversation_history"] = payload.get("conversation_history")
                if any(k not in labels for k in custom_keys) or not _write_confirmed(custom_values, kind="custom", custom_labels=labels):
                    return _confirmation_required(), payload
            if any(values.get(k) for k in ("phone", "customer_phone", "email", "customer_email")):
                if not _write_confirmed(values, kind="contact"):
                    return _confirmation_required(), payload
            return None, {**payload, "people_id": person["id"], "person_id": person["id"]}
        if tool in APPOINTMENT_WRITE:
            aid = _first(api, payload, "appointment_id", "id")
            rows = (api.supabase_admin.table("appointments").select("id,date,time").eq("business_id", business["id"])
                    .eq("person_id", person["id"]).eq("id", aid).limit(1).execute().data or []) if aid else []
            if not rows:
                return unavailable(), payload
            if re.search(r"\bcancel(?:led|lation|ling)?\b", str(payload.get("notes") or "").lower()) and str(payload.get("status") or "").lower() != "cancelled":
                return {"ok": False, "status": "cancellation_status_required", "message": "Cancellation requires status=cancelled. No appointment was changed."}, payload
            if str(payload.get("status") or "").lower() == "cancelled" and not _write_confirmed(payload, kind="cancel", appointment=rows[0]):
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
