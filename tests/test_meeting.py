from datetime import date

from consult_ai.llm import LLMError
from consult_ai.meeting import actions_csv, extract, follow_up_email, summary_markdown


def test_offline_extraction(notes, profile):
    m = extract(notes, profile)
    assert m.meeting_date == date(2026, 12, 17)
    assert m.client_contact == "Priya Shah"
    assert m.decisions == [
        "Start with customer onboarding, invoicing can wait",
        "Keep the booking system, no new software this quarter",
    ]
    by_task = {a.task: a for a in m.actions}
    checklist = by_task["Send the current onboarding checklist"]
    assert (checklist.owner, checklist.due, checklist.side) == ("Priya Shah", date(2026, 12, 18), "client")
    assert by_task["Map the current onboarding process and share it"].due == date(2027, 1, 12)
    assert by_task["Map the current onboarding process and share it"].side == "us"
    assert by_task["Get Alex read-only access to the booking system"].due == date(2026, 12, 21)
    assert by_task["Share three example customer files"].owner == "Unassigned"
    assert len(m.open_questions) == 2
    assert m.next_meeting == "14 Jan, 10am, video call"
    assert len(m.summary) == 3


def test_owner_must_be_an_attendee(profile):
    m = extract("Attendees: Priya Shah, Alex Morgan\n- Sarah to call the bank by Friday", profile,
                meeting_date=date(2026, 12, 17))
    assert m.actions == []  # Sarah was not in the meeting, so it stays a note
    assert m.summary == ["Sarah to call the bank by Friday"]


def test_unresolvable_due_date_is_kept_as_text(profile):
    m = extract("Attendees: Priya Shah, Alex Morgan\n- Action: Priya - review the map, after the board meets",
                profile, meeting_date=date(2026, 12, 17))
    a = m.actions[0]
    assert a.owner == "Priya Shah" and a.due is None
    assert a.task == "Review the map, after the board meets"


def test_follow_up_email(notes, profile):
    m = extract(notes, profile)
    email = follow_up_email(m, profile)
    assert email["to"] == "Priya Shah"
    assert email["subject"] == "Follow-up: Discovery call, Northbank Logistics"
    body = email["body"]
    assert body.startswith("Hi Priya,")
    assert "- Priya: send the current onboarding checklist (by Fri 18 Dec)" in body
    assert "Next steps from me:\n- Map the current onboarding process" in body
    assert "Who on your side will take this?" in body
    assert body.rstrip().endswith("Morgan Operations Consulting")


def test_csv_guards_against_formulas(profile):
    m = extract("Attendees: Priya Shah, Alex Morgan\n- Priya: =HYPERLINK(\"x\") by Friday", profile,
                meeting_date=date(2026, 12, 17))
    assert "'=HYPERLINK" in actions_csv(m)


def test_summary_markdown_table(notes, profile):
    md = summary_markdown(extract(notes, profile))
    assert "| Priya Shah | Send the current onboarding checklist | 2026-12-18 |" in md


def test_model_path_dates_and_owners_checked_by_code(notes, profile, fake):
    p = fake({
        "summary": ["Onboarding is slow"], "decisions": ["Start with onboarding"],
        "actions": [
            {"owner": "Priya", "task": "Send the checklist", "due_text": "by Friday"},
            {"owner": "Someone Else", "task": "Book the room", "due_text": ""},
        ],
        "open_questions": [], "next_meeting": "",
    })
    m = extract(notes, profile, p)
    assert m.source == "fake"
    assert m.actions[0].owner == "Priya Shah" and m.actions[0].due == date(2026, 12, 18)
    assert m.actions[1].owner == "Unassigned"
    assert m.next_meeting == "14 Jan, 10am, video call"  # kept from the notes


def test_model_failure_keeps_offline_result(notes, profile, fake):
    m = extract(notes, profile, fake(error=LLMError("timeout")))
    assert m.source == "offline (model step failed)"
    assert len(m.actions) == 5


def test_csv_guards_every_text_column():
    from consult_ai.meeting import ActionItem, MeetingSummary

    m = MeetingSummary(title="-Kickoff", meeting_date=date(2026, 12, 17), attendees=[], client_contact=None,
                       actions=[ActionItem(owner="@ops", task="Send =SUM(A1)", due_text="+2 days")])
    row = actions_csv(m).splitlines()[1]
    assert row == "Send =SUM(A1),'@ops,,'+2 days,'-Kickoff"


def test_markdown_table_survives_pipes_and_line_breaks():
    from consult_ai.meeting import ActionItem, MeetingSummary

    m = MeetingSummary(title="Kickoff", meeting_date=date(2026, 12, 17), attendees=["Priya"], client_contact=None,
                       actions=[ActionItem(owner="Priya", task="Update pricing | discounts\nand send", due_text="Fri")])
    row = [line for line in summary_markdown(m).splitlines() if line.startswith("| Priya")][0]
    assert row == "| Priya | Update pricing \\| discounts and send | Fri |"
