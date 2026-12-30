"""The WhatsApp chats as the team sees them: a chat with every message either way,
what was read from each photo, each transcript, what the check found and each
template, for the simulator's phone, the dashboard and the Copilot; the chats in a
list; a message's photo, PDF or voice note; what our records hold of
a chat; the claims that came in on WhatsApp;
and whether the phone simulator is on."""

from datetime import date

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import Connection, RowMapping, select

from backend.chat_facts import facts_of
from backend.chats import find_chat
from backend.database import chat_media, chat_messages, chats, claims, customers
from backend.dependencies import Database, SignedInHandler
from backend.drafts import latest_draft, status_of
from backend.identity_check import digits_of
from backend.lookups import find_claim
from backend.media import media_of
from backend.models import (
    ChatFacts,
    ChatLine,
    ChatMessage,
    ChatStatus,
    ChatView,
    ClaimSource,
    MediaInfo,
    WhatsAppClaims,
    WhatsAppMode,
)
from backend.whatsapp_settings import simulator_on

WHATSAPP = "/api/whatsapp"
CHAT = WHATSAPP + "/chats/{chat_id}"
NOT_FROM_WHATSAPP = "Claim {claim_id} didn't come in on WhatsApp"

router = APIRouter(dependencies=[SignedInHandler])


def messages_of(db: Connection, chat_id: str) -> list[ChatMessage]:
    """A chat's messages either way, in the order they came, each with its media's
    type and size and never its bytes."""
    query = (
        select(
            chat_messages,
            chat_media.c.mime_type,
            chat_media.c.filename,
            chat_media.c.size,
        )
        .outerjoin(chat_media)
        .where(chat_messages.c.chat_id == chat_id)
        .order_by(chat_messages.c.message_id)
    )
    return [
        ChatMessage(
            **row,
            taken_in=row["taken_in_at"] is not None,
            media=MediaInfo(**row) if row["mime_type"] else None,
        )
        for row in db.execute(query).mappings()
    ]


def customer_name(db: Connection, chat: RowMapping) -> str | None:
    query = select(customers.c.name).where(
        customers.c.customer_id == chat["customer_id"]
    )
    return db.execute(query).scalar_one_or_none()


def view_of(db: Connection, chat: RowMapping) -> ChatView:
    draft = latest_draft(db, chat["chat_id"])
    return ChatView(
        chat_id=chat["chat_id"],
        phone=chat["phone"],
        customer_name=customer_name(db, chat),
        status=status_of(chat, draft),
        simulated=chat["simulated"],
        claim_id=draft["claim_id"] if draft else None,
        messages=messages_of(db, chat["chat_id"]),
    )


def chat_of_number(db: Connection, number: str) -> ChatView:
    """A number's chat outside any intake evaluation, or an empty one before it
    first writes."""
    phone = digits_of(number)
    query = select(chats).where(chats.c.phone == phone, chats.c.evaluation_id.is_(None))
    chat = db.execute(query).mappings().first()
    if chat is None:
        return ChatView(
            chat_id=None,
            phone=phone,
            customer_name=None,
            status=ChatStatus.CONFIRMING,
            simulated=True,
            claim_id=None,
            messages=[],
        )
    return view_of(db, chat)


def line_of(db: Connection, chat: RowMapping) -> ChatLine:
    """A chat's line in the list, from its row with its customer's name."""
    draft = latest_draft(db, chat["chat_id"])
    return ChatLine(
        chat_id=chat["chat_id"],
        phone=chat["phone"],
        customer_name=chat["customer_name"],
        status=status_of(chat, draft),
        simulated=chat["simulated"],
        summary=draft["summary"] if draft else None,
        claim_id=draft["claim_id"] if draft else None,
        customer_wrote_at=chat["customer_wrote_at"],
    )


@router.get(WHATSAPP + "/mode", operation_id="get_whatsapp_mode")
def get_whatsapp_mode() -> WhatsAppMode:
    """Say whether the phone simulator is on, as it is while WhatsApp isn't set up."""
    return WhatsAppMode(simulator=simulator_on())


@router.get(WHATSAPP + "/chats", operation_id="list_chats")
def list_chats(db: Database) -> list[ChatLine]:
    """List the chats outside any intake evaluation, the latest written first."""
    query = (
        select(chats, customers.c.name.label("customer_name"))
        .outerjoin(customers)
        .where(chats.c.evaluation_id.is_(None))
        .order_by(chats.c.customer_wrote_at.desc(), chats.c.created_at.desc())
    )
    return [line_of(db, chat) for chat in db.execute(query).mappings()]


@router.get(CHAT, operation_id="get_chat")
def get_chat(chat_id: str, db: Database) -> ChatView:
    """Get a chat with every message either way and what was read from each."""
    return view_of(db, find_chat(db, chat_id))


@router.get(CHAT + "/facts", operation_id="get_chat_facts")
def get_chat_facts(chat_id: str, db: Database) -> ChatFacts:
    """Get what our records hold of a chat: its documents and its claims."""
    return facts_of(db, find_chat(db, chat_id))


@router.get(
    CHAT + "/messages/{message_id}/media",
    operation_id="get_chat_media",
    response_class=Response,
)
def get_chat_media(chat_id: str, message_id: int, db: Database) -> Response:
    """Get the photo, PDF or voice note of one of a chat's messages."""
    media = media_of(db, find_chat(db, chat_id)["chat_id"], message_id)
    return Response(media["content"], media_type=media["mime_type"])


@router.get("/api/claims/{claim_id}/chat", operation_id="get_chat_for_claim")
def get_chat_for_claim(claim_id: str, db: Database) -> ChatView:
    """Get the WhatsApp chat a claim came in on, with every message either way."""
    chat_id = find_claim(db, claim_id)["chat_id"]
    if chat_id is None:
        raise HTTPException(404, NOT_FROM_WHATSAPP.format(claim_id=claim_id))
    return view_of(db, find_chat(db, chat_id))


@router.get(WHATSAPP + "/claims/count", operation_id="count_whatsapp_claims")
def count_whatsapp_claims(since: date, db: Database) -> WhatsAppClaims:
    """Count the claims that came in on WhatsApp on or after a day, with their ids."""
    query = (
        select(claims.c.claim_id)
        .where(
            claims.c.source == ClaimSource.WHATSAPP,
            claims.c.evaluation_id.is_(None),
            claims.c.record["submitted_on"].as_string() >= since.isoformat(),
        )
        .order_by(claims.c.claim_id)
    )
    claim_ids = list(db.execute(query).scalars())
    return WhatsAppClaims(since=since, count=len(claim_ids), claim_ids=claim_ids)
