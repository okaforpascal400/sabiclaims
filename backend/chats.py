"""The WhatsApp chats in the app's records: one for each number that messages us, and
who it is, decided in code. Everyone is asked for their date of birth first,
whatever their number, so a stranger can't learn whether a number is a customer's.
A date of birth that matches a customer on the number confirms the chat; any other
answer, or any answer from a number we don't know, gets the same refusal, and the
third wrong answer locks the chat for 24 hours."""

import uuid
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, NamedTuple

from fastapi import HTTPException
from sqlalchemy import Connection, RowMapping, and_, insert, select, update

from backend.database import chats, customers, now, stamp
from backend.identity_check import born_on, digits_of

WRONG_ANSWERS = 3
LOCKED_FOR = timedelta(hours=24)
ASK_BIRTH_DATE = (
    "Hello, this is UnderCover Travel Insurance. Before we go on, please tell us "
    "your date of birth, such as 14 March 1990."
)
# The one answer to a number we don't know, a wrong date of birth and a locked
# chat, which names no person, number or policy.
REFUSAL = (
    "Sorry, we can't find a policy for this number. Please contact our customer "
    "service team on +1 800 555 0100."
)
# What a customer's answer to the date of birth question is kept as.
BIRTH_DATE_GIVEN = "(date of birth given)"
CHAT_NOT_FOUND = "Chat {chat_id} not found"
NOT_CONFIRMED = "This chat isn't confirmed"


class Identity(StrEnum):
    """What an answer to the date of birth question did."""

    CONFIRMED = "confirmed"
    REFUSED = "refused"


def new_chat_id() -> str:
    """A chat's id, which also names its thread: chat- and a UUID."""
    return f"chat-{uuid.uuid4()}"


class Scenario(NamedTuple):
    """A scenario of an intake evaluation, whose chat is its own."""

    evaluation_id: str
    scenario_id: str


def chat_for(
    db: Connection, number: str, simulated: bool, scenario: Scenario | None = None
) -> RowMapping:
    """The chat of a number, made the first time it writes. Each scenario of an
    intake evaluation has a chat of its own, even for a number another plays."""
    phone = digits_of(number)
    query = select(chats).where(
        chats.c.phone == phone,
        chats.c.evaluation_id.is_(None)
        if scenario is None
        else and_(
            chats.c.evaluation_id == scenario.evaluation_id,
            chats.c.scenario_id == scenario.scenario_id,
        ),
    )
    row = db.execute(query).mappings().first()
    if row is not None:
        return row
    chat_id = new_chat_id()
    db.execute(
        insert(chats).values(
            chat_id=chat_id,
            phone=phone,
            customer_id=None,
            asked_for_birth_date=False,
            wrong_answers=0,
            locked_until=None,
            simulated=simulated,
            evaluation_id=scenario and scenario.evaluation_id,
            scenario_id=scenario and scenario.scenario_id,
            turns=0,
            created_at=now(),
        )
    )
    return find_chat(db, chat_id)


def find_chat(db: Connection, chat_id: str) -> RowMapping:
    """One chat's row, or raise a 404."""
    row = db.execute(select(chats).where(chats.c.chat_id == chat_id)).mappings()
    found = row.first()
    if found is None:
        raise HTTPException(404, CHAT_NOT_FOUND.format(chat_id=chat_id))
    return found


def confirmed_chat(db: Connection, chat_id: str) -> RowMapping:
    """A chat whose customer is confirmed, or raise a 404, or a 403 for one that
    isn't confirmed."""
    chat = find_chat(db, chat_id)
    if chat["customer_id"] is None:
        raise HTTPException(403, NOT_CONFIRMED)
    return chat


def customers_on(db: Connection, phone: str) -> list[dict[str, Any]]:
    """The records of every customer whose phone number is this one, in id order:
    usually one, sometimes two who share a number, or none."""
    query = select(customers.c.record).order_by(customers.c.customer_id)
    return [
        record
        for record in db.execute(query).scalars()
        if digits_of(record["phone"]) == phone
    ]


def locked(chat: RowMapping, moment: datetime) -> bool:
    """Say whether a chat is locked at a moment, after three wrong answers."""
    until = chat["locked_until"]
    return until is not None and datetime.fromisoformat(until) > moment


def ask_for_birth_date(db: Connection, chat_id: str) -> None:
    """Record that a chat has been asked for the date of birth."""
    db.execute(
        update(chats)
        .where(chats.c.chat_id == chat_id)
        .values(asked_for_birth_date=True)
    )


def answer_birth_date(
    db: Connection, chat: RowMapping, answer: str, moment: datetime
) -> Identity:
    """Check an answer to the date of birth question against the customers on the
    chat's number. A match confirms the chat for that customer; a miss counts as a
    wrong answer, and the third locks the chat for LOCKED_FOR. A locked chat
    refuses every answer, and counts none."""
    if locked(chat, moment):
        return Identity.REFUSED
    matches = [
        record
        for record in customers_on(db, chat["phone"])
        if born_on(answer, record["date_of_birth"])
    ]
    if matches:
        db.execute(
            update(chats)
            .where(chats.c.chat_id == chat["chat_id"])
            .values(
                customer_id=matches[0]["customer_id"],
                wrong_answers=0,
                locked_until=None,
            )
        )
        return Identity.CONFIRMED
    count_wrong_answer(db, chat["chat_id"], moment)
    return Identity.REFUSED


def count_wrong_answer(db: Connection, chat_id: str, moment: datetime) -> None:
    """Count a wrong answer, and lock the chat on the third, starting the count
    again for when the lock ends."""
    db.execute(
        update(chats)
        .where(chats.c.chat_id == chat_id)
        .values(wrong_answers=chats.c.wrong_answers + 1)
    )
    if find_chat(db, chat_id)["wrong_answers"] >= WRONG_ANSWERS:
        db.execute(
            update(chats)
            .where(chats.c.chat_id == chat_id)
            .values(wrong_answers=0, locked_until=stamp(moment + LOCKED_FOR))
        )
