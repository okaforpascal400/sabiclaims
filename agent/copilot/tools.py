"""The Copilot's tools, which read the app through its API with the Copilot's pass,
the context layer on the route in their context and the handler's own notes in the
memory, the context they read, and the kind of card each one makes. No tool here
changes anything in the app: the actions are in actions.py, for the graph to
propose."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, cast

from langchain.tools import BaseTool, ToolException, ToolRuntime, tool
from langgraph.store.base import BaseStore

from agent.app_terms import CHECK_DECIDES, INSTRUCTIONS_FOUND
from agent.context_tools import (
    CONTEXT_TOOLS,
    Lookup,
    describe_fields,
    get_claim_rules,
    get_plan,
    lookup_term,
    read_section,
    search_documents,
    search_reference_data,
)
from agent.copilot import app_api, memory, waiting
from agent.copilot.actions import ACTIONS, Words
from agent.copilot.app_api import CardKind
from agent.copilot.needs_a_handler import needs_a_handler
from agent.copilot.own_words import as_the_handler_wrote
from agent.json_text import as_json
from agent.routes import Route, Target

log = logging.getLogger(__name__)

# What the model reads in place of a chat's message the check flagged, so no
# instruction hidden in it reaches the model.
WITHHELD = "Withheld: the check found instructions to an AI in this message"
# And in place of what the check on a claim gave as its reason, which quotes them.
REASON_WITHHELD = (
    "Withheld: the check found instructions to an AI in this claim. What it found is "
    "on the claim's page."
)
# And in place of the summary the intake agent sent, which names each document the
# check flagged. Our records of the chat hold the rest of it.
SUMMARY_SENT = "The summary of the claim, as our records of the chat hold it"
MEMORY_UNREACHABLE = "the memory can't be reached"
TOO_MANY_NOTES = f"there are {memory.MOST_NOTES} notes already, so forget one first"
NO_SUCH_NOTE = "there's no note {note_id}"
NOT_THEIR_WORDS = (
    "a note holds only what the handler wrote in this conversation, and they never "
    "wrote those words"
)
TOO_LONG = (
    f"their message is over {memory.LONGEST_NOTE} characters, so ask them to write "
    "it in a short message of its own"
)


@dataclass
class CopilotContext:
    """Who the Copilot works for on a turn and how it reaches them: the Copilot's
    pass, the handler as the app gave them, the conversation and the turn, and
    the route its context layer tools take. LangGraph hands it to the nodes and
    the tools and never saves it."""

    copilot_pass: str = field(repr=False)
    handler: dict[str, Any]
    conversation_id: str
    turn_id: str
    route: Route


def pass_of(runtime: ToolRuntime[CopilotContext]) -> str:
    return runtime.context.copilot_pass


@tool
def list_claims(runtime: ToolRuntime[CopilotContext]) -> str:
    """List the claims in the queue with where each stands, its decision and payout."""
    return as_json(app_api.list_claims(pass_of(runtime)))


def without_the_quote(decision: dict[str, Any]) -> dict[str, Any]:
    """A decision as the model reads it: one the check for hidden instructions made
    goes without its reason, which can quote the instruction."""
    if decision["decided_by"] != CHECK_DECIDES:
        return decision
    return decision | {"reason": REASON_WITHHELD}


def claim_as_read(claim: dict[str, Any]) -> dict[str, Any]:
    """A claim as the model reads it: the documents the check flagged only counted,
    since their names and the check's reasons can hold the instruction, and for a
    claim the check referred, none of the customer's own words or documents."""
    decision = claim["decision"]
    read = claim | {
        "decision": decision and without_the_quote(decision),
        "sent_back_decisions": [
            without_the_quote(each) for each in claim["sent_back_decisions"]
        ],
        "flagged_documents": len(claim["flagged_documents"]),
    }
    if not (decision and decision["decided_by"] == CHECK_DECIDES):
        return read
    theirs = ("summary", "story", "items", "documents", "intake_notes")
    return read | dict.fromkeys(theirs, REASON_WITHHELD)


@tool
def get_claim(claim_id: str, runtime: ToolRuntime[CopilotContext]) -> str:
    """Get a claim in full, with its decision, payout and any decision sent back."""
    return as_json(claim_as_read(app_api.get_claim(pass_of(runtime), claim_id)))


