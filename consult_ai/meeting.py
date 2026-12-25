"""Meeting notes -> decisions, action items, open questions, follow-up email."""

from __future__ import annotations

import csv
import io
import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import date

from .config import ConsultantProfile
from .llm import LLMError, Provider
from .textparse import parse_due

log = logging.getLogger(__name__)

HEADER_KEYS = {
    "meeting": "title", "title": "title", "subject": "title",
    "date": "date",
    "attendees": "attendees", "participants": "attendees", "present": "attendees",
    "client contact": "client_contact", "client": "client_contact",
}
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])?\s*(?:\[\s?\]\s*)?")
_DUE_TAIL = re.compile(
    r"(?:,|\s-|\s–|\s)\s*(?P<due>(?:by|before|due|on|until)\s+.+|next week|tomorrow|today|"
    r"end of (?:the )?(?:week|month|day)|eow|eod)\s*\.?$",
    re.IGNORECASE,
)


@dataclass
class ActionItem:
    owner: str
    task: str
    due_text: str | None = None
    due: date | None = None
    side: str = "client"  # "us" (the consultant) or "client"


@dataclass
class MeetingSummary:
    title: str
    meeting_date: date
    attendees: list[str]
    client_contact: str | None
    summary: list[str] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    actions: list[ActionItem] = field(default_factory=list)
    open_questions: list[str] = field(default_factory=list)
    next_meeting: str | None = None
    source: str = "offline"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["meeting_date"] = self.meeting_date.isoformat()
        for a in d["actions"]:
            a["due"] = a["due"].isoformat() if a["due"] else None
        return d


def _parse_attendees(text: str) -> list[str]:
    names = []
    for part in re.split(r",|;|\band\b", text):
        name = re.sub(r"\(.*?\)", "", part).strip()
        if name:
            names.append(name)
    return names


class _People:
    def __init__(self, attendees: list[str], consultant: str):
        self.attendees = attendees
        self.consultant = consultant
        self.consultant_first = consultant.split()[0].lower()

    def resolve(self, raw: str) -> tuple[str, str] | None:
        """Return (owner display name, side) or None if raw is not a person."""
        r = raw.strip().lower()
        if r in ("i", "me", self.consultant_first, self.consultant.lower()):
            return self.consultant, "us"
        if r in ("we", "both", "all", "everyone"):
            return "Both", "us"
        for name in self.attendees:
            first = name.split()[0].lower()
            if r in (first, name.lower()):
                side = "us" if first == self.consultant_first else "client"
                return name, side
        return None


def _split_due(task: str, today: date) -> tuple[str, str | None, date | None]:
    m = _DUE_TAIL.search(task)
    if m:
        due_text = m.group("due").strip(" .")
        due = parse_due(due_text, today)
        if due is not None:
            return task[: m.start()].strip(" ,.-–"), due_text, due
    return task.strip(" ."), None, None


def _parse_action(line: str, people: _People, today: date) -> ActionItem | None:
    text = re.sub(r"^(?:action(?: item)?|todo|ai)\s*[:\-]\s*", "", line, flags=re.I)
    explicit = text != line or line.lstrip().startswith("[")
    m = re.match(r"^(?P<who>[A-Za-z][\w'-]*(?:\s[A-Z][\w'-]*)?)\s*(?::|-|–|\swill\s|\sto\s)\s*(?P<task>.+)$", text)
    if m:
        person = people.resolve(m.group("who"))
        if person:
            task, due_text, due = _split_due(m.group("task"), today)
            owner, side = person
            return ActionItem(owner, task[0].upper() + task[1:], due_text, due, side)
    if explicit:  # "Action: send the deck by Friday" with no owner
        task, due_text, due = _split_due(text, today)
        return ActionItem("Unassigned", task[0].upper() + task[1:], due_text, due, "client")
    return None


