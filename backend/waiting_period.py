"""The waiting-period check: before a trip delay's approval can be paid, code works
out the delay from the carrier's scheduled and actual departure times and compares
it with the waiting period of the customer's plan. An approval of a delay shorter
than the waiting period is never paid: it is referred to a claims handler, with the
delay, the waiting period and the claim agent's decision and reason kept on the
claim's steps.

The carrier's times are read from the claim's carrier report, which is free text.
The check reads a report only when it finds exactly two times in it, each named by
the words before it: first the scheduled departure ("scheduled", or a service then
said to be canceled) and then the actual one ("actual", "departed", "sailed",
"traveled", "flew"). Each time is on the date written before it. A report with any
other time in it, such as an arrival, isn't read. When the check can't read the
times, it records that it couldn't run and the approval stands: it never blocks a
claim it can't read."""

import re
from datetime import date, datetime, timedelta
from typing import NamedTuple

from backend import referrals
from backend.models import (
    Benefit,
    Claim,
    DecisionRequest,
    DocumentType,
    NewStep,
    Plan,
    Plans,
    Policy,
)

TRIP_DELAY: Benefit = "trip_delay"
CARRIER_REPORT: DocumentType = "carrier_report"
CHECK = "Waiting-period check"
# The referral's reason, which the handler sees and the customer is told after
# "needs a closer look, so a claims handler will review it, usually within a day".
REFERRED = "We check every claim before we pay it, and this one needs a handler."
NOON = 12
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
    r"(?P<month>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?"
    r"|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
DATE = MONTH + r" (?P<day>\d{1,2})(?:st|nd|rd|th)?\b(?:,? (?P<year>\d{4})\b)?"
TIME = r"(?P<hour>[01]?\d|2[0-3]):(?P<minute>[0-5]\d)(?: ?(?P<half>[ap])\.?m\b\.?)?"
MOMENT = re.compile(rf"\b(?:{DATE}|{TIME})")
# The words before a time that name it, the last of them counting.
NAMES = re.compile(
    r"\b(?P<scheduled>scheduled)\b"
    r"|\b(?P<actual>actual|departed|sailed|travel+ed|flew)\b"
)
# Words just after a time, in its clause and before any other time, that say the
# service at that time was canceled.
CANCELED = re.compile(r"^[^.;:]*?\bcancel+ed\b")
# Words around an actual departure with no date of its own that put it on the
# next day, up to the end of its clause.
NEXT_DAY = re.compile(r"\b(?:next|following) (?:day|morning)\b")
CLAUSE_END = re.compile(r"[.;,]")

UNDER = (
    "The carrier's times show a delay of {delay}, from {scheduled} to {actual}, "
    "which is under the {waiting} waiting period on the {plan} plan."
)
NOT_RUN = (
    "The waiting-period check couldn't run: {why}. The claim agent's approval stands."
)
NO_REPORT = "the claim has no carrier report"
NO_TIMES = "no carrier report gives a scheduled and an actual departure time"
NO_PLAN = "plan {plan} wasn't found"
UNDATED = "A time comes before any date"


class Departures(NamedTuple):
    scheduled: datetime
    actual: datetime


class Time(NamedTuple):
    """A time in a carrier's report: when, what the words before it name it,
    whether it has a date of its own, and where its words run in the report, from
    the end of the time before it to the end of its clause."""

    moment: datetime
    name: str | None
    dated: bool
    words: slice


class Finding(NamedTuple):
    """What the check found that it keeps on the claim, and whether the approval is
    referred for it."""

    refer: bool
    note: str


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
    the scheduled departure, the actual one, or none."""
    names = list(NAMES.finditer(before))
    if names:
        return names[-1].lastgroup
    return "scheduled" if CANCELED.search(after) else None


def a_date(match: re.Match[str], year: int, last: date | None) -> date:
    """A date in a report, in the year written, or else the year of the date before
    it, rolled on a year if it would fall before that date."""
    if match["year"]:
        return date(int(match["year"]), MONTHS[match["month"][:3]], int(match["day"]))
    day = date(year, MONTHS[match["month"][:3]], int(match["day"]))
    return day.replace(year=year + 1) if last and day < last else day


def times_in(text: str, year: int) -> list[Time]:
    """Each time in a carrier's report, on the date written before it, with what
    names it and whether that date was written for it alone. A time before any
    date, or a date that doesn't exist, raises a ValueError."""
    text = text.lower()
    found: list[Time] = []
    day: date | None = None
    dated = False
    since = 0
    for match in MOMENT.finditer(text):
        if match["month"]:
            day = a_date(match, year, day)
            year, dated = day.year, True
        elif day is None:
            raise ValueError(UNDATED)
        else:
            hour, minute = clock(match)
            name = name_of(text[since : match.start()], text[match.end() :])
            moment = datetime(day.year, day.month, day.day, hour, minute)
            end = CLAUSE_END.search(text, match.end())
            words = slice(since, end.start() if end else len(text))
            found.append(Time(moment, name, dated, words))
            dated, since = False, match.end()
    return found


def departures(text: str, year: int) -> Departures | None:
    """The scheduled and actual departures in a carrier's report, or none if it
    doesn't give exactly those two times, in that order."""
    try:
        found = times_in(text, year)
    except ValueError:
        return None
    names = [time.name for time in found]
    if names != ["scheduled", "actual"]:
        return None
    scheduled, actual = found
    moment = actual.moment
    if not actual.dated and NEXT_DAY.search(text.lower()[actual.words]):
        moment += timedelta(days=1)
    if moment < scheduled.moment:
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


def check(claim: Claim, policy: Policy, plans: Plans) -> Finding | None:
    """What the check finds on a trip delay's approval: a delay under the plan's
    waiting period, times it can't read, or nothing if the delay meets it."""
    plan = plans.plan_of(policy)
    if plan is None:
        return Finding(False, NOT_RUN.format(why=NO_PLAN.format(plan=policy.plan)))
    if not any(doc.type == CARRIER_REPORT for doc in claim.documents):
        return Finding(False, NOT_RUN.format(why=NO_REPORT))
    read = carrier_departures(claim)
    if read is None:
        return Finding(False, NOT_RUN.format(why=NO_TIMES))
    note = under(read, plan)
    return None if note is None else Finding(True, note)


def checked(
    approval: DecisionRequest, claim: Claim, policy: Policy, plans: Plans
) -> tuple[DecisionRequest, NewStep | None]:
    """The decision to record after the check of an approval, and the step that
    says what the check found, if anything. Only a trip delay is checked."""
    finding = check(claim, policy, plans) if claim.claim_type == TRIP_DELAY else None
    if finding is None:
        return approval, None
    if not finding.refer:
        return approval, referrals.check_step(finding.note)
    found = f"{finding.note} {referrals.agents_decision(approval)}."
    referral = referrals.referral_for(approval, CHECK, REFERRED)
    return referral, referrals.kept_step(approval, found)
