"""The Copilot's records in the app: each handler's conversations, their turns and
each turn's cards. A conversation is found only for its own handler, or its own
visitor to the demo, and takes one message at a time. A turn that has worked too long
reads as stopped and stays stopped, refusing a late record. A turn proposes at most one
action, whose card proposals.py fills in, and keeps the handler's answer and what came
of it."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import Connection, RowMapping, delete, insert, select, update

from backend import proposals
from backend.database import (
    conversations,
    copilot_steps,
    copilot_turns,
    now_precisely,
    stamp_precisely,
)
from backend.dependencies import TheCopilot
from backend.models import (
    ActionResult,
    CardStatus,
    ConfirmationAnswer,
    Conversation,
    ConversationSummary,
    CopilotStep,
    CopilotStepRequest,
    CopilotStepResult,
    CopilotTurn,
    Handler,
    TurnFinishRequest,
    TurnStatus,
)
from backend.proposals import Card

TITLE_LENGTH = 120
# A turn still working this long after it started, or after the handler answered
# its confirmation, reads as stopped.
STOPPED_AFTER = timedelta(minutes=20)
# The demo's Copilot works a turn within one request, of 3 minutes at most, so one still
# working this long after it was taken has stopped.
TAKEN_STOPPED_AFTER = timedelta(minutes=4)
CONVERSATION_NOT_FOUND = "Conversation {conversation_id} not found"
TURN_NOT_FOUND = "Turn {turn_id} not found"
STEP_NOT_FOUND = "Step {step_id} not found"
STILL_WORKING = "The Copilot is still working on your last message"
ANSWER_FIRST = "Answer the confirmation first"
NOT_WORKING = "Turn {number} isn't working"
NOTHING_TO_CONFIRM = "Turn {number} isn't waiting for a confirmation"
NO_SUCH_CONFIRMATION = "That confirmation isn't waiting for an answer"
STEP_FINISHED = "Step {step_id} has finished"
ONE_A_TURN = "Only one action can be proposed in a turn"
TAKEN = "Turn {number} has been taken already"
NOTHING_PROPOSED = "Turn {number} hasn't proposed anything"


def new_conversation_id() -> str:
    """A conversation's id, which works as a Runtime session's id and as the
    memory's session: conversation- and a UUID, 49 letters, digits and hyphens."""
    return f"conversation-{uuid.uuid4()}"


def seconds_from(start: str, end: str) -> float:
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def status_of(turn: RowMapping) -> TurnStatus:
    """Where a turn stands: stopped when it is still working STOPPED_AFTER its
    start, or the answer to its confirmation, or TAKEN_STOPPED_AFTER the demo's
    Copilot took it, and otherwise as recorded."""
    working_since = turn["answered_at"] or turn["started_at"]
    allowed = STOPPED_AFTER
    if turn["taken_at"]:
        working_since, allowed = turn["taken_at"], TAKEN_STOPPED_AFTER
    if turn["status"] == TurnStatus.WORKING:
        since = datetime.now(UTC) - datetime.fromisoformat(working_since)
        if since > allowed:
            return TurnStatus.STOPPED
    return TurnStatus(turn["status"])


def seconds_of(turn: RowMapping) -> float | None:
    """How long a turn that has finished took, leaving out the wait for the
    handler's confirmation."""
    if turn["finished_at"] is None:
        return None
    worked = seconds_from(turn["started_at"], turn["finished_at"])
    if turn["paused_at"] and turn["answered_at"]:
        worked -= seconds_from(turn["paused_at"], turn["answered_at"])
    return worked


def to_step(row: RowMapping) -> CopilotStep:
    """A card, with its seconds so far while it works."""
    end = row["finished_at"] or now_precisely()
    return CopilotStep(**row, seconds=seconds_from(row["started_at"], end))


