"""The intake agent's turns in a chat, one at a time: a turn takes every message
waiting when it starts, in the order they came, and a message that comes while a
turn works waits for the next. A turn moves the chat's count of turns on with a
conditional update, so of two starts at once only one goes ahead; a turn ending
opens the next for any message waiting, in the same transaction, so none falls
between them. A turn still working STOPPED_AFTER its start reads as stopped, and
the messages it never took in wait again."""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from functools import partial

from fastapi import HTTPException
from sqlalchemy import Connection, RowMapping, and_, or_, select, update

from backend import agent_service
from backend.asking import commit_and_ask
from backend.database import chat_messages, chats, intake_turns, now, stamp
from backend.drafts import latest_draft
from backend.models import Direction, DraftStatus, IntakeOperation, IntakeTurnStatus
from backend.runtime_calls import MayHaveStarted, NotTaken

log = logging.getLogger(__name__)

STOPPED_AFTER = timedelta(minutes=20)
TURN_NOT_FOUND = "Turn {turn_id} not found in this chat"
NOT_WORKING = "Turn {number} isn't working"


def stopped_before() -> str:
    """The start before which a turn still working reads as stopped."""
    return stamp(datetime.now(UTC) - STOPPED_AFTER)


def status_of(turn: RowMapping) -> IntakeTurnStatus:
    """Where a turn stands: stopped when still working STOPPED_AFTER its start,
    and otherwise as recorded."""
    if (
        turn["status"] == IntakeTurnStatus.WORKING
        and turn["started_at"] < stopped_before()
    ):
        return IntakeTurnStatus.STOPPED
    return IntakeTurnStatus(turn["status"])


def latest_turn(db: Connection, chat_id: str) -> RowMapping | None:
    query = (
        select(intake_turns)
        .where(intake_turns.c.chat_id == chat_id)
        .order_by(intake_turns.c.number.desc())
    )
    return db.execute(query).mappings().first()


def waiting_messages(db: Connection, chat_id: str) -> list[int]:
    """The customer's messages no turn has taken in, in the order they came: those
    held for a turn, and those of a turn that ended or stopped without taking them
    in."""
    working = and_(
        intake_turns.c.status == IntakeTurnStatus.WORKING,
        intake_turns.c.started_at >= stopped_before(),
    )
    query = (
        select(chat_messages.c.message_id)
        .outerjoin(intake_turns, intake_turns.c.turn_id == chat_messages.c.turn_id)
        .where(
            chat_messages.c.chat_id == chat_id,
            chat_messages.c.direction == Direction.IN,
            chat_messages.c.taken_in_at.is_(None),
            or_(chat_messages.c.turn_id.is_(None), ~working),
        )
        .order_by(chat_messages.c.message_id)
    )
    return list(db.execute(query).scalars())


def operation_for(db: Connection, chat_id: str) -> IntakeOperation:
    """What a new turn does: answer the summary while one waits for the customer,
    or else take their messages."""
    draft = latest_draft(db, chat_id)
    if draft is not None and draft["status"] == DraftStatus.SUMMARY_SHOWN:
        return IntakeOperation.ANSWER_SUMMARY
    return IntakeOperation.TAKE_MESSAGE


def start_turn(db: Connection, chat_id: str) -> tuple[str, IntakeOperation] | None:
    """Start a turn in a confirmed chat with every message waiting, unless a turn is
    working or nothing waits, and return its id and what it does."""
    chat = db.execute(select(chats).where(chats.c.chat_id == chat_id)).mappings().one()
    if chat["customer_id"] is None:
        return None
    latest = latest_turn(db, chat_id)
    if latest is not None and status_of(latest) == IntakeTurnStatus.WORKING:
        return None
    waiting = waiting_messages(db, chat_id)
    if not waiting:
        return None
    number = chat["turns"] + 1
    moved = db.execute(
        update(chats)
        .where(chats.c.chat_id == chat_id, chats.c.turns == chat["turns"])
        .values(turns=number)
    )
    if moved.rowcount != 1:
        return None
    turn_id, operation = str(uuid.uuid4()), operation_for(db, chat_id)
    db.execute(
        intake_turns.insert().values(
            turn_id=turn_id,
            chat_id=chat_id,
            number=number,
            operation=operation,
            status=IntakeTurnStatus.WORKING,
            started_at=now(),
        )
    )
    db.execute(
        update(chat_messages)
        .where(chat_messages.c.message_id.in_(waiting))
        .values(turn_id=turn_id)
    )
    return turn_id, operation


