"""Why a claim was referred to a handler, put together from our records for the Copilot
to explain: the check that stopped the claim agent's decision and what it found, in
the words it kept on the claim, such as a delay and a plan's waiting period; the check
for hidden instructions; or the claim agent's own reason. Each comes with the rule it
rests on and the sections of the policy wording and the claims manual to read. A
claim nothing referred says so."""

import re
from typing import Literal

from fastapi import APIRouter
from sqlalchemy import Connection, select

from backend import decision_check, waiting_period
from backend.database import steps
from backend.dependencies import Database, SignedInHandler
from backend.held import claim_in_full
from backend.models import (
    CheckFound,
    Claim,
    Decision,
    DecisionKind,
    Referral,
    ReferredBy,
    SectionToRead,
)
from backend.referrals import CHECK_STEP, NOT_PAID

router = APIRouter(dependencies=[SignedInHandler])

# Who decides a claim the check for hidden instructions flags, as the claim agent's
# side records it.
HIDDEN_INSTRUCTIONS = "Security check"
# What that check found, without its reason, which can quote the instruction.
INSTRUCTIONS_FOUND = (
    "The check for hidden instructions found text in the claim that tries to tell "
    "whoever handles it what to do. What it found is on the claim's page."
)
RULES = {
    decision_check.CHECK: (
        "A decision whose own reason says the opposite is never paid or sent: a "
        "handler decides."
    ),
    waiting_period.CHECK: (
        "A trip delay is payable only when the delay is at least the plan's waiting "
        "period, so an approval of a shorter one is never paid: a handler decides."
    ),
}
CitedDocument = Literal["policy_wording", "claims_manual"]
WORDING: CitedDocument = "policy_wording"
MANUAL: CitedDocument = "claims_manual"
THREE_DECISIONS = SectionToRead(document=MANUAL, number=2)
YOUR_PLAN = SectionToRead(document=WORDING, number=1)
TRIP_DELAY = SectionToRead(document=WORDING, number=3)
RESTS_ON = {
    decision_check.CHECK: [THREE_DECISIONS],
    waiting_period.CHECK: [YOUR_PLAN, TRIP_DELAY],
}
# A document's name, or the sections cited, one or a list after "sections" or "§§",
# with the document they're of when it's named after them.
CITED = re.compile(
    r"\b(?P<before>manual|wording)\b"
    r"|(?:(?:§§|\bsections)\s*(?P<several>\d{1,2}(?:(?:\s*,\s*|\s*(?:and|&)\s*)+\d{1,2})*)"
    r"|(?:§|\bsection)\s*(?P<one>\d{1,2}))\b"
    r"(?:,?\s*(?:of|in)\s+(?:the\s+|our\s+)?(?:\w+\s+)?(?P<after>manual|wording)\b)?",
    re.IGNORECASE,
)
DOCUMENTS: dict[str, CitedDocument] = {"manual": MANUAL, "wording": WORDING}


def cited_in(text: str) -> list[SectionToRead]:
    """The sections a decision cites, such as "Policy wording §3" or "Section 5 of the
    claims manual", each of the document named with it, or last named before it, or
    of the wording when none is."""
    document: CitedDocument = WORDING
    cited: list[SectionToRead] = []
    for found in CITED.finditer(text):
        if named := found["before"] or found["after"]:
            document = DOCUMENTS[named.lower()]
        numbers = re.findall(r"\d+", found["several"] or found["one"] or "")
        cited += [SectionToRead(document=document, number=int(n)) for n in numbers]
    return cited


def kept_by_checks(db: Connection, claim: Claim) -> list[str]:
    """What the decision checks kept on the claim's latest attempt, in order."""
    query = (
        select(steps.c.content)
        .where(
            steps.c.claim_id == claim.claim_id,
            steps.c.thread_id == claim.thread_id,
            steps.c.kind == CHECK_STEP,
        )
        .order_by(steps.c.step_id)
    )
    return list(db.execute(query).scalars())


def checks_named(decision: Decision) -> list[str]:
    """The checks a referral was recorded for, in the order they ran."""
    who = decision.decided_by.partition(", on ")[0]
    return [check for check in RULES if check in who.split(" and ")]


def referral(
    claim: Claim,
    by: ReferredBy,
    reason: str | None = None,
    checks: list[CheckFound] | None = None,
    read: list[SectionToRead] | None = None,
) -> Referral:
    sections = [*(read or [])]
    return Referral(
        claim_id=claim.claim_id,
        status=claim.status,
        referred_by=by,
        checks=checks or [],
        reason=reason,
        sections=[s for i, s in enumerate(sections) if s not in sections[:i]],
    )


def why_referred(db: Connection, claim: Claim) -> Referral:
    """Why a claim is with a handler, or that nothing referred it."""
    decision = claim.decision
    if decision is None or decision.decision != DecisionKind.REFER:
        return referral(claim, ReferredBy.NOBODY)
    if decision.decided_by == HIDDEN_INSTRUCTIONS:
        return referral(claim, ReferredBy.HIDDEN_INSTRUCTIONS, INSTRUCTIONS_FOUND)
    named = checks_named(decision)
    cited = cited_in(decision.section)
    if not named:
        read = [THREE_DECISIONS, *cited]
        return referral(claim, ReferredBy.CLAIM_AGENT, decision.reason, read=read)
    # Each check that referred the decision kept one step, in the order they ran.
    kept = [found for found in kept_by_checks(db, claim) if NOT_PAID in found]
    checks = [
        CheckFound(check=check, found=found, rule=RULES[check])
        for check, found in zip(named, kept[-len(named) :], strict=False)
    ]
    read = [section for check in named for section in RESTS_ON[check]]
    return referral(claim, ReferredBy.CHECKS, checks=checks, read=[*read, *cited])


@router.get("/api/claims/{claim_id}/referral", operation_id="explain_referral")
def explain_referral(claim_id: str, db: Database) -> Referral:
    """Say which check, or whose decision, referred a claim, what was found and why."""
    return why_referred(db, claim_in_full(db, claim_id))
