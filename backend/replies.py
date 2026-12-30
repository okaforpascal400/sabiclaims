"""A claims handler's own reply to a customer on WhatsApp, in the chat the customer's
claim came in on: who it may go to, when, and which amounts of money it may name,
and what handlers have written in a chat, which the intake agent is told so it
never contradicts them."""

import re
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import Connection, RowMapping, select

from backend import outbox
from backend.chats import confirmed_chat
from backend.database import chat_messages
from backend.lookups import find_claim
from backend.models import Claim, MessageKind
from backend.outbox import Outgoing
from backend.whatsapp_settings import cloud_api

NOT_FROM_WHATSAPP = "Claim {claim_id} didn't come in on WhatsApp"
WINDOW_CLOSED = (
    "The customer last wrote more than 24 hours ago, so WhatsApp takes only our "
    "approved templates"
)
NOT_ON_THE_CLAIM = "{amounts} isn't an amount on claim {claim_id}"
NOT_DELIVERED = "WhatsApp didn't take the message, so the customer hasn't got it"
# An amount of money in a text: a figure with a currency before it or after it.
CURRENCY = r"(?:US\$|\$|USD|EUR|GBP|€|£)"
PLAIN = r"\d[\d,]*(?:\.\d+)?"
# Also "5k", "5 thousand" and "5 000", whose amount is never on a claim as written.
FIGURE = rf"{PLAIN}(?:\s\d{{3}}\b)*(?:\s?(?:k|m|grand|hundred|thousand|million)\b)?"
MONEY = re.compile(
    rf"{CURRENCY}\s?({FIGURE})|({FIGURE})\s?"
    r"(?:€|£|\$(?!\d)|(?:USD|EUR|GBP|(?:US )?dollars?|euros?|pounds?|bucks)\b)",
    re.IGNORECASE,
)


def in_cents(figure: str) -> int | None:
    """A figure in cents, or None for one that isn't written out in full digits."""
    if not re.fullmatch(PLAIN, figure):
        return None
    return round(float(figure.replace(",", "")) * 100)


def amounts_in(text: str) -> dict[str, int | None]:
    """Each amount of money a text names, as written, in cents, with None for one
    such as "$5k", which can't be checked against a claim. One written all in words
    isn't found."""
    return {
        found.group(0).strip(): in_cents(found.group(1) or found.group(2))
        for found in MONEY.finditer(text)
    }


def amounts_on(claim: Claim) -> set[int]:
    """The amounts of money a claim's record holds, in cents: what was claimed, item
    by item and in all, and the decision's payout with each line of its
    calculation."""
    amounts = [claim.amount_claimed, *(item.amount for item in claim.items)]
    if claim.decision:
        amounts.append(claim.decision.payout)
        if claim.decision.calculation:
            amounts += [line.amount for line in claim.decision.calculation.lines]
    return {round(abs(amount) * 100) for amount in amounts}


def refuse_other_amounts(claim: Claim, text: str) -> None:
    """Raise a 409 for a text naming an amount the claim's record doesn't hold."""
    held = amounts_on(claim)
    wrong = [
        written for written, cents in amounts_in(text).items() if cents not in held
    ]
    if wrong:
        raise HTTPException(
            409,
            NOT_ON_THE_CLAIM.format(
                amounts=" and ".join(wrong), claim_id=claim.claim_id
            ),
        )


def open_chat(db: Connection, claim_id: str) -> RowMapping:
    """The chat a claim came in on, when a handler may write in it now, or raise a
    404, a 403 for a chat whose customer isn't confirmed, or a 409 for a claim from
    elsewhere or a chat outside WhatsApp's 24-hour window."""
    chat_id = find_claim(db, claim_id)["chat_id"]
    if chat_id is None:
        raise HTTPException(409, NOT_FROM_WHATSAPP.format(claim_id=claim_id))
    chat = confirmed_chat(db, chat_id)
    if not outbox.in_the_window(chat, datetime.now(UTC)):
        raise HTTPException(409, WINDOW_CLOSED)
    return chat


def goes_to_meta(chat: RowMapping) -> bool:
    """Say whether a chat's messages go through Meta, which gives an id to each one
    it takes: a simulated chat's don't, nor any without WhatsApp set up."""
    return not chat["simulated"] and cloud_api() is not None


def send(db: Connection, chat: RowMapping, text: str) -> bool:
    """Send a handler's reply as every other message goes, and say whether it went:
    a send Meta refuses stays recorded without Meta's id for it."""
    message_id = outbox.send(db, chat, Outgoing(MessageKind.HANDLER_REPLY, text))
    if not goes_to_meta(chat):
        return True
    query = select(chat_messages.c.meta_id).where(
        chat_messages.c.message_id == message_id
    )
    return db.execute(query).scalar_one() is not None


def replies_in(db: Connection, chat: RowMapping) -> list[str]:
    """What claims handlers have written to a chat's customer, oldest first, without
    what WhatsApp didn't take, which the customer never got."""
    query = (
        select(chat_messages.c.text)
        .where(
            chat_messages.c.chat_id == chat["chat_id"],
            chat_messages.c.kind == MessageKind.HANDLER_REPLY,
        )
        .order_by(chat_messages.c.message_id)
    )
    if goes_to_meta(chat):
        query = query.where(chat_messages.c.meta_id.is_not(None))
    return list(db.execute(query).scalars())
