"""The claim a WhatsApp chat is building, kept in the app's records rather than in the
model's memory: one open draft for each chat at a time, changed only through the
intake side's operations, each checked here, and submitted as an ordinary waiting
claim once the customer has seen its summary and pressed Submit claim."""

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import Connection, RowMapping, insert, select, update

from backend.database import chat_messages, claims, drafts, now, policies, waiting_claim
from backend.models import (
    AttachRequest,
    ChatStatus,
    ClaimSource,
    Direction,
    DocumentNeeded,
    Draft,
    DraftChange,
    DraftItem,
    DraftStatus,
    FlagRequest,
    MessageKind,
    SummaryButton,
    to_the_cent,
)
from backend.money import dollars

NOT_THEIR_POLICY = "Policy {policy_id} isn't one of this customer's active policies"
NOT_COMPLETE = "The draft isn't complete: it needs {missing}"
NO_SUMMARY = "The customer hasn't been shown the summary of this draft"
NOTHING_TO_SUBMIT = "This chat has no draft waiting to be submitted"
NOT_PRESSED = "The customer hasn't pressed Submit claim under the latest summary"
ACTIVE = "active"
CLAIM_NUMBER = re.compile(r"CLM-(\d+)")
# What a draft needs before its summary is shown, by field, in plain words.
NEEDED = {
    "policy_id": "the trip",
    "claim_type": "the kind of claim",
    "incident_date": "the date of the incident",
    "incident_location": "the place of the incident",
    "summary": "a summary",
    "story": "what happened",
    "items": "at least one item",
}
STATED_AND_DOCUMENT = (
    "The customer first said {stated} for {description}; the document shows {document}."
)
DOESNT_HAVE = "The customer says they don't have {name}."
OPEN = (DraftStatus.OPEN, DraftStatus.SUMMARY_SHOWN)


def dumped(models: list[Any]) -> list[dict[str, Any]]:
    return [model.model_dump(mode="json") for model in models]


def to_draft(row: RowMapping) -> Draft:
    return Draft(**{field: row[field] for field in Draft.model_fields})


def latest_draft(db: Connection, chat_id: str) -> RowMapping | None:
    """A chat's newest draft, whatever its status, or none."""
    query = (
        select(drafts)
        .where(drafts.c.chat_id == chat_id)
        .order_by(drafts.c.created_at.desc(), drafts.c.draft_id.desc())
    )
    return db.execute(query).mappings().first()


def open_draft(db: Connection, chat: RowMapping) -> RowMapping:
    """A confirmed chat's open draft, started empty when it has none."""
    latest = latest_draft(db, chat["chat_id"])
    if latest is not None and latest["status"] in OPEN:
        return latest
    draft_id = f"draft-{uuid.uuid4()}"
    moment = now()
    db.execute(
        insert(drafts).values(
            draft_id=draft_id,
            chat_id=chat["chat_id"],
            customer_id=chat["customer_id"],
            status=DraftStatus.OPEN,
            items=[],
            documents=[],
            documents_needed=[],
            documents_asked_for=[],
            customer_has_no=[],
            flagged_documents=[],
            created_at=moment,
            updated_at=moment,
        )
    )
    return draft_row(db, draft_id)


def draft_row(db: Connection, draft_id: str) -> RowMapping:
    return (
        db.execute(select(drafts).where(drafts.c.draft_id == draft_id)).mappings().one()
    )


def write(db: Connection, chat: RowMapping, **values: Any) -> Draft:
    """Change a chat's open draft, which opens it again if its summary was shown,
    and return it."""
    draft = open_draft(db, chat)
    db.execute(
        update(drafts)
        .where(drafts.c.draft_id == draft["draft_id"])
        .values(**values, status=DraftStatus.OPEN, updated_at=now())
    )
    return to_draft(draft_row(db, draft["draft_id"]))


def check_policy(db: Connection, chat: RowMapping, policy_id: str) -> None:
    """Refuse a policy that isn't one of the chat's customer's active policies with a
    422, as for one that isn't there, so nothing says whose it is."""
    query = select(policies.c.record).where(policies.c.policy_id == policy_id)
    record = db.execute(query).scalar_one_or_none()
    if (
        record is None
        or record["customer_id"] != chat["customer_id"]
        or record["status"] != ACTIVE
    ):
        raise HTTPException(422, NOT_THEIR_POLICY.format(policy_id=policy_id))