def extract_offline(notes: str, profile: ConsultantProfile,
                    meeting_date: date | None = None) -> MeetingSummary:
    header: dict[str, str] = {}
    body: list[str] = []
    for line in notes.splitlines():
        m = re.match(r"^\s*([A-Za-z ]{3,20}):\s*(.+)$", line)
        key = m and HEADER_KEYS.get(m.group(1).strip().lower())
        if key and key not in header and not body:
            header[key] = m.group(2).strip()
        elif line.strip() and not re.match(r"^\s*(notes|agenda)\s*:?\s*$", line, re.I):
            body.append(line)

    if meeting_date is None:
        meeting_date = parse_due(header.get("date"), date.today()) if header.get("date") else None
        if meeting_date is None:
            m = re.search(r"\d{4}-\d{2}-\d{2}", header.get("date", ""))
            meeting_date = date.fromisoformat(m.group(0)) if m else date.today()

    attendees = _parse_attendees(header.get("attendees", ""))
    people = _People(attendees, profile.name)
    client_contact = header.get("client_contact")
    if not client_contact:
        client_contact = next(
            (a for a in attendees if a.split()[0].lower() != people.consultant_first), None
        )

    out = MeetingSummary(
        title=header.get("title", "Meeting"),
        meeting_date=meeting_date,
        attendees=attendees,
        client_contact=client_contact,
    )
    for raw in body:
        line = _BULLET.sub("", raw, count=1).strip()
        low = line.lower()
        if not line:
            continue
        if re.match(r"^next (meeting|call|session)\s*[:\-]", low):
            out.next_meeting = re.sub(r"^next (meeting|call|session)\s*[:\-]\s*", "", line, flags=re.I)
            continue
        if re.match(r"^(decision|decided|agreed|we agreed)\b\s*:?", low):
            out.decisions.append(_cap(re.sub(r"^(decision|decided|agreed|we agreed)\s*:?\s*", "", line, flags=re.I)))
            continue
        if re.match(r"^(question|open question|q)\s*:", low):
            out.open_questions.append(_cap(line.split(":", 1)[1].strip()))
            continue
        action = _parse_action(line, people, meeting_date)
        if action:
            out.actions.append(action)
        elif line.endswith("?"):
            out.open_questions.append(line)
        else:
            out.summary.append(line)
    return out


MEETING_SYSTEM = (
    "You turn a consultant's rough meeting notes into a clean record. Use only "
    "what the notes say. Every action item needs an owner taken from the "
    "attendee list (use 'Unassigned' if the notes do not say who) and the due "
    "date phrase exactly as written in the notes, or an empty string."
)
MEETING_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "array", "items": {"type": "string"}},
        "decisions": {"type": "array", "items": {"type": "string"}},
        "actions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "owner": {"type": "string"},
                    "task": {"type": "string"},
                    "due_text": {"type": "string"},
                },
                "required": ["owner", "task", "due_text"],
                "additionalProperties": False,
            },
        },
        "open_questions": {"type": "array", "items": {"type": "string"}},
        "next_meeting": {"type": "string"},
    },
    "required": ["summary", "decisions", "actions", "open_questions", "next_meeting"],
    "additionalProperties": False,
}


def extract(notes: str, profile: ConsultantProfile, provider: Provider | None = None,
            meeting_date: date | None = None) -> MeetingSummary:
    result = extract_offline(notes, profile, meeting_date)
    if provider is None:
        return result
    people = _People(result.attendees, profile.name)
    try:
        data = provider.complete_json(
            MEETING_SYSTEM,
            f"Consultant: {profile.name}\nAttendees: {', '.join(result.attendees)}\n"
            f"Meeting date: {result.meeting_date.isoformat()}\n\nNotes:\n{notes}",
            MEETING_SCHEMA,
        )
        actions = []
        for item in data["actions"]:
            task = str(item["task"]).strip()
            if not task:
                continue
            person = people.resolve(str(item["owner"])) or ("Unassigned", "client")
            due_text = str(item.get("due_text") or "").strip() or None
            # dates are resolved by code, not by the model
            actions.append(ActionItem(person[0], task, due_text,
                                      parse_due(due_text, result.meeting_date), person[1]))
        result.summary = [str(s) for s in data["summary"] if str(s).strip()]
        result.decisions = [str(s) for s in data["decisions"] if str(s).strip()]
        result.actions = actions
        result.open_questions = [str(s) for s in data["open_questions"] if str(s).strip()]
        result.next_meeting = str(data.get("next_meeting") or "").strip() or result.next_meeting
        result.source = provider.name
    except (LLMError, KeyError, TypeError) as exc:
        log.warning("model step failed, keeping the offline extraction: %s", exc)
        result.source = "offline (model step failed)"
    return result


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _lower(text: str) -> str:
    if len(text) > 1 and text[0].isupper() and not text[1].isupper():
        return text[0].lower() + text[1:]
    return text


