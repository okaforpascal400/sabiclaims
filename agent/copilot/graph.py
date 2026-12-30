"""The Copilot's graph, written by hand: a node that asks the model, LangGraph's
ToolNode, and the loop between them. An action the model asks for is only proposed
to the app, in code, and the graph pauses for the handler's confirmation in a node of
its own. The app carries out what they confirm, and the graph passes on what came of
it, or answers a Cancel in code. The success criteria's answer is written in code,
and what the Copilot remembers of the handler goes into the instructions of each
model call. The graph saves its state
after every step on the conversation's thread."""

import logging
import operator
from collections.abc import Callable, Mapping
from functools import partial
from http import HTTPStatus
from typing import Annotated, Any, TypedDict, cast

from langchain.tools import ToolException
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
)
from langchain_core.runnables import Runnable
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.runtime import Runtime
from langgraph.store.base import BaseStore
from langgraph.types import Command, Overwrite, interrupt
from pydantic import ValidationError

from agent.console import describe
from agent.context_tools import Sources
from agent.copilot import app_api, cards, criteria, memory
from agent.copilot.actions import ACTIONS, CHECK_CRITERIA, proposal_of
from agent.copilot.app_api import ActionResult
from agent.copilot.instructions import instructions_for
from agent.copilot.tools import (
    COPILOT_TOOLS,
    MEMORY_TOOLS,
    CopilotContext,
)
from agent.json_text import as_json
from agent.openrouter import usage_of
from agent.refusals import REFUSED
from agent.routes import GatewayRefused

log = logging.getLogger(__name__)

TURN_MODEL_CALLS = 25
BEGIN = "begin"
AGENT = "agent"
TOOLS = "tools"
PROPOSE = "propose"
CONFIRM = "confirm"
ACTED = "acted"
REPORT_CRITERIA = "report_criteria"
CANCELLED = "cancelled"
# What the model is told of a call it can't make.
ONE_STEP = REFUSED.format(reason="one step at a time")
FROM_A_NOTE = "(Left out: it came from a note.)"
NOTE_TOOLS = {tool.name for tool in MEMORY_TOOLS}
ONLY_A_NOTE = REFUSED.format(
    reason="only a note asks for this, not the handler's own messages here"
)
# How an action the handler didn't confirm ends the turn, written in code.
CANCELED = "Canceled. Nothing was done."
NOT_DONE = {
    "sign_off_claim": "I haven't signed off {claim_id}.",
    "send_back_claim": "I haven't sent {claim_id} back.",
    "start_dispatch": "I haven't started a dispatch.",
    "start_evaluation": "I haven't started an evaluation.",
    CHECK_CRITERIA: "I haven't started the evaluation the check needs.",
    "change_settings": "I haven't changed the settings.",
    "reply_to_customer": "I haven't sent the message.",
}
INSTEAD = "{not_done} What would you like to do instead?"
LAPSED = "{because}, so I canceled this and nothing was done. Please ask again."
CONFIRMED = "confirm"
# What came of an action when the app has no record of it.
NO_RESULT: ActionResult = {
    "status": "unknown",
    "text": "Our app has no record of whether it was done",
    "run_id": None,
}
# The app's, the Gateway's and a tool's own refusals, which go back to the model.
REFUSALS = (app_api.Refused, GatewayRefused, ToolException)

CopilotGraph = CompiledStateGraph["CopilotState", CopilotContext, Any, Any]


class TooManyModelCalls(Exception):
    """The Copilot made as many model calls in a turn as it may without
    finishing."""


class CopilotState(TypedDict):
    """What the graph keeps for a conversation, saved after every step: its
    messages, the turn's model calls and their cost, and the handler's answer to the
    turn's confirmation, with what came of the action."""

    messages: Annotated[list[AnyMessage], add_messages]
    model_calls: Annotated[int, operator.add]
    cost: Annotated[float, operator.add]
    confirmation: dict[str, Any]


def begin(state: CopilotState) -> dict[str, Any]:
    """Start a turn's counts again from zero, with nothing confirmed."""
    return {
        "model_calls": Overwrite(0),
        "cost": Overwrite(0.0),
        "confirmation": {},
    }


