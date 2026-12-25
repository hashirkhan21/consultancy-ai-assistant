"""Intake form -> structured client brief."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict, dataclass, field

from .config import ConsultantProfile, Service
from .llm import LLMError, Provider
from .textparse import currency_code, parse_budget, parse_weeks

log = logging.getLogger(__name__)

# Form tools label questions differently. Map the common wordings to one key.
FIELD_ALIASES = {
    "contact_name": ["name", "full name", "your name", "contact", "contact name"],
    "role": ["role", "job title", "title", "position", "your role"],
    "email": ["email", "email address", "e-mail"],
    "company": ["company", "company name", "organisation", "organization", "business"],
    "industry": ["industry", "sector", "what does your company do"],
    "company_size": ["company size", "team size", "employees", "number of employees", "size"],
    "challenge": [
        "challenge", "main challenge", "problem", "what do you need help with",
        "what's the problem", "what is the problem", "biggest challenge", "describe the challenge",
    ],
    "goals": ["goals", "goal", "objectives", "what does success look like", "desired outcome", "outcomes"],
    "tried": ["what have you tried", "tried before", "previous attempts", "what have you tried so far"],
    "budget": ["budget", "budget range", "investment", "approximate budget"],
    "timeline": ["timeline", "timeframe", "deadline", "when do you need this", "start date"],
    "decision_maker": [
        "decision maker", "who signs off", "who makes the decision", "who approves",
        "decision makers", "who else is involved",
    ],
    "notes": ["anything else", "other", "notes", "additional information", "comments"],
}
_ALIAS_LOOKUP = {a: key for key, aliases in FIELD_ALIASES.items() for a in aliases + [key]}

REQUIRED_FOR_BRIEF = ["contact_name", "company", "challenge"]


class IntakeError(ValueError):
    """The form is missing what a brief cannot be written without."""


def _norm_label(label: str) -> str:
    label = re.sub(r"[?*:]+$", "", label.strip().lower())
    return re.sub(r"\s+", " ", label.replace("_", " "))


def normalise_form(raw: dict | str) -> dict[str, str]:
    """Accept a JSON form export or pasted 'Question: answer' text."""
    if isinstance(raw, str):
        stripped = raw.strip()
        if stripped.startswith("{"):
            raw = json.loads(stripped)
        else:
            pairs, last = {}, None
            for line in stripped.splitlines():
                # Pasted from an email, Notion or a doc: "- Name: Jo", "1. Name: Jo",
                # "**Name:** Jo" and "Name - Jo" are the same answer as "Name: Jo".
                line = re.sub(r"^\s*(?:[-*•]|\d{1,2}[.)])\s+", "", line).replace("**", "")
                m = re.match(r"^\s*([^:]{2,60}?)\s*(?::|\s[-–—]\s)\s*(.*)$", line)
                if m and _norm_label(m.group(1)) in _ALIAS_LOOKUP:
                    last = m.group(1)
                    pairs[last] = m.group(2).strip()
                elif last and line.strip():
                    pairs[last] += " " + line.strip()  # answer runs over lines
            raw = pairs
    out: dict[str, str] = {}
    extra = []
    for label, value in raw.items():
        if value is None or str(label).startswith("_"):  # "_note" style comments
            continue
        if isinstance(value, list):
            value = "; ".join(str(v) for v in value)
        value = str(value).strip()
        if not value:
            continue
        key = _ALIAS_LOOKUP.get(_norm_label(str(label)))
        if key and key not in out:
            out[key] = value
        else:
            extra.append(f"{label}: {value}")
    if extra:
        out["notes"] = "; ".join(filter(None, [out.get("notes", "")] + extra))
    return out


@dataclass
class ServiceMatch:
    key: str
    name: str
    reasons: list[str]


@dataclass
class Fit:
    score: int
    level: str
    reasons: list[str]


@dataclass
class ClientBrief:
    contact_name: str
    role: str | None
    company: str
    industry: str | None
    company_size: str | None
    problem: str
    goals: list[str]
    current_state: str | None
    success_measures: list[str]
    budget_text: str | None
    budget_low: float | None
    budget_high: float | None
    timeline_text: str | None
    timeline_weeks: int | None
    decision_maker: str | None
    recommended_service: ServiceMatch
    fit: Fit
    risks: list[str] = field(default_factory=list)
    missing_info: list[str] = field(default_factory=list)
    source: str = "offline"
    # set when the budget is in another currency from the profile's prices
    budget_currency: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _split_list(text: str | None) -> list[str]:
    if not text:
        return []
    parts = re.split(r"\s*(?:\n|;|•|(?:^|\s)-\s|\d+[.)]\s)\s*", text)
    return [p.strip(" .,") for p in parts if p and len(p.strip(" .,")) > 2]


def match_service(text: str, profile: ConsultantProfile) -> tuple[Service, list[str]]:
    """Pick the service whose keywords appear most in the client's own words."""
    t = text.lower()
    best, best_hits = None, []
    for service in profile.services:
        hits = [k for k in service.keywords if re.search(rf"\b{re.escape(k)}\b", t)]
        if len(hits) > len(best_hits):
            best, best_hits = service, hits
    if best is None:
        return profile.services[0], []
    return best, best_hits