def to_turn(row: RowMapping, steps: list[CopilotStep]) -> CopilotTurn:
    """A turn with its cards, as it stands. A proposal shows once the turn is paused
    on it, without what it rests on."""
    shown = row["confirmation"]["shown"] if row["paused_at"] else None
    return CopilotTurn(
        **dict(row)
        | {
            "status": status_of(row),
            "seconds": seconds_of(row),
            "steps": steps,
            "confirmation": shown,
        }
    )


def steps_by_turn(db: Connection, turn_ids: list[str]) -> dict[str, list[CopilotStep]]:
    """The cards of the turns given, in order, by turn, in one query."""
    query = (
        select(copilot_steps)
        .where(copilot_steps.c.turn_id.in_(turn_ids))
        .order_by(copilot_steps.c.step_id)
    )
    cards: dict[str, list[CopilotStep]] = {turn_id: [] for turn_id in turn_ids}
    for row in db.execute(query).mappings():
        cards[row["turn_id"]].append(to_step(row))
    return cards


def owned(
    db: Connection, conversation_id: str, handler: Handler, visitor_id: str | None
) -> RowMapping:
    """Return one of the handler's own conversations, or the demo visitor's, or raise
    a 404, as for a conversation that isn't there."""
    query = select(conversations).where(
        conversations.c.conversation_id == conversation_id,
        conversations.c.handler_id == handler.handler_id,
        conversations.c.visitor_id == visitor_id,
    )
    row = db.execute(query).mappings().first()
    if row is None:
        message = CONVERSATION_NOT_FOUND.format(conversation_id=conversation_id)
        raise HTTPException(404, message)
    return row


def conversation(
    db: Connection,
    conversation_id: str,
    handler: Handler,
    visitor_id: str | None = None,
) -> Conversation:
    """One of the handler's conversations, or the demo visitor's, with every turn and
    its cards."""
    row = owned(db, conversation_id, handler, visitor_id)
    query = (
        select(copilot_turns)
        .where(copilot_turns.c.conversation_id == conversation_id)
        .order_by(copilot_turns.c.number)
    )
    turns = list(db.execute(query).mappings())
    cards = steps_by_turn(db, [turn["turn_id"] for turn in turns])
    return Conversation(
        conversation_id=conversation_id,
        title=row["title"],
        created_at=row["created_at"],
        turns=[to_turn(turn, cards[turn["turn_id"]]) for turn in turns],
    )


def conversations_of(
    db: Connection, handler: Handler, visitor_id: str | None
) -> list[ConversationSummary]:
    """The handler's conversations, or the demo visitor's, newest first."""
    query = (
        select(conversations)
        .where(
            conversations.c.handler_id == handler.handler_id,
            conversations.c.visitor_id == visitor_id,
        )
        .order_by(conversations.c.created_at.desc(), conversations.c.conversation_id)
    )
    return [ConversationSummary(**row) for row in db.execute(query).mappings()]


def add_turn(db: Connection, conversation_id: str, number: int, message: str) -> str:
    """Record a conversation's turn, working on its message from now, and return
    its id."""
    turn_id = str(uuid.uuid4())
    db.execute(
        insert(copilot_turns).values(
            turn_id=turn_id,
            conversation_id=conversation_id,
            number=number,
            message=message,
            status=TurnStatus.WORKING,
            started_at=now_precisely(),
        )
    )
    return turn_id


def start(
    db: Connection, handler: Handler, message: str, visitor_id: str | None = None
) -> tuple[str, str]:
    """Start a conversation for the handler, or the demo visitor, titled with its
    first message, with that message as its first turn, and return their ids."""
    conversation_id = new_conversation_id()
    db.execute(
        insert(conversations).values(
            conversation_id=conversation_id,
            handler_id=handler.handler_id,
            title=message[:TITLE_LENGTH],
            turns=1,
            created_at=now_precisely(),
            visitor_id=visitor_id,
        )
    )
    return conversation_id, add_turn(db, conversation_id, 1, message)


def latest_turn(db: Connection, row: RowMapping) -> RowMapping:
    """A conversation's latest turn."""
    query = select(copilot_turns).where(
        copilot_turns.c.conversation_id == row["conversation_id"],
        copilot_turns.c.number == row["turns"],
    )
    return db.execute(query).mappings().one()


