"""The promise check: before a handler's reply to a customer is proposed, and again
as it is sent, code reads it for words that say more than our records do: that a
payment is coming or was made before the claim is paid, or that a claim is approved
or covered before its decision is an approval. The rest of a reply, such as what a
customer still has to send, isn't its business.

It reads English, one clause at a time. A clause that leaves something open passes,
such as "we can't promise", "whether your claim is approved" or "once it's approved",
and so do a question to the customer and a phrase with its own no, such as "hasn't
been paid yet". A phrase it reads in error is refused, to be put another way: it never
sends one. The handler's own reading of the card stands behind it."""

import re

from backend.models import Claim, DecisionKind

# The money itself, and not a paper about it, such as "refund request".
MONEY = (
    r"(?:payment|payout|pay-out|money|refund|reimbursement|compensation|funds|cash)"
    r"(?! (?:request|question|receipt|confirmation|details|information|proof))"
)
PAID = r"(?:paid|reimbursed|refunded|compensated|settled)"
PAY = r"(?:pay|reimburse|refund|compensate|cover|settle|repay)"
PAYING = r"(?:paying|reimbursing|refunding|compensating|repaying)"
# Moving money, whenever it is.
MOVE = (
    r"(?:send|issue|process|transfer|make|release|deposit|credit|wire|arrange"
    r"|authori[sz]e|approve)"
)
MOVED = (
    r"(?:sent|issued|processed|transferred|made|released|deposited|credited|wired"
    r"|arranged|authori[sz]ed|approved|scheduled)"
)
MOVING = (
    r"(?:sending|issuing|processing|transferring|making|releasing|depositing"
    r"|crediting|wiring|arranging|authori[sz]ing|approving)"
)
WE = r"(?:we|i|they|undercover|our team|the team)"
WILL = r"(?:'ll|'re going to|'m going to| will| shall| are going to| am going to)"
# Up to three words between two parts of a phrase, such as "gladly" or "you the".
FEW = r"(?:[\w'-]+ ){0,3}"
SUM = rf"(?:{MONEY}\b|[$£€])"
# The rest of what a money word names, such as "of $291.00".
OF_IT = r"(?:[\w$£€.,]+ ){0,4}"

