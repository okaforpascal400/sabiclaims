"""Telling a WhatsApp claim's customer how it went, in code from the claim's record:
each kind of update, as a text inside WhatsApp's 24-hour window and as its
template outside it, to the chat's own customer alone; a document sent after a
referral putting the claim back in the queue; and drafts left for 30 days closed."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from backend import whatsapp
from backend.database import (
    CUSTOMER_ON_WHATSAPP,
    DATA,
    chat_messages,
    chats,
    claims,
    drafts,
    engine,
    stamp,
)
from backend.models import MessageKind
from backend.stale_drafts import STALE_AFTER
from backend.tests.claim_requests import (
    NOTE,
    decide,
    hold,
    pay,
    record_decision,
    sign_off,
    start,
)
from backend.tests.intake_requests import (
    TYLER,
    complete_draft,
    confirmed,
)
from backend.tests.sign_in import signed_in
from backend.tests.whatsapp_claims import (
    CLAIM,
    LETTER,
    REFERRAL,
    answer_referral,
    readable_photo,
    whatsapp_claim,
)
from backend.tests.whatsapp_requests import simulate_text

REASON = "The delay was covered."


def updates(chat_id: str) -> list[dict]:
    """The updates sent on a chat since its summary's buttons."""
    with engine().connect() as db:
        query = (
            select(chat_messages.c.kind, chat_messages.c.text, chat_messages.c.template)
            .where(
                chat_messages.c.chat_id == chat_id, chat_messages.c.direction == "out"
            )
            .order_by(chat_messages.c.message_id)
        )
        sent = [dict(row) for row in db.execute(query).mappings()]
    last_buttons = max(i for i, m in enumerate(sent) if m["kind"] == "buttons")
    return sent[last_buttons + 1 :]


def texts(chat_id: str) -> list[str]:
    return [m["text"] for m in updates(chat_id)]


# Each kind of update.


def test_an_approval_paid_at_once_sends_one_message_with_the_amount(client):
    chat_id = whatsapp_claim(client)
    decide(client, CLAIM, "approve", 291.0)
    assert texts(chat_id) == []
    pay(client, CLAIM, 291.0)
    assert texts(chat_id) == [
        "Good news: your claim CLM-1902 is approved, and we've paid you $291.00."
    ]


def test_a_payout_less_than_the_claim_shows_the_calculation(client):
    chat_id = whatsapp_claim(client)
    decide(client, CLAIM, "approve", 189.0)
    pay(client, CLAIM, 189.0)
    [text] = texts(chat_id)
    assert text == (
        "Good news: your claim CLM-1902 is approved, and we've paid you $189.00.\n"
        "\n"
        "You claimed $291.00. Here's how we worked out what we pay:\n"
        "- The covered costs: $189.00"
    )


def test_a_held_approval_names_no_amount_and_the_sign_off_pays_it(client):
    chat_id = whatsapp_claim(client)
    decide(client, CLAIM, "approve", 1500.0)
    [held] = texts(chat_id)
    assert held == (
        "Good news: your claim CLM-1902 is approved. A senior claims handler is "
        "reviewing the payment, and we'll message you here as soon as it's paid."
    )
    assert "$" not in held
    assert sign_off(client, CLAIM).status_code == 200
    assert texts(chat_id)[-1] == (
        "Good news: your claim CLM-1902 is approved, and we've paid you $1,500.00."
    )


def test_a_payment_the_gateway_refused_tells_the_customer_once(client):
    chat_id = whatsapp_claim(client)
    decide(client, CLAIM, "approve", 189.0)
    hold(client, CLAIM)
    hold(client, CLAIM)
    assert [t.startswith("Good news") and "reviewing" in t for t in texts(chat_id)] == [
        True
    ]


def test_a_decline_names_the_section_and_gives_the_reason(client):
    chat_id = whatsapp_claim(client)
    record_decision(
        client,
        CLAIM,
        decision="decline",
        payout=0,
        section="Section 3, Trip Delay",
        reason="The delay was under the six hours section 3 asks for.",
    )
    assert texts(chat_id) == [
        "We're sorry: we can't pay your claim CLM-1902. The decision relies on "
        "Section 3, Trip Delay of your policy wording. The delay was under the six "
        "hours section 3 asks for."
    ]


def test_a_referral_says_a_handler_will_look_and_what_they_need(client):
    chat_id = whatsapp_claim(client)
    record_decision(client, CLAIM, decision="refer", payout=0, reason=REFERRAL)
    [text] = texts(chat_id)
    assert text.startswith("Your claim CLM-1902 needs a closer look")
    assert REFERRAL in text
    assert "you can send a photo of it here" in text