def refuse_while_busy(turn: RowMapping) -> None:
    """Raise a 409 while a turn waits for a confirmation, or is still working and
    hasn't stopped."""
    status = status_of(turn)
    if status == TurnStatus.WAITING_FOR_CONFIRMATION:
        raise HTTPException(409, ANSWER_FIRST)
    if status == TurnStatus.WORKING:
        raise HTTPException(409, STILL_WORKING)


def next_turn(
    db: Connection,
    conversation_id: str,
    handler: Handler,
    message: str,
    visitor_id: str | None = None,
) -> str:
    """Add a turn to one of the handler's conversations, or the demo visitor's, and
    return its id."""
    return add_after(db, owned(db, conversation_id, handler, visitor_id), message)


def add_after(db: Connection, row: RowMapping, message: str) -> str:
    """Add a turn after a conversation's latest, as the row read it, once that turn
    is done, failed or stopped, and return its id. The conversation's count of
    turns moves on with a conditional update, so of two messages at once one is
    refused."""
    refuse_while_busy(latest_turn(db, row))
    number = row["turns"] + 1
    moved = db.execute(
        update(conversations)
        .where(
            conversations.c.conversation_id == row["conversation_id"],
            conversations.c.turns == row["turns"],
        )
        .values(turns=number)
    )
    if moved.rowcount != 1:
        raise HTTPException(409, STILL_WORKING)
    return add_turn(db, row["conversation_id"], number, message)


def fail_untaken(db: Connection, turn_id: str, reason: str) -> None:
    """Fail a turn the Copilot didn't take, with why."""
    db.execute(
        update(copilot_turns)
        .where(
            copilot_turns.c.turn_id == turn_id,
            copilot_turns.c.status == TurnStatus.WORKING,
        )
        .values(status=TurnStatus.FAILED, failure=reason, finished_at=now_precisely())
    )


def delete_visitors(db: Connection, before: datetime) -> None:
    """Delete the conversations visitors to the demo started before a moment, with
    their turns and cards, and no handler's."""
    old = select(conversations.c.conversation_id).where(
        conversations.c.visitor_id.is_not(None),
        conversations.c.created_at < stamp_precisely(before),
    )
    turns = select(copilot_turns.c.turn_id).where(
        copilot_turns.c.conversation_id.in_(old)
    )
    db.execute(delete(copilot_steps).where(copilot_steps.c.turn_id.in_(turns)))
    db.execute(delete(copilot_turns).where(copilot_turns.c.conversation_id.in_(old)))
    db.execute(delete(conversations).where(conversations.c.conversation_id.in_(old)))


# The Copilot's own records of a turn.


def turn_of(db: Connection, turn_id: str, copilot: TheCopilot) -> RowMapping:
    """Return a turn of the conversation the Copilot's pass is for, with how many
    turns it has, or raise a 404."""
    query = (
        select(copilot_turns, conversations.c.turns)
        .join(conversations)
        .where(
            copilot_turns.c.turn_id == turn_id,
            conversations.c.conversation_id == copilot.conversation_id,
            conversations.c.handler_id == copilot.handler.handler_id,
        )
    )
    row = db.execute(query).mappings().first()
    if row is None:
        raise HTTPException(404, TURN_NOT_FOUND.format(turn_id=turn_id))
    return row


def working_turn(db: Connection, turn_id: str, copilot: TheCopilot) -> RowMapping:
    """Return the Copilot's turn when it is its conversation's latest and still
    working, by the rule status_of reads it by, or raise a 404 or a 409. A stopped
    turn stays stopped."""
    turn = turn_of(db, turn_id, copilot)
    if turn["number"] != turn["turns"] or status_of(turn) != TurnStatus.WORKING:
        raise HTTPException(409, NOT_WORKING.format(number=turn["number"]))
    return turn


