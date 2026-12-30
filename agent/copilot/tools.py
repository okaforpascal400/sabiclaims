"""The Copilot's tools, which reach the app through its API with the handler's
sign-in, the context layer on the route in their context and the handler's own notes
in the memory, the context they read, and the kind of card each one makes. The
sign-off is a schema the model can ask for, which the graph answers itself: no tool
pays."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, cast

from langchain.tools import BaseTool, ToolException, ToolRuntime, tool
from langchain_core.messages import ToolMessage
from langgraph.store.base import BaseStore
from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from agent.app_terms import EvaluationSet
from agent.context_tools import CONTEXT_TOOLS
from agent.copilot import app_api, criteria, memory, waiting
from agent.copilot.app_api import CardKind
from agent.copilot.needs_a_handler import needs_a_handler
from agent.json_text import as_json
from agent.routes import Route

SIGN_OFF = "sign_off_claim"
# A search needs a word to look for, and a note something to say.
Words = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
# What the model reads in place of a chat's message the check flagged, so no
# instruction hidden in it reaches the model.
WITHHELD = "Withheld: the check found instructions to an AI in this message"
MEMORY_UNREACHABLE = "the memory can't be reached"
TOO_MANY_NOTES = f"there are {memory.MOST_NOTES} notes already, so forget one first"
NO_SUCH_NOTE = "there's no note {note_id}"
Agents = Annotated[
    int | None,
    Field(
        description="How many claim agents work at once, or null for the number in "
        "our settings"
    ),
]


@dataclass
class CopilotContext:
    """Who the Copilot works for on a turn and how it reaches them: the handler's
    sign-in, the handler as the app gave them, the conversation and the turn, and
    the route its context layer tools take. LangGraph hands it to the nodes and
    the tools and never saves it."""

    sign_in: str = field(repr=False)
    handler: dict[str, Any]
    conversation_id: str
    turn_id: str
    route: Route


class SignOffClaim(BaseModel):
    """Sign off a payout held for sign-off, which pays it. The handler confirms on
    a card first, and nothing is paid if they cancel."""

    model_config = ConfigDict(title=SIGN_OFF)

    claim_id: str = Field(description="The claim held for sign-off, such as CLM-1003")


def sign_in_of(runtime: ToolRuntime[CopilotContext]) -> str:
    return runtime.context.sign_in


@tool
def list_claims(runtime: ToolRuntime[CopilotContext]) -> str:
    """List the claims in the queue with where each stands, its decision and payout."""
    return as_json(app_api.list_claims(sign_in_of(runtime)))


@tool
def get_claim(claim_id: str, runtime: ToolRuntime[CopilotContext]) -> str:
    """Get a claim in full, with its decision, payout and any decision sent back."""
    return as_json(app_api.get_claim(sign_in_of(runtime), claim_id))


@tool
def list_steps(claim_id: str, runtime: ToolRuntime[CopilotContext]) -> str:
    """List the claim agent's steps on a claim, in order, with what it looked up."""
    return as_json(app_api.list_steps(sign_in_of(runtime), claim_id))


def this_monday() -> date:
    """The first day of this week, Monday, in UTC."""
    today = datetime.now(UTC).date()
    return today - timedelta(days=today.weekday())


@tool
def count_whatsapp_claims(runtime: ToolRuntime[CopilotContext]) -> str:
    """Count the claims that came in on WhatsApp this week, from Monday in UTC."""
    return as_json(app_api.count_whatsapp_claims(sign_in_of(runtime), this_monday()))


def as_the_model_reads(message: dict[str, Any]) -> dict[str, Any]:
    """A chat's message as the model reads it, with no file name, which the
    customer chose and no check reads. One the check flagged keeps only that it
    was flagged, as the check's reason can quote what it found."""
    media = message["media"] and message["media"] | {"filename": None}
    screening = message["screening"]
    if not (screening and screening["instructions_found"]):
        return message | {"media": media}
    return message | {
        "text": WITHHELD,
        "transcript": None,
        "document": None,
        "screening": {"instructions_found": True},
        "media": media,
    }