def found_some(step: dict[str, Any]) -> bool:
    """Say whether a step is the check's, finding instructions in the claim."""
    found = step["content"].startswith(INSTRUCTIONS_FOUND)
    return step["kind"] == "screening" and found


@tool
def list_steps(claim_id: str, runtime: ToolRuntime[CopilotContext]) -> str:
    """List the claim agent's steps on a claim, in order, with what it looked up."""
    return as_json(
        [
            step | {"content": REASON_WITHHELD} if found_some(step) else step
            for step in app_api.list_steps(pass_of(runtime), claim_id)
        ]
    )


def this_monday() -> date:
    """The first day of this week, Monday, in UTC."""
    today = datetime.now(UTC).date()
    return today - timedelta(days=today.weekday())


@tool
def count_whatsapp_claims(runtime: ToolRuntime[CopilotContext]) -> str:
    """Count the claims that came in on WhatsApp this week, from Monday in UTC."""
    return as_json(app_api.count_whatsapp_claims(pass_of(runtime), this_monday()))


def as_the_model_reads(message: dict[str, Any]) -> dict[str, Any]:
    """A chat's message as the model reads it, with no file name, which the
    customer chose and no check reads. One the check flagged keeps only that it
    was flagged, as the check's reason can quote what it found, and the summary we
    sent goes without its words, which name the flagged documents."""
    media = message["media"] and message["media"] | {"filename": None}
    screening = message["screening"]
    if not (screening and screening["instructions_found"]):
        text = SUMMARY_SENT if message["kind"] == "summary" else message["text"]
        return message | {"text": text, "media": media}
    return message | {
        "text": WITHHELD,
        "transcript": None,
        "document": None,
        "screening": {"instructions_found": True},
        "media": media,
    }


def chat_as_read(copilot_pass: str, chat: dict[str, Any]) -> str:
    """A chat as the model reads it: its messages, without a flagged one's words, and
    beside them what our records hold of it."""
    messages = [as_the_model_reads(message) for message in chat["messages"]]
    facts = app_api.get_chat_facts(copilot_pass, chat["chat_id"])
    return as_json(chat | {"messages": messages, "in_our_records": facts})


@tool
def list_chats(
    name: Annotated[str | None, "Words in the customer's name, or null for every chat"],
    runtime: ToolRuntime[CopilotContext],
) -> str:
    """List the WhatsApp chats, newest first, with their ids, status and any claim."""
    words = (name or "").lower().split()
    return as_json(
        [
            chat
            for chat in app_api.list_chats(pass_of(runtime))
            if all(word in (chat["customer_name"] or "").lower() for word in words)
        ]
    )


@tool
def get_chat(chat_id: str, runtime: ToolRuntime[CopilotContext]) -> str:
    """Get a WhatsApp chat, each message in order, and what our records hold of it."""
    copilot_pass = pass_of(runtime)
    return chat_as_read(copilot_pass, app_api.get_chat(copilot_pass, chat_id))


@tool
def get_chat_for_claim(claim_id: str, runtime: ToolRuntime[CopilotContext]) -> str:
    """Get the WhatsApp chat a claim came in on, as get_chat does."""
    copilot_pass = pass_of(runtime)
    return chat_as_read(
        copilot_pass, app_api.get_chat_for_claim(copilot_pass, claim_id)
    )


def section_read(
    runtime: ToolRuntime[CopilotContext], section: dict[str, Any]
) -> dict[str, Any] | None:
    """A section of the wording or the manual, read from the context layer, or none
    for one a decision cites that isn't there."""
    try:
        return runtime.context.route.call(Target.CONTEXT, "read_section", section)
    except ToolException as missing:
        log.info("Section %s wasn't read: %s", section, missing)
        return None


@tool(response_format="content_and_artifact")
def explain_referral(
    claim_id: str, runtime: ToolRuntime[CopilotContext]
) -> tuple[str, Lookup]:
    """Get why a claim was referred: the check, what it found, its rule and sections."""
    why = app_api.explain_referral(pass_of(runtime), claim_id)
    read = [section_read(runtime, section) for section in why["sections"]]
    sections = [section for section in read if section is not None]
    sources = {
        source["file"]: source for section in sections for source in section["sources"]
    }
    answer = as_json(why | {"sections": sections})
    return answer, ("lookup", f"Why {claim_id} was referred", list(sources.values()))


@tool
def find_customers(name: Words, runtime: ToolRuntime[CopilotContext]) -> str:
    """Find customers whose name holds every word given, with their ids."""
    return as_json(app_api.find_customers(pass_of(runtime), name))