def change(db: Connection, chat: RowMapping, request: DraftChange) -> Draft:
    """Change what the draft holds of the claim, leaving each field given as null
    as it is."""
    if request.policy_id is not None:
        check_policy(db, chat, request.policy_id)
    given = {field: str(value) for field, value in request if value is not None}
    return write(db, chat, **given)


def set_items(db: Connection, chat: RowMapping, items: list[DraftItem]) -> Draft:
    return write(db, chat, items=dumped(items))


def add_types(known: list[str], documents: list[DocumentNeeded]) -> list[str]:
    """The document types known, with any new ones added, in order."""
    return list(dict.fromkeys([*known, *(document.type for document in documents)]))


def note_needed(
    db: Connection, chat: RowMapping, documents: list[DocumentNeeded]
) -> Draft:
    """Set the documents still needed, and add each to those asked for."""
    asked = add_types(open_draft(db, chat)["documents_asked_for"], documents)
    return write(
        db, chat, documents_needed=dumped(documents), documents_asked_for=asked
    )


def without(
    needed: list[dict[str, Any]], document: DocumentNeeded
) -> list[dict[str, Any]]:
    """The documents needed, less the one the customer says they don't have, by its
    name."""
    return [n for n in needed if n["name"].casefold() != document.name.casefold()]


def note_missing(db: Connection, chat: RowMapping, document: DocumentNeeded) -> Draft:
    """Record a document the customer says they don't have, which was asked for and
    is no longer needed. Only the document of that name leaves the documents
    needed; another of its type is still needed."""
    draft = open_draft(db, chat)
    needed = without(draft["documents_needed"], document)
    has_no = [*draft["customer_has_no"], document.model_dump(mode="json")]
    return write(
        db,
        chat,
        documents_needed=needed,
        customer_has_no=has_no,
        documents_asked_for=add_types(draft["documents_asked_for"], [document]),
    )


def attach(db: Connection, chat: RowMapping, request: AttachRequest) -> Draft:
    """Attach a document read from one of the customer's photos."""
    documents = [*open_draft(db, chat)["documents"], request.model_dump(mode="json")]
    return write(db, chat, documents=documents)


def flag(db: Connection, chat: RowMapping, request: FlagRequest) -> Draft:
    """Keep a document the check flagged out of the draft, with the check's
    reason."""
    flagged = [
        *open_draft(db, chat)["flagged_documents"],
        request.model_dump(mode="json"),
    ]
    return write(db, chat, flagged_documents=flagged)


def missing_from(draft: RowMapping) -> list[str]:
    """What a draft still needs before its summary can be shown, in plain words."""
    return [words for field, words in NEEDED.items() if not draft[field]]


def summary_shown(db: Connection, chat: RowMapping) -> Draft:
    """Mark a complete draft's summary as shown to the customer, or raise a 409
    saying what it still needs."""
    draft = open_draft(db, chat)
    if missing := missing_from(draft):
        raise HTTPException(409, NOT_COMPLETE.format(missing=", ".join(missing)))
    db.execute(
        update(drafts)
        .where(drafts.c.draft_id == draft["draft_id"])
        .values(status=DraftStatus.SUMMARY_SHOWN)
    )
    return to_draft(draft_row(db, draft["draft_id"]))


def next_claim_id(db: Connection) -> str:
    """The next claim's id: one more than the highest CLM number in our records."""
    numbers = [
        int(match[1])
        for claim_id in db.execute(select(claims.c.claim_id)).scalars()
        if (match := CLAIM_NUMBER.fullmatch(claim_id))
    ]
    return f"CLM-{max(numbers, default=1000) + 1}"


def differing(draft: RowMapping) -> list[DraftItem]:
    """A draft's items whose stated amount differs from their document's."""
    return [
        item
        for item in map(DraftItem.model_validate, draft["items"])
        if item.stated_amount is not None
        and item.document_amount is not None
        and item.stated_amount != item.document_amount
    ]


def intake_notes(draft: RowMapping) -> list[str]:
    """What the claim agent should know of how the claim was made: each stated
    amount that differs from its document, and each document the customer says
    they don't have."""
    notes = [
        STATED_AND_DOCUMENT.format(
            stated=dollars(item.stated_amount or 0),
            description=item.description,
            document=dollars(item.document_amount or 0),
        )
        for item in differing(draft)
    ]
    return notes + [
        DOESNT_HAVE.format(name=n["name"]) for n in draft["customer_has_no"]
    ]


