"""The waiting-period check: a trip delay's approval whose carrier times show a
delay under the plan's waiting period, as for Tyler's 11h35m on Economy in the live
run, is never paid but referred to a handler. A delay of at least the waiting period
is paid as before, and a claim whose carrier times can't be read isn't blocked."""

from datetime import datetime

import pytest
from sqlalchemy import select, update

from backend.database import claims, engine, payout_rules
from backend.referrals import REFERRED
from backend.tests.claim_requests import MAKER, pay, record_decision
from backend.tests.rows import calculated
from backend.tests.sign_in import signed_in
from backend.tests.updates import texts
from backend.tests.whatsapp_claims import CLAIM, whatsapp_claim
from backend.waiting_period import departures, hours_and_minutes

SECTION = "Policy wording §3; Economy plan"
REASON = "The delay exceeded the Economy 12-hour waiting period."
# Tyler's cancellation notice, with the time he actually departed left to each test.
NOTICE = (
    "Northwind Airlines. Flight NW 1184 San Francisco SFO, August 25, 2026, "
    "scheduled departure 19:35, was cancelled. Rebooked on NW 1186, which departed "
    "{actual}."
)
UNDER = NOTICE.format(actual="the next morning at 07:10")  # 11h35m
EXACTLY = NOTICE.format(actual="August 26, 2026 at 07:35")  # 12h
OVER = NOTICE.format(actual="August 26, 2026 at 09:05")  # 13h30m
# Tyler's cancellation notice as the photo reader read it in the live run.
REAL_NOTICE = """NORTHWIND AIRLINES
Flight Disruption Notice

Passenger: BROOKS/TYLER MR
Booking ref: NW7QKD
Flight: NW 1184  SFO -> BNA
Scheduled: 25 AUG 2026  19:35

STATUS: CANCELLED
Reason: Aircraft mechanical issue

Rebooked: NW 1190  SFO -> BNA
Departs: 26 AUG 2026  07:10

We apologise for the disruption to your journey.
Keep this notice for your travel insurer."""


def carrier_report(claim_id: str, content: str | None) -> None:
    """Give a claim a carrier report with the content given, or none at all."""
    with engine().begin() as db:
        query = select(claims.c.record).where(claims.c.claim_id == claim_id)
        record = db.execute(query).scalar_one()
        others = [doc for doc in record["documents"] if doc["type"] != "carrier_report"]
        report = {"name": "Cancellation notice", "type": "carrier_report"}
        added = [] if content is None else [{**report, "content": content}]
        record = {**record, "documents": [*others, *added]}
        db.execute(
            update(claims).where(claims.c.claim_id == claim_id).values(record=record)
        )


def approve_tyler(client, content: str | None):
    """Tyler's trip delay with the carrier report given, approved at $286.00."""
    chat_id = whatsapp_claim(client)
    carrier_report(CLAIM, content)
    calculated(CLAIM, 286.0)
    response = record_decision(
        client,
        CLAIM,
        decision="approve",
        payout=286.0,
        section=SECTION,
        reason=REASON,
    )
    assert response.status_code == 200
    return chat_id, response.json()


def check_steps(dashboard) -> list[str]:
    steps = dashboard.get(f"/api/claims/{CLAIM}/steps", headers=signed_in()).json()
    return [step["content"] for step in steps if step["kind"] == "decision_check"]


# Reading the carrier's times.


