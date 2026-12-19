"""The referral a decision check makes of a claim agent's decision it stops: the
decision becomes a referral to a claims handler, never paid, and the claim agent's
decision and reason are kept on the claim's steps for the handler, after what the
check found. The decision check and the waiting-period check both refer this way."""

from backend.models import DecisionKind, DecisionRequest, NewStep
from backend.money import dollars

# The kind of the step that keeps what a check found.
CHECK_STEP = "decision_check"
KEPT = (
    "{found} Referred to a handler and not paid. The agent's section: {section}. "
    "Its reason: {reason}"
)


def referral_for(request: DecisionRequest, check: str, reason: str) -> DecisionRequest:
    """The referral the check named makes of a decision it stops, with the reason
    the handler sees and the customer is told."""
    return DecisionRequest(
        decision=DecisionKind.REFER,
        payout=0,
        section=request.section,
        reason=reason,
        decided_by=f"{check}, on {request.decided_by}'s decision",
    )


def agents_decision(request: DecisionRequest) -> str:
    """The claim agent's decision as the handler reads it, such as "The claim agent
    decided to approve $286.00"."""
    payout = f" {dollars(request.payout)}" if request.payout else ""
    return f"The claim agent decided to {request.decision.value}{payout}"


def check_step(content: str) -> NewStep:
    """A step that says what a check found."""
    return NewStep(kind=CHECK_STEP, content=content, sources=[])


def kept_step(request: DecisionRequest, found: str) -> NewStep:
    """The step that keeps what the check found, and the claim agent's decision and
    reason, for the handler."""
    content = KEPT.format(found=found, section=request.section, reason=request.reason)
    return check_step(content)
