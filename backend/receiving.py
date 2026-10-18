"""The one way a customer's WhatsApp message comes in, from Meta's webhook or the
phone simulator alike: a message Meta delivers again is ignored; a chat not yet
confirmed is answered here, in code, and never reaches the agent; and a confirmed
chat's message is kept for the intake agent, which takes it in a turn of its own or
the next one."""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Connection, RowMapping, insert, select, update

from backend import chat_turns, outbox, stale_drafts
from backend.chats import (
    ASK_BIRTH_DATE,
    BIRTH_DATE_GIVEN,
    REFUSAL,
    Identity,
    Scenario,
    answer_birth_date,
    ask_for_birth_date,
    chat_for,
    locked,
)
from backend.database import chat_media, chat_messages, chats, now
from backend.models import Direction, MessageKind
from backend.outbox import Outgoing


@dataclass(frozen=True)
class Media:
    """A message's photo, PDF or voice note: Meta's id for it, to download when it
    is first read, or its bytes, from the simulator."""

    mime_type: str
    filename: str | None
    meta_media_id: str | None = None
    content: bytes | None = None


@dataclass(frozen=True)
class Incoming:
    """A customer's message as it came: its kind, its text or caption, Meta's id
    for it and its media."""

    kind: MessageKind
    text: str | None
    meta_id: str | None = None
    media: Media | None = None


def seen(db: Connection, meta_id: str | None) -> bool:
    """Say whether Meta has delivered this message before."""
    if meta_id is None:
        return False
    query = select(chat_messages.c.message_id).where(chat_messages.c.meta_id == meta_id)
    return db.execute(query).first() is not None


def keep(
    db: Connection,
    chat_id: str,
    incoming: Incoming,
    text: str | None,
    taken_in: bool = False,
) -> int:
    """Record a customer's message, with its media, and return its id. A message
    already taken in, such as an answer to the date of birth question, never goes
    to a turn."""
    moment = now()
    message_id = db.execute(
        insert(chat_messages)
        .values(
            chat_id=chat_id,
            direction=Direction.IN,
            kind=incoming.kind,
            meta_id=incoming.meta_id,
            text=text,
            buttons=[],
            taken_in_at=moment if taken_in else None,
            created_at=moment,
        )
        .returning(chat_messages.c.message_id)
    ).scalar_one()
    if media := incoming.media:
        db.execute(
            insert(chat_media).values(
                message_id=message_id,
                meta_media_id=media.meta_media_id,
                mime_type=media.mime_type,
                filename=media.filename,
                size=None if media.content is None else len(media.content),
                content=media.content,
            )
        )
    return message_id


def identify(db: Connection, chat: RowMapping, incoming: Incoming) -> None:
    """Answer a chat that isn't confirmed, in code. A locked chat gets the refusal.
    A first message is kept for the intake agent and the date of birth asked for,
    as it is again for a photo or a voice note while the question waits. A text
    then is the answer: kept only as given, checked, and the refusal sent when it
    doesn't confirm the chat."""
    moment = datetime.now(UTC)
    is_text = incoming.kind == MessageKind.TEXT
    if locked(chat, moment):
        keep(db, chat["chat_id"], incoming, BIRTH_DATE_GIVEN if is_text else None, True)
        outbox.send(db, chat, Outgoing(MessageKind.REPLY, REFUSAL))
        return
    if not chat["asked_for_birth_date"] or not is_text:
        keep(db, chat["chat_id"], incoming, incoming.text)
        ask_for_birth_date(db, chat["chat_id"])
        outbox.send(db, chat, Outgoing(MessageKind.REPLY, ASK_BIRTH_DATE))
        return
    keep(db, chat["chat_id"], incoming, BIRTH_DATE_GIVEN, taken_in=True)
    if answer_birth_date(db, chat, incoming.text or "", moment) == Identity.REFUSED:
        outbox.send(db, chat, Outgoing(MessageKind.REPLY, REFUSAL))


def receive(
    db: Connection,
    number: str,
    incoming: Incoming,
    simulated: bool,
    scenario: Scenario | None = None,
) -> str:
    """Take a customer's message from a number, once, and return its chat's id. A
    confirmed chat's message, and the messages kept from before it was confirmed,
    go to the intake agent in a turn, now or after the one working."""
    stale_drafts.close_stale_drafts(db)
    chat = chat_for(db, number, simulated, scenario)
    if seen(db, incoming.meta_id):
        return chat["chat_id"]
    db.execute(
        update(chats)
        .where(chats.c.chat_id == chat["chat_id"])
        .values(customer_wrote_at=now())
    )
    if chat["customer_id"] is None:
        identify(db, chat, incoming)
    else:
        keep(db, chat["chat_id"], incoming, incoming.text)
    chat_turns.hand_on(db, chat["chat_id"])
    return chat["chat_id"]
