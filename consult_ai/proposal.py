"""Client brief -> draft proposal (Markdown), ready for the consultant to edit.

Service names, phases, weeks and the price come from the consultant profile.
A model, if configured, only rewrites the two narrative paragraphs.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta

from .config import ConsultantProfile
from .intake import ClientBrief
from .llm import LLMError, Provider

log = logging.getLogger(__name__)

NARRATIVE_SYSTEM = (
    "You write the opening of a consulting proposal in British English, in the "
    "consultant's voice (first person, plain words, no hype). Use only facts in "
    "the brief. Never mention prices, dates or numbers that are not in the brief."
)
NARRATIVE_SCHEMA = {
    "type": "object",
    "properties": {
        "understanding": {"type": "string"},
        "why_this_approach": {"type": "string"},
    },
    "required": ["understanding", "why_this_approach"],
    "additionalProperties": False,
}


def _lower_first(text: str) -> str:
    # keep acronyms and names ("CRM", "Priya") as they are
    if len(text) > 1 and text[0].isupper() and not text[1].isupper():
        return text[0].lower() + text[1:]
    return text


def _join(items: list[str]) -> str:
    items = [_lower_first(i.rstrip(".")) for i in items]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _offline_narrative(brief: ClientBrief, service_name: str, service_summary: str) -> tuple[str, str]:
    understanding = (
        f"From your intake form, this is the situation at {brief.company}: "
        f"{brief.problem.rstrip('.')}."
    )
    if brief.current_state:
        understanding += f" What has been tried so far: {_lower_first(brief.current_state.rstrip('.'))}."
    if brief.goals:
        understanding += f" The aim is {_join(brief.goals[:3])}."
    why = (
        f"I recommend the {service_name} because {_lower_first(service_summary.rstrip('.'))}. "
        "Each phase ends with something you can use, so you can stop after any phase "
        "and keep what has been delivered."
    )
    return understanding, why


def build_proposal(brief: ClientBrief, profile: ConsultantProfile,
                   provider: Provider | None = None, today: date | None = None) -> str:
    today = today or date.today()
    service = profile.service(brief.recommended_service.key)
    if service is None:  # brief was edited by hand to an unknown key
        raise ValueError(f"service '{brief.recommended_service.key}' is not in the profile")

    understanding, why = _offline_narrative(brief, service.name, service.summary)
    source = "template"
    if provider is not None:
        try:
            data = provider.complete_json(
                NARRATIVE_SYSTEM,
                "Brief:\n" + brief_to_prompt(brief) + f"\n\nRecommended service: {service.name}. "
                f"{service.summary}\nWrite 'understanding' (2-3 sentences that show I "
                "understood their situation) and 'why_this_approach' (2-3 sentences).",
                NARRATIVE_SCHEMA,
            )
            u, w = str(data["understanding"]).strip(), str(data["why_this_approach"]).strip()
            if not u or not w:
                raise LLMError("empty narrative")
            understanding, why, source = u, w, provider.name
        except (LLMError, KeyError, TypeError) as exc:
            log.warning("model step failed, using the template narrative: %s", exc)

    cur = profile.currency_symbol
    first_name = brief.contact_name.split()[0]
    out = [
        f"# Proposal: {service.name} for {brief.company}",
        "",
        f"Prepared for {brief.contact_name}" + (f", {brief.role}" if brief.role else "")
        + f" | {profile.business} | {today:%d %B %Y}",
        "",
        "> DRAFT for review. Check every section before sending.",
        "",
        "## Your situation",
        understanding,
        "",
        "## What success looks like",
    ]
    out += [f"- {g}" for g in brief.goals] or ["- To be agreed on our first call."]
    out += ["", "## My approach", why, ""]
    start_week = 1
    for phase in service.phases:
        end_week = start_week + phase.weeks - 1
        weeks = f"week {start_week}" if phase.weeks == 1 else f"weeks {start_week}-{end_week}"
        out.append(f"### {phase.name} ({weeks})")
        out += [f"- {d}" for d in phase.deliverables]
        out.append("")
        start_week = end_week + 1
    out += [
        "## Timeline",
        f"About {service.total_weeks} weeks from the start date we agree.",
    ]
    if brief.timeline_weeks is not None and brief.timeline_weeks < service.total_weeks:
        out.append(
            f"You mentioned {brief.timeline_text}. To fit that, we could agree which "
            "deliverables move to a second phase. [confirm with client]"
        )
    out += [
        "",
        "## Investment",
        f"{cur}{service.price:,.0f} ({service.price_note}).",
    ]
    if brief.budget_high is not None and brief.budget_high < service.price:
        out.append(
            f"This is above the budget you mentioned ({brief.budget_text}). A smaller first "
            "phase is possible. [decide before sending]"
        )
    valid_until = today + timedelta(days=profile.proposal_valid_days)
    out += [
        "",
        "## Next steps",
        f"1. {first_name}, reply with any changes to scope or timing.",
        "2. We agree a start date and I send the agreement.",
        "3. Kick-off call in the first week.",
        "",
        f"This proposal is valid until {valid_until:%d %B %Y}.",
        "",
    ]
    if brief.missing_info:
        out += ["## Before sending: open questions (delete this section)"]
        out += [f"- {q}" for q in brief.missing_info] + [""]
    out.append(f"<!-- narrative: {source}; brief extraction: {brief.source} -->")
    return "\n".join(out) + "\n"


def brief_to_prompt(brief: ClientBrief) -> str:
    parts = [
        f"Company: {brief.company}",
        f"Contact: {brief.contact_name}",
        f"Problem: {brief.problem}",
        "Goals: " + "; ".join(brief.goals),
    ]
    if brief.current_state:
        parts.append(f"Tried so far: {brief.current_state}")
    if brief.timeline_text:
        parts.append(f"Timeline: {brief.timeline_text}")
    return "\n".join(parts)