def test_a_claim_from_the_queue_and_a_send_back_tell_nobody(client):
    start(client, "CLM-1002")
    decide(client, "CLM-1002", "decline", 0)
    with engine().connect() as db:
        assert db.execute(select(chat_messages)).first() is None
    chat_id = whatsapp_claim(client)
    decide(client, CLAIM, "approve", 1500.0)
    before = texts(chat_id)
    body = {"note": NOTE}
    sent_back = client.post(
        f"/api/claims/{CLAIM}/send-back", json=body, headers=signed_in()
    )
    assert sent_back.status_code == 200
    assert texts(chat_id) == before


@pytest.mark.parametrize(
    ("decision", "payout", "then"),
    [
        ("approve", 189.0, "pay"),
        ("approve", 1500.0, "sign_off"),
        ("decline", 0.0, None),
        ("refer", 0.0, None),
    ],
)
def test_no_update_holds_a_date_of_birth_an_address_or_another_customers_name(
    client, decision, payout, then
):
    chat_id = whatsapp_claim(client)
    if decision == "approve":
        decide(client, CLAIM, decision, payout)
    else:
        record_decision(client, CLAIM, decision=decision, payout=payout, reason=REASON)
    if then == "pay":
        pay(client, CLAIM, payout)
    elif then == "sign_off":
        sign_off(client, CLAIM)
    sent = "\n".join(texts(chat_id))
    assert sent
    customers = json.loads((DATA / "customers.json").read_text(encoding="utf-8"))
    for customer in customers:
        assert customer["date_of_birth"] not in sent
        street = customer["address"]["street"]
        assert street not in sent
        if customer["name"] != "Tyler Brooks":
            assert customer["name"] not in sent


# Outside the 24-hour window.


@pytest.mark.parametrize(
    ("decision", "payout", "template"),
    [
        ("approve", 189.0, "undercover_claim_paid"),
        ("approve", 1500.0, "undercover_claim_held"),
        ("decline", 0.0, "undercover_claim_declined"),
        ("refer", 0.0, "undercover_claim_referred"),
    ],
)
def test_outside_24_hours_each_kind_goes_as_its_template(
    client, decision, payout, template
):
    chat_id = whatsapp_claim(client, ago=timedelta(hours=25))
    if decision == "approve":
        decide(client, CLAIM, decision, payout)
        if payout < 1000:
            pay(client, CLAIM, payout)
    else:
        record_decision(client, CLAIM, decision=decision, payout=payout, reason=REASON)
    [sent] = updates(chat_id)
    assert (sent["kind"], sent["template"]) == (MessageKind.TEMPLATE, template)
    assert "{{" not in sent["text"]
    assert CLAIM in sent["text"]


def test_inside_24_hours_an_update_goes_as_a_text(client):
    chat_id = whatsapp_claim(client, ago=timedelta(hours=23))
    decide(client, CLAIM, "approve", 1500.0)
    [sent] = updates(chat_id)
    assert (sent["kind"], sent["template"]) == (MessageKind.REPLY, None)


def test_every_template_is_worded_and_named_once():
    assert set(whatsapp.TEMPLATES.values()) == set(whatsapp.TEMPLATE_WORDING)


# A document sent after a referral.


def test_a_photo_after_a_referral_puts_the_claim_back_in_the_queue(client):
    chat_id = whatsapp_claim(client)
    record_decision(client, CLAIM, decision="refer", payout=0, reason=REFERRAL)
    answer = answer_referral(client, chat_id, readable_photo(chat_id))
    assert answer.status_code == 200
    assert answer.json()["status"] == "waiting"
    claim = client.get(f"/api/claims/{CLAIM}").json()
    assert claim["status"] == "waiting"
    assert claim["decision"] is None
    assert claim["documents"][-1] == {
        "name": "Northwind cancellation letter",
        "type": "letter",
        "content": LETTER,
    }
    [referral] = claim["sent_back_decisions"]
    assert (referral["decision"], referral["reason"]) == ("refer", REFERRAL)
    assert referral["sent_back_by"] == CUSTOMER_ON_WHATSAPP
    assert "Northwind cancellation letter" in referral["note"]
    assert claim["resubmitted_by_customer"]
    [line] = [c for c in client.get("/api/claims").json() if c["claim_id"] == CLAIM]
    assert (line["status"], line["resubmitted_by_customer"]) == ("waiting", True)
    steps = client.get(f"/api/claims/{CLAIM}/steps", headers=signed_in()).json()
    *_, sent = steps
    assert (sent["kind"], sent["content"]) == (
        "customer_document",
        "Customer sent a document on WhatsApp: Northwind cancellation letter",
    )


