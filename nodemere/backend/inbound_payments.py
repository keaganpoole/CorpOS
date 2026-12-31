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
        return bool("?" in q and not re.search(r"\b(?:different|another|new|other) (?:email|address)\b|\binstead of\b", q)
                    and (explicit_destination or short_destination)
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
    # A full same-turn description can also disambiguate "send it" when
    # repeated after an informational question. The preceding caller turn
    # must not request a changed recipient, unrelated action or withdrawal.
    if not direct_question and not contextual_question and len(turns) >= 3 and asks_for_link(question, allow_pronoun=True):
        prev_role, prev_reply = turns[-3]
        contextual_question = (
            prev_role == "user" and "payment link" in question and "email" in question and "on file" in question
            and not re.search(r"\b(?:different|another|new (?:email|address)|instead|don't|can't|wait|hold off|change (?:my|the) email|cancel)\b", prev_reply)
        )
    a = reply.replace("\u2019", "'").strip()
    # An explicit agreement may carry a separate acknowledgement, a timing
    # plan, or a restriction that is already inherent in blind resend. Parse
    # those as benign context, not a new action. Still fail closed for
    # unresolved questions about payment itself, withdrawal, redirection,
    # contact changes or any other instruction.
    a = re.sub(r"\bi (?:get|understand|know) that it (?:might|may|will) not show what i owe,? so i(?:'ll| will) (?:just )?check when i open it\b", "i will open the link later", a)
    a = a.replace("tell me if the request was received", "tell me whether the request was received")
    # Only these delivery-acknowledgement questions are nonconditional.
    # A question about the actual charge, amount, recipient or next action
    # must be answered before a new confirmation.
    a = re.sub(
        r"\b(?:can|could|would) you (?:just )?(?:tell me|let me know)(?: know)? (?:when|whether|if) (?:it(?:'s| is) sent|the request was received)(?: so i know (?:to look|when to check(?: my email)?))?\s*\?",
        "tell me whether the request was received", a,
    )
    # "Only the existing link" and "no new charge" do not change the
    # operation being authorized: this endpoint can neither create a link
    # nor charge the caller. Normalize only the explicit safe restriction,
    # not arbitrary "if", "but" or negative phrases.
    safe_existing = (
        r"\b(?:but )?(?:just|only) the existing (?:secure )?(?:payment )?link(?: (?:if|assuming) (?:there is one|it's already available|one exists))?\b",
        r"\b(?:but )?only if there(?:'s| is) (?:already )?one\b",
        r"\bif there(?:'s| is) not one already,? i don't need a new one\b",
        r"\bi don't want (?:anything new charged|a new charge(?: made)?|to be charged again)\b",
    )
    # A caller can distinguish an existing link from buying/paying again.
    a = re.sub(r"\b(?:just|only) the existing (?:payment )?link,? not a new (?:payment|charge|link|one)\b",
               "i only want the existing link", a)
    for pattern in safe_existing:
        a = re.sub(pattern, "i only want the existing link", a)
    if (not (direct_question or contextual_question)
            or "?" in a
            or re.search(r"\b(?:no|not|never|don't|can't|cannot|won't|wait|hold off|maybe|if|unless|instead|different|another|but|actually|new)\b", a)):
        return False
    a = re.sub(r"^(?:(?:uh+|um+|hmm+|well)[,. !]+)+", "", a)
    # Recognize a definite affirmative core and bounded, independently safe
    # continuations. Constrain the action and destination; do not interpret
    # arbitrary trailing instructions as approval.
    ack = r"(?:yes|yeah|yep|yup|sure|okay|ok|absolutely|of course|please do|go ahead|send it|that works|that's fine|that'd be great|that would be great)"
    link = r"(?:it|that one|the (?:existing )?(?:secure )?payment link)"
    destination = r"(?:that email(?: address)?|the one (?:you have )?on file|(?:the|my) email(?: address)? (?:already )?on file)"
    send = rf"(?:go ahead and )?(?:just )?(?:send|request) {link}(?: now)?(?: to {destination})?"
    later = (r"(?:then )?(?:i'll|i will) (?:just )?(?:deal with it|take care of it|pay it|check (?:my email|my inbox|for it)|look (?:at it|for it)|open the link|complete the payment)"
             r"(?: (?:after (?:we hang up|this call|work|my shift|lunch|dinner|breakfast)|later(?: today| on| this (?:morning|afternoon|evening))?|tonight|tomorrow|this (?:morning|afternoon|evening|weekend)|in (?:a bit|a little while|an hour)|(?:when|once) (?:i get home|i'm home|i finish work|i get off work|i'm back at my computer|i get to my computer)|tonight when i get home|tomorrow when i'm home|tomorrow when i get home))?(?:,? though)?")
    purpose = r"i (?:just|only) (?:need|want) the (?:existing one|existing (?:payment )?link|one from the reminder email)(?: for (?:that|the) missed payment)?"
    reference = r"the (?:payment )?link that was already requested"
    suffix = rf"(?:{ack}|please|thank you|thanks|i already said yes|i'm good with that|i accept that|that's what i was hoping for|{send}|{later}|{purpose}|{reference}|let me know when (?:it's sent|it is sent|you've sent it|you send it)|(?:and )?tell me whether the request was received)"
    # Split at natural punctuation without requiring every benign clause to
    # be a literal pre-enumerated combined sentence.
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