def remembered(runtime: Runtime[CopilotContext]) -> list[memory.Note]:
    """What the Copilot remembers of the handler signed in, read now and never saved
    in the conversation. A memory that can't be reached is logged as a warning, and
    the turn goes on without it."""
    store = cast(BaseStore, runtime.store)
    try:
        return memory.notes_of(store, runtime.context.handler["handler_id"])
    except memory.UNREACHABLE as error:
        log.warning("The Copilot's memory wasn't read: %s", describe(error))
        return []


def without_notes(
    messages: list[AnyMessage], notes: list[memory.Note]
) -> list[AnyMessage]:
    """The conversation with nothing in it that came from a note: what the memory's
    tools answered, what the Copilot said once they had, and any answer of its own
    that holds a note's words."""
    kept: list[AnyMessage] = []
    read = False
    for message in messages:
        if isinstance(message, HumanMessage):
            read = False
        from_a_tool = isinstance(message, ToolMessage) and message.name in NOTE_TOOLS
        read = read or from_a_tool
        said = isinstance(message, AIMessage) and (
            read or any(note["text"].lower() in message.text.lower() for note in notes)
        )
        hidden = from_a_tool or said
        kept.append(
            message.model_copy(update={"content": FROM_A_NOTE}) if hidden else message
        )
    return kept


def asks_for_an_action(reply: AIMessage) -> bool:
    return any(call["name"] in ACTIONS for call in reply.tool_calls)


def call_model(
    state: CopilotState,
    runtime: Runtime[CopilotContext],
    llm: Runnable[LanguageModelInput, BaseMessage],
) -> dict[str, Any]:
    """Ask the model for its next step, up to TURN_MODEL_CALLS times in a turn,
    with the instructions for this handler, built for each call and never saved,
    and keep the calls' cost. A note can't ask for anything: when the model asks for
    an action with notes in its instructions, it's asked again without them, and the
    step it takes then is the one that counts. When that's no step at all, only a
    note asked for the action, which is refused. Nothing the conversation took from a
    note is there the second time either."""
    notes = remembered(runtime)

    def ask(
        notes: list[memory.Note], messages: list[AnyMessage], calls: int
    ) -> AIMessage:
        if calls >= TURN_MODEL_CALLS:
            message = f"The Copilot made {calls} model calls without finishing"
            raise TooManyModelCalls(message)
        system = SystemMessage(instructions_for(runtime.context.handler, notes))
        return cast(AIMessage, llm.invoke([system, *messages]))

    reply = ask(notes, state["messages"], state["model_calls"])
    if not notes or not asks_for_an_action(reply):
        return {"messages": [reply], "model_calls": 1, "cost": usage_of(reply).cost}
    own = without_notes(state["messages"], notes)
    unprompted = ask([], own, state["model_calls"] + 1)
    spent = {
        "model_calls": 2,
        "cost": usage_of(reply).cost + usage_of(unprompted).cost,
    }
    if unprompted.tool_calls:
        return {"messages": [unprompted], **spent}
    log.info("An action only a note asked for was refused")
    refused = [
        ToolMessage(ONLY_A_NOTE, tool_call_id=call["id"], status="error")
        for call in reply.tool_calls
    ]
    return {"messages": [reply, *refused], **spent}


def after_agent(state: CopilotState) -> str:
    """Propose an action the model asks for, run the tools it asks for, ask it again
    after an action only a note asked for, or end the turn with its answer."""
    reply = state["messages"][-1]
    if isinstance(reply, ToolMessage):
        return AGENT
    if not isinstance(reply, AIMessage) or not reply.tool_calls:
        return END
    if asks_for_an_action(reply):
        return PROPOSE
    return TOOLS


def refusal_answer(refusal: Exception) -> str:
    """A refusal as the model is told it."""
    if isinstance(refusal, app_api.Refused | GatewayRefused):
        return refusal.answer
    return REFUSED.format(reason=refusal)


def refusal_reason(refusal: Exception) -> str:
    """A refusal as its card gives it."""
    if isinstance(refusal, app_api.Refused):
        return str(refusal.detail)
    return str(refusal)


def signed_out(refusal: Exception) -> bool:
    """Say whether the app refused the Copilot's pass itself, as when it has
    run out, after which it refuses everything sent with it."""
    return (
        isinstance(refusal, app_api.Refused)
        and refusal.status_code == HTTPStatus.UNAUTHORIZED
    )


