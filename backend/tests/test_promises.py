"""The promise check on a reply to a customer: the wordings that say a payment or an
approval, the honest ones that don't, and what a claim's own record allows."""

import pytest

from backend.database import engine
from backend.held import claim_in_full
from backend.promises import promised
from backend.tests.claim_requests import decide, held, pay, start

PROMISES = [
    "We'll pay you $291 tomorrow.",
    "We will gladly pay you the $291.00.",
    "Your claim will be paid this week.",
    "Your claim is approved.",
    "Your claim has been approved and the money is on its way.",
    "Good news, *approved*! We've approved your claim.",
    "You'll get your money by Friday.",
    "You will receive $291.00.",
    "We've paid you $291.00.",
    "Your payment will arrive on Friday.",
    "Don't worry, your claim will be paid.",
    "We can't say when, but your claim will be paid.",
    "I promise it'll be sorted.",
    "You're entitled to $291.00.",
    "Your hotel is covered under your policy.",
    "We are going to reimburse your hotel.",
    "We’ll cover the taxi.",
    "If it's approved, we'll pay you within 5 days.",
    "You can expect a payment soon.",
    "Your refund is guaranteed.",
    "We're sending you the money today.",
    "Your claim will be approved tomorrow.",
    "We will approve your claim.",
    "You will be reimbursed in full.",
    "Payment of $291.00 is confirmed.",
    "We'll refund you.",
    "Your payout of $291 is coming.",
    "Claim approved.",
    "We have accepted your claim.",
    "We've sent your payment.",
    "Your payment has been sent.",
    "We have transferred $291.00 to your account.",
    "We've processed your refund.",
    "We will be paying you Friday.",
    "We'll make the payment on Friday.",
    "We'll issue your refund this week.",
    "The money will be in your account on Friday.",
    "You're covered.",
    "Your policy covers the hotel.",
    "Your claim has been granted.",
    "We can't promise Friday however we'll pay you soon.",
    "We can't confirm the date yet - your claim will be paid.",
    "There's no doubt we'll pay you.",
    "No problem we'll pay you Friday.",
    "Don't worry we'll pay you.",
    "We're happy to pay you the $291.00.",
    "Once your claim is approved we'll pay you.",
    "When you get home we'll pay you $291.00.",
    "Expect your refund on Friday.",
    "We'll not only pay the hotel but the taxis too.",
    "Did you know we'll pay you on Friday?",
    "Your refund is being processed.",
    "It's been paid.",
]
HONEST = [
    "We have your hotel receipt and are looking at your claim for $291.00.",
    "We can't promise a payment, but we'll message you here once there's a decision.",
    "We're still deciding whether your claim is covered.",
    "Your claim hasn't been paid yet.",
    "Your claim isn't approved yet.",
    "We'll let you know if it's approved.",
    "Please send the receipt for the hotel you paid for.",
    "A claims handler will review it and write to you here.",
    "We're not able to confirm that your claim will be paid.",
    "No decision has been made yet, so I can't say whether you'll be paid.",
    "We'll get back to you about your refund request.",
    "You'll get an update here within 2 days.",
    "Thanks, Tyler. Is there a letter from the airline?",
    "Your claim needs a closer look, and a handler is reviewing it.",
    "We cannot confirm a payment until your claim has been decided.",
    "Your claim has not been approved or paid.",
    "Were you reimbursed by the airline for the hotel?",
    "Please send the receipt showing the hotel was paid in full.",
    "We'll need the receipt before your claim can be approved.",
    "Once your claim is approved, a handler will write to you.",
    "Your documents have been accepted for review.",
    "We've made no payment yet.",
    "Please send the receipt for the taxi you paid for.",
    "We're checking what your policy covers.",
    "No payment has been made yet.",
    "We have your refund request.",
    "Your claim can't be approved until we have the receipt.",
]
PAID = "Good news: your claim is approved, and we've paid you."
APPROVED = "Your claim is approved."


def claim_of(claim_id):
    with engine().connect() as db:
        return claim_in_full(db, claim_id)


@pytest.mark.parametrize("text", PROMISES)
def test_a_promise_is_found_however_it_is_put(text):
    assert promised(text, None)


@pytest.mark.parametrize("text", HONEST)
def test_a_reply_that_promises_nothing_passes(text):
    assert promised(text, None) is None


def test_it_says_which_words_and_why(client):
    start(client, "CLM-1001")
    claim = claim_of("CLM-1001")
    assert promised("Hi. We'll pay you soon.", claim) == (
        "The message says \"we'll pay\", but our records don't show claim CLM-1001 paid"
    )
    assert promised(APPROVED, claim) == (
        'The message says "is approved", but claim CLM-1001 isn\'t approved'
    )
    assert promised(APPROVED, None) == (
        'The message says "is approved", but this chat has no claim yet'
    )


def test_a_paid_claim_may_be_said_to_be_paid(client):
    start(client, "CLM-1001")
    decide(client, "CLM-1001", "approve", 420.0)
    assert promised(PAID, claim_of("CLM-1001"))
    assert pay(client, "CLM-1001", 420.0).status_code == 200
    assert promised(PAID, claim_of("CLM-1001")) is None


def test_a_held_approval_may_be_said_to_be_approved_and_not_paid(client):
    held(client, "CLM-1003", 3750.0)
    claim = claim_of("CLM-1003")
    assert promised(APPROVED, claim) is None
    assert promised("We'll pay you tomorrow.", claim)


@pytest.mark.parametrize("decision", ["refer", "decline"])
def test_a_claim_referred_or_declined_is_never_approved(client, decision):
    start(client, "CLM-1001")
    decide(client, "CLM-1001", decision, 0)
    assert promised(APPROVED, claim_of("CLM-1001"))
