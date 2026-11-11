"""The decision check: before an approval can be paid, or a decline sent, code reads
the decision's reason for words that say the opposite of the decision, such as an
approval whose reason says the claim is not payable. A decision that disagrees with
its own reason is never paid: it is recorded as a referral to a claims handler, with
the claim agent's decision and reason kept on the claim's steps for the handler.

It reads only whole-claim phrases, such as "the claim is not payable", so an
approval that leaves one item out, such as "the taxi is not covered", still stands.
A phrase it reads in error refers a claim to a handler; it never pays one."""

import re

from backend.models import DecisionKind, DecisionRequest, NewStep
from backend.money import dollars

CLAIM = r"\b(?:the |this |your )?claim"
# Words in an approval's reason that say the claim shouldn't be paid.
SAYS_NO = [
    CLAIM + r" (?:is not|isn't|is no longer) (?:payable|covered|eligible)",
    CLAIM + r" (?:cannot|can't|can not|should not|shouldn't) be (?:paid|approved)",
    CLAIM + r" (?:should|must) be declined",
    r"\bnothing is payable",
    r"\bno (?:benefit|payout|payment) is (?:payable|due)",
]
# Words in a decline's reason that say the claim should be paid.
SAYS_YES = [
    CLAIM + r" is (?:payable|covered)",
    CLAIM + r" (?:should|must) be (?:paid|approved)",
]
SAYS = {DecisionKind.APPROVE: SAYS_NO, DecisionKind.DECLINE: SAYS_YES}

CHECK = "Decision check"
# The referral's reason, which the handler sees and the customer is told.
REFERRED = (
    "Our checks found that the first decision on it and its reasons didn't agree."
)
KEPT = (
    'The claim agent decided to {decision}{payout}, but its reason says "{words}". '
    "Referred to a handler and not paid. The agent's section: {section}. "
    "Its reason: {reason}"
)


def plain(text: str) -> str:
    """Lower case, straight apostrophes and single spaces, for matching."""
    return " ".join(text.lower().replace("’", "'").split())


def disagreement(decision: DecisionKind, reason: str) -> str | None:
    """The words in a decision's reason that say the opposite of the decision, or
    none. A referral never disagrees."""
    read = plain(reason)
    for pattern in SAYS.get(decision, []):
        if found := re.search(pattern, read):
            return found.group(0)
    return None


def referral_for(request: DecisionRequest) -> DecisionRequest:
    """The referral a decision that disagrees with its reason becomes."""
    return DecisionRequest(
        decision=DecisionKind.REFER,
        payout=0,
        section=request.section,
        reason=REFERRED,
        decided_by=f"{CHECK}, on {request.decided_by}'s decision",
    )


def kept_step(request: DecisionRequest, words: str) -> NewStep:
    """The step that keeps the claim agent's decision and reason for the handler."""
    payout = f" {dollars(request.payout)}" if request.payout else ""
    content = KEPT.format(
        decision=request.decision.value,
        payout=payout,
        words=words,
        section=request.section,
        reason=request.reason,
    )
    return NewStep(kind="decision_check", content=content, sources=[])
