"""Drafts a customer left: one untouched for STALE_AFTER is closed, and the
customer told, through its template outside WhatsApp's 24-hour window. There's no
scheduler on the laptop or on Lambda, so this runs when a message arrives and when
a dispatch starts, which already happen."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import Connection, select, update

from backend import outbox, whatsapp
from backend.chats import find_chat
from backend.database import drafts, now, stamp
from backend.intake_summary import spelled
from backend.models import DraftStatus
from backend.outbox import Template

STALE_AFTER = timedelta(days=30)
CLOSED = (
    "We've closed the claim you started with us on {started}, as we haven't heard "
    "from you for 30 days. Message us here any time to start again."
)
DRAFT_CLOSED = "draft_closed"


def close_stale_drafts(db: Connection) -> list[str]:
    """Close every draft still open and untouched for STALE_AFTER, tell each one's
    customer, and return the drafts closed. Of two closes at once, only the first
    moves a draft, and only its customer is told."""
    before = stamp(datetime.now(UTC) - STALE_AFTER)
    query = select(drafts).where(
        drafts.c.status.in_([DraftStatus.OPEN, DraftStatus.SUMMARY_SHOWN]),
        drafts.c.updated_at < before,
    )
    closed = []
    for draft in db.execute(query).mappings().all():
        moved = db.execute(
            update(drafts)
            .where(
                drafts.c.draft_id == draft["draft_id"],
                drafts.c.updated_at == draft["updated_at"],
            )
            .values(status=DraftStatus.CLOSED, updated_at=now())
        )
        if moved.rowcount != 1:
            continue
        started = spelled(draft["created_at"][:10])
        template = Template(whatsapp.TEMPLATES[DRAFT_CLOSED], [started])
        chat = find_chat(db, draft["chat_id"])
        outbox.send_update(db, chat, CLOSED.format(started=started), template)
        closed.append(draft["draft_id"])
    return closed
