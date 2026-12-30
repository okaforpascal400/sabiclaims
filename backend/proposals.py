"""The actions the Copilot proposes: whether the handler may take one, its card filled
in from our records, whether what the card rests on has changed since it was shown,
and carrying the action out once the handler confirms, through the same functions the
dashboard's own buttons use. The Copilot only asks; nothing here runs on its word."""

import logging
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, TypeAdapter
from sqlalchemy import Connection, RowMapping, func, select

from backend import configuration, held, replies, runs, settings_changes
from backend.agent_work import refuse_while_work_is_heard_from
from backend.database import chat_messages, claims, customers
from backend.dependencies import refuse_unless_senior
from backend.lookups import (
    A_COPY,
    NOT_WAITING_FOR_SIGN_OFF,
    current_settings,
    find_claim,
)
from backend.models import (
    ActionProposal,
    ActionResult,
    ActionStatus,
    Confirmation,
    ConfirmationAnswer,
    CriteriaProposal,
    DispatchProposal,
    EvaluationProposal,
    EvaluationSet,
    Fact,
    Handler,
    ProposedAction,
    ReplyProposal,
    SendBackProposal,
    SettingsProposal,
    SignOffProposal,
    StartDispatchRequest,
    StartEvaluationRequest,
    Status,
)
from backend.money import dollars
from backend.runtime_calls import MayHaveStarted
from backend.scoreboard import average_claim_cost

log = logging.getLogger(__name__)

PROPOSALS: TypeAdapter[ActionProposal] = TypeAdapter(ActionProposal)
# A card waits this long for an answer.
LAPSES_AFTER = timedelta(hours=24)
TOO_OLD = "The card was shown more than 24 hours ago"
CHANGED = {
    ProposedAction.SIGN_OFF: "The claim changed since the card was shown",
    ProposedAction.SEND_BACK: "The claim changed since the card was shown",
    ProposedAction.START_DISPATCH: "The queue changed since the card was shown",
    ProposedAction.CHANGE_SETTINGS: "The settings changed since the card was shown",
    ProposedAction.REPLY: "The customer wrote again since the card was shown",
}
NO_CLAIM_YET = "None made in this chat yet"
NOT_EDITABLE = "Only a message to a customer can be changed on its card"
SENT = "Sent to the customer on WhatsApp"
SENT_EDITED = "Sent to the customer on WhatsApp, as you changed it"
NOTHING_WAITING = "No claim is waiting for a dispatch"
WENT_WRONG = "It stopped partway, so check whether it was done"
NOT_KNOWN = "Not known until a claim has been worked"
# What only a handler who can sign off over the limit may do, as a refusal says it.
SENIOR = {
    ProposedAction.SIGN_OFF: held.SIGN_OFF,
    ProposedAction.SEND_BACK: held.SEND_BACK,
    ProposedAction.CHANGE_SETTINGS: configuration.CHANGE_SETTINGS,
}
SETS = {
    EvaluationSet.EVALUATION: "The evaluation set",
    EvaluationSet.HELD_OUT: "The held-out set",
}
TINY = "{name}'s tiny claims"


class Card(BaseModel):
    """A proposal as a turn keeps it: what the handler sees, the action it carries
    out, what in our records it rests on, which the handler isn't shown, and whether
    the handler changed its message."""

    shown: Confirmation
    proposal: ActionProposal
    basis: list[Any]
    edited: bool = False


def fact(label: str, value: object) -> Fact:
    return Fact(label=label, value=str(value))


def check_allowed(db: Connection, handler: Handler, action: ProposedAction) -> None:
    """Raise a 403 for an action only a senior handler may take, unless the handler
    is one, as the dashboard's own button does."""
    if action in SENIOR:
        refuse_unless_senior(db, handler, SENIOR[action])


# Each action's card.


def held_card(db: Connection, proposal: SignOffProposal | SendBackProposal) -> Card:
    """The card of a sign-off or a send back, from the claim's held decision, or a
    404, or a 409 for a claim that isn't waiting for sign-off or is an evaluation's
    copy. It rests on that decision, even beside a new one with the same payout."""
    claim_id = proposal.claim_id
    claim = find_claim(db, claim_id)
    signing = isinstance(proposal, SignOffProposal)
    if claim["evaluation_id"] is not None:
        answered = "signed off" if signing else "sent back"
        raise HTTPException(409, A_COPY.format(claim_id=claim_id, answered=answered))
    if claim["status"] != Status.WAITING_FOR_SIGN_OFF:
        raise HTTPException(409, NOT_WAITING_FOR_SIGN_OFF.format(claim_id=claim_id))
    return Card(
        shown=Confirmation(
            action=proposal.action,
            claim_id=claim_id,
            facts=[
                fact("Customer", claim["customer_name"]),
                fact("Amount", dollars(claim["payout"])),
            ],
            text=claim["reason"] if signing else proposal.note,
        ),
        proposal=proposal,
        basis=[claim["decided_at"], claim["payout"], claim["reason"]],
    )


