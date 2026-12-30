"""A handler's own reply on WhatsApp, proposed by the Copilot and sent once they
confirm: the reasons it's refused, what it may promise, that it goes as any other
message does with the text the handler left on its card, that a chat with no claim yet
may be answered, and that the intake agent is told of it."""

from datetime import timedelta

import pytest
from sqlalchemy import select, update

from backend.chats import confirmed_chat
from backend.database import chat_messages, chats, engine
from backend.proposals import NO_CLAIM_YET, NOT_EDITABLE, SENT, SENT_EDITED
from backend.replies import (
    NOT_DELIVERED,
    ONE_OF_THEM,
    WINDOW_CLOSED,
    amounts_in,
    replies_in,
)
from backend.tests.claim_requests import decide, held, send_back
from backend.tests.copilot_requests import (
    answer,
    confirm_edited,
    latest,
    pass_in,
    propose,
    started,
    waiting_for,
)
from backend.tests.intake_requests import (
    TYLER,
    complete_draft,
    intake,
    new_chat,
    turn_path,
)
from backend.tests.intake_requests import confirmed as confirmed_chat_id
from backend.tests.sign_in import signed_in
from backend.tests.whatsapp_claims import CLAIM, whatsapp_claim, wrote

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


# What a reply may promise.


@pytest.mark.parametrize(
    "text",
    [
        "Good news, Tyler: we'll pay you $291.00 tomorrow.",
        "Your claim is approved.",
        "Your payment is on its way.",
    ],
)
def test_a_promise_our_records_dont_bear_out_gets_no_card(client, dashboard, text):
    chat_id = whatsapp_claim(client)
    status, detail = refusal_of(dashboard, text=text)
    assert (status, detail.startswith("The message says")) == (409, True)
    assert sent_on(chat_id) == []


def test_a_promise_that_stopped_being_true_isnt_sent(client, dashboard):
    chat_id = whatsapp_claim(client)
    decide(client, CLAIM, "approve", 1500.0)
    text = "Your claim is approved, and a senior handler is looking at the payment."
    card = waiting_for(dashboard, "reply_to_customer", claim_id=CLAIM, text=text)
    send_back(client, CLAIM)
    turn = latest(answer(dashboard, *card).json())
    assert turn["confirmation_answer"] == "cancel"
    assert "isn't approved" in turn["canceled_because"]
    assert sent_on(chat_id) == []


# A message the handler changes on its card.

HERS = "Hi Tyler, thanks for the receipt. We'll write to you here by Friday."


def on_a_card(dashboard):
    return waiting_for(dashboard, "reply_to_customer", claim_id=CLAIM, text=TEXT)


def test_the_text_she_left_on_the_card_is_what_is_sent_once(client, dashboard):
    chat_id = whatsapp_claim(client)
    card = on_a_card(dashboard)
    turn = latest(confirm_edited(dashboard, *card, HERS).json())
    assert turn["confirmation"]["text"] == HERS
    assert turn["confirmation_result"]["text"] == SENT_EDITED
    assert confirm_edited(dashboard, *card, HERS).status_code == 409
    assert sent_on(chat_id) == [HERS]


def test_text_left_as_it_was_isnt_said_to_be_changed(client, dashboard):
    whatsapp_claim(client)
    turn = latest(confirm_edited(dashboard, *on_a_card(dashboard), TEXT).json())
    assert turn["confirmation_result"]["text"] == SENT


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("We have your receipt of $500.", "isn't an amount on claim"),
        ("We'll pay you this week.", "The message says"),
    ],
)
def test_a_change_our_records_dont_bear_out_leaves_the_card_waiting(
    client, dashboard, text, said
):
    chat_id = whatsapp_claim(client)
    card = on_a_card(dashboard)
    refused = confirm_edited(dashboard, *card, text)
    assert refused.status_code == 409
    assert said in refused.json()["detail"]
    assert sent_on(chat_id) == []
    assert (
        latest(confirm_edited(dashboard, *card, HERS).json())["confirmation"]["text"]
        == HERS
    )
    assert sent_on(chat_id) == [HERS]