def move(db: Connection, turn: RowMapping, **values: Any) -> None:
    """Move a working turn on with the values given, or raise a 409 when another
    record moved it first."""
    moved = db.execute(
        update(copilot_turns)
        .where(
            copilot_turns.c.turn_id == turn["turn_id"],
            copilot_turns.c.status == TurnStatus.WORKING,
        )
        .values(**values)
    )
    if moved.rowcount != 1:
        raise HTTPException(409, NOT_WORKING.format(number=turn["number"]))


def take(db: Connection, turn: RowMapping) -> None:
    """Record that the demo's Copilot starts work on a working turn, or raise a 409
    when it already has, so a message the queue delivers twice is worked once."""
    taken = db.execute(
        update(copilot_turns)
        .where(
            copilot_turns.c.turn_id == turn["turn_id"],
            copilot_turns.c.status == TurnStatus.WORKING,
            copilot_turns.c.taken_at.is_(None),
        )
        .values(taken_at=now_precisely())
    )
    if taken.rowcount != 1:
        raise HTTPException(409, TAKEN.format(number=turn["number"]))


def turn_view(db: Connection, turn_id: str) -> CopilotTurn:
    """A turn as it stands, with its cards."""
    row = db.execute(
        select(copilot_turns).where(copilot_turns.c.turn_id == turn_id)
    ).mappings()
    return to_turn(row.one(), steps_by_turn(db, [turn_id])[turn_id])


def step_view(db: Connection, step_id: int) -> CopilotStep:
    query = select(copilot_steps).where(copilot_steps.c.step_id == step_id)
    return to_step(db.execute(query).mappings().one())


def add_step(db: Connection, turn: RowMapping, request: CopilotStepRequest) -> int:
    """Record a card for a tool the Copilot starts, working, and return its id."""
    query = (
        insert(copilot_steps)
        .values(
            turn_id=turn["turn_id"],
            **request.model_dump(),
            status=CardStatus.WORKING,
            sources=[],
            started_at=now_precisely(),
        )
        .returning(copilot_steps.c.step_id)
    )
    return db.execute(query).scalar_one()


def finish_step(
    db: Connection, turn: RowMapping, step_id: int, request: CopilotStepResult
) -> None:
    """Finish a working card of a turn with what came back, or raise a 404 for a
    card of another turn or a 409 for one that has finished."""
    query = select(copilot_steps.c.status).where(
        copilot_steps.c.step_id == step_id,
        copilot_steps.c.turn_id == turn["turn_id"],
    )
    if db.execute(query).scalar_one_or_none() is None:
        raise HTTPException(404, STEP_NOT_FOUND.format(step_id=step_id))
    finished = db.execute(
        update(copilot_steps)
        .where(
            copilot_steps.c.step_id == step_id,
            copilot_steps.c.status == CardStatus.WORKING,
        )
        .values(**request.model_dump(mode="json"), finished_at=now_precisely())
    )
    if finished.rowcount != 1:
        raise HTTPException(409, STEP_FINISHED.format(step_id=step_id))


def finish(db: Connection, turn: RowMapping, request: TurnFinishRequest) -> None:
    """Record a working turn's answer, with its model calls and their cost."""
    move(
        db,
        turn,
        status=TurnStatus.DONE,
        **request.model_dump(),
        finished_at=now_precisely(),
    )


def fail(db: Connection, turn: RowMapping, reason: str) -> None:
    """Record that a working turn failed, with why."""
    move(
        db, turn, status=TurnStatus.FAILED, failure=reason, finished_at=now_precisely()
    )


def propose(db: Connection, turn: RowMapping, card: Card) -> None:
    """Keep the card of the one action a working turn may propose, or raise a 409
    for a second. The handler sees it once the turn is paused on it."""
    proposed = db.execute(
        update(copilot_turns)
        .where(
            copilot_turns.c.turn_id == turn["turn_id"],
            copilot_turns.c.status == TurnStatus.WORKING,
            copilot_turns.c.confirmation.is_(None),
        )
        .values(confirmation=card.model_dump(mode="json"))
    )
    if proposed.rowcount != 1:
        raise HTTPException(409, ONE_A_TURN)