@pytest.mark.parametrize(
    ("text", "scheduled", "actual"),
    [
        (REAL_NOTICE, datetime(2026, 8, 25, 19, 35), datetime(2026, 8, 26, 7, 10)),
        (
            "August 25, 2026. Scheduled 08:00. Departed 26 August at 10:00.",
            datetime(2026, 8, 25, 8, 0),
            datetime(2026, 8, 26, 10, 0),
        ),
        (UNDER, datetime(2026, 8, 25, 19, 35), datetime(2026, 8, 26, 7, 10)),
        (
            "Flight NW 1427, July 24, 2026. Scheduled departure 09:15. Actual "
            "departure 16:20.",
            datetime(2026, 7, 24, 9, 15),
            datetime(2026, 7, 24, 16, 20),
        ),
        (
            "Scheduled August 12, 2026 at 10:30, departed August 13 at 1:40 pm.",
            datetime(2026, 8, 12, 10, 30),
            datetime(2026, 8, 13, 13, 40),
        ),
        (
            "Sailing IS 105 to Dublin on September 4 at 08:15 is canceled because of "
            "Storm Ysolde. Passengers sailed on September 6 at 08:15.",
            datetime(2026, 9, 4, 8, 15),
            datetime(2026, 9, 6, 8, 15),
        ),
        (
            "Flight 9 from Marseille, December 31, 2026. Scheduled departure 22:00. "
            "Departed January 1 at 11:00.",
            datetime(2026, 12, 31, 22, 0),
            datetime(2027, 1, 1, 11, 0),
        ),
        (
            "Scheduled August 25, 2026 at 9:40 pm. Departed August 26 at 12:15 am.",
            datetime(2026, 8, 25, 21, 40),
            datetime(2026, 8, 26, 0, 15),
        ),
        (
            "August 25, 2026. Scheduled departure 19:00. Departed at 21:00, the next "
            "day.",
            datetime(2026, 8, 25, 19, 0),
            datetime(2026, 8, 26, 21, 0),
        ),
    ],
    ids=[
        "real notice",
        "day first",
        "next morning",
        "labelled",
        "dated",
        "canceled then sailed",
        "new year",
        "12:xx am",
        "next day after a comma",
    ],
)
def test_the_carriers_times_are_read(text, scheduled, actual):
    read = departures(text, 2026)
    assert read is not None
    assert (read.scheduled, read.actual) == (scheduled, actual)


@pytest.mark.parametrize(
    "text",
    [
        "The flight was cancelled and the passenger flew the next day.",
        "Scheduled departure 19:35, August 25, 2026.",
        "August 25, 2026: scheduled 19:35, departed 07:10.",
        "August 25, 2026: scheduled 10:00, boarded 11:00, departed 12:00.",
        "Flight XX1, August 25, 2026. Departure 19:35, arrival 22:10. Cancelled; "
        "rebooked on a later flight.",
        "August 25, 2026. Scheduled 19:35. Departed two days later at 07:10; voucher "
        "for the next day.",
        "Flight to Marseille 14:20, August 25, 2026. Scheduled 19:35. Departed 21:00.",
        "26 August 2026, scheduled 19:35, departed 07:10 on 27 August 2026.",
        "August 25, 2026. Departure 19:35, arrival 22:10, cancelled.",
        # An actual time with no date of its own, where other words name its day.
        "Scheduled departure August 25, 2026 at 08:00. Departed at 09:30 on August 26.",
        "August 25, 2026. Scheduled 08:00. Departed the next evening at 19:00.",
        "August 25, 2026. Scheduled 08:00. Departed the day after at 10:00.",
        "August 25, 2026. Scheduled 08:00. Departed Tuesday at 10:00.",
        "August 25, 2026. Scheduled 08:00. Departed overnight at 23:30 on the 26th.",
        "August 25, 2026. Scheduled 08:00. Departed 26/08/2026 at 10:00.",
        "August 25, 2026. Scheduled 08:00. Departed 2026-08-26 10:00.",
        "August 25, 2026. Scheduled 19:00. Delays continued into the next morning. "
        "Departed 21:00.",
        # A cancellation that names when it happened, not the service.
        "August 25, 2026. At 17:00 the airline canceled the flight; passengers flew "
        "at 23:00.",
        "August 25, 2026. Scheduled 10:305. Departed 11:00.",
        # Present-tense "departs" names a timetable, not a departure, without a date.
        "Flight NW 1184 scheduled 25 AUG 2026 19:35 is cancelled. The airport shuttle "
        "departs 21:00.",
        "Scheduled: 25 AUG 2026 19:35. Your rebooked flight departs 22:00 daily from "
        "gate 4.",
        # A number and a month-like word that aren't a date.
        "Scheduled: 25 AUG 2026 19:35. Gate 12 may change. Departed 21:00.",
        # A delay longer than a week is a misread date.
        "Scheduled August 25, 2026 at 19:35. Departed September 5, 2026 at 07:10.",
    ],
)
def test_times_that_cant_be_read_give_none(text):
    assert departures(text, 2026) is None


