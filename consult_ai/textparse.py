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


_RANGE = re.compile(
    r"(?P<cur1>[£$€])?\s*(?P<a>\d+(?:[.,]\d+)*)\s*(?P<k1>k\b|thousand\b)?\s*"
    r"(?:-|–|to|and)\s*"
    r"(?P<cur2>[£$€])?\s*(?P<b>\d+(?:[.,]\d+)*)\s*(?P<k2>k\b|thousand\b)?",
    re.IGNORECASE,
)


def _range(text: str) -> tuple[float, float, str | None] | None:
    """'4 - 6k', 'between 4 and 6k', '$5 to 8k': the k or symbol on one end applies to both."""
    m = _RANGE.search(text)
    if not m or not (m.group("k1") or m.group("k2") or m.group("cur1") or m.group("cur2")):
        return None
    k = m.group("k1") or m.group("k2")
    a = _to_number(m.group("a"), m.group("k1") or (k if _to_number(m.group("a"), None) < 1000 else None))
    b = _to_number(m.group("b"), m.group("k2") or (k if _to_number(m.group("b"), None) < 1000 else None))
    return min(a, b), max(a, b), m.group("cur1") or m.group("cur2")


def parse_budget(text: str | None) -> tuple[float | None, float | None, str | None]:
    """Return (low, high, currency symbol) from text like '£5,000 - £8k'.

    A single amount gives low == high. Text without any amount gives
    (None, None, None), so 'not sure yet' never turns into a number.
    """
    if not text:
        return None, None, None
    if found := _range(text):
        return found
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


_CODE = re.compile(
    r"\b(USD|GBP|EUR|PKR|INR|AED|SAR|CAD|AUD|NZD|SGD|CHF|JPY)\b", re.IGNORECASE
)
_WORD = {
    "dollar": "USD", "pound": "GBP", "sterling": "GBP", "euro": "EUR",
    "rupee": "INR", "dirham": "AED", "riyal": "SAR",
}
_SYMBOL = {"£": "GBP", "$": "USD", "€": "EUR", "₹": "INR", "₨": "PKR", "¥": "JPY"}


def currency_code(text: str | None) -> str | None:
    """Best guess at the currency a budget is written in, as an ISO code.

    A written code wins over a symbol, so 'CAD $5,000' is CAD, not USD, and
    the first symbol wins over a later word ('£5k, about 6k dollars' is GBP).
    Returns None when the text names no currency at all.
    """
    if not text:
        return None
    if m := _CODE.search(text):
        return m.group(1).upper()
    symbols = [(text.index(s), code) for s, code in _SYMBOL.items() if s in text]
    if symbols:
        return min(symbols)[1]
    if re.search(r"\brs\.?\s*\d", text, re.IGNORECASE):
        return "INR"
    if m := re.search(r"\b(" + "|".join(_WORD) + r")s?\b", text, re.IGNORECASE):
        return _WORD[m.group(1).lower()]
    return None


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
    """Resolve 'by Friday', 'next Tuesday', 'in two weeks', '12 Jan', '2027-01-12' to a date.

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
    # "in 3 days", "within two weeks", "in a week"
    rel = re.sub(r"\b(" + "|".join(_NUMBER_WORDS) + r")\b", lambda m: str(_NUMBER_WORDS[m.group(1)]), t)
    rel = re.sub(r"\b(?:in|within)\s+an?\s+(?=(?:day|week)\b)", "in 1 ", rel)
    if m := re.search(r"\b(?:in|within)\s+(\d{1,3})\s+(day|week)s?\b", rel):
        n = int(m.group(1))
        return today + timedelta(days=n if m.group(2) == "day" else 7 * n)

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

    # "by the 20th": the next 20th from the meeting date (this month, or next if it has passed)
    m = re.search(r"\b(?:by|on|before|until|till)\s+the\s+(\d{1,2})(?:st|nd|rd|th)\b", t)
    if m:
        day_n = int(m.group(1))
        year, month = today.year, today.month
        for _ in range(3):  # "the 31st" may need to skip a short month
            try:
                d = date(year, month, day_n)
            except ValueError:
                d = None
            if d and d >= today:
                return d
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        return None

    m = re.search(r"\bin (\d+) (day|week)s?\b", t)
    if m:
        n = int(m.group(1))
        return today + timedelta(days=n * (7 if m.group(2) == "week" else 1))
    return None


_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}


def parse_weeks(text: str | None) -> int | None:
    """'within 6 weeks' -> 6, '2 months' -> 8, '3 to 4 wks' -> 4, '10 days' -> 2,
    'a month' -> 4, 'three weeks' -> 3, 'a fortnight' -> 2, 'half a year' -> 26,
    'ASAP' -> None. A range gives its upper end."""
    if not text:
        return None
    t = text.lower()
    t = re.sub(r"\bhalf (?:a|an|one) year\b", "26 weeks", t)
    t = re.sub(r"\bhalf (?:a|an|one) month\b", "2 weeks", t)
    t = re.sub(r"\b(?:a|one) fortnight\b|\bfortnight\b", "2 weeks", t)
    t = re.sub(r"\b(?:a )?couple(?: of)?\s+(?=(?:week|wk|month|day|year)s?\b)", "2 ", t)
    t = re.sub(r"\b(?:a )?few\s+(?=(?:week|wk|month|day|year)s?\b)", "3 ", t)
    t = re.sub(r"\b(" + "|".join(_NUMBER_WORDS) + r")\b", lambda m: str(_NUMBER_WORDS[m.group(1)]), t)
    t = re.sub(r"\b(?:a|an)\s+(?=(?:week|wk|month|day|year)s?\b)", "1 ", t)
    m = re.search(r"(\d+)\s*(?:-|–|to)?\s*(\d+)?\s*(week|wk|month|day|year)s?\b", t)
    if not m:
        return None
    n = int(m.group(2) or m.group(1))
    unit = m.group(3)
    if unit == "month":
        return n * 4
    if unit == "year":
        return n * 52
    if unit == "day":
        return -(-n // 7)  # whole weeks, rounded up
    return n