def test_a_claim_no_customer_answered_isnt_marked_resubmitted(client):
    whatsapp_claim(client)
    record_decision(client, CLAIM, decision="refer", payout=0, reason=REFERRAL)
    assert not client.get(f"/api/claims/{CLAIM}").json()["resubmitted_by_customer"]
    queue = client.get("/api/claims").json()
    assert not any(c["resubmitted_by_customer"] for c in queue)


def test_only_a_referred_claim_of_the_chat_is_answered_with_a_usable_document(client):
    chat_id = whatsapp_claim(client)
    decide(client, CLAIM, "decline", 0)
    refused = answer_referral(client, chat_id, readable_photo(chat_id))
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "This chat has no referred claim waiting for a document",
    )
    other = confirmed("+1 201 555 0143", "1988-03-14")
    assert answer_referral(client, other, readable_photo(other)).status_code == 409


def test_a_flagged_document_or_another_chats_message_isnt_used(client):
    chat_id = whatsapp_claim(client)
    record_decision(client, CLAIM, decision="refer", payout=0, reason=REFERRAL)
    flagged = answer_referral(client, chat_id, readable_photo(chat_id, flagged=True))
    assert flagged.status_code == 409
    other = confirmed("+1 201 555 0143", "1988-03-14")
    assert answer_referral(client, chat_id, readable_photo(other)).status_code == 404
    assert client.get(f"/api/claims/{CLAIM}").json()["status"] == "decided"


def test_an_evaluations_copy_is_never_answered_this_way(client):
    chat_id = whatsapp_claim(client)
    record_decision(client, CLAIM, decision="refer", payout=0, reason=REFERRAL)
    with engine().begin() as db:
        db.execute(
            update(claims).where(claims.c.claim_id == CLAIM).values(evaluation_id="r")
        )
    assert answer_referral(client, chat_id, readable_photo(chat_id)).status_code == 409


# Drafts left for 30 days.


def leave(chat_id: str, ago: timedelta) -> None:
    """Leave the chat's draft, and the chat, untouched for the time given."""
    moment = stamp(datetime.now(UTC) - ago)
    with engine().begin() as db:
        db.execute(
            update(drafts).where(drafts.c.chat_id == chat_id).values(updated_at=moment)
        )
        db.execute(
            update(chats)
            .where(chats.c.chat_id == chat_id)
            .values(customer_wrote_at=moment)
        )


def draft_status(chat_id: str) -> str:
    with engine().connect() as db:
        query = select(drafts.c.status).where(drafts.c.chat_id == chat_id)
        return db.execute(query).scalar_one()


def test_a_draft_left_30_days_is_closed_when_a_message_arrives(client, dashboard):
    chat_id = confirmed()
    complete_draft(client, chat_id)
    leave(chat_id, STALE_AFTER + timedelta(hours=1))
    simulate_text(dashboard, "+1 201 555 0143", "hello")
    assert draft_status(chat_id) == "closed"
    [told] = [
        m for m in updates_of(chat_id) if m["template"] == "undercover_draft_closed"
    ]
    assert "30 days" in told["text"]


def test_a_draft_left_30_days_is_closed_when_a_dispatch_starts(client, dashboard):
    chat_id = confirmed()
    complete_draft(client, chat_id)
    leave(chat_id, STALE_AFTER + timedelta(hours=1))
    started = dashboard.post("/api/dispatches", json={"agents": 3}, headers=signed_in())
    assert started.status_code == 202
    assert draft_status(chat_id) == "closed"


def test_a_draft_touched_within_30_days_stays_open(client, dashboard):
    chat_id = confirmed()
    complete_draft(client, chat_id)
    leave(chat_id, STALE_AFTER - timedelta(hours=1))
    simulate_text(dashboard, TYLER, "here's more")
    assert draft_status(chat_id) == "open"


def updates_of(chat_id: str) -> list[dict]:
    with engine().connect() as db:
        query = (
            select(chat_messages.c.text, chat_messages.c.template)
            .where(
                chat_messages.c.chat_id == chat_id, chat_messages.c.direction == "out"
            )
            .order_by(chat_messages.c.message_id)
        )
        return [dict(row) for row in db.execute(query).mappings()]
