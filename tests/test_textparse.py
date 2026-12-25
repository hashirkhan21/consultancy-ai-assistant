from datetime import date

import pytest

from consult_ai.textparse import currency_code, parse_budget, parse_due, parse_weeks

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


@pytest.mark.parametrize(
    "text,expected",
    [
        ("between 4 and 6k", (4000.0, 6000.0, None)),
        ("5 - 8k", (5000.0, 8000.0, None)),
        ("from 2 to 3 thousand", (2000.0, 3000.0, None)),
        ("$3000-$5000", (3000.0, 5000.0, "$")),
    ],
)
def test_parse_budget_range_with_one_suffix(text, expected):
    # The k or symbol on one end of a range applies to both ends.
    assert parse_budget(text) == expected


@pytest.mark.parametrize(
    "text,weeks",
    [("3 to 4 wks", 4), ("10 days", 2), ("a month", 4), ("1 year", 52), ("an hour", None)],
)
def test_parse_weeks_more_units(text, weeks):
    assert parse_weeks(text) == weeks


@pytest.mark.parametrize(
    "text, code",
    [
        ("£5,000", "GBP"),
        ("$8k", "USD"),
        ("€3.000", "EUR"),
        ("PKR 500,000", "PKR"),
        ("pkr 2 lakh", "PKR"),
        ("CAD $5,000", "CAD"),
        ("Rs. 40,000", "INR"),
        ("about 6000 dollars", "USD"),
        ("£5k, about 6k dollars", "GBP"),
        ("5000", None),
        ("not sure yet", None),
        (None, None),
    ],
)
def test_currency_code(text, code):
    assert currency_code(text) == code


@pytest.mark.parametrize(
    "text, weeks",
    [
        ("half a year", 26),
        ("within a fortnight", 2),
        ("three weeks", 3),
        ("two to three months", 12),
        ("a couple of months", 8),
        ("a few weeks", 3),
        ("someone said soon", None),
    ],
)
def test_parse_weeks_in_words(text, weeks):
    assert parse_weeks(text) == weeks


@pytest.mark.parametrize(
    "text, expected",
    [("in two weeks", date(2026, 12, 31)), ("within 3 days", date(2026, 12, 20)),
     ("in a week", date(2026, 12, 24)), ("in a while", None)],
)
def test_parse_due_relative(text, expected):
    assert parse_due(text, THU) == expected


def test_parse_due_day_of_month():
    assert parse_due("by the 20th", THU) == date(2026, 12, 20)
    assert parse_due("by the 5th", THU) == date(2027, 1, 5)  # already passed this month
    assert parse_due("the 1st thing we do", THU) is None
