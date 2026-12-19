"""The waiting-period check: before a trip delay's approval can be paid, code works
out the delay from the carrier's scheduled and actual departure times and compares
it with the waiting period of the customer's plan. An approval of a delay shorter
than the waiting period is never paid: it is referred to a claims handler, with the
delay, the waiting period and the claim agent's decision and reason kept on the
claim's steps.

The carrier's times are read from the claim's carrier report, which is free text.
The check reads a report only when it finds exactly two times in it, each named by
the words before it: first the scheduled departure ("scheduled", or a time straight
followed by "was canceled") and then the actual one ("actual", "departed", "sailed",
"traveled", "flew", or "departs" for a time with a date of its own). Each time is on
the date written before it, month first ("August 25, 2026") or day first with a year
or a time after it ("25 AUG 2026"). An actual time with no date of its own is on the
scheduled day, or the next day when its own sentence says "the next day" or "the
following morning", and only when no other words between the two times and to the
end of its sentence could name a day. A report with any other time in it, such as an
arrival, or a date after the actual time, isn't read, and a delay longer than a week
is taken for a misread date. When the check can't read the times, it records that it
couldn't run: it never blocks a claim it can't read, and reads a doubtful day as
unreadable rather than as a short delay."""

import re
from datetime import date, datetime, timedelta
from typing import NamedTuple

from backend import referrals
from backend.models import (
    Benefit,
    Claim,
    DecisionRequest,
    DocumentType,
    Plan,
    Plans,
    Policy,
)

TRIP_DELAY: Benefit = "trip_delay"
CARRIER_REPORT: DocumentType = "carrier_report"
CHECK = "Waiting-period check"
NOON = 12
# A delay longer than this is a misread date, not a delay.
LONGEST = timedelta(days=7)
MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}
MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?"
    r"|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
# A date month first, such as August 25, 2026, or day first, such as 25 AUG 2026.
MONTH_FIRST = (
    rf"(?P<month>{MONTH})\.? +(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\b"
    r"(?:,? +(?P<year>\d{4})\b)?"
)
DAY_FIRST = (
    rf"(?P<dday>\d{{1,2}})(?:st|nd|rd|th)? +(?P<dmonth>{MONTH})\b\.?"
    r"(?:,? +(?P<dyear>\d{4})\b|(?=,? +(?:at +)?\d{1,2}:\d\d))"
)
DATE = rf"(?:{MONTH_FIRST}|{DAY_FIRST})"
TIME = (
    r"(?P<hour>[01]?\d|2[0-3]):(?P<minute>[0-5]\d)(?!\d)"
    r"(?: ?(?P<half>[ap])\.?m\b\.?)?"
)
MOMENT = re.compile(rf"\b(?:{DATE}|{TIME})")
# The words before a time that name it, the last of them counting.
NAMES = re.compile(
    r"\b(?P<scheduled>scheduled)\b"
    r"|\b(?P<actual>actual|departed|sailed|travel+ed|flew)\b"
    r"|\b(?P<departs>departs)\b"
)
# Words straight after a time that say the service at that time was canceled, as
# in "at 11:40 was canceled" or "July 22 at 10:05, canceled".
CANCELED = re.compile(r"^,? (?:(?:was|is|were|has been|had been) )?cancel+ed\b")
# Words in an actual departure's own sentence that put it on the next day.
NEXT_DAY = re.compile(r"\b(?:the )?(?:next|following) (?:day|morning)\b")
SENTENCE_END = re.compile(r"\.(?:\s|$)|;")
# Words that could name a day, other than a month-first date before a time: an
# actual departure with no date of its own isn't read when any of them comes
# between the scheduled time and the end of the actual time's sentence.
WEEKDAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
DAY_WORDS = re.compile(
    rf"\b(?:{MONTH}|{WEEKDAY}|next|following|after|overnight|tomorrow|later|"
    r"evening|night|afternoon|morning|days?|weeks?)\b"
    r"|\b\d{1,2}(?:st|nd|rd|th)\b|\b\d{1,4}[/.-]\d{1,2}\b|\b(?:19|20)\d\d\b"
)
DATES = re.compile(rf"\b{DATE}")

