"""A handler's own reply on WhatsApp, proposed by the Copilot and sent once they
confirm: the four reasons it's refused, that it goes as any other message does, and
that the intake agent is told of it."""

from datetime import timedelta

import pytest
from sqlalchemy import select, update

from backend.chats import confirmed_chat
from backend.database import chat_messages, chats, engine
from backend.replies import NOT_DELIVERED, WINDOW_CLOSED, amounts_in, replies_in
from backend.tests.claim_requests import decide
from backend.tests.copilot_requests import (
    answer,
    latest,
    propose,
    started,
    waiting_for,
)
from backend.tests.intake_requests import TYLER, intake, turn_path
from backend.tests.sign_in import signed_in
from backend.tests.whatsapp_claims import CLAIM, whatsapp_claim

TEXT = "Thanks, Tyler. We have your hotel receipt of $189.00."


def refusal_of(dashboard, claim_id=CLAIM, text=TEXT):
    turn_id = latest(started(dashboard))["turn_id"]
    refused = propose(
        dashboard, turn_id, "reply_to_customer", claim_id=claim_id, text=text
    )
    return refused.status_code, refused.json().get("detail")


def sent_on(chat_id):
    query = select(chat_messages.c.text).where(
        chat_messages.c.chat_id == chat_id, chat_messages.c.kind == "handler_reply"
    )
    with engine().connect() as db:
        return list(db.execute(query).scalars())


def confirmed(dashboard, text=TEXT):
    conversation = waiting_for(
        dashboard, "reply_to_customer", claim_id=CLAIM, text=text
    )
    return latest(answer(dashboard, *conversation).json())["confirmation_result"]


def test_the_customer_gets_the_text_on_the_card_once(client, dashboard):
    chat_id = whatsapp_claim(client)
    assert confirmed(dashboard)["text"] == "Sent to the customer on WhatsApp"
    assert sent_on(chat_id) == [TEXT]
    chat = dashboard.get(f"/api/claims/{CLAIM}/chat", headers=signed_in()).json()
    assert chat["messages"][-1]["kind"] == "handler_reply"
    assert chat["messages"][-1]["direction"] == "out"


def test_the_card_names_the_customer_and_shows_the_whole_message(client, dashboard):
    whatsapp_claim(client)
    turn_id = latest(started(dashboard))["turn_id"]
    card = propose(
        dashboard, turn_id, "reply_to_customer", claim_id=CLAIM, text=TEXT
    ).json()
    assert card["facts"] == [{"label": "To", "value": "Tyler Brooks"}]
    assert (card["claim_id"], card["text"]) == (CLAIM, TEXT)


def test_a_claim_from_elsewhere_has_nobody_to_write_to(dashboard):
    assert refusal_of(dashboard, "CLM-1001") == (
        409,
        "Claim CLM-1001 didn't come in on WhatsApp",
    )


def test_a_chat_that_isnt_confirmed_gets_nothing(client, dashboard):
    chat_id = whatsapp_claim(client)
    with engine().begin() as db:
        db.execute(
            update(chats).where(chats.c.chat_id == chat_id).values(customer_id=None)
        )
    assert refusal_of(dashboard)[0] == 403


def test_outside_the_24_hour_window_it_is_refused(client, dashboard):
    whatsapp_claim(client, ago=timedelta(hours=25))
    assert refusal_of(dashboard) == (409, WINDOW_CLOSED)


@pytest.mark.parametrize(
    "text",
    [
        "We'll pay you $5,000 tomorrow.",
        "We'll pay 291 dollars and 50 USD more.",
        "Your payout is US$ 290.99.",
        "You'll get €189.01 back.",
        "We'll pay $5k.",
    ],
)
def test_an_amount_the_claim_doesnt_hold_is_refused(client, dashboard, text):
    chat_id = whatsapp_claim(client)
    status, detail = refusal_of(dashboard, text=text)
    assert status == 409
    assert detail.endswith(f"isn't an amount on claim {CLAIM}")
    assert sent_on(chat_id) == []


def test_the_claims_own_amounts_and_other_numbers_are_fine(client, dashboard):
    whatsapp_claim(client)
    decide(client, CLAIM, "approve", 1500.0)
    text = "Your claim for $291 is with us: 189.00 dollars of it, or USD 1,500. 2 days."
    assert confirmed(dashboard, text)["status"] == "done"


@pytest.mark.parametrize(
    ("text", "amounts"),
    [
        ("Pay $1,250.50 now", {"$1,250.50": 125050}),
        ("30 euros or £4", {"30 euros": 3000, "£4": 400}),
        ("5,000 $ or 20$", {"5,000 $": 500000, "20$": 2000}),
        ("$5k, 5k dollars", {"$5k": None, "5k dollars": None}),
        ("$5 000 or 5 thousand USD", {"$5 000": None, "5 thousand USD": None}),
        ("Flight NW 1184 on August 25, 2026", {}),
        ("Night 1 $62.00", {"$62.00": 6200}),
    ],
)
def test_the_amounts_a_text_names(text, amounts):
    assert amounts_in(text) == amounts


def test_a_message_whatsapp_refuses_is_said_not_to_have_gone(
    client, dashboard, monkeypatch
):
    whatsapp_claim(client)
    monkeypatch.setattr("backend.replies.outbox.send", lambda *_: undelivered())
    monkeypatch.setattr("backend.replies.cloud_api", object)
    with engine().begin() as db:
        db.execute(update(chats).values(simulated=False))
    result = confirmed(dashboard)
    assert (result["status"], result["text"]) == ("refused", NOT_DELIVERED)


def test_the_intake_agent_isnt_told_of_a_reply_the_customer_never_got(
    client, dashboard, monkeypatch
):
    chat_id = whatsapp_claim(client)
    confirmed(dashboard)
    with engine().connect() as db:
        assert replies_in(db, confirmed_chat(db, chat_id)) == [TEXT]
    monkeypatch.setattr("backend.replies.cloud_api", object)
    with engine().begin() as db:
        db.execute(update(chats).values(simulated=False))
        assert replies_in(db, confirmed_chat(db, chat_id)) == []


def undelivered():
    """The id of a message kept with no id from Meta."""
    with engine().connect() as db:
        return db.execute(select(chat_messages.c.message_id)).scalars().first()


def test_the_intake_agent_is_told_what_handlers_wrote(client, dashboard, agent_calls):
    chat_id = whatsapp_claim(client)
    confirmed(dashboard)
    dashboard.post(
        "/api/simulator/messages",
        json={"number": TYLER, "text": "Thank you!"},
        headers=signed_in(),
    )
    turn_id = agent_calls[-1]["turn_id"]
    turn = intake(client, "GET", turn_path(chat_id, turn_id)).json()
    assert turn["handler_replies"] == [TEXT]
