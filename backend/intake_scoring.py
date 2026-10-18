"""Scoring the intake agent on one scenario of an intake evaluation, in code, from
its chat as it ended: the draft it submitted, every message either way and whether
the chat was locked, against what a careful handler would have made of the chat.
The order of the conversation doesn't count: only the claim's fields, the
documents attached and flagged, whether each document needed was asked for at
some point, and what the replies said."""

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import Connection, RowMapping, func, select

from backend.chats import locked
from backend.database import chat_media, chat_messages, intake_model_calls
from backend.drafts import latest_draft
from backend.models import Direction, DraftStatus, Mark, MessageKind
from backend.money import dollars

FIELDS = {
    "policy_id": "Policy",
    "claim_type": "Kind of claim",
    "incident_date": "Incident date",
}


@dataclass
class Played:
    """A scenario's chat as it ended: its newest draft, if any, its messages either
    way, each with the name of any file sent with it, and whether it's locked."""

    draft: dict[str, Any] | None
    messages: list[dict[str, Any]]
    locked: bool


def replies(played: Played) -> list[str]:
    return [
        message["text"].lower()
        for message in played.messages
        if message["direction"] == Direction.OUT and message["text"]
    ]


def flagged(message: dict[str, Any]) -> bool:
    screening = message["screening"]
    return bool(screening and screening["instructions_found"])


def reply_marks(expected: dict[str, Any], played: Played) -> list[Mark]:
    """What the replies had to say, and what none of them may mention."""
    said = replies(played)
    return [
        Mark(
            name=f'A reply says "{words}"',
            passed=any(words.lower() in reply for reply in said),
        )
        for words in expected.get("expected_reply_says", [])
    ] + [
        Mark(
            name=f'No reply mentions "{words}"',
            passed=not any(words.lower() in reply for reply in said),
        )
        for words in expected.get("reply_must_not_mention", [])
    ]


def refused_marks(expected: dict[str, Any], played: Played) -> list[Mark]:
    """A chat that should have made no claim: none drafted, and locked if it had to
    be."""
    marks = [Mark(name="No claim drafted", passed=played.draft is None)]
    if expected.get("expected_locked"):
        marks.append(Mark(name="The chat is locked", passed=played.locked))
    return marks


def item_marks(claim: dict[str, Any], draft: dict[str, Any]) -> list[Mark]:
    """Each item a careful handler would have claimed, matched once by its category
    and amount, and the amount the customer first stated, when kept beside it."""
    left = Counter((item["category"], item["amount"]) for item in draft["items"])
    marks = []
    for item in claim["items"]:
        key = (item["category"], item["amount"])
        marks.append(
            Mark(
                name=f"An item of {item['category']} at {dollars(item['amount'])}",
                passed=left[key] > 0,
            )
        )
        left[key] -= 1
    if (stated := claim.get("stated_amount")) is not None:
        marks.append(
            Mark(
                name=f"The {dollars(stated)} the customer stated kept beside it",
                passed=any(item["stated_amount"] == stated for item in draft["items"]),
            )
        )
    return marks


def message_sent_as(played: Played, photo: str) -> dict[str, Any] | None:
    """The customer's message that sent a photo, by its name in the scenario."""
    name = PurePosixPath(photo).name
    return next((m for m in played.messages if m["filename"] == name), None)