UNDER = (
    "The carrier's times show a delay of {delay}, from {scheduled} to {actual}, "
    "which is under the {waiting} waiting period on the {plan} plan."
)
NOT_RUN = "The waiting-period check couldn't run: {why}."
NO_REPORT = "the claim has no carrier report"
NO_TIMES = "no carrier report gives a scheduled and an actual departure time"
NO_PLAN = "plan {plan} wasn't found"
UNDATED = "A time comes before any date"


class Departures(NamedTuple):
    scheduled: datetime
    actual: datetime


class Time(NamedTuple):
    """A time in a carrier's report: when, what the words before it name it,
    whether it has a date of its own, and where it starts and ends in the report."""

    moment: datetime
    name: str | None
    dated: bool
    start: int
    end: int


def hours_and_minutes(span: timedelta) -> str:
    """A span of time as the handler reads it, such as 11h35m or 12h."""
    hours, minutes = divmod(int(span.total_seconds()) // 60, 60)
    return f"{hours}h{minutes:02d}m" if minutes else f"{hours}h"


def when(moment: datetime) -> str:
    """A date and time as the handler reads it, such as August 25, 2026 19:35."""
    return f"{moment:%B} {moment.day}, {moment:%Y %H:%M}"


def clock(match: re.Match[str]) -> tuple[int, int]:
    """The hour and minute of a time, on the 24-hour clock."""
    hour, minute = int(match["hour"]), int(match["minute"])
    if match["half"] == "p" and hour < NOON:
        hour += NOON
    elif match["half"] == "a" and hour == NOON:
        hour = 0
    return hour, minute


def name_of(before: str, after: str) -> str | None:
    """What a time is, from the words since the last time and those just after it:
    the scheduled departure, the actual one, or none. The words before it name it;
    with none, it is the scheduled departure if the words straight after it say
    that service was canceled."""
    names = list(NAMES.finditer(before))
    if names:
        return names[-1].lastgroup
    return "scheduled" if CANCELED.search(after) else None


def a_date(match: re.Match[str], year: int, last: date | None) -> date:
    """A date in a report, month first or day first, in the year written, or else
    the year of the date before it, rolled on a year if it would fall before that
    date."""
    month = MONTHS[(match["month"] or match["dmonth"])[:3]]
    day = int(match["day"] or match["dday"])
    written = match["year"] or match["dyear"]
    if written:
        return date(int(written), month, day)
    found = date(year, month, day)
    return found.replace(year=year + 1) if last and found < last else found


def times_in(text: str, year: int) -> list[Time]:
    """Each time in a carrier's report, given in lower case, on the date written
    before it, with what names it and whether that date was written for it alone.
    A time before any date, or a date that doesn't exist, raises a ValueError."""
    found: list[Time] = []
    day: date | None = None
    dated = False
    since = 0
    for match in MOMENT.finditer(text):
        if match["month"] or match["dmonth"]:
            day = a_date(match, year, day)
            year, dated = day.year, True
        elif day is None:
            raise ValueError(UNDATED)
        else:
            hour, minute = clock(match)
            name = name_of(text[since : match.start()], text[match.end() :])
            moment = datetime(day.year, day.month, day.day, hour, minute)
            found.append(Time(moment, name, dated, match.start(), match.end()))
            dated, since = False, match.end()
    return found


def days_on(text: str, scheduled: Time, actual: Time) -> int | None:
    """How many days after the scheduled day an actual departure with no date of
    its own falls: 1 when its own sentence says the next day, else 0, or none when
    any other words from the scheduled time to the end of the actual time's
    sentence could name a day."""
    end = SENTENCE_END.search(text, actual.end)
    stop = end.start() if end else len(text)
    ends = [found.end() for found in SENTENCE_END.finditer(text, 0, actual.start)]
    own = max([scheduled.end, *ends])
    next_day = NEXT_DAY.search(text, own, stop)
    allowed = next_day.span() if next_day else (stop, stop)
    for word in DAY_WORDS.finditer(text, scheduled.end, stop):
        if not allowed[0] <= word.start() < word.end() <= allowed[1]:
            return None
    return 1 if next_day else 0


def named(found: list[Time]) -> tuple[Time, Time] | None:
    """The scheduled and actual times, when a report gives exactly those two, in
    that order; "departs" names an actual time only when it has a date of its
    own."""
    if len(found) != 2:  # noqa: PLR2004
        return None
    scheduled, actual = found
    if scheduled.name != "scheduled" or actual.name not in ("actual", "departs"):
        return None
    if actual.name == "departs" and not actual.dated:
        return None
    return scheduled, actual


def departures(text: str, year: int) -> Departures | None:
    """The scheduled and actual departures in a carrier's report, or none if it
    doesn't give exactly those two times, in that order, on days it can be sure
    of."""
    text = text.lower()
    try:
        found = times_in(text, year)
    except ValueError:
        return None
    pair = named(found)
    if pair is None or DATES.search(text, pair[1].end):
        return None
    scheduled, actual = pair
    days = 0 if actual.dated else days_on(text, scheduled, actual)
    if days is None:
        return None
    moment = actual.moment + timedelta(days=days)
    if not timedelta(0) <= moment - scheduled.moment <= LONGEST:
        return None
    return Departures(scheduled.moment, moment)


def carrier_departures(claim: Claim) -> Departures | None:
    """The departures in the claim's first carrier report that gives them."""
    year = int(claim.incident_date[:4])
    for report in claim.documents:
        if report.type == CARRIER_REPORT and (read := departures(report.content, year)):
            return read
    return None


def under(read: Departures, plan: Plan) -> str | None:
    """What the check keeps if the delay is under the plan's waiting period, or
    none if it is at least the waiting period, as the policy wording asks."""
    delay = read.actual - read.scheduled
    waiting = timedelta(hours=plan.trip_delay_waiting_hours)
    if delay >= waiting:
        return None
    return UNDER.format(
        delay=hours_and_minutes(delay),
        scheduled=when(read.scheduled),
        actual=when(read.actual),
        waiting=hours_and_minutes(waiting),
        plan=plan.plan.title(),
    )


def note_on(claim: Claim, policy: Policy, plans: Plans) -> tuple[bool, str] | None:
    """What the check finds on a trip delay: whether its delay is under the plan's
    waiting period, and the note it keeps, or nothing when the delay meets it."""
    plan = plans.plan_of(policy)
    if plan is None:
        return False, NOT_RUN.format(why=NO_PLAN.format(plan=policy.plan))
    if not any(doc.type == CARRIER_REPORT for doc in claim.documents):
        return False, NOT_RUN.format(why=NO_REPORT)
    read = carrier_departures(claim)
    if read is None:
        return False, NOT_RUN.format(why=NO_TIMES)
    note = under(read, plan)
    return None if note is None else (True, note)


def check(
    approval: DecisionRequest, claim: Claim, policy: Policy, plans: Plans
) -> referrals.Finding | None:
    """What the check finds on an approval: for a trip delay, a delay under the
    plan's waiting period, kept with the claim agent's decision and reason, or times
    it couldn't read; otherwise nothing."""
    if claim.claim_type != TRIP_DELAY:
        return None
    found = note_on(claim, policy, plans)
    if found is None:
        return None
    refers, note = found
    if not refers:
        return referrals.Finding(CHECK, False, referrals.check_step(note))
    kept = f"{note} {referrals.agents_decision(approval)}."
    return referrals.Finding(CHECK, True, referrals.kept_step(approval, kept))
