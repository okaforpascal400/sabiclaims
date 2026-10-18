"""Who is messaging on WhatsApp, worked out in code: a number as its digits alone,
and the dates a customer's answer to the date of birth question can mean. A numeric
date can be read day first or month first, so it can mean two dates."""

import re
from datetime import date

MONTHS = {
    name: number
    for number, names in enumerate(
        [
            ("january", "jan"),
            ("february", "feb"),
            ("march", "mar"),
            ("april", "apr"),
            ("may",),
            ("june", "jun"),
            ("july", "jul"),
            ("august", "aug"),
            ("september", "sep", "sept"),
            ("october", "oct"),
            ("november", "nov"),
            ("december", "dec"),
        ],
        start=1,
    )
    for name in names
}
ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
NUMERIC = re.compile(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})")
DAY_FIRST = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]+)\.?,?\s+(\d{4})")
MONTH_FIRST = re.compile(r"([a-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})")


def digits_of(number: str) -> str:
    """A phone number as its digits alone, as WhatsApp gives a sender's number, so
    spaces, dashes, brackets and a leading + don't matter."""
    return re.sub(r"\D", "", number)


def a_date(year: int, month: int, day: int) -> date | None:
    """The date, or none when there's no such day."""
    try:
        return date(year, month, day)
    except ValueError:
        return None


def dates_meant(answer: str) -> set[date]:
    """Every date an answer can mean, such as 02/08/1995 read day first and month
    first, or none when it isn't a whole date, such as 1995 alone."""
    text = answer.strip().lower()
    found: set[date | None] = set()
    if match := ISO.fullmatch(text):
        year, month, day = map(int, match.groups())
        found.add(a_date(year, month, day))
    elif match := NUMERIC.fullmatch(text):
        first, second, year = map(int, match.groups())
        found |= {a_date(year, second, first), a_date(year, first, second)}
    elif (match := DAY_FIRST.fullmatch(text)) and match[2] in MONTHS:
        found.add(a_date(int(match[3]), MONTHS[match[2]], int(match[1])))
    elif (match := MONTH_FIRST.fullmatch(text)) and match[1] in MONTHS:
        found.add(a_date(int(match[3]), MONTHS[match[1]], int(match[2])))
    return {meant for meant in found if meant is not None}


def born_on(answer: str, birth_date: str) -> bool:
    """Say whether an answer can mean a customer's date of birth."""
    return date.fromisoformat(birth_date) in dates_meant(answer)
