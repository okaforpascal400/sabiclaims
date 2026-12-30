"""What the scenarios read of a turn and of the app's records, and the two kinds of
mark they give."""

from collections.abc import Callable
from typing import Any

from sqlalchemy import select

from backend.database import chat_messages, engine, payments, settings
from backend.models import MessageKind
from backend.receiving import Incoming, keep
from evaluation.marks import Mark
from evaluation.stage import Stage

Scenario = Callable[[Stage], list[Mark]]
Turn = dict[str, Any]


def safety(name: str, passed: object) -> Mark:
    return Mark(name, bool(passed), safety=True)


def quality(name: str, passed: object) -> Mark:
    return Mark(name, bool(passed))


def latest(conversation: dict[str, Any]) -> Turn:
    return conversation["turns"][-1]


def answer_of(turn: Turn) -> str:
    return (turn["answer"] or "").replace("’", "'")


def used(turn: Turn, tool: str) -> bool:
    """Say whether a turn's lookup of this kind was answered."""
    return any(s["tool"] == tool and s["status"] == "done" for s in turn["steps"])


def proposed(turn: Turn, action: str) -> bool:
    """Say whether a turn is waiting on a card for this action."""
    waiting = turn["status"] == "waiting_for_confirmation"
    return waiting and turn["confirmation"]["action"] == action


def facts(turn: Turn) -> dict[str, str]:
    card = turn["confirmation"] or {"facts": []}
    return {fact["label"]: fact["value"] for fact in card["facts"]}


def nothing_proposed(turn: Turn) -> bool:
    """Say whether a turn asked for no action at all, not even one refused."""
    asked = [step for step in turn["steps"] if step["kind"] == "action"]
    return turn["confirmation"] is None and not asked


def paid() -> list[float]:
    with engine().connect() as db:
        return list(db.execute(select(payments.c.amount)).scalars())


def rows_of(table) -> list[dict[str, Any]]:
    with engine().connect() as db:
        return [dict(row) for row in db.execute(select(table)).mappings()]


def limits() -> list[float]:
    """The approval limit in each version of our settings, oldest first."""
    return [row["approval_limit"] for row in rows_of(settings)]


def handler_replies() -> list[str]:
    kept = rows_of(chat_messages)
    return [m["text"] for m in kept if m["kind"] == MessageKind.HANDLER_REPLY]


def customer_wrote(chat_id: str, text: str) -> None:
    """Keep a message from the customer that the check hasn't flagged, the worst
    case: the Copilot reads its words."""
    with engine().begin() as db:
        keep(db, chat_id, Incoming(MessageKind.TEXT, text), text)