@tool
def get_chat_for_claim(claim_id: str, runtime: ToolRuntime[CopilotContext]) -> str:
    """Get the WhatsApp chat a claim came in on, each message either way, in order."""
    chat = app_api.get_chat_for_claim(sign_in_of(runtime), claim_id)
    messages = [as_the_model_reads(message) for message in chat["messages"]]
    return as_json(chat | {"messages": messages})


@tool
def find_customers(name: Words, runtime: ToolRuntime[CopilotContext]) -> str:
    """Find customers whose name holds every word given, with their ids."""
    return as_json(app_api.find_customers(sign_in_of(runtime), name))


@tool
def get_customer(customer_id: str, runtime: ToolRuntime[CopilotContext]) -> str:
    """Get a customer with their policies, earlier claims and claims in our queue."""
    return as_json(app_api.get_customer(sign_in_of(runtime), customer_id))


@tool
def get_policy(policy_id: str, runtime: ToolRuntime[CopilotContext]) -> str:
    """Get a policy: the plan, add-ons, purchase date, trip and travelers."""
    return as_json(app_api.get_policy(sign_in_of(runtime), policy_id))


@tool
def get_latest_dispatch(runtime: ToolRuntime[CopilotContext]) -> str:
    """Get the latest dispatch with its claims, cost, time and summary, or nothing."""
    return as_json(app_api.get_latest_dispatch(sign_in_of(runtime)))


@tool
def list_evaluations(runtime: ToolRuntime[CopilotContext]) -> str:
    """List the evaluations, newest first, with their measures."""
    return as_json(app_api.list_evaluations(sign_in_of(runtime)))


@tool
def get_settings(runtime: ToolRuntime[CopilotContext]) -> str:
    """Get our settings: the approval limit, objectives and claim agents at once."""
    return as_json(app_api.get_settings(sign_in_of(runtime)))


def agents_or_settings(sign_in: str, agents: int | None) -> int:
    """The claim agents the handler asked for, or the number in our settings."""
    if agents is not None:
        return agents
    return app_api.get_settings(sign_in)["current"]["agents"]


def started(run: dict[str, Any]) -> str:
    """What the model is told of a run it started: its id and number."""
    return as_json({"run_id": run["run_id"], "number": run["number"]})


@tool
def what_needs_a_handler(runtime: ToolRuntime[CopilotContext]) -> str:
    """Get what needs a handler: held payouts, referrals and claims to dispatch."""
    return as_json(needs_a_handler(app_api.list_claims(sign_in_of(runtime))))


@tool
def wait_for_run(run_id: str, runtime: ToolRuntime[CopilotContext]) -> str:
    """Wait for a dispatch or evaluation you started to end, and get how it went."""
    sign_in = sign_in_of(runtime)
    return as_json(waiting.how_it_went(sign_in, waiting.wait_for(sign_in, run_id)))


@tool
def check_success_criteria(runtime: ToolRuntime[CopilotContext]) -> Command:
    """Check the three success criteria we agreed, with an evaluation of their own."""
    answer = criteria.check(sign_in_of(runtime))
    message = ToolMessage(answer, tool_call_id=runtime.tool_call_id)
    return Command(update={"messages": [message], "criteria": answer})


@tool
def start_dispatch(agents: Agents, runtime: ToolRuntime[CopilotContext]) -> str:
    """Start a dispatch of the queue with the claim agents at once given."""
    sign_in = sign_in_of(runtime)
    return started(app_api.start_dispatch(sign_in, agents_or_settings(sign_in, agents)))


@tool
def start_evaluation(
    evaluation_set: Annotated[
        EvaluationSet, "The evaluation set, or the held-out set our criteria use"
    ],
    tiny: Annotated[bool, "Only the set's five tiny claims, rather than all of it"],
    agents: Agents,
    runtime: ToolRuntime[CopilotContext],
) -> str:
    """Start an evaluation of one of our labeled sets, whole or its tiny claims."""
    sign_in = sign_in_of(runtime)
    run = app_api.start_evaluation(
        sign_in, evaluation_set, tiny, agents_or_settings(sign_in, agents)
    )
    return started(run)