def _due_label(a: ActionItem) -> str:
    if a.due:
        return f" (by {a.due:%a} {a.due.day} {a.due:%b})"
    if a.due_text:
        return f" ({a.due_text})"
    return ""


def follow_up_email(m: MeetingSummary, profile: ConsultantProfile) -> dict[str, str]:
    """Plain-text follow-up email draft. It is never sent automatically."""
    first = (m.client_contact or "there").split()[0]
    lines = [f"Hi {first},", "",
             f"Thanks for your time on {m.meeting_date:%A %d %B}. Here's a short summary "
             "so we're working from the same list.", ""]
    if m.decisions:
        lines += ["What we agreed:"] + [f"- {d}" for d in m.decisions] + [""]
    ours = [a for a in m.actions if a.side == "us"]
    theirs = [a for a in m.actions if a.side == "client"]
    if ours:
        lines += ["Next steps from me:"] + [f"- {a.task}{_due_label(a)}" for a in ours] + [""]
    if theirs:
        lines += ["Next steps from your side:"]
        lines += [f"- {a.owner.split()[0]}: {_lower(a.task)}{_due_label(a)}" if a.owner != "Unassigned"
                  else f"- {a.task}{_due_label(a)}. Who on your side will take this?" for a in theirs]
        lines.append("")
    if m.open_questions:
        lines += ["Still to answer:"] + [f"- {q}" for q in m.open_questions] + [""]
    if m.next_meeting:
        lines += [f"Next meeting: {m.next_meeting}.", ""]
    lines += ["If I've missed or misread anything, just reply and I'll update it.", "",
              "Best,", profile.email_signature]
    return {
        "to": m.client_contact or "",
        "subject": f"Follow-up: {m.title}",
        "body": "\n".join(lines) + "\n",
    }


def _md_cell(text: str) -> str:
    """Text that stays inside one Markdown table cell: a | would start a new column and a
    line break would end the row."""
    return " ".join(str(text).split()).replace("|", "\\|")


def summary_markdown(m: MeetingSummary) -> str:
    out = [f"# {m.title}", "", f"**Date:** {m.meeting_date:%d %B %Y}  ",
           f"**Attendees:** {', '.join(m.attendees) or 'not listed'}", ""]
    if m.summary:
        out += ["## Notes"] + [f"- {s}" for s in m.summary] + [""]
    if m.decisions:
        out += ["## Decisions"] + [f"- {d}" for d in m.decisions] + [""]
    if m.actions:
        out += ["## Action items", "", "| Owner | Task | Due |", "|---|---|---|"]
        for a in m.actions:
            due = a.due.isoformat() if a.due else (a.due_text or "")
            out.append(f"| {_md_cell(a.owner)} | {_md_cell(a.task)} | {_md_cell(due)} |")
        out.append("")
    if m.open_questions:
        out += ["## Open questions"] + [f"- {q}" for q in m.open_questions] + [""]
    if m.next_meeting:
        out += [f"**Next meeting:** {m.next_meeting}", ""]
    out.append(f"_Extraction: {m.source}_")
    return "\n".join(out) + "\n"


def _cell(text: str) -> str:
    """Keep spreadsheets from running a cell as a formula (any text column can come from the notes)."""
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def actions_csv(m: MeetingSummary) -> str:
    """CSV that imports into Asana, Trello, ClickUp or a Google Sheet."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["Task", "Owner", "Due date", "Due (as written)", "Meeting"])
    for a in m.actions:
        w.writerow([_cell(a.task), _cell(a.owner), a.due.isoformat() if a.due else "",
                    _cell(a.due_text or ""), _cell(m.title)])
    return buf.getvalue()
