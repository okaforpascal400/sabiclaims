"""What the demo's visitors may ask of the Copilot, checked before anything wakes: so
many messages for each pass, for each network address in a day and for everyone in a
day, and so much model cost for everyone in a day. Days are UTC. Each message sets an
amount aside, under a lock, so the day's cost holds when messages arrive together; its
turn's real cost replaces it, and a turn that never reports keeps the whole amount.
What visitors wrote is deleted after a week."""

import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

from fastapi import HTTPException, Request
from sqlalchemy import ColumnElement, Connection, delete, func, insert, select, update

from backend import conversations, demo_pass
from backend.database import DEMO_MESSAGES, demo_messages, locks, now

MESSAGES_A_PASS = 10
MESSAGES_AN_ADDRESS = 30
MESSAGES_A_DAY = 100
# In US dollars, for the model.
COST_A_DAY = 0.10
# About twice the dearest turn measured.
SET_ASIDE = 0.01
# Smaller than any cost, so adding up cents never refuses the last message.
ROUNDING = 1e-9
MESSAGES_KEPT = timedelta(days=2)
CONVERSATIONS_KEPT = timedelta(days=7)
PASS_USED = f"You've used the {MESSAGES_A_PASS} messages in this demo."
ADDRESS_USED = "You've used today's messages in this demo. Come back tomorrow."
DAY_USED = "The demo Copilot has reached today's limit. Come back tomorrow."
NO_LOCK = "The locks table has no row for the demo's messages."


def today() -> str:
    return datetime.now(UTC).date().isoformat()


def address_of(request: Request) -> str:
    """The visitor's network address, as a hash keyed by the app's own secret that
    changes each day. Someone calling the app directly can make one up, so it's there
    for fairness, and the day's limits are what hold."""
    forwarded = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    address = forwarded or (request.client.host if request.client else "")
    text = f"{today()} {address}".encode()
    return hmac.new(demo_pass.key().encode(), text, hashlib.sha256).hexdigest()


def take_the_lock(db: Connection) -> None:
    """Take the lock on the demo's messages until the transaction ends, as its first
    write, so a second message waits for this one and then counts it."""
    lock = update(locks).where(locks.c.name == DEMO_MESSAGES).values(taken_at=now())
    if db.execute(lock).rowcount != 1:
        raise RuntimeError(NO_LOCK)


def sent(db: Connection, *which: ColumnElement[bool]) -> int:
    query = select(func.count()).select_from(demo_messages).where(*which)
    return db.execute(query).scalar_one()


def left_for(db: Connection, visitor_id: str) -> int:
    """How many more messages a visitor's pass allows."""
    used = sent(db, demo_messages.c.visitor_id == visitor_id)
    return max(0, MESSAGES_A_PASS - used)


def check(db: Connection, visitor_id: str, address: str) -> None:
    """Take the lock, then raise a 429 that says why when a visitor's message would go
    over a limit."""
    take_the_lock(db)
    in_the_day = demo_messages.c.day == today()
    spent = select(func.coalesce(func.sum(demo_messages.c.cost), 0)).where(in_the_day)
    if left_for(db, visitor_id) == 0:
        reason = PASS_USED
    elif sent(db, in_the_day, demo_messages.c.address == address) >= (
        MESSAGES_AN_ADDRESS
    ):
        reason = ADDRESS_USED
    elif (
        sent(db, in_the_day) >= MESSAGES_A_DAY
        or db.execute(spent).scalar_one() + SET_ASIDE > COST_A_DAY + ROUNDING
    ):
        reason = DAY_USED
    else:
        return
    raise HTTPException(HTTPStatus.TOO_MANY_REQUESTS, reason)


def set_aside(db: Connection, turn_id: str, visitor_id: str, address: str) -> None:
    """Count a visitor's message, with the most its turn is expected to cost."""
    db.execute(
        insert(demo_messages).values(
            turn_id=turn_id,
            visitor_id=visitor_id,
            address=address,
            day=today(),
            cost=SET_ASIDE,
        )
    )


def settle(db: Connection, turn_id: str, cost: float) -> None:
    """Replace what a message set aside with what its turn cost."""
    db.execute(
        update(demo_messages)
        .where(demo_messages.c.turn_id == turn_id)
        .values(cost=cost)
    )


def give_back(db: Connection, turn_id: str) -> None:
    """Count a message out again when the Copilot never got it."""
    db.execute(delete(demo_messages).where(demo_messages.c.turn_id == turn_id))


def clear_old(db: Connection) -> None:
    """Delete the counts older than MESSAGES_KEPT, with the address each holds, and
    visitors' conversations older than CONVERSATIONS_KEPT, and no handler's."""
    moment = datetime.now(UTC)
    oldest = (moment - MESSAGES_KEPT).date().isoformat()
    db.execute(delete(demo_messages).where(demo_messages.c.day <= oldest))
    conversations.delete_visitors(db, moment - CONVERSATIONS_KEPT)
