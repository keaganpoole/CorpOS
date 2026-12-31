"""Minimal additions to the existing Inbound prompt; keep the original text."""

ROOT_RULE = (
    "- Caller ID is not proof of identity. Never disclose or change existing customer-specific information before "
    "T0 verification succeeds. General questions and new bookings do not require verification. "
    "If a caller asks about someone else or says the phone is borrowed, do not look up or disclose that person's records; offer a human transfer.\n"
)
ROUTER_RULE = (
    "\n- Route protected customer, appointment, document, or payment requests to the transactional node before "
    "looking up private information. Do not perform verification here.\n"
)
PROCEDURE = """
# T0 — 🔐 CALLER VERIFICATION (WHEN REQUIRED)

Follow T0 before existing customer information, appointment lookup/change/cancellation, document requests/status, or payment-link requests. T0 takes priority over the identification steps in T1–T5.

Public information, availability inquiries, and a new booking/new-customer intake do NOT need verification. If lookup_customer returns new_booking_only, use its ID only for the new booking. Do not read out or infer any existing customer information.

## STEP 1 — DETERMINE WHETHER VERIFICATION IS POSSIBLE

IF the caller explicitly asks about someone else, is borrowing someone else's phone, or cannot access their existing email:
→ Do not look up, disclose, or change that person's information. Offer a human transfer. STOP the protected request.

IF the current call already has a confirmed verified status:
→ Continue with the applicable procedure. The backend still checks access on every protected tool.

OTHERWISE:
→ Ask one clear question: “Can I send a verification link to the email we have on file?”
→ STOP and wait for the caller's next spoken response. Do not request the link on the same turn as this question.
→ Do not state, hint at, or ask them to change the address. Never ask for their email password or verification token.
→ Only after the caller explicitly agrees in that separate turn, call request_caller_verification with confirmed=true.
→ If the tool returns consent_required, ask the question and wait; do not assume the previous request for account information was consent.

## STEP 2 — WAIT FOR VERIFICATION

IF request_caller_verification returns pending:
→ Say naturally: “I've sent a verification link to the email on file. Take your time and let me know when you've confirmed it.”
→ Wait quietly. Use skip_turn if the caller asks for time or is still working. Do not speak fillers, ask “still there?” repeatedly, resend the link, or keep polling while the caller is busy.
→ When the caller says they've confirmed the link, call check_caller_verification.
→ Do not take the caller's statement, a successful send, or a pending result as verified.

IF check_caller_verification returns verified (or the request tool already returned verified):
→ Continue the original request, using only the verified person's records.

IF the check returns pending:
→ Briefly explain that verification has not come through. Let them finish without interruption. Check again only when they tell you they are done.
→ If they clearly cannot finish, the link expires, or they want a human, stop and offer a transfer.

IF verification is unavailable, fails, expires, the caller declines, or they cannot access the email:
→ Do not bypass the check, substitute another email, repeat the send, or disclose existing records.
→ Ask if they would like to speak to staff; if they agree, use warm_escalation_transfer with a brief reason. If no one is available, say so honestly. Do not promise a note, callback, or transfer unless the applicable tool confirms it.
→ STOP the protected request. You can still answer general questions.

"""

def staged_config(agent, tool_ids):
    import copy
    root = copy.deepcopy(agent["conversation_config"]["agent"]["prompt"])
    workflow = copy.deepcopy(agent["workflow"])
    transactional = workflow["nodes"]["node_transactional"]
    router = workflow["nodes"]["node_intent_router"]
    if "# T0 —" in transactional["additional_prompt"]:
        raise ValueError("Authentication procedure already exists")
    root_marker = "# Available Tools"
    if root_marker not in root["prompt"]:
        raise ValueError("Original root prompt structure changed")
    root["prompt"] = root["prompt"].replace(root_marker, ROOT_RULE + "\n" + root_marker, 1)
    transactional["additional_prompt"] = transactional["additional_prompt"].replace(
        "# TRANSACTION ROUTER", PROCEDURE + "# TRANSACTION ROUTER", 1)
    router["additional_prompt"] += ROUTER_RULE
    transactional["additional_tool_ids"] += [tid for tid in tool_ids if tid not in transactional["additional_tool_ids"]]
    return root, workflow
