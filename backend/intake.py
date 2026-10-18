"""The intake side's operations, each on one confirmed chat and for the intake side's
key alone: the chat's customer, their active policies and their claims' status,
the chat's draft, and submitting it. Every path names the chat and nothing else,
so the intake side can reach no other customer's records."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import Connection, RowMapping, select

from backend import drafts
from backend.chats import confirmed_chat
from backend.database import claims, customers, policies
from backend.dependencies import Database, IntakeKey
from backend.intake_summary import summary_of
from backend.models import (
    AttachRequest,
    DocumentsNeededRequest,
    Draft,
    DraftChange,
    FlagRequest,
    IntakeChat,
    ItemsRequest,
    MissingDocumentRequest,
    MyClaim,
    MyPolicy,
    Summary,
)

router = APIRouter(dependencies=[IntakeKey])

CHAT = "/api/intake/chats/{chat_id}"
DRAFT = CHAT + "/draft"


def the_chat(chat_id: str, db: Database) -> RowMapping:
    """The confirmed chat a request names."""
    return confirmed_chat(db, chat_id)


Chat = Annotated[RowMapping, Depends(the_chat)]


def claim_of(db: Connection, claim_id: str) -> MyClaim:
    query = select(claims.c.record, claims.c.status).where(
        claims.c.claim_id == claim_id
    )
    row = db.execute(query).mappings().one()
    return MyClaim(**row["record"] | {"status": row["status"]})


@router.get(CHAT, operation_id="get_intake_chat")
def get_intake_chat(chat: Chat, db: Database) -> IntakeChat:
    """Get a confirmed chat, with where it stands and its customer's name."""
    query = select(customers.c.name).where(
        customers.c.customer_id == chat["customer_id"]
    )
    return IntakeChat(
        chat_id=chat["chat_id"],
        status=drafts.chat_status(db, chat),
        customer_name=db.execute(query).scalar_one(),
    )


@router.get(CHAT + "/policies", operation_id="list_my_policies")
def list_my_policies(chat: Chat, db: Database) -> list[MyPolicy]:
    """List the chat's customer's active policies, each with its trip."""
    query = (
        select(policies.c.record)
        .where(policies.c.record["customer_id"].as_string() == chat["customer_id"])
        .order_by(policies.c.policy_id)
    )
    return [
        MyPolicy(**policy, **policy["trip"])
        for policy in db.execute(query).scalars()
        if policy["status"] == drafts.ACTIVE
    ]


@router.get(CHAT + "/claims", operation_id="list_my_claims")
def list_my_claims(chat: Chat, db: Database) -> list[MyClaim]:
    """List the chat's customer's claims in our queue, each with its status."""
    query = (
        select(claims.c.record, claims.c.status)
        .where(
            claims.c.customer_id == chat["customer_id"],
            claims.c.evaluation_id.is_(None),
        )
        .order_by(claims.c.claim_id)
    )
    return [
        MyClaim(**row["record"] | {"status": row["status"]})
        for row in db.execute(query).mappings()
    ]


@router.get(DRAFT, operation_id="get_draft")
def get_draft(chat: Chat, db: Database) -> Draft:
    """Get the chat's open draft, started empty when it has none."""
    return drafts.to_draft(drafts.open_draft(db, chat))


@router.put(DRAFT, operation_id="update_draft")
def update_draft(request: DraftChange, chat: Chat, db: Database) -> Draft:
    """Change what the draft holds of the claim; a null leaves a field as it is."""
    return drafts.change(db, chat, request)


@router.put(DRAFT + "/items", operation_id="set_items")
def set_items(request: ItemsRequest, chat: Chat, db: Database) -> Draft:
    """Set every item claimed on the draft, each with its amounts."""
    return drafts.set_items(db, chat, request.items)


@router.put(DRAFT + "/documents-needed", operation_id="note_documents_needed")
def note_documents_needed(
    request: DocumentsNeededRequest, chat: Chat, db: Database
) -> Draft:
    """Set the documents the draft still needs, each recorded as asked for."""
    return drafts.note_needed(db, chat, request.documents)


@router.post(DRAFT + "/missing", operation_id="record_customer_has_no")
def record_customer_has_no(
    request: MissingDocumentRequest, chat: Chat, db: Database
) -> Draft:
    """Record a document the customer says they don't have."""
    return drafts.note_missing(db, chat, request.document)


@router.post(DRAFT + "/documents", operation_id="attach_document")
def attach_document(request: AttachRequest, chat: Chat, db: Database) -> Draft:
    """Attach a document read from one of the customer's photos to the draft."""
    return drafts.attach(db, chat, request)


@router.post(DRAFT + "/flagged", operation_id="flag_document")
def flag_document(request: FlagRequest, chat: Chat, db: Database) -> Draft:
    """Keep a document the check flagged out of the draft, with the check's reason."""
    return drafts.flag(db, chat, request)


@router.post(DRAFT + "/summary", operation_id="show_summary")
def show_summary(chat: Chat, db: Database) -> Summary:
    """Show the customer the summary of a complete draft, written from our records."""
    draft = drafts.summary_shown(db, chat)
    return Summary(text=summary_of(db, drafts.draft_row(db, draft.draft_id)))


@router.post(DRAFT + "/submission", operation_id="submit_draft")
def submit_draft(chat: Chat, db: Database) -> MyClaim:
    """Submit the draft whose summary the customer saw as a waiting claim."""
    return claim_of(db, drafts.submit(db, chat))