def _score_fit(form: dict, service: Service, low, high, weeks,
               other_currency: str | None = None) -> Fit:
    score, reasons = 50, []
    if other_currency:
        reasons.append(f"budget is in {other_currency}, so it was not compared with your prices")
    elif high is not None:
        if high < service.min_budget:
            score -= 25
            reasons.append(
                f"stated budget tops out below the usual minimum for {service.name}"
            )
        else:
            score += 20
            reasons.append("stated budget covers the recommended service")
    else:
        reasons.append("no budget given")
    if form.get("decision_maker"):
        score += 10
        reasons.append("decision maker named")
    if weeks is not None:
        if weeks >= service.total_weeks:
            score += 10
            reasons.append("timeline allows the full engagement")
        else:
            score -= 10
            reasons.append(
                f"timeline ({weeks} weeks) is shorter than the {service.total_weeks}-week plan"
            )
    if not form.get("goals"):
        score -= 10
        reasons.append("no goals stated")
    elif re.search(r"\d|%", form["goals"]):
        score += 10
        reasons.append("goals include a measurable target")
    score = max(0, min(100, score))
    level = "strong" if score >= 70 else "possible" if score >= 45 else "weak"
    return Fit(score=score, level=level, reasons=reasons)


def _missing_questions(form: dict, low, weeks, service_hits,
                       other_currency: str | None = None) -> list[str]:
    q = []
    if not form.get("goals"):
        q.append("What would a successful outcome look like in six months?")
    elif not re.search(r"\d|%", form["goals"]):
        q.append("Is there a number we can measure success against (hours, revenue, churn)?")
    if other_currency:
        q.append(f"The budget was given in {other_currency}; confirm the figure in your "
                 "own currency before quoting.")
    elif low is None:
        q.append("Is there a budget range you have in mind?")
    if weeks is None:
        q.append("Is there a date this needs to be finished by, and why that date?")
    if not form.get("decision_maker"):
        q.append("Who else will be involved in the decision?")
    if not form.get("tried"):
        q.append("What has already been tried, and what got in the way?")
    if not service_hits:
        q.append("Which part of the problem matters most? (no service was a clear match)")
    return q


def _risks(form: dict, service: Service, high, weeks) -> list[str]:
    risks = []
    if high is not None and high < service.min_budget:
        risks.append("Budget may not cover the full scope; consider a smaller first phase.")
    if weeks is not None and weeks < service.total_weeks:
        risks.append("Timeline is tight for the full plan; agree what can move to phase two.")
    tried = form.get("tried", "").lower()
    if re.search(r"didn'?t work|failed|stalled|gave up|no one used|went back to|abandoned", tried):
        risks.append("A previous attempt stalled; find out why before repeating the approach.")
    if re.search(r"\basap\b|urgent|immediately|right away", form.get("timeline", ""), re.I):
        risks.append("Wants to start as soon as possible; ask what is driving the date.")
    if not form.get("decision_maker"):
        risks.append("Decision maker unknown; the proposal may stall after it is sent.")
    return risks


def _other_currency(budget: str | None, profile: ConsultantProfile) -> str | None:
    """The budget's currency code when it differs from the one the profile prices in."""
    theirs = currency_code(budget)
    ours = currency_code(profile.currency_symbol)
    if theirs and ours and theirs != ours:
        return theirs
    return None


def build_brief_offline(form: dict, profile: ConsultantProfile) -> ClientBrief:
    missing = [k for k in REQUIRED_FOR_BRIEF if not form.get(k)]
    if missing:
        raise IntakeError(f"intake form is missing: {', '.join(missing)}")
    low, high, _ = parse_budget(form.get("budget"))
    other = _other_currency(form.get("budget"), profile)
    if other:
        low = high = None  # amounts in another currency are not comparable
    weeks = parse_weeks(form.get("timeline"))
    match_text = " ".join(form.get(k, "") for k in ("challenge", "goals", "tried", "notes"))
    service, hits = match_service(match_text, profile)
    reasons = [f"you mentioned: {', '.join(hits)}"] if hits else [
        "no clear keyword match; confirm the focus on the discovery call"
    ]
    goals = _split_list(form.get("goals"))
    return ClientBrief(
        contact_name=form["contact_name"],
        role=form.get("role"),
        company=form["company"],
        industry=form.get("industry"),
        company_size=form.get("company_size"),
        problem=form["challenge"].strip(),
        goals=goals,
        current_state=form.get("tried"),
        success_measures=[g for g in goals if re.search(r"\d|%", g)],
        budget_text=form.get("budget"),
        budget_low=low,
        budget_high=high,
        timeline_text=form.get("timeline"),
        timeline_weeks=weeks,
        decision_maker=form.get("decision_maker"),
        recommended_service=ServiceMatch(service.key, service.name, reasons),
        fit=_score_fit(form, service, low, high, weeks, other),
        risks=_risks(form, service, high, weeks),
        missing_info=_missing_questions(form, low, weeks, hits, other),
        budget_currency=other,
    )


