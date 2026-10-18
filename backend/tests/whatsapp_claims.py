"""A claim made on WhatsApp in the tests: Tyler's trip delay submitted through the
intake side's operations and started by the claim agent, and a photo the customer
sent after a referral, as the intake agent records it once read and checked."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from backend.database import chat_messages, chats, engine, stamp
from backend.models import MessageKind
from backend.receiving import Incoming, keep
from backend.tests.claim_requests import start
from backend.tests.intake_requests import (
    complete_draft,
    confirmed,
    draft_path,
    intake,
    press,
)

CLAIM = "CLM-1902"
REFERRAL = "We need the airline's letter confirming the cancellation."
LETTER = "NW 1184 on August 25, 2026 was cancelled."


def wrote(chat_id: str, ago: timedelta) -> None:
    """Set when the chat's customer last wrote."""
    with engine().begin() as db:
        moment = stamp(datetime.now(UTC) - ago)
        db.execute(
            update(chats)
            .where(chats.c.chat_id == chat_id)
            .values(customer_wrote_at=moment)
        )


def whatsapp_claim(client, ago: timedelta = timedelta(minutes=5)) -> str:
    """Tyler's trip delay of $291.00, submitted on WhatsApp as CLM-1902 and started
    by the claim agent, whose customer last wrote the time ago given; return the
    chat's id."""
    chat_id = confirmed()
    complete_draft(client, chat_id)
    intake(client, "POST", draft_path(chat_id, "/summary"))
    press(chat_id, "Submit claim")
    assert intake(client, "POST", draft_path(chat_id, "/submission")).status_code == 200
    wrote(chat_id, ago)
    start(client, CLAIM)
    return chat_id


def readable_photo(chat_id: str, flagged: bool = False) -> int:
    """A photo the customer sent on the chat, as the intake agent recorded it once
    read and checked; return its message's id."""
    with engine().begin() as db:
        message_id = keep(db, chat_id, Incoming(MessageKind.PHOTO, None), None)
        db.execute(
            update(chat_messages)
            .where(chat_messages.c.message_id == message_id)
            .values(
                document={
                    "readable": True,
                    "problem": None,
                    "name": "Northwind cancellation letter",
                    "type": "letter",
                    "content": LETTER,
                },
                screening={"reason": "Fine", "instructions_found": flagged},
                taken_in_at=stamp(datetime.now(UTC)),
            )
        )
    return message_id


def answer_referral(client, chat_id: str, message_id: int):
    path = f"/api/intake/chats/{chat_id}/referral-documents"
    return intake(client, "POST", path, {"message_id": message_id})
