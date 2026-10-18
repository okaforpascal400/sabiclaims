"""The summary a customer sees before they submit a claim on WhatsApp, written in
code from the draft in our records, never from what the model wrote: the trip, what
happened, each item and its amount, the documents attached and any still missing,
and each stated amount that differs from its document."""

from datetime import date
from typing import Any

from sqlalchemy import Connection, RowMapping, select

from backend.database import policies
from backend.drafts import differing
from backend.models import DraftItem, SummaryButton
from backend.money import dollars

INTRO = "Here's your claim. Please check it before you submit it."
DIFFERS = "You said {stated} for {description}; the document shows {document}"
ASK = (
    f"Press {SummaryButton.SUBMIT} to send it to our claims team, or "
    f"{SummaryButton.CHANGE}."
)
# The message the reply buttons come with, after the summary.
BUTTONS_TEXT = "Is everything right?"


def spelled(day: str) -> str:
    """A date as the customer reads it, such as 25 August 2026."""
    moment = date.fromisoformat(day)
    return f"{moment.day} {moment:%B %Y}"


def kind_of(claim_type: str) -> str:
    """A kind of claim in plain words, such as Trip delay."""
    return claim_type.replace("_", " ").capitalize()


def trip_of(db: Connection, policy_id: str) -> str:
    """A policy's trip, by its destination and dates."""
    query = select(policies.c.record).where(policies.c.policy_id == policy_id)
    trip: dict[str, Any] = db.execute(query).scalar_one()["trip"]
    return (
        f"{trip['destination']}, {spelled(trip['departs_on'])} to "
        f"{spelled(trip['returns_on'])}"
    )


def bullets(lines: list[str]) -> list[str]:
    return [f"- {line}" for line in lines] or ["- none"]


def summary_of(db: Connection, draft: RowMapping) -> str:
    """The summary of a complete draft, from our records."""
    items = [DraftItem.model_validate(item) for item in draft["items"]]
    total = sum(item.amount for item in items)
    lines = [
        INTRO,
        "",
        f"Trip: {trip_of(db, draft['policy_id'])}",
        f"Kind of claim: {kind_of(draft['claim_type'])}",
        f"What happened: {draft['summary']}, on {spelled(draft['incident_date'])} "
        f"in {draft['incident_location']}",
        "",
        "Items:",
        *bullets([f"{item.description}: {dollars(item.amount)}" for item in items]),
        f"Total: {dollars(total)}",
        "",
        "Documents attached:",
        *bullets([document["name"] for document in draft["documents"]]),
    ]
    missing = [
        n["name"] for n in [*draft["documents_needed"], *draft["customer_has_no"]]
    ]
    if missing:
        lines += ["", "Still missing:", *bullets(missing)]
    if draft["flagged_documents"]:
        flagged = [f["name"] for f in draft["flagged_documents"]]
        lines += ["", "We couldn't use:", *bullets(flagged)]
    if differ := differing(draft):
        notes = [
            DIFFERS.format(
                stated=dollars(item.stated_amount or 0),
                description=item.description,
                document=dollars(item.document_amount or 0),
            )
            for item in differ
        ]
        lines += ["", "Amounts that differ:", *bullets(notes)]
    return "\n".join([*lines, "", ASK])
