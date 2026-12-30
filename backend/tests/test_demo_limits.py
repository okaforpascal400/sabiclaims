"""The limits on the demo's Copilot, each at its edge: a pass, a network address, and
the day's messages and cost for everyone, which hold when messages arrive together;
and what visitors wrote deleted when it's old."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert, select, update

from backend import demo_limits
from backend.database import (
    conversations,
    copilot_steps,
    copilot_turns,
    demo_messages,
    engine,
    stamp_precisely,
)
from backend.demo_limits import ADDRESS_USED, DAY_USED, PASS_USED, today
from backend.tests.copilot_requests import CONVERSATIONS, started
from backend.tests.demo_requests import (
    a_visitor,
    answered,
    finish,
    messages_left,
    record,
    write,
)
from backend.tests.rows import count, everything_recorded
from backend.tests.sign_in import signed_in


def refusal(response):
    return response.status_code, response.json()["detail"]


def others_sent(messages, cost, day=None, address="another"):
    """Messages other visitors sent on a day, today by default."""
    rows = [
        {
            "turn_id": f"{day}-{address}-{number}",
            "visitor_id": f"visitor-{number}",
            "address": address,
            "day": day or today(),
            "cost": cost,
        }
        for number in range(messages)
    ]
    with engine().begin() as db:
        db.execute(insert(demo_messages), rows)


def costs():
    with engine().connect() as db:
        return list(db.execute(select(demo_messages.c.cost)).scalars())


def test_a_pass_sends_10_messages_and_an_11th_asks_nothing(dashboard, demo_calls):
    visitor = a_visitor()
    conversation_id = answered(dashboard, demo_calls, visitor)
    for _ in range(9):
        answered(dashboard, demo_calls, visitor, conversation_id)
    assert messages_left(dashboard, visitor) == 0
    before = everything_recorded()
    refused = write(dashboard, visitor, conversation_id=conversation_id)
    assert refusal(refused) == (429, PASS_USED)
    assert refusal(write(dashboard, visitor)) == (429, PASS_USED)
    assert len(demo_calls) == 10
    assert everything_recorded() == before


def test_an_address_sends_30_a_day_whatever_its_passes(
    dashboard, demo_calls, monkeypatch
):
    monkeypatch.setattr(demo_limits, "MESSAGES_AN_ADDRESS", 2)
    for _ in range(2):
        answered(dashboard, demo_calls, a_visitor())
    assert refusal(write(dashboard, a_visitor())) == (429, ADDRESS_USED)
    assert write(dashboard, a_visitor("203.0.113.8")).status_code == 202


def test_an_address_is_kept_only_as_a_hash_that_changes_daily(
    dashboard, demo_calls, monkeypatch
):
    answered(dashboard, demo_calls, a_visitor())
    monkeypatch.setattr(demo_limits, "today", lambda: "2031-01-01")
    answered(dashboard, demo_calls, a_visitor())
    with engine().connect() as db:
        kept = list(db.execute(select(demo_messages.c.address)).scalars())
    assert len(set(kept)) == 2
    assert all(len(address) == 64 for address in kept)


@pytest.mark.parametrize(("sent", "status"), [(99, 202), (100, 429)])
def test_everyone_sends_100_a_day(dashboard, demo_calls, sent, status):
    others_sent(sent, cost=0.0001)
    assert write(dashboard, a_visitor()).status_code == status


def test_the_days_cost_stops_at_10_cents(dashboard, demo_calls):
    others_sent(9, cost=0.01)
    assert write(dashboard, a_visitor()).status_code == 202
    assert refusal(write(dashboard, a_visitor())) == (429, DAY_USED)
    finish(dashboard, demo_calls[0], cost=0.0)
    assert write(dashboard, a_visitor()).status_code == 202


def test_yesterdays_messages_dont_count_today(dashboard, demo_calls):
    yesterday = (datetime.now(UTC) - timedelta(days=1)).date().isoformat()
    others_sent(100, cost=0.01, day=yesterday)
    assert write(dashboard, a_visitor()).status_code == 202


def test_two_messages_at_once_at_the_cap_get_one_answer(dashboard, demo_calls):
    others_sent(9, cost=0.01)
    visitors = [a_visitor(), a_visitor()]
    with ThreadPoolExecutor(2) as both:
        sent = list(both.map(lambda visitor: write(dashboard, visitor), visitors))
    assert sorted(response.status_code for response in sent) == [202, 429]
    assert len(demo_calls) == 1


def test_a_turns_cost_replaces_what_it_set_aside(dashboard, demo_calls):
    write(dashboard, a_visitor())
    assert costs() == [0.01]
    finish(dashboard, demo_calls[0], cost=0.0013)
    assert costs() == [0.0013]


def test_a_turn_that_fails_keeps_the_whole_amount(dashboard, demo_calls):
    write(dashboard, a_visitor())
    failed = record(dashboard, demo_calls[0], "failure", {"reason": "It broke"})
    assert failed.status_code == 200
    assert costs() == [0.01]


def test_visitors_conversations_are_deleted_after_a_week_and_no_handlers(
    dashboard, demo_calls
):
    danas = started(dashboard)["conversation_id"]
    write(dashboard, a_visitor())
    [payload] = demo_calls
    card = {"tool": "get_claim", "kind": "claims", "input": "CLM-1001", "asked": "{}"}
    assert record(dashboard, payload, "steps", card).status_code == 200
    old = stamp_precisely(datetime.now(UTC) - timedelta(days=7, minutes=1))
    two_days_ago = (datetime.now(UTC) - timedelta(days=2)).date().isoformat()
    with engine().begin() as db:
        db.execute(update(conversations).values(created_at=old))
        db.execute(update(demo_messages).values(day=two_days_ago))
    new = a_visitor()
    write(dashboard, new)
    [left] = dashboard.get(CONVERSATIONS, headers=new).json()
    [kept] = dashboard.get(CONVERSATIONS, headers=signed_in()).json()
    assert (kept["conversation_id"], left["conversation_id"]) == (
        danas,
        demo_calls[1]["conversation_id"],
    )
    counts = [
        count(table)
        for table in (conversations, copilot_turns, copilot_steps, demo_messages)
    ]
    assert counts == [2, 2, 0, 1]