def cost_of(db: Connection, number: int) -> str:
    """What working some claims is likely to cost, from every claim worked so far."""
    average = average_claim_cost(db)
    return NOT_KNOWN if average is None else f"About {dollars(average * number)}"


def agents_or_settings(db: Connection, agents: int | None) -> int:
    """The claim agents the handler asked for, or the number in our settings."""
    return current_settings(db).agents if agents is None else agents


def dispatch_card(db: Connection, proposal: DispatchProposal) -> Card:
    """The card of a dispatch, which rests on the claims it would work."""
    refuse_while_work_is_heard_from(db)
    query = (
        select(claims.c.claim_id)
        .where(claims.c.status.in_(runs.UNFINISHED), claims.c.evaluation_id.is_(None))
        .order_by(claims.c.claim_id)
    )
    waiting = list(db.execute(query).scalars())
    if not waiting:
        raise HTTPException(409, NOTHING_WAITING)
    agents = agents_or_settings(db, proposal.agents)
    return Card(
        shown=Confirmation(
            action=proposal.action,
            claim_id=None,
            facts=[
                fact("Claims", len(waiting)),
                fact("Claim agents at once", agents),
                fact("Estimated cost", cost_of(db, len(waiting))),
            ],
            text=None,
        ),
        proposal=proposal.model_copy(update={"agents": agents}),
        basis=waiting,
    )


def evaluation_card(
    db: Connection, proposal: EvaluationProposal | CriteriaProposal
) -> Card:
    """The card of an evaluation: the one asked for, or the whole held-out set our
    success criteria are checked on."""
    refuse_while_work_is_heard_from(db)
    evaluation = evaluation_of(db, proposal)
    records = runs.originals(db, evaluation.evaluation_set, evaluation.tiny)
    name = SETS[evaluation.evaluation_set]
    return Card(
        shown=Confirmation(
            action=proposal.action,
            claim_id=None,
            facts=[
                fact("Set", TINY.format(name=name) if evaluation.tiny else name),
                fact("Claims", len(records)),
                fact("Claim agents at once", evaluation.agents),
                fact("Estimated cost", cost_of(db, len(records))),
            ],
            text=None,
        ),
        proposal=proposal.model_copy(update={"agents": evaluation.agents}),
        basis=[],
    )


def settings_card(db: Connection, proposal: SettingsProposal) -> Card:
    """The card of a change to the settings, which rests on the settings in force."""
    current = current_settings(db)
    after = settings_changes.changed(current, proposal.changes)
    return Card(
        shown=Confirmation(
            action=proposal.action,
            claim_id=None,
            facts=settings_changes.facts(current, after),
            text=None,
        ),
        proposal=proposal,
        basis=[current.number],
    )


def reply_card(db: Connection, proposal: ReplyProposal) -> Card:
    """The card of a reply to a customer, which rests on the last message they
    sent."""
    chat, claim, _ = replies.open_chat(db, proposal)
    name = select(customers.c.name).where(
        customers.c.customer_id == chat["customer_id"]
    )
    last = select(func.max(chat_messages.c.message_id)).where(
        chat_messages.c.chat_id == chat["chat_id"], chat_messages.c.direction == "in"
    )
    return Card(
        shown=Confirmation(
            action=proposal.action,
            claim_id=claim and claim.claim_id,
            facts=[
                fact("To", db.execute(name).scalar_one()),
                *([] if claim else [fact("Claim", NO_CLAIM_YET)]),
            ],
            text=proposal.text,
        ),
        proposal=proposal,
        basis=[db.execute(last).scalar_one()],
    )


def card_of(db: Connection, handler: Handler, proposal: ActionProposal) -> Card:
    """A proposal's card, or raise the app's refusal of the action, so no card ever
    shows for one the handler can't take."""
    check_allowed(db, handler, proposal.action)
    match proposal:
        case SignOffProposal() | SendBackProposal():
            return held_card(db, proposal)
        case DispatchProposal():
            return dispatch_card(db, proposal)
        case EvaluationProposal() | CriteriaProposal():
            return evaluation_card(db, proposal)
        case SettingsProposal():
            return settings_card(db, proposal)
        case ReplyProposal():
            return reply_card(db, proposal)


# The handler's answer.


def edited(db: Connection, turn: RowMapping, text: str) -> Card:
    """A reply's card with the text the handler left on it, checked as the Copilot's
    was, or raise a 409 for a text our records don't bear out, which leaves the card
    waiting, or for the card of any other action."""
    card = Card.model_validate(turn["confirmation"])
    if not isinstance(card.proposal, ReplyProposal):
        raise HTTPException(409, NOT_EDITABLE)
    if text == card.proposal.text:
        return card
    replies.check_text(replies.about(db, card.proposal), text)
    return card.model_copy(
        update={
            "shown": card.shown.model_copy(update={"text": text}),
            "proposal": card.proposal.model_copy(update={"text": text}),
            "edited": True,
        }
    )