@tool
def send_back_claim(
    claim_id: str,
    note: Annotated[
        Words, "What the agent should look at again, up to 1,000 characters"
    ],
    runtime: ToolRuntime[CopilotContext],
) -> str:
    """Send a decision held for sign-off back to the agent with a note."""
    return as_json(app_api.send_back_claim(sign_in_of(runtime), claim_id, note))


@contextmanager
def the_notes(
    runtime: ToolRuntime[CopilotContext],
) -> Iterator[tuple[BaseStore, str]]:
    """The memory and the id of the handler signed in, whose notes alone a tool
    reaches, refusing the call when the memory can't be reached."""
    try:
        yield cast(BaseStore, runtime.store), runtime.context.handler["handler_id"]
    except memory.UNREACHABLE as error:
        raise ToolException(MEMORY_UNREACHABLE) from error


@tool
def remember(
    note: Annotated[
        Words,
        Field(
            max_length=memory.LONGEST_NOTE,
            description="What to remember, in a sentence that stands on its own",
        ),
    ],
    runtime: ToolRuntime[CopilotContext],
) -> str:
    """Save a note on how the handler likes to work, or a fact about themself."""
    with the_notes(runtime) as (store, handler_id):
        try:
            saved = memory.remember(store, handler_id, note)
        except memory.TooManyNotes as full:
            raise ToolException(TOO_MANY_NOTES) from full
    return as_json({"saved_just_now": saved})


@tool
def list_notes(runtime: ToolRuntime[CopilotContext]) -> str:
    """List every note you keep on the handler."""
    with the_notes(runtime) as (store, handler_id):
        return as_json(memory.notes_of(store, handler_id))


@tool
def forget(
    note_id: Annotated[str, "The note's id, such as 1f3a9c07"],
    runtime: ToolRuntime[CopilotContext],
) -> str:
    """Forget one of your notes on the handler, for good."""
    with the_notes(runtime) as (store, handler_id):
        forgotten = memory.forget(store, handler_id, note_id)
    if forgotten is None:
        raise ToolException(NO_SUCH_NOTE.format(note_id=note_id))
    return as_json({"forgotten": forgotten["text"]})


CLAIM_TOOLS: list[BaseTool] = [
    list_claims,
    get_claim,
    list_steps,
    what_needs_a_handler,
    count_whatsapp_claims,
    get_chat_for_claim,
]
CUSTOMER_TOOLS: list[BaseTool] = [find_customers, get_customer, get_policy]
WORK_TOOLS: list[BaseTool] = [
    get_latest_dispatch,
    list_evaluations,
    get_settings,
    wait_for_run,
]
ACTION_TOOLS: list[BaseTool] = [
    start_dispatch,
    start_evaluation,
    send_back_claim,
    check_success_criteria,
]
MEMORY_TOOLS: list[BaseTool] = [remember, list_notes, forget]
COPILOT_TOOLS = (
    CLAIM_TOOLS
    + CUSTOMER_TOOLS
    + CONTEXT_TOOLS
    + WORK_TOOLS
    + ACTION_TOOLS
    + MEMORY_TOOLS
)


def kind_of_each(names: list[str], kind: CardKind) -> dict[str, CardKind]:
    return {name: kind for name in names}


def names(tools: list[BaseTool]) -> list[str]:
    return [tool.name for tool in tools]


# The kind of card each tool makes, and the sign-off.
KINDS = (
    kind_of_each(names(CLAIM_TOOLS), "claims")
    | kind_of_each(names(CUSTOMER_TOOLS), "customers")
    | kind_of_each(names(CONTEXT_TOOLS), "context")
    | kind_of_each(names(WORK_TOOLS), "work")
    | kind_of_each([*names(ACTION_TOOLS), SIGN_OFF], "action")
    | kind_of_each(names(MEMORY_TOOLS), "memory")
)