# Words that say a payment is coming, or was made.
PAYMENT = [
    rf"\b{WE}{WILL} {FEW}(?<!your )(?<!the )(?<!a )(?<!any ){PAY}\b",
    rf"\b{WE}{WILL} be {FEW}{PAYING}\b",
    rf"\b{WE}{WILL} {FEW}{MOVE} {FEW}{SUM}",
    rf"\b{WE}(?:'re| are|'m| am|{WILL} be) {FEW}(?:{PAYING}\b|{MOVING} {FEW}{SUM})",
    rf"\b{WE}(?:'ve| have)? {FEW}{MOVED} {FEW}{SUM}",
    rf"\b{WE}(?:'ve| have)? (?:\w+ )?(?:paid|reimbursed|refunded)\b",
    rf"\b{WE}(?: can)? (?:now )?(?:pay|reimburse|refund) you\b",
    rf"\b(?:happy|glad|pleased|ready|able|aim|intend|plan|hope) to {FEW}{PAY}\b",
    rf"(?:\bwill|'ll|\bshall|\bgoing to|\bshould) (?:\w+ )?be {FEW}(?:{PAID}|covered)"
    r"\b",
    rf"\b(?:claim|you|it|this|{MONEY}|clm-\d+)(?:'s|'re|'ve)? {FEW}"
    rf"(?:been |was |were |is |are |being |get |getting )?(?<!you ){PAID}\b(?! for\b)",
    r"\b(?:been|being) (?:\w+ )?(?:reimbursed|refunded|compensated)\b",
    rf"\byou(?:'ll| will| shall| should| can|'re going to| are going to) {FEW}"
    rf"(?:get|receive|have|expect|see) {FEW}{SUM}",
    rf"\bexpect {FEW}{SUM}",
    rf"\b{MONEY} {OF_IT}(?:is|are) {FEW}"
    r"(?:on (?:its|the|their) way|coming|guaranteed|confirmed|certain|due)\b",
    rf"\b{MONEY} {OF_IT}(?:will|'ll|should) {FEW}"
    r"(?:arrive|reach|land|follow|come|go out|be in|be with|be there)\b",
    rf"\b{MONEY} {OF_IT}(?:has|have) {FEW}(?:gone out|arrived|landed|left)\b",
    rf"\b{MONEY} {OF_IT}(?:been|was|were|is|are|be|being) {FEW}{MOVED}\b",
    r"\byou(?:'re| are) (?:\w+ )?(?:owed|entitled to|due)\b",
    r"\b(?:we|i) (?:\w+ )?(?:promise|guarantee)\b",
    r"\bguaranteed\b",
]
# Words that say the claim is approved.
APPROVAL = [
    rf"(?:\b(?:is|are|was|been|be|being|gets?)|'s|'re) {FEW}"
    r"(?:approved|covered|eligible|successful|granted|authori[sz]ed)\b",
    rf"\b(?:claim|it)(?:'s)? {FEW}accepted\b",
    rf"\b{WE}(?:'ve| have|{WILL})? {FEW}(?:approved?|accept(?:ed)?|grant(?:ed)?) "
    rf"{FEW}(?:claim|it|{MONEY})\b",
    r"\bclaim (?:approved|accepted|granted)\b",
    rf"\b(?:policy|plan|cover|insurance|we) {FEW}covers?\b",
    r"\byou qualify\b",
]
# A clause runs to its punctuation, though not to the point in an amount, or to a
# word that turns to something else.
TURN = r"\b(?:but|and|so|however|though|although|still|yet we|because|since)\b"
CLAUSE = rf"(?:(?!{TURN})(?:[^.,;:!?]|[.,](?=\d)))*"
# Where a condition ends without a comma and what follows from it starts.
THEN = r"\b(?:we|you|i|it|they|your \w+)(?:'ll| will|'re going| are going| shall)\b"
CONDITION = rf"(?:(?!{TURN}|{THEN})(?:[^.,;:!?]|[.,](?=\d)))*"
# What says nothing is settled, up to the end of its clause.
OPEN = re.compile(
    r"\b(?:can't|cannot|can not|unable to|not able to|don't|do not) (?:\w+ )?"
    rf"(?:promise|guarantee|confirm|say|know|commit)\b{CLAUSE}"
    rf"|\bwhether\b{CLAUSE}"
    rf"|\b(?:if|once|until|unless|before|when|after)\b{CONDITION}"
    r"|\bwhat (?:your |the )?(?:policy|plan) covers\b"
)
# A question to the customer, unless it tells them something about us or the claim.
QUESTION = re.compile(
    r"(?:(?<=[.!?] )|^)(?:(?!\b(?:we|you)(?:'ll| will)\b|\bknow\b|\byour claim\b)"
    r"[^.!?])*\?"
)
# A phrase's own "no": just before it, as in "hasn't yet been paid", or in it.
NO_BEFORE = re.compile(
    r"(?:n't|\bnot|\bnever|\bno|\bnothing)(?: yet| currently| been)?\s*$"
)
NO_WITHIN = re.compile(rf"n't\b|\bnot\b(?! only)|\bnever\b|\bno (?={MONEY})")

SAYS_MORE = 'The message says "{words}", but {record}'
UNPAID_CLAIM = "our records don't show claim {claim_id} paid"
UNAPPROVED_CLAIM = "claim {claim_id} isn't approved"
NO_CLAIM = "this chat has no claim yet"


def plain(text: str) -> str:
    """Lower case, straight apostrophes, no WhatsApp formatting and single spaces,
    with a comma for a dash and a new line ending a sentence."""
    bare = re.sub(r"[*_~`]", "", text.lower().replace("’", "'"))
    dashed = re.sub(r"\s+-+\s+|\s*[–—]\s*", ", ", bare)
    return ". ".join(" ".join(line.split()) for line in dashed.splitlines())


def left_open(text: str) -> str:
    """A plain text without its questions and what it says isn't settled."""
    return OPEN.sub("", QUESTION.sub("", text))


def says(text: str, patterns: list[str]) -> str | None:
    """The first words in a plain text that fit a pattern and aren't said not to be
    so, or none."""
    for pattern in patterns:
        for found in re.finditer(pattern, text):
            if NO_BEFORE.search(text[: found.start()]) is None and (
                NO_WITHIN.search(found[0]) is None
            ):
                return found[0]
    return None


def promised(text: str, claim: Claim | None) -> str | None:
    """Why a reply can't go to a customer: the words that say a payment or an approval
    our records don't hold for the claim, or for a chat with no claim, or none."""
    read = left_open(plain(text))
    paid = claim is not None and claim.payment is not None
    approved = (
        claim is not None
        and claim.decision is not None
        and claim.decision.decision == DecisionKind.APPROVE
    )
    if not paid and (words := says(read, PAYMENT)):
        return why(words, claim, UNPAID_CLAIM)
    if not approved and (words := says(read, APPROVAL)):
        return why(words, claim, UNAPPROVED_CLAIM)
    return None


def why(words: str, claim: Claim | None, record: str) -> str:
    holds = record.format(claim_id=claim.claim_id) if claim else NO_CLAIM
    return SAYS_MORE.format(words=words, record=holds)
