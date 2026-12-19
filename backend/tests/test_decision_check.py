"""The decision check: a decision whose reason says the opposite, such as Tyler's
approval whose reason says the claim is not payable, is never paid but referred to
a handler, with the claim agent's decision and reason kept on the claim's steps."""

import pytest

from backend.decision_check import disagreement
from backend.models import DecisionKind
from backend.referrals import REFERRED
from backend.tests.claim_requests import MAKER, pay, record_decision, start
from backend.tests.rows import calculated
from backend.tests.sign_in import signed_in
from backend.tests.updates import texts
from backend.tests.whatsapp_claims import CLAIM, whatsapp_claim

# The reason the claim agent gave for approving Tyler's trip delay in the live run.
TYLERS_REASON = (
    "The carrier confirms a mechanical cancellation with departure 11 hours 35 "
    "minutes after schedule, exceeding the Economy 12-hour waiting period? "
    "Correction: scheduled 19:35 to 07:10 is 11 hours 35 minutes, below the "
    "12-hour threshold. Therefore the delay condition is not met; the claim is not "
    "payable."
)
TYLERS_SECTION = "Policy wording §3, 10–11; Claims manual §4–7, 10; Economy plan"


# Reading a reason.


@pytest.mark.parametrize(
    ("decision", "reason", "words"),
    [
        (DecisionKind.APPROVE, TYLERS_REASON, "the claim is not payable"),
        (DecisionKind.APPROVE, "This claim isn’t covered.", "this claim isn't covered"),
        (
            DecisionKind.APPROVE,
            "The claim should be declined.",
            "the claim should be declined",
        ),
        (DecisionKind.APPROVE, "So nothing is payable.", "nothing is payable"),
        (DecisionKind.DECLINE, "The claim is payable in full.", "the claim is payable"),
        (DecisionKind.DECLINE, "The claim should be paid.", "the claim should be paid"),
    ],
)
def test_a_reason_that_says_the_opposite_is_found(decision, reason, words):
    assert disagreement(decision, reason) == words


@pytest.mark.parametrize(
    ("decision", "reason"),
    [
        (DecisionKind.APPROVE, "The delay was covered, so we pay the hotel and taxis."),
        (
            DecisionKind.APPROVE,
            "The taxi is not covered; the claim is payable for the hotel.",
        ),
        (DecisionKind.APPROVE, "Cash over $300 is not payable, the rest is."),
        (
            DecisionKind.DECLINE,
            "The claim is not payable: the delay was under 12 hours.",
        ),
        (DecisionKind.DECLINE, "The claim is not covered by the Economy plan."),
        (DecisionKind.REFER, "The claim is not payable without the airline's letter."),
    ],
)
def test_a_reason_that_agrees_or_leaves_one_item_out_stands(decision, reason):
    assert disagreement(decision, reason) is None


# Recording one.


def approve_as_tyler(client):
    """Approve Tyler's claim as the claim agent did in the live run."""
    calculated(CLAIM, 286.0)
    return record_decision(
        client,
        CLAIM,
        decision="approve",
        payout=286.0,
        section=TYLERS_SECTION,
        reason=TYLERS_REASON,
    )


def test_tylers_approval_that_says_not_payable_is_referred_and_never_paid(client):
    whatsapp_claim(client)
    response = approve_as_tyler(client)
    assert response.status_code == 200
    claim = response.json()
    assert claim["status"] == "decided"
    assert claim["decision"]["decision"] == "refer"
    assert claim["decision"]["payout"] == 0
    assert claim["decision"]["reason"] == REFERRED
    assert claim["decision"]["section"] == TYLERS_SECTION
    assert claim["decision"]["decided_by"] == f"Decision check, on {MAKER}'s decision"
    assert pay(client, CLAIM, 286.0).status_code == 409
    assert client.get(f"/api/claims/{CLAIM}").json()["payment"] is None


def test_the_agents_decision_and_reason_are_kept_for_the_handler(client, dashboard):
    whatsapp_claim(client)
    approve_as_tyler(client)
    steps = dashboard.get(f"/api/claims/{CLAIM}/steps", headers=signed_in()).json()
    checks = [step["content"] for step in steps if step["kind"] == "decision_check"]
    [kept] = [content for content in checks if content.startswith("The claim agent")]
    assert kept.startswith(
        'The claim agent decided to approve $286.00, but its reason says "the claim '
        'is not payable". Referred to a handler and not paid.'
    )
    assert TYLERS_REASON in kept
    assert TYLERS_SECTION in kept


def test_tyler_is_told_a_handler_will_look_not_that_he_was_paid(client):
    chat_id = whatsapp_claim(client)
    approve_as_tyler(client)
    [text] = texts(chat_id)
    assert text.startswith("Your claim CLM-1902 needs a closer look")
    assert REFERRED in text
    assert "paid" not in text
    assert "not payable" not in text
    assert "didn't agree" not in text


def test_the_same_approval_sent_again_gets_the_referral_back(client):
    whatsapp_claim(client)
    approve_as_tyler(client)
    again = approve_as_tyler(client)
    assert again.status_code == 200
    assert again.json()["decision"]["decision"] == "refer"


def test_a_decline_whose_reason_says_payable_is_referred(client):
    start(client, "CLM-1002")
    response = record_decision(
        client,
        "CLM-1002",
        decision="decline",
        payout=0,
        reason="The delay was long enough, so the claim is payable.",
    )
    assert response.json()["decision"]["decision"] == "refer"
    assert response.json()["status"] == "decided"


def test_an_approval_that_agrees_with_its_reason_is_paid_as_before(client):
    whatsapp_claim(client)
    calculated(CLAIM, 286.0)
    response = record_decision(
        client,
        CLAIM,
        decision="approve",
        payout=286.0,
        reason="The delay was covered; the taxi tip is not covered.",
    )
    assert response.json()["decision"]["decision"] == "approve"
    assert pay(client, CLAIM, 286.0).json()["status"] == "decided"
