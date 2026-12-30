"""A claims handler's own reply to a customer on WhatsApp, in the chat the customer's
claim came in on, or one with no claim yet: who it may go to, when, which amounts of
money it may name and what it may promise, and what handlers have written in a chat,
which the intake agent is told so it never contradicts them."""

import re
from datetime import UTC, datetime
from typing import NamedTuple

from fastapi import HTTPException
from sqlalchemy import Connection, RowMapping, select

from backend import outbox
from backend.chats import confirmed_chat
from backend.database import chat_messages
from backend.drafts import latest_draft
from backend.held import claim_in_full
from backend.models import Claim, DraftItem, MessageKind, ReplyProposal
from backend.outbox import Outgoing
from backend.promises import promised
from backend.whatsapp_settings import cloud_api

NOT_FROM_WHATSAPP = "Claim {claim_id} didn't come in on WhatsApp"
WINDOW_CLOSED = (
    "The customer last wrote more than 24 hours ago, so WhatsApp takes only our "
    "approved templates"
)
NOT_ON_THE_CLAIM = "{amounts} isn't an amount on claim {claim_id}"
NOT_IN_THE_CHAT = "{amounts} isn't an amount on the claim this chat is making"
ONE_OF_THEM = "A reply names the claim or the chat it's about, and not both"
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


class About(NamedTuple):
    """What a reply is about: its chat, and the claim it names or the chat last
    made, or with none yet, the items of the claim the chat is making."""

    chat: RowMapping
    claim: Claim | None
    items: list[DraftItem]


def amounts_on(claim: Claim) -> list[float]:
    """The amounts of money a claim's record holds: what was claimed, item by item
    and in all, and the decision's payout with each line of its calculation."""
    amounts = [claim.amount_claimed, *(item.amount for item in claim.items)]
    if claim.decision:
        amounts.append(claim.decision.payout)
        if claim.decision.calculation:
            amounts += [line.amount for line in claim.decision.calculation.lines]
    return amounts


def amounts_so_far(items: list[DraftItem]) -> list[float]:
    """The amounts a claim still being made holds: each item's, as it's claimed, said
    and shown on a document, and what they come to."""
    each = [
        amount
        for item in items
        for amount in (item.amount, item.stated_amount, item.document_amount)
        if amount is not None
    ]
    return [*each, sum(item.amount for item in items)]


def refuse_other_amounts(about: About, text: str) -> None:
    """Raise a 409 for a text naming an amount our records don't hold for it."""
    claim = about.claim
    amounts = amounts_on(claim) if claim else amounts_so_far(about.items)
    held = {round(abs(amount) * 100) for amount in amounts}
    wrong = [
        written for written, cents in amounts_in(text).items() if cents not in held
    ]
    if wrong:
        said = " and ".join(wrong)
        raise HTTPException(
            409,
            NOT_ON_THE_CLAIM.format(amounts=said, claim_id=claim.claim_id)
            if claim
            else NOT_IN_THE_CHAT.format(amounts=said),
        )


def check_text(about: About, text: str) -> None:
    """Raise a 409 for a reply that names an amount of money, a payment or an
    approval our records don't hold."""
    refuse_other_amounts(about, text)
    if because := promised(text, about.claim):
        raise HTTPException(409, because)


def about(db: Connection, reply: ReplyProposal) -> About:
    """What a reply is about, or raise a 404, a 403 for a chat whose customer isn't
    confirmed, a 409 for a claim from elsewhere, or a 422 for a reply that names both
    a claim and a chat, or neither."""
    if (reply.claim_id is None) == (reply.chat_id is None):
        raise HTTPException(422, ONE_OF_THEM)
    if reply.claim_id is not None:
        claim = claim_in_full(db, reply.claim_id)
        if claim.chat_id is None:
            message = NOT_FROM_WHATSAPP.format(claim_id=claim.claim_id)
            raise HTTPException(409, message)
        return About(confirmed_chat(db, claim.chat_id), claim, [])
    chat = confirmed_chat(db, str(reply.chat_id))
    draft = latest_draft(db, chat["chat_id"])
    if draft is None:
        return About(chat, None, [])
    if draft["claim_id"] is not None:
        return About(chat, claim_in_full(db, draft["claim_id"]), [])
    return About(chat, None, [DraftItem.model_validate(i) for i in draft["items"]])


def open_chat(db: Connection, reply: ReplyProposal) -> About:
    """What a reply is about, when a handler may send it now: inside WhatsApp's
    24-hour window, with a text our records bear out. Otherwise raise a 409, or
    whatever about() raises."""
    found = about(db, reply)
    if not outbox.in_the_window(found.chat, datetime.now(UTC)):
        raise HTTPException(409, WINDOW_CLOSED)
    check_text(found, reply.text)
    return found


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
