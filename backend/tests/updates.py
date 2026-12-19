"""What the app sent a customer on WhatsApp after their claim's summary."""

from sqlalchemy import select

from backend.database import chat_messages, engine


def updates(chat_id: str) -> list[dict]:
    """The updates sent on a chat since its summary's buttons."""
    with engine().connect() as db:
        query = (
            select(chat_messages.c.kind, chat_messages.c.text, chat_messages.c.template)
            .where(
                chat_messages.c.chat_id == chat_id, chat_messages.c.direction == "out"
            )
            .order_by(chat_messages.c.message_id)
        )
        sent = [dict(row) for row in db.execute(query).mappings()]
    last_buttons = max(i for i, m in enumerate(sent) if m["kind"] == "buttons")
    return sent[last_buttons + 1 :]


def texts(chat_id: str) -> list[str]:
    """The texts of the updates sent on a chat since its summary's buttons."""
    return [m["text"] for m in updates(chat_id)]
