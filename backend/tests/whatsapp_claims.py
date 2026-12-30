"""A claim made on WhatsApp in the tests: Tyler's trip delay submitted through the
intake side's operations and started by the claim agent, its approval with a carrier
report, and a photo the customer
sent after a referral, as the intake agent records it once read and checked."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from backend.database import chat_messages, chats, claims, engine, stamp
from backend.models import MessageKind
from backend.receiving import Incoming, keep
from backend.tests.claim_requests import record_decision, start
from backend.tests.intake_requests import (
    complete_draft,
    confirmed,
    draft_path,
    intake,
    press,
)
from backend.tests.rows import calculated

CLAIM = "CLM-1902"
REFERRAL = "We need the airline's letter confirming the cancellation."
LETTER = "NW 1184 on August 25, 2026 was cancelled."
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
