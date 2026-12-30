"""The referral the decision checks make of a claim agent's decision they stop: the
decision becomes one referral to a claims handler, never paid, however many checks
stopped it, and what each check found is kept on the claim's steps for the handler,
with the claim agent's decision and reason. The decision check and the
waiting-period check both refer this way."""

from typing import NamedTuple

from backend.models import DecisionKind, DecisionRequest, NewStep
from backend.money import dollars

# The kind of the step that keeps what a check found.
CHECK_STEP = "decision_check"
# The referral's reason, which the handler sees and the customer is told in
# claim_updates.REFERRED.
REFERRED = "We check every claim before we pay it, and this one needs a handler."
# What marks the step of a check that referred the decision.
NOT_PAID = "Referred to a handler and not paid."
KEPT = f"{{found}} {NOT_PAID} The agent's section: {{section}}. Its reason: {{reason}}"


class Finding(NamedTuple):
    """What a check found on a decision: the check, whether it refers the
    decision, and the step that keeps what it found on the claim."""

    check: str
    refers: bool
    step: NewStep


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


def after_checks(
    request: DecisionRequest, findings: list[Finding]
) -> tuple[DecisionRequest, list[NewStep]]:
    """The decision to record after the checks, one referral if any check refers
    it, named for the checks that did, and the steps that keep every finding."""
    referring = [finding.check for finding in findings if finding.refers]
    steps = [finding.step for finding in findings]
    if not referring:
        return request, steps
    referral = DecisionRequest(
        decision=DecisionKind.REFER,
        payout=0,
        section=request.section,
        reason=REFERRED,
        decided_by=f"{' and '.join(referring)}, on {request.decided_by}'s decision",
    )
    return referral, steps
