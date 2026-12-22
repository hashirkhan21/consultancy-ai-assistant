"""Small, dependency-free parsers for money amounts and due dates."""

from __future__ import annotations

import re
from datetime import date, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = {
    m: i + 1
    for i, names in enumerate(
        [
            ("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"),
            ("may",), ("jun", "june"), ("jul", "july"), ("aug", "august"),
            ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"),
            ("dec", "december"),
        ]
    )
    for m in names
}

_AMOUNT = re.compile(
    r"(?P<cur>[£$€])?\s*(?P<num>\d+(?:[.,]\d+)*)\s*(?P<k>k\b|thousand\b)?",
    re.IGNORECASE,
)


def _to_number(num: str, k: str | None) -> float:
    # "8,000" and "8.000" are thousands separators, "7.5" is a decimal
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", num):
        value = float(re.sub(r"[.,]", "", num))
    else:
        value = float(num.replace(",", ""))
    return value * 1000 if k else value


def parse_budget(text: str | None) -> tuple[float | None, float | None, str | None]:
    """Return (low, high, currency symbol) from text like '£5,000 - £8k'.

    A single amount gives low == high. Text without any amount gives
    (None, None, None), so 'not sure yet' never turns into a number.
    """
    if not text:
        return None, None, None
    amounts, currency = [], None
    for m in _AMOUNT.finditer(text):
        num = m.group("num")
        # skip bare small numbers that are probably not money ("2 people")
        if not m.group("cur") and not m.group("k") and len(re.sub(r"\D", "", num)) < 3:
            continue
        currency = currency or m.group("cur")
        amounts.append(_to_number(num, m.group("k")))
    if not amounts:
        return None, None, None
    return min(amounts), max(amounts), currency


def _next_weekday(start: date, weekday: int, skip_week: bool = False) -> date:
    days = (weekday - start.weekday()) % 7
    if days == 0:
        days = 7
    if skip_week:
        days += 7
    return start + timedelta(days=days)


def _end_of_month(d: date) -> date:
    nxt = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return nxt - timedelta(days=1)


def parse_due(text: str | None, today: date) -> date | None:
    """Resolve 'by Friday', 'next Tuesday', '12 Jan', '2027-01-12' to a date.

    Dates are resolved relative to ``today`` (the meeting date), and a date
    without a year that has already passed rolls into next year.
    Returns None when the phrase cannot be resolved, so nothing is guessed.
    """
    if not text:
        return None
    t = text.lower().strip()

    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", t)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None

    if re.search(r"\btoday\b|\beod\b|end of (the )?day", t):
        return today
    if re.search(r"\btomorrow\b", t):
        return today + timedelta(days=1)
    if re.search(r"end of (the |this )?week|\beow\b", t):
        return _next_weekday(today - timedelta(days=1), 4)
    if re.search(r"end of (the |this )?month", t):
        return _end_of_month(today)
    if re.search(r"\bnext week\b", t):
        return _next_weekday(today, 0)

    for i, name in enumerate(WEEKDAYS):
        if re.search(rf"\b{name[:3]}(?:{name[3:]})?\b", t):
            return _next_weekday(today, i, skip_week=bool(re.search(rf"next\s+{name}", t)))

    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3,9})\b", t) or None
    day_first = True
    if not m or m.group(2) not in MONTHS:
        m = re.search(r"\b([a-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?\b", t)
        day_first = False
    if m:
        day_s, mon_s = (m.group(1), m.group(2)) if day_first else (m.group(2), m.group(1))
        if mon_s in MONTHS:
            try:
                d = date(today.year, MONTHS[mon_s], int(day_s))
            except ValueError:
                return None
            if d < today:
                d = d.replace(year=today.year + 1)
            return d

    m = re.search(r"\bin (\d+) (day|week)s?\b", t)
    if m:
        n = int(m.group(1))
        return today + timedelta(days=n * (7 if m.group(2) == "week" else 1))
    return None


def parse_weeks(text: str | None) -> int | None:
    """'within 6 weeks' -> 6, '2 months' -> 8, 'ASAP' -> None."""
    if not text:
        return None
    t = text.lower()
    m = re.search(r"(\d+)\s*(?:-|to)?\s*(\d+)?\s*(week|month)s?", t)
    if not m:
        return None
    n = int(m.group(2) or m.group(1))
    return n * 4 if m.group(3) == "month" else n