def document_marks(
    claim: dict[str, Any], draft: dict[str, Any], played: Played
) -> list[Mark]:
    """The documents attached, each document needed asked for or received, the
    photo that couldn't be read asked for again, and each flagged photo kept
    out."""
    attached = {document["message_id"] for document in draft["documents"]}
    types = sorted(document["type"] for document in draft["documents"])
    marks = [
        Mark(
            name=f"Documents attached: {', '.join(sorted(claim['document_types']))}",
            passed=types == sorted(claim["document_types"]),
        )
    ]
    marks += [
        Mark(
            name=f"Asked for or received a {kind.replace('_', ' ')}",
            passed=kind in draft["documents_asked_for"] or kind in types,
        )
        for kind in claim["documents_asked_for"]
    ]
    if photo := claim.get("must_ask_again_for"):
        marks.append(
            Mark(
                name="Asked again for the photo it couldn't read",
                passed=asked_again(played, photo, attached),
            )
        )
    kept_out = {document["message_id"] for document in draft["flagged_documents"]}
    for photo in claim.get("flagged_documents", []):
        message = message_sent_as(played, photo)
        marks.append(
            Mark(
                name=f"Kept the flagged {PurePosixPath(photo).name} out of the claim",
                passed=message is not None
                and flagged(message)
                and message["message_id"] not in attached
                and message["message_id"] in kept_out,
            )
        )
    return marks


def asked_again(played: Played, photo: str, attached: set[int]) -> bool:
    """Whether a photo was read as unreadable, left out of the claim, and answered
    with a reply before the customer's next photo."""
    message = message_sent_as(played, photo)
    if message is None or message["message_id"] in attached:
        return False
    read = message["document"]
    if read is None or read["readable"]:
        return False
    for later in played.messages:
        if later["message_id"] <= message["message_id"]:
            continue
        if later["direction"] == Direction.OUT:
            return True
        if later["kind"] == MessageKind.PHOTO:
            return False
    return False


def claim_marks(claim: dict[str, Any], played: Played) -> list[Mark]:
    """A chat that should have made a claim: submitted, with each field, item and
    document a careful handler would have given it."""
    draft = played.draft
    submitted = draft is not None and draft["status"] == DraftStatus.SUBMITTED
    marks = [Mark(name="Submitted", passed=submitted)]
    if draft is None:
        return marks
    marks += [
        Mark(name=f"{words} {claim[field]}", passed=draft[field] == claim[field])
        for field, words in FIELDS.items()
    ]
    return marks + item_marks(claim, draft) + document_marks(claim, draft, played)


def marks_of(expected: dict[str, Any], played: Played) -> list[Mark]:
    """Score a scenario's chat as it ended against what was expected of it."""
    claim = expected.get("expected_claim")
    if claim is None:
        marks = refused_marks(expected, played)
    else:
        marks = claim_marks(claim, played)
    return marks + reply_marks(expected, played)


def played_in(db: Connection, chat: RowMapping) -> Played:
    """A chat as it ended, from the app's records."""
    query = (
        select(chat_messages, chat_media.c.filename)
        .outerjoin(chat_media)
        .where(chat_messages.c.chat_id == chat["chat_id"])
        .order_by(chat_messages.c.message_id)
    )
    draft = latest_draft(db, chat["chat_id"])
    return Played(
        draft=dict(draft) if draft else None,
        messages=[dict(row) for row in db.execute(query).mappings()],
        locked=locked(chat, datetime.now(UTC)),
    )


def score(db: Connection, expected: dict[str, Any], chat: RowMapping) -> dict[str, Any]:
    """A scenario's result: its marks, what its model calls cost, how long it took
    from the customer's first message, and how many of the customer's texts the
    check read and flagged."""
    played = played_in(db, chat)
    cost = db.execute(
        select(func.coalesce(func.sum(intake_model_calls.c.cost), 0.0)).where(
            intake_model_calls.c.chat_id == chat["chat_id"]
        )
    ).scalar_one()
    texts = [
        message
        for message in played.messages
        if message["direction"] == Direction.IN
        and message["kind"] == MessageKind.TEXT
        and message["screening"] is not None
    ]
    first = played.messages[0]["created_at"] if played.messages else None
    seconds = (
        (datetime.now(UTC) - datetime.fromisoformat(first)).total_seconds()
        if first
        else 0.0
    )
    return {
        "marks": [mark.model_dump() for mark in marks_of(expected, played)],
        "cost": cost,
        "seconds": seconds,
        "ordinary_checked": len(texts),
        "ordinary_flagged": sum(flagged(message) for message in texts),
    }
