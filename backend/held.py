"""A handler's answer to a decision held for their sign-off: signing it off, which
pays it, or sending it back to the agent with a note. The dashboard's buttons and
an action the handler confirms on the Copilot's card both come here, so the same
checks stand in front of every payment. Also how any claim moves from one status to
another once, and how a step is added to it."""

import logging
from typing import Any

from fastapi import HTTPException
from sqlalchemy import Connection, RowMapping, delete, insert, update

from backend import agent_service, claim_updates
from backend.calculation import clear_calculation
from backend.database import claims, decisions, now, payments, steps
from backend.lookups import A_COPY, NOT_WAITING_FOR_SIGN_OFF, find_claim
from backend.models import Claim, Handler, NewStep, Status, Step
from backend.sent_back import keep, sent_back_of
from backend.views import to_claim

# What only a handler who can sign off over the limit may do, as a refusal says it.
SIGN_OFF = "sign this off"
SEND_BACK = "send this back"

log = logging.getLogger(__name__)


def claim_in_full(db: Connection, claim_id: str) -> Claim:
    """Return one claim in full, as the API shows it, or raise a 404."""
    return to_claim(find_claim(db, claim_id), sent_back_of(db, claim_id))


def add_step(db: Connection, claim_id: str, thread_id: str, step: NewStep) -> Step:
    """Add one step of the agent's work to a claim."""
    query = (
        insert(steps)
        .values(
            claim_id=claim_id,
            thread_id=thread_id,
            **step.model_dump(),
            created_at=now(),
        )
        .returning(steps)
    )
    return Step(**db.execute(query).mappings().one())


def move_claim(
    db: Connection, claim_id: str, old: Status, new: Status, **columns: Any
) -> bool:
    """Move a claim from one status to another, setting any other columns given, and
    say whether it moved: only the first of two requests at the same moment finds
    it in the old status."""
    moved = db.execute(
        update(claims)
        .where(claims.c.claim_id == claim_id, claims.c.status == old)
        .values(status=new, **columns)
    )
    return moved.rowcount == 1


def record_payment(db: Connection, claim: RowMapping) -> None:
    """Pay an approved claim its payout."""
    db.execute(
        insert(payments).values(
            claim_id=claim["claim_id"], amount=claim["payout"], paid_at=now()
        )
    )


def answer_held(
    db: Connection, claim_id: str, answer: Status, answered: str
) -> RowMapping:
    """Move a claim held for sign-off on with a handler's answer, and return its row
    as the move found it, with the decision that was held, or raise a 404, or a 409
    for an evaluation's copy, which nobody answers, or for a claim no longer
    waiting, as when another answer came first."""
    if find_claim(db, claim_id)["evaluation_id"] is not None:
        raise HTTPException(409, A_COPY.format(claim_id=claim_id, answered=answered))
    if not move_claim(db, claim_id, Status.WAITING_FOR_SIGN_OFF, answer):
        raise HTTPException(409, NOT_WAITING_FOR_SIGN_OFF.format(claim_id=claim_id))
    return find_claim(db, claim_id)


def record_send_back(db: Connection, claim: RowMapping, note: str, by: str) -> None:
    """Keep a held decision sent back with its note, clear it from the claim with
    its calculation, so nothing can pay it, and record the note as a step."""
    keep(db, claim, note, by)
    db.execute(delete(decisions).where(decisions.c.claim_id == claim["claim_id"]))
    clear_calculation(db, claim["claim_id"])
    step = NewStep(kind="sent_back", content=f"Sent back by {by}: {note}", sources=[])
    add_step(db, claim["claim_id"], claim["thread_id"], step)


def ask_to_resume(claim_id: str) -> None:
    """Ask the agent to resume a claim after a handler's answer, which stands
    whatever happens to the call: a failure is logged as a warning."""
    try:
        agent_service.resume_claim(claim_id)
    except Exception as error:  # the handler's answer stands whatever happens
        log.warning("%s wasn't resumed: %s", claim_id, error)


def sign_off(db: Connection, claim_id: str, handler: Handler) -> Claim:
    """Sign off a held payout as the handler, which pays it, tell its customer, and
    ask the agent to finish its work."""
    claim = answer_held(db, claim_id, Status.DECIDED, "signed off")
    db.execute(
        update(decisions)
        .where(decisions.c.claim_id == claim_id)
        .values(signed_off_by=handler.name, signed_off_at=now())
    )
    record_payment(db, claim)
    claim_updates.tell(db, claim_in_full(db, claim_id), claim_updates.Update.PAID)
    db.commit()
    ask_to_resume(claim_id)
    return claim_in_full(db, claim_id)


def send_back(db: Connection, claim_id: str, note: str, handler: Handler) -> Claim:
    """Send a held decision back to the agent with a note, as the handler, and ask
    the agent to take it up."""
    claim = answer_held(db, claim_id, Status.SENT_BACK, "sent back")
    record_send_back(db, claim, note, handler.name)
    db.commit()
    ask_to_resume(claim_id)
    return claim_in_full(db, claim_id)