@tool
def get_customer(customer_id: str, runtime: ToolRuntime[CopilotContext]) -> str:
    """Get a customer with their policies, earlier claims and claims in our queue."""
    return as_json(app_api.get_customer(pass_of(runtime), customer_id))


@tool
def get_policy(policy_id: str, runtime: ToolRuntime[CopilotContext]) -> str:
    """Get a policy: the plan, add-ons, purchase date, trip and travelers."""
    return as_json(app_api.get_policy(pass_of(runtime), policy_id))


@tool
def get_latest_dispatch(runtime: ToolRuntime[CopilotContext]) -> str:
    """Get the latest dispatch with its claims, cost, time and summary, or nothing."""
    return as_json(app_api.get_latest_dispatch(pass_of(runtime)))


@tool
def list_evaluations(runtime: ToolRuntime[CopilotContext]) -> str:
    """List the evaluations, newest first, with their measures."""
    return as_json(app_api.list_evaluations(pass_of(runtime)))


@tool
def get_settings(runtime: ToolRuntime[CopilotContext]) -> str:
    """Get our settings: the approval limit, objectives and claim agents at once."""
    return as_json(app_api.get_settings(pass_of(runtime)))


@tool
def what_needs_a_handler(runtime: ToolRuntime[CopilotContext]) -> str:
    """Get what needs a handler: held payouts, referrals and claims to dispatch."""
    return as_json(needs_a_handler(app_api.list_claims(pass_of(runtime))))


@tool
def wait_for_run(run_id: str, runtime: ToolRuntime[CopilotContext]) -> str:
    """Wait for a dispatch or evaluation you started to end, and get how it went."""
    copilot_pass = pass_of(runtime)
    return as_json(
        waiting.how_it_went(copilot_pass, waiting.wait_for(copilot_pass, run_id))
    )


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
    their_words: Annotated[
        Words, "The handler's own words to keep, copied exactly from their message"
    ],
    runtime: ToolRuntime[CopilotContext],
) -> str:
    """Save what the handler wrote on how they like to work, or on themself, a note."""
    note = as_the_handler_wrote(their_words, runtime.state["messages"])
    if note is None:
        raise ToolException(NOT_THEIR_WORDS)
    if len(note) > memory.LONGEST_NOTE:
        raise ToolException(TOO_LONG)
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
    explain_referral,
    what_needs_a_handler,
    count_whatsapp_claims,
    list_chats,
    get_chat,
    get_chat_for_claim,
]
CUSTOMER_TOOLS: list[BaseTool] = [find_customers, get_customer, get_policy]
WORK_TOOLS: list[BaseTool] = [
    get_latest_dispatch,
    list_evaluations,
    get_settings,
    wait_for_run,
]
MEMORY_TOOLS: list[BaseTool] = [remember, list_notes, forget]
COPILOT_TOOLS = CLAIM_TOOLS + CUSTOMER_TOOLS + CONTEXT_TOOLS + WORK_TOOLS + MEMORY_TOOLS
# All the demo's Copilot has, named one by one, so a tool added above is never the
# public's until it's added here too: lookups alone, with no action, note or wait.
DEMO_TOOLS: list[BaseTool] = [
    list_claims,
    get_claim,
    list_steps,
    explain_referral,
    what_needs_a_handler,
    count_whatsapp_claims,
    list_chats,
    get_chat,
    get_chat_for_claim,
    find_customers,
    get_customer,
    get_policy,
    get_latest_dispatch,
    list_evaluations,
    get_settings,
    lookup_term,
    describe_fields,
    get_plan,
    get_claim_rules,
    search_reference_data,
    search_documents,
    read_section,
]


def kind_of_each(names: list[str], kind: CardKind) -> dict[str, CardKind]:
    return {name: kind for name in names}


def names(tools: list[BaseTool]) -> list[str]:
    return [tool.name for tool in tools]


# The kind of card each tool makes, and each action.
KINDS = (
    kind_of_each(names(CLAIM_TOOLS), "claims")
    | kind_of_each(names(CUSTOMER_TOOLS), "customers")
    | kind_of_each(names(CONTEXT_TOOLS), "context")
    | kind_of_each(names(WORK_TOOLS), "work")
    | kind_of_each(list(ACTIONS), "action")
    | kind_of_each(names(MEMORY_TOOLS), "memory")
)