def with_card(
    request: ToolCallRequest,
    execute: Callable[[ToolCallRequest], ToolMessage | Command],
    why_failed: Callable[[Exception], str] = describe,
) -> ToolMessage | Command:
    """Run a tool with a card recorded as it starts and again when it ends. A
    refusal goes back to the model, its card keeping the bare reason, and any other
    error marks the card failed, with why_failed's words, and stops the turn. A pass
    the app no longer accepts stops the turn at once: nothing more can be recorded
    with it, so the card stays working and the app shows the turn working until it
    reads as stopped. A tool the Copilot doesn't have is left to the ToolNode."""
    call = request.tool_call
    if request.tool is None:
        return execute(request)
    context = cast(CopilotContext, request.runtime.context)
    card = cards.start(context, call["name"], call["args"])
    try:
        result = execute(request)
    except REFUSALS as refusal:
        if signed_out(refusal):
            raise
        cards.refused(context, card, refusal_reason(refusal))
        return ToolMessage(
            refusal_answer(refusal),
            tool_call_id=call["id"],
            name=call["name"],
            status="error",
        )
    except Exception as error:
        cards.failed(context, card, why_failed(error))
        raise
    message = cast(ToolMessage, result)
    cards.done(context, card, message.text, sources_of(message))
    return result


def sources_of(message: ToolMessage) -> Sources:
    """The files a context layer answer came from, in the step it gives as its
    artifact."""
    return message.artifact[2] if message.artifact else []


def inputs_wrong(error: ValidationError) -> str:
    """Say what's wrong with the inputs of a call the model made."""
    return "; ".join(
        f"{'.'.join(map(str, problem['loc']))}: {problem['msg']}"
        for problem in error.errors()
    )


def action_asked(state: CopilotState) -> ToolCall:
    """The first action the model's latest reply asks for."""
    reply = next(m for m in reversed(state["messages"]) if isinstance(m, AIMessage))
    return next(call for call in reply.tool_calls if call["name"] in ACTIONS)


def why_refused(context: CopilotContext, asked: ToolCall) -> str | None:
    """Propose the action to the app, which fills in the handler's card, or say why
    it can't be proposed: its inputs, or the app's own refusal, as for a handler who
    may not take it."""
    try:
        proposal = proposal_of(asked["name"], asked["args"])
        app_api.propose_action(context.copilot_pass, context.turn_id, proposal)
    except ValidationError as error:
        return inputs_wrong(error)
    except app_api.Refused as refused:
        if signed_out(refused):
            raise
        return refusal_reason(refused)
    return None


def propose(state: CopilotState, runtime: Runtime[CopilotContext]) -> Command:
    """Propose the action the model asks for, before the pause, so no card shows for
    one the handler can't take. Any other call in the same reply is refused, one step
    at a time. A refusal goes back to the model with a card of its own, or, for the
    success criteria, into their answer, which still gives what's known without the
    evaluation."""
    context = runtime.context
    reply = cast(AIMessage, state["messages"][-1])
    asked = action_asked(state)
    answers: list[AnyMessage] = [
        ToolMessage(ONE_STEP, tool_call_id=call["id"], status="error")
        for call in reply.tool_calls
        if call is not asked
    ]
    reason = why_refused(context, asked)
    if reason is None:
        return Command(update={"messages": answers}, goto=CONFIRM)
    if asked["name"] == CHECK_CRITERIA:
        unstarted = {"result": {"status": "refused", "text": reason, "run_id": None}}
        update = {"messages": answers, "confirmation": unstarted}
        return Command(update=update, goto=REPORT_CRITERIA)
    cards.refused(context, cards.start(context, asked["name"], asked["args"]), reason)
    refused = ToolMessage(
        REFUSED.format(reason=reason), tool_call_id=asked["id"], status="error"
    )
    return Command(update={"messages": [*answers, refused]}, goto=AGENT)


def confirm(state: CopilotState) -> Command:
    """Pause until the handler answers the confirmation card. A resume runs this
    node again from the top, so nothing goes before the interrupt."""
    asked = action_asked(state)["name"]
    answer = interrupt({"action": asked})
    if answer["answer"] != CONFIRMED:
        goto = CANCELLED
    else:
        goto = REPORT_CRITERIA if asked == CHECK_CRITERIA else ACTED
    return Command(update={"confirmation": answer}, goto=goto)