def test_a_span_reads_as_hours_and_minutes():
    assert (
        hours_and_minutes(datetime(2026, 8, 26, 7, 10) - datetime(2026, 8, 25, 19, 35))
        == "11h35m"
    )


# Recording an approval.


def test_an_approval_under_the_waiting_period_is_referred_and_never_paid(client):
    _, claim = approve_tyler(client, UNDER)
    assert claim["status"] == "decided"
    assert claim["decision"]["decision"] == "refer"
    assert claim["decision"]["payout"] == 0
    assert claim["decision"]["reason"] == REFERRED
    assert claim["decision"]["section"] == SECTION
    assert claim["decision"]["decided_by"] == (
        f"Waiting-period check, on {MAKER}'s decision"
    )
    assert pay(client, CLAIM, 286.0).status_code == 409
    assert client.get(f"/api/claims/{CLAIM}").json()["payment"] is None


def test_the_delay_and_the_agents_decision_are_kept_for_the_handler(client, dashboard):
    approve_tyler(client, UNDER)
    [kept] = check_steps(dashboard)
    assert kept.startswith(
        "The carrier's times show a delay of 11h35m, from August 25, 2026 19:35 to "
        "August 26, 2026 07:10, which is under the 12h waiting period on the Economy "
        "plan. The claim agent decided to approve $286.00. Referred to a handler and "
        "not paid."
    )
    assert REASON in kept
    assert SECTION in kept


def test_tyler_is_told_in_neutral_words_that_a_handler_will_look(client):
    chat_id, _ = approve_tyler(client, UNDER)
    [text] = texts(chat_id)
    assert text.startswith(
        "Your claim CLM-1902 needs a closer look, so a claims handler will review "
        f"it, usually within a day. {REFERRED}"
    )
    assert "paid" not in text
    assert "didn't agree" not in text
    assert text == (
        "Your claim CLM-1902 needs a closer look, so a claims handler will review "
        f"it, usually within a day. {REFERRED} If they need a document from you, you "
        "can send a photo of it here, in this chat."
    )
    assert "waiting period" not in text


def test_the_same_approval_sent_again_gets_the_referral_back(client):
    approve_tyler(client, UNDER)
    calculated(CLAIM, 286.0)
    again = record_decision(
        client, CLAIM, decision="approve", payout=286.0, section=SECTION, reason=REASON
    )
    assert again.status_code == 200
    assert again.json()["decision"]["decision"] == "refer"


@pytest.mark.parametrize("report", [EXACTLY, OVER], ids=["exactly", "over"])
def test_a_delay_of_at_least_the_waiting_period_is_paid_as_before(
    client, dashboard, report
):
    _, claim = approve_tyler(client, report)
    assert claim["decision"]["decision"] == "approve"
    assert check_steps(dashboard) == []
    assert pay(client, CLAIM, 286.0).json()["status"] == "decided"


@pytest.mark.parametrize(
    ("report", "why"),
    [
        (None, "the claim has no carrier report"),
        (
            "Northwind Airlines. Flight NW 1184 was cancelled.",
            "no carrier report gives a scheduled and an actual departure time",
        ),
    ],
    ids=["missing", "unreadable"],
)
def test_times_that_cant_be_read_dont_block_and_say_so(client, dashboard, report, why):
    _, claim = approve_tyler(client, report)
    assert claim["decision"]["decision"] == "approve"
    assert check_steps(dashboard) == [f"The waiting-period check couldn't run: {why}."]
    assert pay(client, CLAIM, 286.0).json()["status"] == "decided"


