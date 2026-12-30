"""A WhatsApp chat's facts from our records, for the Copilot's summary of it: what the
claim it builds is about, the documents we have and those still missing, how many of
its messages the check flagged, and where each claim made in it stands. None of it is
a flagged message's words, whose document is only counted, since its name is the
customer's own."""

from sqlalchemy import Connection, RowMapping, select

from backend.database import chat_messages, claim_view, claims
from backend.drafts import latest_draft
from backend.models import ChatFacts, ClaimedItem, ClaimInChat


def names(documents: list[dict[str, str]]) -> list[str]:
    return [document["name"] for document in documents]


def flagged_in(db: Connection, chat_id: str) -> int:
    """How many of a chat's messages the check found instructions in."""
    query = select(chat_messages.c.screening).where(chat_messages.c.chat_id == chat_id)
    return sum(
        bool(screening and screening["instructions_found"])
        for screening in db.execute(query).scalars()
    )


def claims_in(db: Connection, chat_id: str) -> list[ClaimInChat]:
    """Each claim made in a chat, oldest first, as it stands."""
    query = claim_view.where(
        claims.c.chat_id == chat_id, claims.c.evaluation_id.is_(None)
    ).order_by(claims.c.claim_id)
    return [
        ClaimInChat(
            claim_id=claim["claim_id"],
            status=claim["status"],
            decision=claim["decision"],
            payout=claim["payout"],
            paid=claim["paid_at"] is not None,
            documents=names(claim["record"]["documents"]),
        )
        for claim in db.execute(query).mappings()
    ]


def facts_of(db: Connection, chat: RowMapping) -> ChatFacts:
    """A chat's facts: those of the claim it is building or last built, and of the
    claims made in it."""
    chat_id = chat["chat_id"]
    draft = latest_draft(db, chat_id)
    made = {
        "claims": claims_in(db, chat_id),
        "messages_flagged": flagged_in(db, chat_id),
    }
    if draft is None:
        return ChatFacts(
            claim_type=None,
            incident_date=None,
            incident_location=None,
            what_happened=None,
            items=[],
            documents_received=[],
            documents_missing=[],
            customer_has_no=[],
            **made,
        )
    return ChatFacts(
        claim_type=draft["claim_type"],
        incident_date=draft["incident_date"],
        incident_location=draft["incident_location"],
        what_happened=draft["summary"],
        items=[ClaimedItem(**item) for item in draft["items"]],
        documents_received=names(draft["documents"]),
        documents_missing=names(draft["documents_needed"]),
        customer_has_no=names(draft["customer_has_no"]),
        **made,
    )