def pause(db: Connection, turn: RowMapping) -> None:
    """Show the handler the card a working turn proposed, and wait for their
    answer, or raise a 409 for a turn that proposed nothing."""
    if turn["confirmation"] is None:
        raise HTTPException(409, NOTHING_PROPOSED.format(number=turn["number"]))
    move(
        db,
        turn,
        status=TurnStatus.WAITING_FOR_CONFIRMATION,
        paused_at=now_precisely(),
    )


# The handler's answer to a confirmation.


def waiting_turn(
    db: Connection, conversation_id: str, turn_id: str, handler: Handler
) -> RowMapping:
    """Return the turn of one of the handler's conversations whose card was shown,
    if it is the one waiting for a confirmation, or raise a 404 or a 409, as for an
    older card or one answered already."""
    turn = latest_turn(db, owned(db, conversation_id, handler, None))
    if turn["turn_id"] != turn_id:
        raise HTTPException(409, NO_SUCH_CONFIRMATION)
    if turn["status"] != TurnStatus.WAITING_FOR_CONFIRMATION:
        raise HTTPException(409, NOTHING_TO_CONFIRM.format(number=turn["number"]))
    return turn


def keep_edit(
    db: Connection, handler: Handler, turn: RowMapping, text: str
) -> RowMapping:
    """Keep the text the handler left on a waiting reply's card, once it's checked,
    and return the turn with it, or raise a 409. A card that has lapsed keeps its own
    text, since its Confirm sends nothing."""
    if proposals.why_lapsed(db, handler, turn):
        return turn
    kept = db.execute(
        update(copilot_turns)
        .where(
            copilot_turns.c.turn_id == turn["turn_id"],
            copilot_turns.c.status == TurnStatus.WAITING_FOR_CONFIRMATION,
        )
        .values(confirmation=proposals.edited(db, turn, text).model_dump(mode="json"))
    )
    if kept.rowcount == 0:
        raise HTTPException(409, NOTHING_TO_CONFIRM.format(number=turn["number"]))
    query = select(copilot_turns).where(copilot_turns.c.turn_id == turn["turn_id"])
    return db.execute(query).mappings().one()


def record_answer(
    db: Connection, handler: Handler, turn: RowMapping, answer: ConfirmationAnswer
) -> ConfirmationAnswer:
    """Record the handler's answer to a turn's confirmation and when it came, move
    the turn back to working, and return the answer as recorded: a Confirm of a card
    that has lapsed is a Cancel, with why. Of two answers at once, one is refused."""
    recorded, canceled_because = proposals.taken(db, handler, turn, answer)
    answered = db.execute(
        update(copilot_turns)
        .where(
            copilot_turns.c.turn_id == turn["turn_id"],
            copilot_turns.c.status == TurnStatus.WAITING_FOR_CONFIRMATION,
        )
        .values(
            status=TurnStatus.WORKING,
            confirmation_answer=recorded,
            canceled_because=canceled_because,
            answered_at=now_precisely(),
        )
    )
    if answered.rowcount != 1:
        raise HTTPException(409, NOTHING_TO_CONFIRM.format(number=turn["number"]))
    return recorded


def record_result(db: Connection, turn_id: str, result: ActionResult) -> None:
    """Record what came of the action a turn's handler confirmed."""
    db.execute(
        update(copilot_turns)
        .where(copilot_turns.c.turn_id == turn_id)
        .values(confirmation_result=result.model_dump(mode="json"))
    )


def undo_answer(db: Connection, turn_id: str) -> None:
    """Undo an answer the Copilot didn't take, so the card waits again."""
    db.execute(
        update(copilot_turns)
        .where(
            copilot_turns.c.turn_id == turn_id,
            copilot_turns.c.status == TurnStatus.WORKING,
        )
        .values(
            status=TurnStatus.WAITING_FOR_CONFIRMATION,
            confirmation_answer=None,
            canceled_because=None,
            answered_at=None,
        )
    )
