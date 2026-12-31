from backend.demo_knowledge import BRIEF_SECTIONS, render_knowledge


def fact(area, field, value, entity="", origins=None, variant=""):
    return dict(area=area, field=field, value=value, entity=entity, variant=variant, origins=origins or ["researched"])


def test_brief_sections_and_grounded_faq_and_policy_format():
    evidence = [
        fact("identity", "name", "Example Studio"), fact("about", "history", "Founded in 1998"),
        fact("about", "specialties", "Color correction and cuts"), fact("about", "customer_types", "Adults and children"),
        fact("about", "service_area", "Downtown neighborhood"), fact("about", "operations", "By appointment"),
        fact("about", "credentials", "Licensed cosmetologists"), fact("about", "languages", "Spanish and English"),
        fact("policies", "cancellation", "Give 24 hours notice"), fact("policies", "deposit", "A deposit is required"),
        fact("faqs", "answer", "Give 24 hours notice", "Can I cancel?"),
        fact("faqs", "answer", "By appointment", "Do I need an appointment?"),
        fact("services", "duration", "45 minutes", "Haircut"), fact("services", "duration", "45 minutes", "Trim"),
        fact("services", "requirements", "Patch test 48 hours in advance", "Color"),
        fact("services", "description", "Made-up claim", "Color", origins=["fictional"]),
    ]
    profile = {"name": "Example Studio"}
    assert render_knowledge(evidence, profile) == []
    assert all(f"{section}:\n\n" in profile["about_us"] for section in BRIEF_SECTIONS)
    assert profile["policies"].count("Q:") == profile["policies"].count("A:") == 2
    assert "Give 24 hours notice" not in profile["faq"] and "By appointment" not in profile["faq"]
    assert profile["faq"].count("45 minutes") == 1 and "Haircut; Trim" in profile["faq"]
    assert "Patch test 48 hours" in profile["faq"] and "Made-up claim" not in profile["faq"]
    assert all(row["origins"] == ["researched"] for row in evidence if row.get("origin_area"))


def test_sparse_source_warns_without_placeholders_and_uses_no_fiction():
    profile = {"name": "Example Studio"}
    evidence = [fact("identity", "name", "Example Studio")]
    missing = render_knowledge(evidence, profile)
    assert "Story" in missing and "Licenses & Credentials" in missing
    assert profile["faq"] == "" and "[" not in profile["about_us"]
