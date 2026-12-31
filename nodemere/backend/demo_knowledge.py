"""Render reviewed demo research into the existing Knowledge Base text format.

Never infer unsupported business facts. Derived FAQ/brief entries carry the exact
source provenance so customer import can still exclude fictional material.
"""
from collections import defaultdict
from .demo_research_facts import folded

BRIEF_SECTIONS = ("Story", "Identity", "What We Do", "Who We Serve", "Service Area", "Operations", "Licenses & Credentials", "Extra Context")
ABOUT_SECTIONS = {
    "history": "Story", "founding": "Story", "ownership": "Identity", "identity": "Identity",
    "specialties": "What We Do", "services_overview": "What We Do", "customer_types": "Who We Serve",
    "service_area": "Service Area", "operations": "Operations", "credentials": "Licenses & Credentials",
    "experience": "Extra Context", "accessibility": "Extra Context", "languages": "Extra Context",
    "additional_context": "Extra Context", "mission": "Identity",
}
REAL = {"researched", "user-provided", "user-confirmed"}
MAX_TEXT = 40000  # Existing Knowledge Base editor limit, not a research spending limit.

POLICY_QUESTIONS = {
    "cancellation": "What is the cancellation policy?", "rescheduling": "What is the rescheduling policy?",
    "deposit": "What are the deposit requirements?", "refund": "What is the refund policy?",
    "lateness": "What happens if a customer arrives late?", "no_show": "What is the no-show policy?",
    "payment": "What are the payment requirements?", "consultation": "When is a consultation required?",
    "restrictions": "What restrictions apply?", "emergency": "How are emergencies handled?",
    "repeat_cancellation": "What happens after repeated cancellations?", "booking_rules": "What are the booking rules?",
    "location_requirements": "What location requirements apply?", "escalation_hours": "When is escalation available?",
}


def real(row):
    origins = set(row.get("origins", ()))
    return bool(origins) and origins <= REAL


def bounded_join(blocks):
    result = []
    length = 0
    for block in blocks:
        if length + len(block) + (2 if result else 0) > MAX_TEXT:
            break  # Never cut an answer or section in half.
        result.append(block)
        length += len(block) + (2 if len(result) > 1 else 0)
    return "\n\n".join(result)


def qa(question, answer):
    return f"Q: {question.strip().rstrip('?')}?\nA: {answer.strip()}"


def distinct_rows(rows):
    seen = set()
    for row in rows:
        key = folded(row.get("value"))
        if key and key not in seen:
            seen.add(key)
            yield row


def render_policies(rows, fallback=None):
    blocks = []
    for row in distinct_rows(rows):
        field = row["field"]
        title = row.get("entity", "").strip()
        question = POLICY_QUESTIONS.get(field) or (f"What is the policy for {title}" if title else "What other business rules apply")
        if title and field in POLICY_QUESTIONS and folded(title) not in folded(field):
            question = question.rstrip("?") + f" ({title})?"
        blocks.append(qa(question, row["value"]))
    if fallback:
        blocks.append(qa(POLICY_QUESTIONS["cancellation"], fallback))
    return bounded_join(blocks)


def render_knowledge(evidence, profile, fallback_policy=None):
    # Snapshot the reviewed evidence; append only traceable derived observations.
    source = list(evidence)
    derived = []
    sections = defaultdict(list)
    used = set()

    def add(section, row, text=None, *, derived_field=None):
        value = str(text if text is not None else row.get("value", "")).strip()
        key = folded(value)
        if not key or key in used:
            return
        used.add(key)
        sections[section].append(value)
        if derived_field:
            derived.append({**row, "area": "about", "field": derived_field, "value": value,
                            "origin_area": row["area"], "origin_field": row["field"]})

    for row in source:
        if row["area"] == "about":
            add(ABOUT_SECTIONS.get(row["field"], "Extra Context"), row)
        elif row["area"] == "identity" and real(row):
            if row["field"] == "name":
                add("Identity", row, f"Business name: {profile.get('name') or row['value']}", derived_field="identity")
            elif row["field"] in {"industry", "subindustry"}:
                add("Identity", row, f"Business type: {row['value']}", derived_field="identity")
            elif row["field"] in {"city", "state"}:
                add("Service Area", row, f"Location {row['field']}: {row['value']}", derived_field="service_area")
        elif row["area"] == "services" and row["field"] == "category" and real(row):
            add("What We Do", row, f"Service category: {row['value']}", derived_field="services_overview")

    # With no published company-level overview, use verified service names as a
    # concise factual description rather than guessing how or whom they serve.
    if not sections["What We Do"]:
        for row in distinct_rows(r for r in source if r["area"] == "services" and r["field"] == "name" and real(r)):
            add("What We Do", row, f"Offers {row['value']}", derived_field="services_overview")
    brief = bounded_join(f"{label}:\n\n" + "\n\n".join(sections[label]) for label in BRIEF_SECTIONS if sections[label])
    policy_rows = [r for r in source if r["area"] == "policies" or r["area"] == "operations" and r["field"] not in {"weekly_hours", "inbound_hours", "outbound_hours", "closures", "exceptions"}]
    policies = render_policies(policy_rows, fallback_policy)
    known = folded(brief + " " + policies)
    questions, answers = set(), set()
    faq_blocks = []

    def add_faq(question, answer, row, *, generated=False):
        q, a = folded(question), folded(answer)
        if not q or not a or q in questions or a in answers or a in known:
            return
        # Policy questions are already answered in their own tab when evidence exists.
        policy_terms = {"cancellation": ("cancel", "cancellation"), "deposit": ("deposit",), "refund": ("refund",),
                        "lateness": ("late", "lateness"), "no_show": ("no show",), "rescheduling": ("reschedule", "rescheduling")}
        if any(any(term in q.split() or term in q for term in policy_terms.get(r["field"], ())) for r in policy_rows):
            return
        questions.add(q); answers.add(a)
        faq_blocks.append(qa(question, answer))
        if generated:
            derived.append({**row, "area": "faqs", "field": "answer", "entity": question, "value": answer,
                            "origin_area": row["area"], "origin_field": row["field"]})

    for row in source:
        if row["area"] == "faqs":
            add_faq(row["entity"], row["value"], row)
    # Turn nonredundant reviewed service facts into actionable caller questions.
    # Group identical answers across service variations rather than duplicating FAQs.
    groups = defaultdict(list)
    for row in source:
        if row["area"] == "services" and row["field"] in {"duration", "requirements", "booking_guidance", "description"} and real(row):
            groups[(row["field"], folded(row["value"]))].append(row)
    for (field, _), rows in groups.items():
        names = list(dict.fromkeys((r["entity"] + (f" ({r['variant']})" if r.get("variant") else "")).strip() for r in rows))
        if not names or not names[0]: continue
        name = "; ".join(names)
        question = {"duration": f"How long does an appointment for {name} take?", "requirements": f"What should I know before booking {name}?",
                    "booking_guidance": f"How should I book {name}?", "description": f"What does {name} involve?"}[field]
        add_faq(question, rows[0]["value"], rows[0], generated=True)
    # Do not mark a fact as imported if there was no room in the rendered document.
    faq = bounded_join(faq_blocks)
    profile.update(about_us=brief, policies=policies, faq=faq)
    evidence.extend(row for row in derived if folded(row["value"]) in folded(brief if row["area"] == "about" else faq))
    return [label for label in BRIEF_SECTIONS if not sections[label]]