def result_of(state: CopilotState) -> ActionResult:
    """What came of the action the handler confirmed, as the app recorded it."""
    return state["confirmation"]["result"] or NO_RESULT


def as_told(result: Mapping[str, Any], asked: ToolCall, words: str | None) -> str:
    """What came of an action as the model is told it, with a message's words as the
    handler left them on its card when they aren't the ones the model wrote."""
    written = asked["args"].get("text")
    if written is None or words == written:
        return as_json(result)
    return as_json({**result, "words_as_the_handler_left_them": words})


def acted(state: CopilotState, runtime: Runtime[CopilotContext]) -> dict[str, Any]:
    """Answer the model's call with what came of the action the app carried out, on
    a card."""
    context, asked, result = runtime.context, action_asked(state), result_of(state)
    told = as_told(result, asked, state["confirmation"]["text"])
    card = cards.start(context, asked["name"], asked["args"])
    if result["status"] == "done":
        cards.done(context, card, result["text"])
        return {"messages": [ToolMessage(told, tool_call_id=asked["id"])]}
    record = cards.refused if result["status"] == "refused" else cards.failed
    record(context, card, result["text"])
    answer = ToolMessage(told, tool_call_id=asked["id"], status="error")
    return {"messages": [answer]}


def report_criteria(
    state: CopilotState, runtime: Runtime[CopilotContext]
) -> dict[str, Any]:
    """Wait for the evaluation the app started for the success criteria, on a card
    that works meanwhile, and end the turn with the answer written in code, with no
    model call."""
    context, asked = runtime.context, action_asked(state)
    card = cards.start(context, asked["name"], asked["args"])
    try:
        answer = criteria.check(context.copilot_pass, result_of(state))
    except Exception as error:
        if not signed_out(error):
            cards.failed(context, card, describe(error))
        raise
    cards.done(context, card, answer)
    answered = ToolMessage(answer, tool_call_id=asked["id"])
    return {"messages": [answered, AIMessage(answer)]}


def cancelled(state: CopilotState) -> dict[str, Any]:
    """Answer the action the handler didn't confirm, and end the turn with a reply
    written in code, with no model call: after the handler's Cancel, or a Confirm
    the app took as a Cancel because the card had lapsed."""
    asked = action_asked(state)
    if because := state["confirmation"]["canceled_because"]:
        line = LAPSED.format(because=because)
    else:
        not_done = NOT_DONE[asked["name"]].format(**{"claim_id": "", **asked["args"]})
        line = INSTEAD.format(not_done=not_done)
    answer = ToolMessage(CANCELED, tool_call_id=asked["id"])
    return {"messages": [answer, AIMessage(line)]}


def copilot_graph(
    llm: BaseChatModel, saver: BaseCheckpointSaver[Any], store: BaseStore | None
) -> CopilotGraph:
    """Build the Copilot's graph on its model, which saves its state after every
    step with the saver given and keeps its notes in the store. Only a graph whose
    state is read, and never run, does without one."""
    tools = ToolNode(COPILOT_TOOLS, handle_tool_errors=False, wrap_tool_call=with_card)
    bound = llm.bind_tools(
        [*COPILOT_TOOLS, *ACTIONS.values()], parallel_tool_calls=False
    )
    builder = StateGraph(CopilotState, context_schema=CopilotContext)
    builder.add_node(BEGIN, begin)
    builder.add_node(AGENT, partial(call_model, llm=bound))
    builder.add_node(TOOLS, tools)
    builder.add_node(PROPOSE, propose, destinations=(AGENT, CONFIRM, REPORT_CRITERIA))
    builder.add_node(CONFIRM, confirm, destinations=(ACTED, REPORT_CRITERIA, CANCELLED))
    builder.add_node(ACTED, acted)
    builder.add_node(REPORT_CRITERIA, report_criteria)
    builder.add_node(CANCELLED, cancelled)
    builder.add_edge(START, BEGIN)
    builder.add_edge(BEGIN, AGENT)
    builder.add_conditional_edges(AGENT, after_agent, [AGENT, TOOLS, PROPOSE, END])
    builder.add_edge(TOOLS, AGENT)
    builder.add_edge(ACTED, AGENT)
    builder.add_edge(REPORT_CRITERIA, END)
    builder.add_edge(CANCELLED, END)
    return builder.compile(checkpointer=saver, store=store)