@pytest.mark.parametrize("text", ["", "   ", "x" * 1001])
def test_an_empty_or_too_long_change_is_refused(client, dashboard, text):
    chat_id = whatsapp_claim(client)
    assert confirm_edited(dashboard, *on_a_card(dashboard), text).status_code == 422
    assert sent_on(chat_id) == []


def test_only_a_message_can_be_changed_on_its_card(client, dashboard):
    held(client, "CLM-1003", 3750.0)
    card = waiting_for(dashboard, "sign_off_claim", claim_id="CLM-1003")
    refused = confirm_edited(dashboard, *card, "Pay them double")
    assert (refused.status_code, refused.json()["detail"]) == (409, NOT_EDITABLE)


def test_the_copilots_pass_cant_change_a_message_or_send_it(client, dashboard):
    chat_id = whatsapp_claim(client)
    card = on_a_card(dashboard)
    refused = confirm_edited(dashboard, *card, HERS, pass_in(card[0]))
    assert refused.status_code == 403
    assert sent_on(chat_id) == []


def test_a_changed_message_still_lapses_when_the_customer_writes(client, dashboard):
    chat_id = whatsapp_claim(client)
    card = on_a_card(dashboard)
    dashboard.post(
        "/api/simulator/messages",
        json={"number": TYLER, "text": "Any news?"},
        headers=signed_in(),
    )
    turn = latest(confirm_edited(dashboard, *card, HERS).json())
    assert turn["confirmation_answer"] == "cancel"
    assert turn["confirmation"]["text"] == TEXT
    assert sent_on(chat_id) == []


# A chat with no claim yet.


def about_a_chat(dashboard, chat_id, text):
    turn_id = latest(started(dashboard))["turn_id"]
    return propose(dashboard, turn_id, "reply_to_customer", chat_id=chat_id, text=text)


@pytest.fixture
def unmade(client):
    """Tyler's chat with a claim complete and not submitted."""
    chat_id = confirmed_chat_id()
    complete_draft(client, chat_id)
    wrote(chat_id, timedelta(minutes=5))
    return chat_id


def test_a_reply_in_a_chat_with_no_claim_yet(dashboard, unmade):
    card = waiting_for(dashboard, "reply_to_customer", chat_id=unmade, text=TEXT)
    turn = latest(answer(dashboard, *card).json())
    assert turn["confirmation"]["claim_id"] is None
    assert {"label": "Claim", "value": NO_CLAIM_YET} in turn["confirmation"]["facts"]
    assert turn["confirmation_result"]["status"] == "done"
    assert sent_on(unmade) == [TEXT]


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("That comes to $300.", "the claim this chat is making"),
        ("Your claim will be paid.", "has no claim yet"),
    ],
)
def test_with_no_claim_yet_only_the_drafts_amounts_and_no_promise(
    dashboard, unmade, text, said
):
    refused = about_a_chat(dashboard, unmade, text)
    assert refused.status_code == 409
    assert said in refused.json()["detail"]
    assert about_a_chat(dashboard, unmade, "So far, $291.00.").status_code == 200


def test_a_chat_whose_claim_is_made_is_about_that_claim(client, dashboard):
    chat_id = whatsapp_claim(client)
    assert about_a_chat(dashboard, chat_id, TEXT).json()["claim_id"] == CLAIM


def test_a_chat_that_hasnt_said_who_it_is_gets_nothing(dashboard):
    chat_id = new_chat()
    wrote(chat_id, timedelta(minutes=5))
    assert about_a_chat(dashboard, chat_id, "Hello").status_code == 403


def test_a_chat_with_nothing_made_may_be_answered_without_amounts(dashboard):
    chat_id = confirmed_chat_id()
    wrote(chat_id, timedelta(minutes=5))
    assert about_a_chat(dashboard, chat_id, "How can we help?").status_code == 200
    assert about_a_chat(dashboard, chat_id, "It's $5.").status_code == 409


def test_a_reply_names_a_claim_or_a_chat_and_not_both(client, dashboard):
    chat_id = whatsapp_claim(client)
    turn_id = latest(started(dashboard))["turn_id"]
    for named in ({}, {"claim_id": CLAIM, "chat_id": chat_id}):
        refused = propose(dashboard, turn_id, "reply_to_customer", text=TEXT, **named)
        assert (refused.status_code, refused.json()["detail"]) == (422, ONE_OF_THEM)