def test_a_decline_under_the_waiting_period_is_left_alone(client, dashboard):
    whatsapp_claim(client)
    carrier_report(CLAIM, UNDER)
    response = record_decision(
        client,
        CLAIM,
        decision="decline",
        payout=0,
        section=SECTION,
        reason="The delay of 11h35m is under the 12-hour waiting period.",
    )
    assert response.json()["decision"]["decision"] == "decline"
    assert check_steps(dashboard) == []


def test_an_approval_on_a_plan_that_isnt_found_isnt_blocked(client, dashboard):
    whatsapp_claim(client)
    with engine().begin() as db:
        rules = db.execute(select(payout_rules.c.plans)).scalar_one()
        others = [plan for plan in rules["plans"] if plan["plan"] != "economy"]
        db.execute(update(payout_rules).values(plans={**rules, "plans": others}))
    carrier_report(CLAIM, UNDER)
    calculated(CLAIM, 286.0)
    response = record_decision(
        client, CLAIM, decision="approve", payout=286.0, section=SECTION, reason=REASON
    )
    assert response.json()["decision"]["decision"] == "approve"
    assert check_steps(dashboard) == [
        "The waiting-period check couldn't run: plan economy wasn't found."
    ]


def test_a_second_carrier_report_is_read_when_the_first_cant_be(client):
    whatsapp_claim(client)
    carrier_report(CLAIM, UNDER)
    with engine().begin() as db:
        query = select(claims.c.record).where(claims.c.claim_id == CLAIM)
        record = db.execute(query).scalar_one()
        unreadable = {
            "name": "Boarding pass",
            "type": "carrier_report",
            "content": "NW 1184, gate B12.",
        }
        record = {**record, "documents": [unreadable, *record["documents"]]}
        db.execute(
            update(claims).where(claims.c.claim_id == CLAIM).values(record=record)
        )
    calculated(CLAIM, 286.0)
    response = record_decision(
        client, CLAIM, decision="approve", payout=286.0, section=SECTION, reason=REASON
    )
    assert response.json()["decision"]["decision"] == "refer"


def test_both_checks_run_and_the_claim_is_referred_once(client, dashboard):
    chat_id = whatsapp_claim(client)
    carrier_report(CLAIM, REAL_NOTICE)
    calculated(CLAIM, 286.0)
    response = record_decision(
        client,
        CLAIM,
        decision="approve",
        payout=286.0,
        section=SECTION,
        reason="The delay is under 12 hours, so the claim is not payable.",
    )
    claim = response.json()
    assert claim["decision"]["decision"] == "refer"
    assert claim["decision"]["decided_by"] == (
        f"Decision check and Waiting-period check, on {MAKER}'s decision"
    )
    disagreed, under = check_steps(dashboard)
    assert 'its reason says "the claim is not payable"' in disagreed
    assert under.startswith(
        "The carrier's times show a delay of 11h35m, from August 25, 2026 19:35 to "
        "August 26, 2026 07:10, which is under the 12h waiting period"
    )
    assert len(texts(chat_id)) == 1


def test_tylers_real_notice_refers_an_approval_whose_reason_agrees(client, dashboard):
    whatsapp_claim(client)
    carrier_report(CLAIM, REAL_NOTICE)
    calculated(CLAIM, 286.0)
    response = record_decision(
        client, CLAIM, decision="approve", payout=286.0, section=SECTION, reason=REASON
    )
    assert response.json()["decision"]["decided_by"] == (
        f"Waiting-period check, on {MAKER}'s decision"
    )
    [under] = check_steps(dashboard)
    assert "a delay of 11h35m" in under


def test_an_unreadable_report_on_a_referred_approval_says_only_what_it_found(
    client, dashboard
):
    whatsapp_claim(client)
    carrier_report(CLAIM, "Northwind Airlines. Flight NW 1184 was cancelled.")
    calculated(CLAIM, 286.0)
    record_decision(
        client,
        CLAIM,
        decision="approve",
        payout=286.0,
        section=SECTION,
        reason="The claim is not payable.",
    )
    disagreed, not_run = check_steps(dashboard)
    assert "Referred to a handler and not paid." in disagreed
    assert not_run == (
        "The waiting-period check couldn't run: no carrier report gives a scheduled "
        "and an actual departure time."
    )
