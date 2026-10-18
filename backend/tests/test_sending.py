"""Every message we send on WhatsApp goes through the outbox, recorded on its chat and
sent through Meta unless the chat is simulated; the summary is written from the
draft in our records and sent with its two buttons, within WhatsApp's limits; and
a draft is submitted only once the customer has pressed Submit claim."""

import httpx
import pytest
from sqlalchemy import select

from backend import outbox, whatsapp
from backend.chats import find_chat
from backend.database import chat_messages, engine
from backend.intake_summary import BUTTONS_TEXT
from backend.models import MessageKind
from backend.outbox import Outgoing
from backend.tests.intake_requests import (
    TYLER,
    complete_draft,
    confirmed,
    draft_path,
    intake,
    item,
    new_chat,
    press,
    turn_path,
)
from backend.tests.whatsapp_requests import (
    META_ACCESS,
    PHONE_NUMBER_ID,
    simulate_text,
)

SENT = ("kind", "text", "buttons", "template")


def sent_on(chat_id: str) -> list[dict]:
    """The messages we sent a chat's customer, as recorded."""
    with engine().connect() as db:
        query = (
            select(*(chat_messages.c[name] for name in SENT))
            .where(
                chat_messages.c.chat_id == chat_id, chat_messages.c.direction == "out"
            )
            .order_by(chat_messages.c.message_id)
        )
        return [dict(row) for row in db.execute(query).mappings()]


def send(chat_id: str, message: Outgoing) -> None:
    with engine().begin() as db:
        outbox.send(db, find_chat(db, chat_id), message)


# The outbox.


def test_the_outbox_records_a_simulated_chats_message_and_sends_nothing(
    meta, cloud_api
):
    chat_id = new_chat()
    send(chat_id, Outgoing(MessageKind.REPLY, "Thanks, Tyler."))
    assert sent_on(chat_id) == [
        {"kind": "reply", "text": "Thanks, Tyler.", "buttons": [], "template": None}
    ]
    assert meta.requests == []


def test_the_outbox_sends_through_meta_with_the_token_and_the_number_id(
    meta, cloud_api
):
    chat_id = new_chat(simulated=False)
    send(chat_id, Outgoing(MessageKind.REPLY, "Thanks, Tyler."))
    send(chat_id, Outgoing(MessageKind.BUTTONS, "Is it right?", ("Yes", "No")))
    send(
        chat_id,
        Outgoing(
            MessageKind.TEMPLATE,
            "Your claim CLM-1902 has been paid.",
            template=outbox.Template("claim_paid", ["CLM-1902"]),
        ),
    )
    text, buttons, template = meta.sent
    assert text["to"] == "16155550169"
    assert text["text"] == {"body": "Thanks, Tyler."}
    assert [
        b["reply"]["title"] for b in buttons["interactive"]["action"]["buttons"]
    ] == [
        "Yes",
        "No",
    ]
    assert template["template"]["name"] == "claim_paid"
    assert template["template"]["components"][0]["parameters"] == [
        {"type": "text", "text": "CLM-1902"}
    ]
    for request in meta.requests:
        assert request.url.path == f"/v23.0/{PHONE_NUMBER_ID}/messages"
        assert request.headers["Authorization"] == f"Bearer {META_ACCESS}"
    assert sent_on(chat_id)[2]["template"] == "claim_paid"


def test_with_whatsapp_not_set_up_the_outbox_sends_nothing(meta):
    chat_id = new_chat(simulated=False)
    send(chat_id, Outgoing(MessageKind.REPLY, "Thanks, Tyler."))
    assert meta.requests == []
    assert len(sent_on(chat_id)) == 1


def test_a_send_meta_refuses_is_logged_and_the_message_kept(
    cloud_api, monkeypatch, caplog
):
    refusing = httpx.Client(
        base_url=whatsapp.GRAPH_API,
        transport=httpx.MockTransport(lambda request: httpx.Response(400)),
    )
    monkeypatch.setattr(whatsapp, "meta", refusing)
    chat_id = new_chat(simulated=False)
    send(chat_id, Outgoing(MessageKind.REPLY, "Thanks, Tyler."))
    assert "wasn't sent" in caplog.text
    assert len(sent_on(chat_id)) == 1


# Replies in a turn.


