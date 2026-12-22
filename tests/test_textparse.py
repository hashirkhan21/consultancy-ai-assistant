from datetime import date

import pytest

from consult_ai.textparse import parse_budget, parse_due, parse_weeks

THU = date(2026, 12, 17)  # a Thursday


@pytest.mark.parametrize("text, expected", [
    ("£3,000 - £5,000", (3000, 5000, "£")),
    ("around 8k", (8000, 8000, None)),
    ("$2500", (2500, 2500, "$")),
    ("€7.5k to €10k", (7500, 10000, "€")),
    ("£4.000", (4000, 4000, "£")),
    ("not sure yet", (None, None, None)),
    ("for 2 people", (None, None, None)),
    (None, (None, None, None)),
])
def test_parse_budget(text, expected):
    assert parse_budget(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("by Friday", date(2026, 12, 18)),
    ("by Thursday", date(2026, 12, 24)),           # same weekday means next week
    ("next Tuesday", date(2026, 12, 29)),
    ("tomorrow", date(2026, 12, 18)),
    ("next week", date(2026, 12, 21)),
    ("by end of week", date(2026, 12, 18)),
    ("end of month", date(2026, 12, 31)),
    ("by 12 Jan", date(2027, 1, 12)),              # past month rolls into next year
    ("January 5th", date(2027, 1, 5)),
    ("by 20 December", date(2026, 12, 20)),
    ("2027-02-01", date(2027, 2, 1)),
    ("in 2 weeks", date(2026, 12, 31)),
    ("when we can", None),
    ("31 Feb", None),
])
def test_parse_due(text, expected):
    assert parse_due(text, THU) == expected


def test_month_words_are_not_weekdays():
    assert parse_due("end of the month", THU) == date(2026, 12, 31)


@pytest.mark.parametrize("text, weeks", [
    ("Within 6 weeks", 6), ("2 months", 8), ("4-6 weeks", 6), ("ASAP", None), (None, None),
])
def test_parse_weeks(text, weeks):
    assert parse_weeks(text) == weeks