def why_lapsed(db: Connection, handler: Handler, turn: RowMapping) -> str | None:
    """Say why a card can't be confirmed any more, if it can't: it was shown too long
    ago, or what it rests on has changed, so the action isn't the one it showed."""
    shown_at = datetime.fromisoformat(turn["paused_at"])
    if datetime.now(UTC) - shown_at > LAPSES_AFTER:
        return TOO_OLD
    card = Card.model_validate(turn["confirmation"])
    action = card.proposal.action
    try:
        current = card_of(db, handler, card.proposal)
    except HTTPException as refusal:
        held_changed = refusal.status_code != HTTPStatus.FORBIDDEN and isinstance(
            card.proposal, SignOffProposal | SendBackProposal
        )
        return CHANGED[action] if held_changed else str(refusal.detail)
    return None if current.basis == card.basis else CHANGED[action]


def taken(
    db: Connection, handler: Handler, turn: RowMapping, answer: ConfirmationAnswer
) -> tuple[ConfirmationAnswer, str | None]:
    """The handler's answer as it's recorded: a Confirm of a card that has lapsed is
    a Cancel, with why."""
    if answer == ConfirmationAnswer.CONFIRM and (
        because := why_lapsed(db, handler, turn)
    ):
        return ConfirmationAnswer.CANCEL, because
    return answer, None


# Carrying it out.


def done(text: str, run_id: str | None = None) -> ActionResult:
    return ActionResult(status=ActionStatus.DONE, text=text, run_id=run_id)


def evaluation_of(
    db: Connection, proposal: EvaluationProposal | CriteriaProposal
) -> StartEvaluationRequest:
    """The evaluation a proposal starts: the one asked for, or the whole held-out
    set for the success criteria, with the claim agents asked for or our settings'."""
    if isinstance(proposal, CriteriaProposal):
        return StartEvaluationRequest(
            evaluation_set=EvaluationSet.HELD_OUT,
            tiny=False,
            agents=agents_or_settings(db, proposal.agents),
        )
    return StartEvaluationRequest(
        evaluation_set=proposal.evaluation_set,
        tiny=proposal.tiny,
        agents=agents_or_settings(db, proposal.agents),
    )


def start_work(
    db: Connection, proposal: DispatchProposal | EvaluationProposal | CriteriaProposal
) -> ActionResult:
    """Start the dispatch or the evaluation a proposal asks for."""
    if isinstance(proposal, DispatchProposal):
        agents = agents_or_settings(db, proposal.agents)
        run = runs.start_dispatch(StartDispatchRequest(agents=agents), db)
        return done(f"Dispatch {run.number} started", run.run_id)
    run = runs.start_evaluation(evaluation_of(db, proposal), db)
    return done(f"Evaluation {run.number} started", run.run_id)


def act(db: Connection, handler: Handler, card: Card) -> ActionResult:
    """Carry a card's action out as the handler, through the function its button on
    the dashboard uses, after the same check of who may."""
    proposal = card.proposal
    check_allowed(db, handler, proposal.action)
    match proposal:
        case SignOffProposal():
            payout = find_claim(db, proposal.claim_id)["payout"]
            held.sign_off(db, proposal.claim_id, handler)
            return done(f"Signed off and paid {dollars(payout)}")
        case SendBackProposal():
            held.send_back(db, proposal.claim_id, proposal.note, handler)
            return done("Sent back to the claim agent with the note")
        case SettingsProposal():
            values = settings_changes.changed(current_settings(db), proposal.changes)
            configuration.change_settings(values, handler, db)
            return done("The settings are changed")
        case ReplyProposal():
            chat = replies.open_chat(db, proposal).chat
            if replies.send(db, chat, proposal.text):
                return done(SENT_EDITED if card.edited else SENT)
            return ActionResult(status=ActionStatus.REFUSED, text=replies.NOT_DELIVERED)
        case _:
            return start_work(db, proposal)


def carry_out(db: Connection, handler: Handler, turn: RowMapping) -> ActionResult:
    """Carry out the action a turn's card showed and say what came of it, whatever
    happened: the app's own refusal, or not known when it failed or its answer was
    lost partway."""
    card = Card.model_validate(turn["confirmation"])
    try:
        return act(db, handler, card)
    except MayHaveStarted as lost:
        return ActionResult(status=ActionStatus.UNKNOWN, text=str(lost.detail))
    except HTTPException as refusal:
        db.rollback()
        return ActionResult(status=ActionStatus.REFUSED, text=str(refusal.detail))
    except Exception:  # the card says it isn't known, and the log says why
        db.rollback()
        log.exception("%s on turn %s failed", card.proposal.action, turn["turn_id"])
        return ActionResult(status=ActionStatus.UNKNOWN, text=WENT_WRONG)