def claim_record(draft: RowMapping, claim_id: str) -> dict[str, Any]:
    """A draft as a claim's record, in the shape of every other claim's."""
    items = [DraftItem.model_validate(item) for item in draft["items"]]
    return {
        "claim_id": claim_id,
        "policy_id": draft["policy_id"],
        "customer_id": draft["customer_id"],
        "claim_type": draft["claim_type"],
        "submitted_on": datetime.now(UTC).date().isoformat(),
        "incident_date": draft["incident_date"],
        "incident_location": draft["incident_location"],
        "summary": draft["summary"],
        "story": draft["story"],
        "items": [
            {"description": i.description, "category": i.category, "amount": i.amount}
            for i in items
        ],
        "amount_claimed": to_the_cent(sum(item.amount for item in items)),
        "documents": [
            {"name": d["name"], "type": d["type"], "content": d["content"]}
            for d in draft["documents"]
        ],
        "status": "open",
    }


def latest_message(db: Connection, chat_id: str, direction: Direction, kind: str):
    """A chat's latest message one way of one kind, or none."""
    query = (
        select(chat_messages)
        .where(
            chat_messages.c.chat_id == chat_id,
            chat_messages.c.direction == direction,
            chat_messages.c.kind == kind,
        )
        .order_by(chat_messages.c.message_id.desc())
    )
    return db.execute(query).mappings().first()


def pressed_submit(db: Connection, chat_id: str) -> bool:
    """Say whether the customer's latest press of a button came after the latest
    summary's buttons, and was Submit claim."""
    buttons = latest_message(db, chat_id, Direction.OUT, MessageKind.BUTTONS)
    press = latest_message(db, chat_id, Direction.IN, MessageKind.BUTTON)
    return (
        buttons is not None
        and press is not None
        and press["message_id"] > buttons["message_id"]
        and press["text"] == SummaryButton.SUBMIT
    )


def submit(db: Connection, chat: RowMapping) -> dict[str, Any]:
    """Submit a chat's draft, once its summary has been shown, as a waiting claim in
    our queue, from WhatsApp, with the chat's id, the intake agent's notes and the
    documents the check flagged, and return its record. Of two submissions at
    once, only the first moves the draft. An intake evaluation's draft is
    submitted under its own id and never enters the queue, where the dispatcher
    would find it: the evaluation scores the draft."""
    draft = latest_draft(db, chat["chat_id"])
    if draft is None or draft["status"] not in OPEN:
        raise HTTPException(409, NOTHING_TO_SUBMIT)
    if draft["status"] != DraftStatus.SUMMARY_SHOWN:
        raise HTTPException(409, NO_SUMMARY)
    if not pressed_submit(db, chat["chat_id"]):
        raise HTTPException(409, NOT_PRESSED)
    evaluated = chat["evaluation_id"] is not None
    claim_id = draft["draft_id"] if evaluated else next_claim_id(db)
    record = claim_record(draft, claim_id)
    moved = db.execute(
        update(drafts)
        .where(
            drafts.c.draft_id == draft["draft_id"],
            drafts.c.status == DraftStatus.SUMMARY_SHOWN,
        )
        .values(
            status=DraftStatus.SUBMITTED,
            claim_id=record["claim_id"],
            updated_at=now(),
        )
    )
    if moved.rowcount != 1:
        raise HTTPException(409, NOTHING_TO_SUBMIT)
    if evaluated:
        return record
    db.execute(
        insert(claims).values(
            waiting_claim(
                record,
                source=ClaimSource.WHATSAPP,
                chat_id=chat["chat_id"],
                intake_notes=intake_notes(draft),
                flagged_documents=[
                    {"name": f["name"], "reason": f["reason"]}
                    for f in draft["flagged_documents"]
                ],
            )
        )
    )
    return record


def chat_status(db: Connection, chat: RowMapping) -> ChatStatus:
    """Where a chat stands: confirming until its customer is, then as its newest
    draft stands."""
    return status_of(chat, latest_draft(db, chat["chat_id"]))


def status_of(chat: RowMapping, draft: RowMapping | None) -> ChatStatus:
    """Where a chat stands, given its newest draft, if any."""
    if chat["customer_id"] is None:
        return ChatStatus.CONFIRMING
    if draft is None:
        return ChatStatus.COLLECTING
    return {
        DraftStatus.OPEN: ChatStatus.COLLECTING,
        DraftStatus.SUMMARY_SHOWN: ChatStatus.WAITING_TO_SUBMIT,
        DraftStatus.SUBMITTED: ChatStatus.SUBMITTED,
        DraftStatus.CLOSED: ChatStatus.CLOSED,
    }[DraftStatus(draft["status"])]