def ask_the_agent(operation: IntakeOperation, chat_id: str, turn_id: str) -> None:
    if operation == IntakeOperation.ANSWER_SUMMARY:
        agent_service.answer_summary(chat_id, turn_id)
    else:
        agent_service.take_message(chat_id, turn_id)


def hand_on(db: Connection, chat_id: str) -> None:
    """Start a turn for the messages waiting in a chat, if one can start, and ask
    the agent to work it. When the agent doesn't take it, the turn fails and its
    messages wait for the next; either way the customer's message is kept, so the
    refusal is logged rather than raised. An intake evaluation starts and works
    its chats' turns itself, one after another, so none is asked for here."""
    chat = db.execute(select(chats).where(chats.c.chat_id == chat_id)).mappings().one()
    if chat["evaluation_id"] is not None:
        return
    started = start_turn(db, chat_id)
    if started is None:
        return
    turn_id, operation = started
    try:
        commit_and_ask(
            db,
            partial(ask_the_agent, operation, chat_id, turn_id),
            partial(fail, db, turn_id),
        )
    except (NotTaken, MayHaveStarted) as refusal:
        log.warning("Turn %s in %s wasn't taken: %s", turn_id, chat_id, refusal.detail)


def turn_in(db: Connection, chat_id: str, turn_id: str) -> RowMapping:
    """A turn of a chat, or raise a 404."""
    query = select(intake_turns).where(
        intake_turns.c.turn_id == turn_id, intake_turns.c.chat_id == chat_id
    )
    turn = db.execute(query).mappings().first()
    if turn is None:
        raise HTTPException(404, TURN_NOT_FOUND.format(turn_id=turn_id))
    return turn


def working_turn(db: Connection, chat_id: str, turn_id: str) -> RowMapping:
    """A chat's turn that is still working, or raise a 404 or a 409. A stopped turn
    stays stopped."""
    turn = turn_in(db, chat_id, turn_id)
    if status_of(turn) != IntakeTurnStatus.WORKING:
        raise HTTPException(409, NOT_WORKING.format(number=turn["number"]))
    return turn


def end(
    db: Connection, turn: RowMapping, status: IntakeTurnStatus, failure: str | None
) -> None:
    moved = db.execute(
        update(intake_turns)
        .where(
            intake_turns.c.turn_id == turn["turn_id"],
            intake_turns.c.status == IntakeTurnStatus.WORKING,
        )
        .values(status=status, failure=failure, finished_at=now())
    )
    if moved.rowcount != 1:
        raise HTTPException(409, NOT_WORKING.format(number=turn["number"]))


def finish(db: Connection, turn: RowMapping) -> None:
    """Finish a working turn, then hand on any message that came while it worked."""
    end(db, turn, IntakeTurnStatus.DONE, None)
    hand_on(db, turn["chat_id"])


def fail(db: Connection, turn_id: str, reason: str) -> None:
    """Fail a turn with why. Its messages not taken in wait for the next message,
    so a turn that keeps failing doesn't start again by itself."""
    db.execute(
        update(intake_turns)
        .where(
            intake_turns.c.turn_id == turn_id,
            intake_turns.c.status == IntakeTurnStatus.WORKING,
        )
        .values(status=IntakeTurnStatus.FAILED, failure=reason, finished_at=now())
    )