BRIEF_SYSTEM = (
    "You help a solo consultant prepare for a new client. Read the intake form "
    "and extract only what the client actually wrote. Do not invent facts, "
    "numbers or names. Pick the one service from the list that best fits the "
    "client's problem. Risks and missing_info are short, specific sentences."
)


def brief_schema(profile: ConsultantProfile) -> dict:
    str_list = {"type": "array", "items": {"type": "string"}}
    return {
        "type": "object",
        "properties": {
            "problem": {"type": "string"},
            "goals": str_list,
            "current_state": {"type": "string"},
            "success_measures": str_list,
            "recommended_service_key": {
                "type": "string",
                "enum": [s.key for s in profile.services],
            },
            "service_reasons": str_list,
            "risks": str_list,
            "missing_info": str_list,
        },
        "required": [
            "problem", "goals", "current_state", "success_measures",
            "recommended_service_key", "service_reasons", "risks", "missing_info",
        ],
        "additionalProperties": False,
    }


def _clean_list(value, limit: int = 8) -> list[str]:
    if not isinstance(value, list):
        raise LLMError("expected a list of strings")
    return [str(v).strip() for v in value if str(v).strip()][:limit]


def build_brief(form_raw: dict | str, profile: ConsultantProfile,
                provider: Provider | None = None) -> ClientBrief:
    """Build a brief. With a provider, the model reads the free text and the
    code still computes budget, timeline and fit, so numbers stay traceable."""
    form = normalise_form(form_raw)
    brief = build_brief_offline(form, profile)
    if provider is None:
        return brief

    services = "\n".join(f"- {s.key}: {s.name}. {s.summary}" for s in profile.services)
    form_text = "\n".join(f"{k}: {v}" for k, v in form.items())
    try:
        data = provider.complete_json(
            BRIEF_SYSTEM,
            f"Services I offer:\n{services}\n\nIntake form:\n{form_text}",
            brief_schema(profile),
        )
        service = profile.service(str(data.get("recommended_service_key")))
        if service is None:
            raise LLMError("model picked a service that is not in the profile")
        problem = str(data.get("problem", "")).strip()
        if not problem:
            raise LLMError("model returned an empty problem statement")
        brief.problem = problem
        brief.goals = _clean_list(data["goals"]) or brief.goals
        brief.current_state = str(data.get("current_state") or "").strip() or brief.current_state
        brief.success_measures = _clean_list(data["success_measures"])
        brief.recommended_service = ServiceMatch(
            service.key, service.name, _clean_list(data["service_reasons"], 4)
        )
        brief.fit = _score_fit(form, service, brief.budget_low, brief.budget_high,
                               brief.timeline_weeks, brief.budget_currency)
        brief.risks = _clean_list(data["risks"])
        brief.missing_info = _clean_list(data["missing_info"])
        brief.source = provider.name
    except (LLMError, KeyError, TypeError) as exc:
        log.warning("model step failed, keeping the offline brief: %s", exc)
        brief.source = "offline (model step failed)"
    return brief


def brief_markdown(brief: ClientBrief, profile: ConsultantProfile) -> str:
    cur = profile.currency_symbol
    lines = [
        f"# Client brief: {brief.company}",
        "",
        f"**Contact:** {brief.contact_name}" + (f", {brief.role}" if brief.role else ""),
    ]
    if brief.industry or brief.company_size:
        lines.append(
            "**Company:** " + ", ".join(x for x in (brief.industry, brief.company_size) if x)
        )
    lines += ["", "## The problem", brief.problem, ""]
    if brief.goals:
        lines += ["## Goals"] + [f"- {g}" for g in brief.goals] + [""]
    if brief.current_state:
        lines += ["## Tried so far", brief.current_state, ""]
    budget = brief.budget_text or "not given"
    if brief.budget_low is not None:
        rng = (f"{cur}{brief.budget_low:,.0f}" if brief.budget_low == brief.budget_high
               else f"{cur}{brief.budget_low:,.0f} to {cur}{brief.budget_high:,.0f}")
        budget += f" (read as {rng})"
    lines += [
        "## Constraints",
        f"- **Budget:** {budget}",
        f"- **Timeline:** {brief.timeline_text or 'not given'}",
        f"- **Decision maker:** {brief.decision_maker or 'not given'}",
        "",
        "## Recommended service",
        f"**{brief.recommended_service.name}**",
    ] + [f"- {r}" for r in brief.recommended_service.reasons] + [
        "",
        f"## Fit: {brief.fit.level} ({brief.fit.score}/100)",
    ] + [f"- {r}" for r in brief.fit.reasons] + [""]
    if brief.risks:
        lines += ["## Risks"] + [f"- {r}" for r in brief.risks] + [""]
    if brief.missing_info:
        lines += ["## Ask on the discovery call"] + [f"- {q}" for q in brief.missing_info] + [""]
    lines.append(f"_Extraction: {brief.source}_")
    return "\n".join(lines) + "\n"
