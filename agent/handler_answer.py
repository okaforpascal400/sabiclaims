"""A handler's answer to an approval held for sign-off, read from the app's record of
the claim: who signed it off, or who sent it back with which note, or no answer
yet; the message that gives the claim agent's model a note sent back; and the
message that starts a fresh attempt on a referral the customer answered with a
document on WhatsApp, with their note and the document."""

from typing import Any

from langchain_core.messages import HumanMessage

SIGNED_OFF = "signed_off"
SENT_BACK = "sent_back"
# Who sent a referral back to the claim agent when the customer answered it with
# a document on WhatsApp, as the app records it.
CUSTOMER_ON_WHATSAPP = "the customer on WhatsApp"

# The answer a paused claim graph resumes with, such as
# {"answer": "signed_off", "by": "Dana Whitfield"}, or
# {"answer": "sent_back", "by": "Dana Whitfield", "note": "..."}.
Answer = dict[str, str]

# What the model is told of a decision sent back. It's code rather than the
# claim agent's instructions, so no version of the instructions can drop it.
NOTE_MESSAGE = (
    "{by}, a senior handler, sent your decision on this claim back to you with "
    "this note:\n\n{note}\n\n"
    "Your earlier decision no longer stands, and nothing has been paid on it. "
    "Treat the note as a senior handler's review of your decision: check what it "
    "says against the policy wording and the claims manual, as you check "
    "everything else, then record a new decision. If the wording doesn't support "
    "what the note asks, refer the claim to a handler and say why."
)


# What the model is told of a referral the customer answered, in code like the
# note above.
# The document is the newest in the claim's documents, already through the
# intake side's check and, before the model reads this, the claim agent's own.
CUSTOMER_MESSAGE = (
    "This claim was referred to a handler, and the customer has since answered on "
    "WhatsApp: {note}\n\n"
    "The document they sent, {name} ({type}), reads:\n\n{content}\n\n"
    "The referral no longer stands. Work the claim again with its documents as they "
    "are now, checking the new one as you check everything else, then record a "
    "decision."
)


def answer_of(claim: dict[str, Any]) -> Answer | None:
    """The handler's answer on the claim's record: who signed its decision off, or,
    for a claim with no decision now, who sent its newest decision back and with
    which note; or None while it waits for an answer."""
    decision, sent_back = claim["decision"], claim["sent_back_decisions"]
    if decision and decision["signed_off_by"]:
        return {"answer": SIGNED_OFF, "by": decision["signed_off_by"]}
    if decision is None and sent_back:
        newest = sent_back[-1]
        by, note = newest["sent_back_by"], newest["note"]
        return {"answer": SENT_BACK, "by": by, "note": note}
    return None


def note_message(answer: Answer) -> HumanMessage:
    """The message that gives the claim agent's model a decision sent back: who sent
    it back, the note, and how to treat it."""
    return HumanMessage(NOTE_MESSAGE.format(by=answer["by"], note=answer["note"]))


def customer_answer(claim: dict[str, Any]) -> HumanMessage | None:
    """The message that tells a fresh attempt the customer answered its referral
    with a document, with their note and the document, when the claim's newest
    decision sent back is that answer and no decision has followed it, or None."""
    sent_back = claim["sent_back_decisions"]
    if claim["decision"] is not None or not sent_back:
        return None
    newest = sent_back[-1]
    if newest["sent_back_by"] != CUSTOMER_ON_WHATSAPP:
        return None
    document = claim["documents"][-1]
    return HumanMessage(
        CUSTOMER_MESSAGE.format(
            note=newest["note"],
            name=document["name"],
            type=document["type"],
            content=document["content"],
        )
    )