def test_a_reply_is_sent_in_a_working_turn_alone(client, dashboard, agent_calls):
    simulate_text(dashboard, TYLER, "hi")
    simulate_text(dashboard, TYLER, "02/08/1995")
    [call] = agent_calls
    path = turn_path(call["chat_id"], call["turn_id"])
    reply = intake(client, "POST", f"{path}/replies", {"text": "Sorry to hear it."})
    assert reply.status_code == 200
    assert sent_on(call["chat_id"])[-1]["text"] == "Sorry to hear it."
    intake(client, "POST", f"{path}/failure", {"reason": "Stopped"})
    late = intake(client, "POST", f"{path}/replies", {"text": "Another"})
    assert late.status_code == 409


# The summary.


def test_the_summary_is_sent_as_a_text_and_its_buttons(client):
    chat_id = confirmed()
    complete_draft(client, chat_id)
    text = intake(client, "POST", draft_path(chat_id, "/summary")).json()["text"]
    summary, buttons = sent_on(chat_id)
    assert summary == {
        "kind": "summary",
        "text": text,
        "buttons": [],
        "template": None,
    }
    assert buttons == {
        "kind": "buttons",
        "text": BUTTONS_TEXT,
        "buttons": ["Submit claim", "Change something"],
        "template": None,
    }
    assert len(summary["text"]) <= whatsapp.TEXT_LIMIT
    assert len(buttons["text"]) <= whatsapp.BUTTONS_BODY_LIMIT
    assert all(len(b) <= whatsapp.BUTTON_TITLE_LIMIT for b in buttons["buttons"])


def test_the_summary_follows_the_draft_whatever_the_model_wrote(client):
    """The model can only change the draft through the API; the summary is written
    from what the draft then holds."""
    chat_id = confirmed()
    complete_draft(client, chat_id)
    first = intake(client, "POST", draft_path(chat_id, "/summary")).json()["text"]
    assert "Total: $291.00" in first
    hotel = item("Airport hotel", "accommodation", 150.0, document_amount=150.0)
    intake(client, "PUT", draft_path(chat_id, "/items"), {"items": [hotel]})
    second = intake(client, "POST", draft_path(chat_id, "/summary")).json()["text"]
    assert "Total: $150.00" in second
    assert "Taxis" not in second
    assert [m["text"] for m in sent_on(chat_id) if m["kind"] == "summary"] == [
        first,
        second,
    ]


def test_a_long_summary_is_sent_in_pieces_within_the_limit(client):
    chat_id = confirmed()
    complete_draft(client, chat_id)
    items = [
        item(f"Item {n} " + "x" * 180, "other", 1.0 + n, document_amount=1.0 + n)
        for n in range(40)
    ]
    intake(client, "PUT", draft_path(chat_id, "/items"), {"items": items})
    text = intake(client, "POST", draft_path(chat_id, "/summary")).json()["text"]
    pieces = [m["text"] for m in sent_on(chat_id) if m["kind"] == "summary"]
    assert len(pieces) > 1
    assert all(len(piece) <= whatsapp.TEXT_LIMIT for piece in pieces)
    assert "\n".join(pieces) == text


@pytest.mark.parametrize(
    "text",
    ["short", "a\nb\nc", "x" * 5000, ("line\n" * 2000).strip(), ""],
    ids=["short", "lines", "one long line", "many lines", "empty"],
)
def test_pieces_keep_every_character_within_the_limit(text):
    pieces = whatsapp.pieces_of(text)
    assert all(len(piece) <= whatsapp.TEXT_LIMIT for piece in pieces)
    assert "".join(pieces).replace("\n", "") == text.replace("\n", "")


# Submitting.


def test_a_draft_is_submitted_only_once_the_customer_presses_submit(client):
    chat_id = confirmed()
    complete_draft(client, chat_id)
    press(chat_id, "Submit claim")
    intake(client, "POST", draft_path(chat_id, "/summary"))
    early = intake(client, "POST", draft_path(chat_id, "/submission"))
    assert (early.status_code, early.json()["detail"]) == (
        409,
        "The customer hasn't pressed Submit claim under the latest summary",
    )
    press(chat_id, "Change something")
    changed = intake(client, "POST", draft_path(chat_id, "/submission"))
    assert changed.status_code == 409
    press(chat_id, "Submit claim")
    assert intake(client, "POST", draft_path(chat_id, "/submission")).status_code == 200
