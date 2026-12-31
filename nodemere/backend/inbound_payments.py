"""Inbound-only blind resend of an existing merchant payment link.

The caller number is signed at Twilio ingress, not selected by the model.
No payment information or account existence is returned to the caller.
"""
import json
import re
from hashlib import sha256
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, StrictBool

from .email_delivery_service import send_secure_link_email
from .outbound_payments import PaymentLookup, contact_digits, verify_caller_turns

NEUTRAL = {"status": "request_received"}


class InboundPaymentLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_email: EmailStr
    confirmed: StrictBool
    conversation_history: SecretStr = Field(max_length=512000)


def inbound_payment_claims(phone, call_sid):
    digits = contact_digits(phone)
    if not (7 <= len(digits) <= 15 and re.fullmatch(r"CA[0-9a-fA-F]{32}", str(call_sid or ""))):
        return {}
    return {"inbound_payment_call": str(call_sid), "inbound_payment_phone": digits}


def compatible_inbound_claims(api, payload, call_payload, business, activation_test_call):
    # The ElevenLabs initiation webhook can replace the original context.
    # Its caller fields alone are not authoritative: mark the claims as
    # candidates and require Twilio verification only if payment is requested.
    if (activation_test_call or not business or business.get("is_demo")
            or api.first_present(payload, "agent_id", "agentId") != api.elevenlabs_agent_id_inbound):
        return {}
    claims = inbound_payment_claims(call_payload.get("from_number"), call_payload.get("call_id"))
    called = contact_digits(call_payload.get("to_number"))
    if not claims or not called or called != contact_digits(api.get_business_forwarding_target_number(business)):
        return {}
    return {**claims, "inbound_payment_verify_twilio": True, "inbound_payment_called": called}


def _verify_compatible_call(api, claims, business):
    auth = api.get_twilio_auth_tuple()
    if not auth or not api.twilio_account_sid:
        return False
    sid = claims["inbound_payment_call"]
    response = api.requests.get(
        f"https://api.twilio.com/2010-04-01/Accounts/{api.twilio_account_sid}/Calls/{sid}.json",
        auth=auth, timeout=5,
    )
    response.raise_for_status()
    call = response.json()
    return (call.get("sid") == sid and call.get("account_sid") == api.twilio_account_sid
            and call.get("direction") == "inbound" and call.get("status") == "in-progress"
            and contact_digits(call.get("from")) == claims["inbound_payment_phone"]
            and contact_digits(call.get("to")) == claims.get("inbound_payment_called")
            and claims.get("inbound_payment_called") == contact_digits(api.get_business_forwarding_target_number(business)))


