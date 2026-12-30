"""The intake agent's tools, which reach the app through its API on the chat in their
context and the context layer on the route there. None takes a customer, a policy
it can't own or a claim id: the app answers for the chat's customer alone. Showing
the summary is a schema the model can ask for, which the graph answers itself."""

from dataclasses import dataclass, field
from datetime import date
from typing import Annotated

from langchain.tools import BaseTool, ToolRuntime, tool
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from agent.app_terms import DocumentType
from agent.context_tools import CONTEXT_TOOLS
from agent.intake import app_api
from agent.json_text import as_json
from agent.routes import Route

READY_TO_SUBMIT = "ready_to_submit"
Words = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


@dataclass
class IntakeContext:
    """The chat the intake agent works on, its customer's name, its turn, and the
    route its context layer tools take. LangGraph hands it to the nodes and the
    tools and never saves it."""

    chat_id: str
    customer_name: str
    turn_id: str
    route: Route
    # Whether the chat's claim has been submitted, after which a photo is read but
    # attached to nothing until the model attaches it to a referred claim.
    submitted: bool = False
    # What claims handlers have written to the customer in the chat, oldest first.
    handler_replies: list[str] = field(default_factory=list)


class ReadyToSubmit(BaseModel):
    """Show the customer the summary of their claim, with Submit claim and Change
    something, once the draft is complete or they have nothing more to send."""

    model_config = ConfigDict(title=READY_TO_SUBMIT)


class DraftChange(BaseModel):
    """What you've learned of the claim; a null leaves a field as it is."""

    policy_id: str | None = Field(description="One of the customer's active policies")
    claim_type: str | None = Field(
        description="One of the data dictionary's kinds of claim"
    )
    incident_date: date | None = Field(description="The day it happened")
    incident_location: str | None = Field(
        description="Where it happened, such as Cusco, Peru"
    )
    summary: str | None = Field(description="One line on what happened")
    story: str | None = Field(description="What happened, in the customer's own words")


class Item(BaseModel):
    """An item or expense the customer claims."""

    description: Words
    category: str = Field(description="One of the data dictionary's item categories")
    amount: float = Field(
        description="The amount the customer claims, in US dollars, never lowered to "
        "a limit or an allowance"
    )
    stated_amount: float | None = Field(
        description="The figure the customer first said it cost, never changed "
        "afterwards, or null"
    )
    document_amount: float | None = Field(
        description="What a document they sent shows it cost, or null"
    )


class Needed(BaseModel):
    """A document the claims manual asks for."""

    type: DocumentType
    name: Words = Field(
        description="In plain words, such as a photo of the hotel receipt"
    )


def chat_of(runtime: ToolRuntime[IntakeContext]) -> str:
    return runtime.context.chat_id


@tool
def get_my_policies(runtime: ToolRuntime[IntakeContext]) -> str:
    """List the customer's active policies, each with its trip and dates."""
    return as_json(app_api.list_my_policies(chat_of(runtime)))


@tool
def get_my_claims(runtime: ToolRuntime[IntakeContext]) -> str:
    """List the customer's claims with us, each with its id and where it stands."""
    return as_json(app_api.list_my_claims(chat_of(runtime)))


@tool
def get_draft(runtime: ToolRuntime[IntakeContext]) -> str:
    """Get the claim being built: what it holds, the documents and what's missing."""
    return as_json(app_api.get_draft(chat_of(runtime)))


@tool
def update_draft(change: DraftChange, runtime: ToolRuntime[IntakeContext]) -> str:
    """Record what you've learned of the claim; a null leaves a field as it is."""
    return as_json(
        app_api.update_draft(chat_of(runtime), change.model_dump(mode="json"))
    )


@tool
def set_items(items: list[Item], runtime: ToolRuntime[IntakeContext]) -> str:
    """Set every item the customer claims, each with its amounts."""
    listed = [item.model_dump() for item in items]
    return as_json(app_api.set_items(chat_of(runtime), listed))


@tool
def note_documents_needed(
    documents: list[Needed], runtime: ToolRuntime[IntakeContext]
) -> str:
    """Set the documents the claims manual asks for that are still to come. Call it
    whenever you ask the customer for a document, before you ask."""
    listed = [document.model_dump() for document in documents]
    return as_json(app_api.note_documents_needed(chat_of(runtime), listed))


@tool
def record_customer_has_no(
    document: Needed, runtime: ToolRuntime[IntakeContext]
) -> str:
    """Record a document the customer says they don't have."""
    return as_json(
        app_api.record_customer_has_no(chat_of(runtime), document.model_dump())
    )


@tool
def attach_to_claim(
    message_id: Annotated[int, "The customer's message with the photo"],
    runtime: ToolRuntime[IntakeContext],
) -> str:
    """Add a document the customer sent to their referred claim, to be worked again."""
    return as_json(app_api.attach_to_referred_claim(chat_of(runtime), message_id))


DRAFT_TOOLS: list[BaseTool] = [
    get_my_policies,
    get_my_claims,
    get_draft,
    update_draft,
    set_items,
    note_documents_needed,
    record_customer_has_no,
    attach_to_claim,
]
INTAKE_TOOLS = DRAFT_TOOLS + CONTEXT_TOOLS
