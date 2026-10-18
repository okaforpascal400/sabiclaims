"""The WhatsApp chats as the team sees them: a chat with every message either way,
what was read from each photo, each transcript, what the check found and each
template, for the simulator's phone, the dashboard and the Copilot."""

from sqlalchemy import Connection, RowMapping, select

from backend.database import chat_media, chat_messages, chats, customers
from backend.drafts import chat_status
from backend.identity_check import digits_of
from backend.models import ChatMessage, ChatStatus, ChatView, MediaInfo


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


def view_of(db: Connection, chat: RowMapping) -> ChatView:
    query = select(customers.c.name).where(
        customers.c.customer_id == chat["customer_id"]
    )
    return ChatView(
        chat_id=chat["chat_id"],
        phone=chat["phone"],
        customer_name=db.execute(query).scalar_one_or_none(),
        status=chat_status(db, chat),
        simulated=chat["simulated"],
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
            messages=[],
        )
    return view_of(db, chat)
