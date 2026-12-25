import pytest

from consult_ai.intake import IntakeError, brief_markdown, build_brief, normalise_form
from consult_ai.llm import LLMError
from consult_ai.proposal import build_proposal


def test_json_form_labels_are_mapped(form):
    f = normalise_form(form)
    assert f["contact_name"] == "Priya Shah"
    assert f["company"] == "Northbank Logistics"
    assert f["budget"] == "£3,000 - £5,000"
    assert "_note" not in f.get("notes", "")


def test_pasted_text_with_answers_over_several_lines():
    text = (
        "Name: Sam Lee\nCompany: Lee & Co\nWhat do you need help with?: Reporting takes\n"
        "two days every month.\nFavourite colour: blue\nBudget: £4k\n"
    )
    f = normalise_form(text)
    assert f["challenge"] == "Reporting takes two days every month. Favourite colour: blue"
    assert f["budget"] == "£4k"


def test_unknown_fields_are_kept_as_notes():
    f = normalise_form({"Name": "A B", "Company": "C", "Challenge": "x y z", "Referral": "LinkedIn"})
    assert f["notes"] == "Referral: LinkedIn"


def test_offline_brief(form, profile):
    b = build_brief(form, profile)
    assert b.recommended_service.key == "ops-diagnostic"
    assert b.budget_low == 3000 and b.budget_high == 5000
    assert b.timeline_weeks == 6
    assert b.fit.level == "strong"
    assert "Onboarding done in 1 week" in b.success_measures
    assert any("previous attempt" in r.lower() for r in b.risks)
    assert b.source == "offline"


def test_thin_form_gets_questions_not_guesses(profile):
    b = build_brief({"Name": "D O", "Company": "Harbour Dental", "Challenge": "we want to grow",
                     "Budget": "not sure", "Timeline": "ASAP"}, profile)
    assert b.budget_low is None and b.timeline_weeks is None
    assert b.fit.level == "weak"
    assert any("budget range" in q for q in b.missing_info)
    assert any("as soon as possible" in r for r in b.risks)


def test_missing_required_fields(profile):
    with pytest.raises(IntakeError, match="company, challenge"):
        build_brief({"Name": "Only A Name"}, profile)


def test_low_budget_is_flagged(form, profile):
    form["Budget range"] = "£1,000"
    b = build_brief(form, profile)
    assert b.fit.score < 70
    assert any("smaller first phase" in r for r in b.risks)


def test_model_output_is_used_but_numbers_stay_computed(form, profile, fake):
    p = fake({
        "problem": "Customer onboarding takes three weeks because data is re-keyed by hand.",
        "goals": ["Onboard in one week"], "current_state": "A CRM was tried and dropped.",
        "success_measures": ["Onboarding time"], "recommended_service_key": "ai-automation",
        "service_reasons": ["Most of the time goes on copying data"],
        "risks": ["Busy season starts in February"], "missing_info": ["Who owns the booking system?"],
    })
    b = build_brief(form, profile, p)
    assert b.source == "fake"
    assert b.recommended_service.name == "AI Workflow Pilot"
    assert b.budget_high == 5000  # from the form, not the model
    assert p.calls[0]["schema"]["properties"]["recommended_service_key"]["enum"] == [
        "ops-diagnostic", "ai-automation", "growth-strategy"]


@pytest.mark.parametrize("reply, error", [
    ({"recommended_service_key": "made-up"}, None),
    ({"problem": "", "recommended_service_key": "ai-automation"}, None),
    (None, LLMError("rate limited")),
])
def test_bad_model_output_falls_back(form, profile, fake, reply, error):
    b = build_brief(form, profile, fake(reply, error))
    assert b.source == "offline (model step failed)"
    assert b.recommended_service.key == "ops-diagnostic"


def test_proposal_prices_come_from_profile(form, profile):
    b = build_brief(form, profile)
    md = build_proposal(b, profile)
    assert "£2,500 (fixed fee, 50% at kick-off)" in md
    assert "### Discovery (week 1)" in md and "### Plan (week 3)" in md
    assert "About 3 weeks" in md


def test_proposal_flags_budget_and_timeline_gaps(form, profile):
    form["Budget range"] = "£3,000"
    form["Timeline"] = "4 weeks"
    form["What do you need help with?"] = "We want to grow revenue and fix pricing"
    b = build_brief(form, profile)
    md = build_proposal(b, profile)
    assert b.recommended_service.key == "growth-strategy"
    assert "above the budget you mentioned" in md
    assert "second phase" in md


def test_model_cannot_change_the_price(form, profile, fake):
    b = build_brief(form, profile)
    md = build_proposal(b, profile, fake({"understanding": "It costs £99.", "why_this_approach": "Cheap."}))
    assert "£2,500" in md  # investment section still from the profile
    assert "narrative: fake" in md


def test_brief_markdown(form, profile):
    md = brief_markdown(build_brief(form, profile), profile)
    assert "read as £3,000 to £5,000" in md
    assert "## Fit: strong" in md


@pytest.mark.parametrize("pasted", [
    "- Name: Jo Park\n- Company: Acme\n- Challenge: onboarding takes three weeks",
    "1. Name: Jo Park\n2. Company: Acme\n3. Challenge: onboarding takes three weeks",
    "**Name:** Jo Park\n**Company:** Acme\n**Challenge:** onboarding takes three weeks",
    "Name - Jo Park\nCompany – Acme\nChallenge — onboarding takes three weeks",
])
def test_pasted_forms_with_bullets_bold_or_dashes(pasted):
    from consult_ai.intake import normalise_form

    assert normalise_form(pasted) == {
        "contact_name": "Jo Park", "company": "Acme", "challenge": "onboarding takes three weeks",
    }


def test_budget_in_another_currency_is_not_compared(form, profile):
    form["Budget range"] = "PKR 500,000"
    b = build_brief(form, profile)
    assert b.budget_currency == "PKR"
    assert b.budget_low is None and b.budget_high is None
    assert "budget is in PKR, so it was not compared with your prices" in b.fit.reasons
    assert "stated budget covers the recommended service" not in b.fit.reasons
    assert any("PKR" in q for q in b.missing_info)
    assert not any("budget range" in q for q in b.missing_info)
    md = brief_markdown(b, profile)
    assert "PKR 500,000" in md and "read as" not in md


def test_budget_in_the_profile_currency_is_still_compared(form, profile):
    form["Budget range"] = "GBP 6,000"
    b = build_brief(form, profile)
    assert b.budget_currency is None
    assert b.budget_high == 6000