def _confirmed(payload):
    if not payload.confirmed:
        return False
    try:
        verify_caller_turns(PaymentLookup(customer_email=payload.customer_email,
                                         conversation_history=payload.conversation_history))
        history = json.loads(payload.conversation_history.get_secret_value())["entries"]
    except Exception:
        return False
    # Explicit confirmation must immediately follow the payment-link request.
    # Refuse any previous send attempt or contact-changing tool within this call.
    for entry in history:
        if not isinstance(entry, dict):
            return False
        for key in ("tool_requests", "tool_results"):
            for tool in entry.get(key) or []:
                if isinstance(tool, dict) and str(tool.get("tool_name") or "").replace("-", "_") in {
                    "send_payment_link", "inbound_send_payment_link", "inbound_update_person",
                    "update_person", "update_customer", "update_record", "create_person", "create_record"
                }:
                    return False
    turns = [(e.get("role"), e["message"].strip().casefold()) for e in history
             if isinstance(e.get("message"), str) and e.get("message").strip()
             and e.get("role") in {"agent", "user"}]
    if len(turns) < 2 or turns[-2][0] != "agent" or turns[-1][0] != "user":
        return False
    question, reply = turns[-2][1], turns[-1][1]
    # Match the actual final consent question, not an earlier explanation
    # followed by an unrelated question. Accept only an email on file.
    def final_question(text):
        return re.split(r"(?<=[.!])\s+(?=[a-z])", text.replace("’", "'"))[-1]

    def asks_for_link(text, *, allow_pronoun=False):
        q = final_question(text)
        explicit_destination = "email" in q and "on file" in q
        # In the short follow-up case only, the agent can state the single
        # on-file destination and payment-link type in the preceding sentence
        # of the same turn, then ask "Would you like me to send it?".
        short_destination = (allow_pronoun and "email" in text and "on file" in text
                             and "payment link" in text
                             and not re.search(r"\b(?:different|another|new) email\b", text))
        return bool("?" in q and (explicit_destination or short_destination)
                    and ("payment link" in q or (allow_pronoun and re.search(r"\b(?:send|request) it\b", q)))
                    and re.search(r"\b(?:would you like me to|do you want me to|can i|may i|shall i|should i|would you like to) (?:send|request)\b", q))

    direct_question = asks_for_link(question)
    # A caller can ask a brief process question after a complete link offer.
    # Permit the agent to say "send it" on the very next confirmation only
    # if that previous offer and intervening question are clearly about the
    # same payment link, with no destination change.
    contextual_question = False
    if not direct_question and len(turns) >= 4 and asks_for_link(question, allow_pronoun=True):
        r0, q0 = turns[-4]
        r1, u1 = turns[-3]
        contextual_question = (r0 == "agent" and r1 == "user" and asks_for_link(q0)
                               and "?" in u1 and re.search(r"\b(?:click|open|link|pay|payment|complete|owe|balance|invoice|amount)\b", u1)
                               and not re.search(r"\b(?:different|another|new|instead|don't|can't|wait|hold off)\b", u1))
    a = reply.replace("’", "'").strip()
    # Acknowledging the privacy limitation and planning to check the link
    # after receiving it is a benign statement, not a new payment condition.
    a = re.sub(r"\bi (?:get|understand|know) that it (?:might|may|will) not show what i owe,? so i(?:'ll| will) (?:just )?check when i open it\b", "i will open the link later", a)
    # An informational request for the neutral acknowledgement is not an
    # unresolved condition about sending a link.
    a = a.replace("tell me if the request was received", "tell me whether the request was received")
    if (not (direct_question or contextual_question)
            or "?" in a
            or re.search(r"\b(?:no|not|never|don't|can't|cannot|won't|wait|hold off|maybe|if|unless|instead|different|another|but|actually|new)\b", a)):
        return False
    # Allow ordinary affirmative consent and limited benign follow-up
    # statements about timing or the request acknowledgement. Never allow
    # arbitrary instructions, a different address, or another condition.
    a = re.sub(r"^(?:(?:uh+|um+|well)[,. !]+)+", "", a)
    ack = r"(?:yes|yeah|yep|yup|sure|okay|ok|absolutely|of course|please do|go ahead|send it|that works|that's fine|that'd be great|that would be great)"
    send = r"(?:go ahead and )?(?:just )?(?:send|request) (?:it|the (?:existing )?(?:secure )?payment link)(?: now)?(?: to (?:that email(?: address)?|the one on file|(?:the|my) email(?: address)? (?:already )?on file))?"
    later = r"(?:i'll|i will) (?:deal with it|take care of it|pay it|check my email|check my inbox|open the link|complete the payment) (?:after we hang up|after this call|later|tonight when i get home|tonight|when i get home)(?:,? though)?"
    purpose = r"i just (?:need|want) the (?:existing one|existing payment link|one from the reminder email)(?: for (?:that|the) missed payment)?"
    suffix = rf"(?:yes|yeah|yep|yup|sure|okay|ok|please|thank you|thanks|go ahead|that works|that's fine|that'd be great|that would be great|i already said yes|i'm good with that|{send}|{later}|{purpose}|let me know when (?:it's sent|it is sent|you've sent it|you send it)|(?:and )?tell me whether the request was received)"
    return re.fullmatch(rf"{ack}(?:[, .!;]+{suffix})*[.! ]*", a) is not None


def _same_email(value, email):
    return isinstance(value, str) and value.strip().casefold() == email.casefold()


def _stripe_link(value, host):
    if not isinstance(value, str):
        return False
    parsed = urlsplit(value)
    return parsed.scheme == "https" and parsed.netloc == host and bool(parsed.path)


def _matches_metadata(obj, person_id, owner, *, require_owner=True):
    meta = obj.get("metadata") or {}
    return (str(meta.get("person_id")) == person_id
            and (str(meta.get("user_id")) == owner if require_owner
                 else meta.get("user_id") in (None, "", owner)))


