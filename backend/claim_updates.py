"""Telling a customer on WhatsApp how their claim went, written in code from the
claim's record as the claims manual's section 12 asks: the decision and the amount
first, the calculation line by line when the payout is less than the amount
claimed, the section a decline relied on and why, and for a referral what the
handler needs and how to send it. Only claims that came in on WhatsApp are told,
and only their own chat's customer. Outside WhatsApp's 24-hour window, each kind
of update goes as its approved template."""

from enum import StrEnum

from sqlalchemy import Connection

from backend import outbox, whatsapp
from backend.chats import find_chat
from backend.models import (
    Claim,
    ClaimSource,
    Decision,
    DecisionKind,
    Status,
)
from backend.money import dollars
from backend.outbox import Template

PAID = "Good news: your claim {claim_id} is approved, and we've paid you {payout}."
WORKED_OUT = "You claimed {claimed}. Here's how we worked out what we pay:"
LINE = "- {step}: {amount}"
HELD = (
    "Good news: your claim {claim_id} is approved. A senior claims handler is "
    "reviewing the payment, and we'll message you here as soon as it's paid."
)
DECLINED = (
    "We're sorry: we can't pay your claim {claim_id}. The decision relies on "
    "{section} of your policy wording. {reason}"
)
REFERRED = (
    "Your claim {claim_id} needs a closer look, so a claims handler will review it, "
    "usually within a day. {reason} If they need a document from you, you can send "
    "a photo of it here, in this chat."
)


class Update(StrEnum):
    """The kinds of update a customer gets on a claim."""

    PAID = "paid"
    HELD = "held"
    DECLINED = "declined"
    REFERRED = "referred"


def kind_after_decision(claim: Claim) -> Update | None:
    """The update a decision gives the customer: a decline, a referral, or an
    approval held over the limit. An approval within the limit waits to be paid,
    so the customer hears once."""
    decision = claim.decision
    if decision is None:
        return None
    if decision.decision == DecisionKind.DECLINE:
        return Update.DECLINED
    if decision.decision == DecisionKind.REFER:
        return Update.REFERRED
    if claim.status == Status.WAITING_FOR_SIGN_OFF:
        return Update.HELD
    return None


def calculation_lines(claim: Claim) -> list[str]:
    """The calculation line by line, when the payout is less than the amount
    claimed, or nothing."""
    decision = claim.decision
    if decision is None or decision.calculation is None:
        return []
    if decision.payout >= claim.amount_claimed:
        return []
    lines = [
        LINE.format(step=line.step, amount=dollars(line.amount))
        for line in decision.calculation.lines
    ]
    return ["", WORKED_OUT.format(claimed=dollars(claim.amount_claimed)), *lines]


def text_of(claim: Claim, decision: Decision, kind: Update) -> str:
    """The update as the customer reads it inside the 24-hour window."""
    claim_id = claim.claim_id
    match kind:
        case Update.PAID:
            paid = PAID.format(claim_id=claim_id, payout=dollars(decision.payout))
            return "\n".join([paid, *calculation_lines(claim)])
        case Update.HELD:
            return HELD.format(claim_id=claim_id)
        case Update.DECLINED:
            return DECLINED.format(
                claim_id=claim_id, section=decision.section, reason=decision.reason
            )
        case Update.REFERRED:
            return REFERRED.format(claim_id=claim_id, reason=decision.reason)


def template_of(claim: Claim, decision: Decision, kind: Update) -> Template:
    """The update as its approved template, with its body's parameters in order."""
    parameters = {
        Update.PAID: [claim.claim_id, dollars(decision.payout)],
        Update.HELD: [claim.claim_id],
        Update.DECLINED: [claim.claim_id, decision.section, decision.reason],
        Update.REFERRED: [claim.claim_id, decision.reason],
    }[kind]
    return Template(whatsapp.TEMPLATES[kind], parameters)


def tell(db: Connection, claim: Claim, kind: Update | None) -> None:
    """Tell a WhatsApp claim's customer, in its own chat, of an update, as a text
    inside the 24-hour window and as its template outside it. A claim that came in
    any other way, or an evaluation's copy, tells nobody."""
    decision = claim.decision
    if kind is None or decision is None or claim.chat_id is None:
        return
    if claim.source != ClaimSource.WHATSAPP or claim.evaluation_id is not None:
        return
    chat = find_chat(db, claim.chat_id)
    text, template = text_of(claim, decision, kind), template_of(claim, decision, kind)
    outbox.send_update(db, chat, text, template)
