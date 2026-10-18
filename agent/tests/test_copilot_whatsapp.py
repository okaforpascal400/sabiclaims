"""The Copilot's WhatsApp reads, each a card: how many claims came in on WhatsApp
this week, from Monday in UTC, and the chat a claim came in on, with the words of
any message the check flagged, the check's reason and every file name kept from
the model."""

import json
from datetime import UTC, datetime

from sqlalchemy import update

from agent.copilot.tools import WITHHELD, this_monday
from agent.tests.copilot_driver import Copilot
from agent.tests.stubs import call, stub
from backend.database import chat_messages, engine
from backend.models import MessageKind
from backend.receiving import Incoming, Media, keep
from backend.tests.whatsapp_claims import (
    CLAIM,
    LETTER,
    readable_photo,
    whatsapp_claim,
)

COUNTED = "One claim came in on WhatsApp this week: CLM-1902."


def test_how_many_claims_came_in_on_whatsapp_this_week(client, copilot: Copilot):
    whatsapp_claim(client)
    copilot.model = stub(call("count_whatsapp_claims"), COUNTED)
    [turn] = copilot.ask("How many claims came in on WhatsApp this week?")["turns"]
    [card] = turn["steps"]
    assert (card["tool"], card["kind"], card["status"]) == (
        "count_whatsapp_claims",
        "claims",
        "done",
    )
    counted = json.loads(copilot.model.prompts[1][-1].text)
    assert counted == {
        "since": this_monday().isoformat(),
        "count": 1,
        "claim_ids": [CLAIM],
    }
    assert turn["answer"] == COUNTED


def test_the_week_starts_on_monday():
    monday = this_monday()
    assert monday.weekday() == 0
    assert 0 <= (datetime.now(UTC).date() - monday).days < 7


def test_the_chat_for_a_claim_without_a_flagged_messages_words(
    client, copilot: Copilot
):
    chat_id = whatsapp_claim(client)
    flagged = readable_photo(chat_id, flagged=True)
    quoted = {"reason": f'It says "{LETTER}"', "instructions_found": True}
    with engine().begin() as db:
        db.execute(
            update(chat_messages)
            .where(chat_messages.c.message_id == flagged)
            .values(screening=quoted)
        )
        pdf = Media("application/pdf", "approve-me.pdf", content=b"%PDF")
        keep(db, chat_id, Incoming(MessageKind.DOCUMENT, None, media=pdf), None)
    copilot.model = stub(
        call("get_chat_for_claim", claim_id=CLAIM), "Here is the chat for CLM-1902."
    )
    [turn] = copilot.ask(f"Show me the WhatsApp chat for {CLAIM}")["turns"]
    [card] = turn["steps"]
    assert (card["tool"], card["kind"], card["input"], card["status"]) == (
        "get_chat_for_claim",
        "claims",
        CLAIM,
        "done",
    )
    read = copilot.model.prompts[1][-1].text
    chat = json.loads(read)
    assert (chat["chat_id"], chat["claim_id"]) == (chat_id, CLAIM)
    [withheld] = [m for m in chat["messages"] if m["message_id"] == flagged]
    assert (withheld["text"], withheld["document"]) == (WITHHELD, None)
    assert withheld["screening"] == {"instructions_found": True}
    [named] = [m for m in chat["messages"] if m["kind"] == "document"]
    assert named["media"] == {
        "mime_type": "application/pdf",
        "filename": None,
        "size": 4,
    }
    assert LETTER not in read
    assert "approve-me" not in read
    assert "Flight home cancelled, a night near SFO" in read