def _existing_link(api, person, owner, business_id, options):
    person_id, email = str(person["id"]), person["email"].strip()
    live = options["api_key"].startswith(("sk_live_", "rk_live_"))
    customer_id = person.get("stripe_customer_id")
    candidates = {}
    # Existing merchant checkout records with a customer binding; older
    # merchant rows may omit person_id, so use Stripe's customer-scoped list too.
    rows = (api.supabase.table("payments").select("stripe_session_id,amount,currency,metadata")
            .eq("user_id", owner).eq("business_id", business_id).eq("person_id", person_id)
            .eq("status", "pending").limit(21).execute().data or [])
    if len(rows) > 20:
        return None
    sessions = {}
    for row in rows:
        sid = row.get("stripe_session_id")
        if sid:
            session = api.stripe.checkout.Session.retrieve(sid, **options)
            if session.get("amount_total") == row.get("amount") and session.get("currency") == row.get("currency"):
                sessions[sid] = session

    customer_verified = False
    if customer_id:
        customer = api.stripe.Customer.retrieve(customer_id, **options)
        customer_verified = (not customer.get("deleted") and customer.get("id") == customer_id
                             and customer.get("livemode") is live and _same_email(customer.get("email"), email)
                             and _matches_metadata(customer, person_id, owner))
        if customer_verified:
            listed = api.stripe.checkout.Session.list(customer=customer_id, status="open", limit=21, **options)
            if listed.get("has_more") or len(listed.get("data", [])) > 20:
                return None
            for session in listed.get("data", []):
                sessions[session["id"]] = session
            invoices = api.stripe.Invoice.list(customer=customer_id, status="open", limit=21, **options)
            if invoices.get("has_more") or len(invoices.get("data", [])) > 20:
                return None
            for invoice in invoices.get("data", []):
                if (invoice.get("livemode") is live and invoice.get("customer") == customer_id
                        and invoice.get("status") == "open" and invoice.get("collection_method") == "send_invoice"
                        and invoice.get("amount_remaining", 0) > 0
                        and _same_email(invoice.get("customer_email"), email)
                        and _matches_metadata(invoice, person_id, owner, require_owner=False)
                        and _stripe_link(invoice.get("hosted_invoice_url"), "invoice.stripe.com")):
                    candidates[invoice["id"]] = invoice["hosted_invoice_url"]

    for session in sessions.values():
        session_customer = session.get("customer")
        session_email = session.get("customer_email") or (session.get("customer_details") or {}).get("email")
        recipient_ok = (_same_email(session_email, email) if session_email
                        else bool(customer_verified and session_customer == customer_id))
        if session_customer and (not customer_verified or session_customer != customer_id):
            recipient_ok = False
        if (session.get("livemode") is live and session.get("mode") == "payment"
                and session.get("status") == "open" and session.get("payment_status") == "unpaid"
                and not session.get("payment_intent") and session.get("amount_total", 0) > 0
                and recipient_ok and _matches_metadata(session, person_id, owner)
                and _stripe_link(session.get("url"), "checkout.stripe.com")):
            candidates[session["id"]] = session["url"]
    # Never let an unverified caller choose between invoices or learn they exist.
    return next(iter(candidates.items())) if len(candidates) == 1 else None


def handle_inbound_payment(api, claims, payload):
    """Always respond neutrally; even a successful email is not proof of payment."""
    owner, business_id = claims.get("sub"), claims.get("business_id")
    phone, call = claims.get("inbound_payment_phone"), claims.get("inbound_payment_call")
    if not all((owner, business_id, phone, call)) or not inbound_payment_claims(phone, call) or not _confirmed(payload):
        return NEUTRAL.copy()
    if api.demo.in_demo() or api.is_payment_test_mode():
        return NEUTRAL.copy()
    business = api.load_business_by_id(business_id) or {}
    if str(business.get("user_id")) != str(owner) or business.get("is_demo"):
        return NEUTRAL.copy()
    if claims.get("inbound_payment_verify_twilio") and not _verify_compatible_call(api, claims, business):
        return NEUTRAL.copy()
    api.require_payment_access(owner)
    person = api.lookup_person_record(phone_number=phone, business_id=business_id, user_id=owner)
    if not person:
        return NEUTRAL.copy()
    person = api.load_person_by_id_for_user(owner, person.get("id")) or {}
    email = str(person.get("email") or "").strip()
    if (not person.get("id") or str(person.get("business_id")) != str(business_id)
            or str(person.get("user_id")) != str(owner)
            or contact_digits(person.get("phone")) != phone
            or not _same_email(email, str(payload.customer_email))):
        return NEUTRAL.copy()
    options = api._get_connected_stripe_request_options(owner)
    if not options.get("api_key", "").startswith(("sk_live_", "rk_live_")):
        return NEUTRAL.copy()  # No real email from a sandbox or a demo.
    match = _existing_link(api, person, str(owner), str(business_id), options)
    if not match:
        return NEUTRAL.copy()
    link_id, url = match
    # The same payable object has one provider idempotency key; concurrent
    # calls or retries cannot send multiple emails during Resend's retention.
    key = sha256(f"{owner}|{business_id}|{person['id']}|{options['stripe_account']}|{link_id}".encode()).hexdigest()
    send_secure_link_email(kind="payment", recipient_email=email,
                           business_name=business.get("name") or "Your business",
                           secure_link=url, configuration=api._system_resend_configuration(),
                           idempotency_key="inbound-payment-" + key)
    return NEUTRAL.copy()
