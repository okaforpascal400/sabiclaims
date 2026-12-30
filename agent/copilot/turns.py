"""Working a turn of a conversation, and the handler's answer to its confirmation:
the turn checked with the app first, then its model, graph and context built, any
tool call a stopped turn left open closed, the graph run on the conversation's
thread, and the app told how the turn ended: answered, paused or failed."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolCall, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.store.base import BaseStore
from langgraph.types import Command, StateSnapshot

from agent import tool_route
from agent.console import describe
from agent.copilot import app_api
from agent.copilot.graph import CopilotGraph, as_told, copilot_graph
from agent.copilot.tools import CopilotContext
from agent.openrouter import chat_model

log = logging.getLogger(__name__)

STOPPED_STEP = (
    "This step stopped before it finished. Look up how things stand before you "
    "rely on it"
)
NOT_THE_TURN = "Turn {turn_id} isn't the conversation's latest working turn"
NOTHING_TO_RESUME = "Nothing is waiting for an answer in this conversation"
NO_ANSWER = "The Copilot finished without an answer"

Start = Callable[[CopilotGraph, RunnableConfig], dict[str, Any] | Command]


class NotThisTurn(Exception):
    """The turn the app asked for isn't one the Copilot will work, and why."""


class NoAnswer(Exception):
    """The model's last reply had no text to give the handler."""


@dataclass
class Turn:
    """A turn the app asked the Copilot to work, as the app gave it: the Copilot's
    pass, the handler, the conversation, and the app's records of the turn and of the
    ones before it."""

    copilot_pass: str = field(repr=False)
    handler: dict[str, Any]
    conversation_id: str
    record: dict[str, Any]
    earlier: list[dict[str, Any]]

    @property
    def before(self) -> dict[str, Any] | None:
        """The turn before it, if any."""
        return self.earlier[-1] if self.earlier else None

    @property
    def turn_id(self) -> str:
        return self.record["turn_id"]


def the_turn(copilot_pass: str, conversation_id: str, turn_id: str) -> Turn:
    """Ask the app who the pass is for, before any model call, and read its
    conversation. The app refuses a pass it doesn't accept and any other conversation;
    a turn that isn't the conversation's latest working one is refused here."""
    handler = app_api.get_signed_in_handler(copilot_pass)
    *earlier, latest = app_api.get_conversation(copilot_pass, conversation_id)["turns"]
    if latest["turn_id"] != turn_id or latest["status"] != app_api.WORKING:
        raise NotThisTurn(NOT_THE_TURN.format(turn_id=turn_id))
    return Turn(copilot_pass, handler, conversation_id, latest, earlier)


def copilot_model(copilot_pass: str) -> ChatOpenAI:
    """The model the app names for the Copilot, at its reasoning effort."""
    named = app_api.get_copilot_model(copilot_pass)
    return chat_model(named["model"], named["reasoning_effort"])


def thread_of(conversation_id: str) -> RunnableConfig:
    """The conversation's thread, where its graph saves its state, one tool call at
    a time."""
    return {"configurable": {"thread_id": conversation_id}, "max_concurrency": 1}


def what_came_of(call: ToolCall, before: dict[str, Any] | None) -> ToolMessage:
    """The answer to a call the turn before left open: what the app recorded of the
    action the handler confirmed there, or that the step stopped."""
    result = before and before["confirmation_result"]
    if before and result and before["confirmation"]["action"] == call["name"]:
        told = as_told(result, call, before["confirmation"]["text"])
        return ToolMessage(told, tool_call_id=call["id"])
    return ToolMessage(STOPPED_STEP, tool_call_id=call["id"], status="error")


def left_open(
    graph: CopilotGraph, config: RunnableConfig, before: dict[str, Any] | None
) -> list[ToolMessage]:
    """An answer for every tool call a stopped turn left open, so the model never
    sees a call without its answer."""
    messages = graph.get_state(config).values.get("messages", [])
    answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    return [
        what_came_of(call, before)
        for message in messages
        if isinstance(message, AIMessage)
        for call in message.tool_calls
        if call["id"] not in answered
    ]


def tell_the_app(turn: Turn, saved: StateSnapshot) -> None:
    """Tell the app how the turn ended: paused on the action it proposed, once the
    interrupt is saved, or answered, with its model calls and their cost."""
    if saved.interrupts:
        app_api.pause_turn(turn.copilot_pass, turn.turn_id)
        return
    values = saved.values
    answer = values["messages"][-1].text
    if not answer:
        raise NoAnswer(NO_ANSWER)
    app_api.finish_turn(
        turn.copilot_pass, turn.turn_id, answer, values["model_calls"], values["cost"]
    )


def work(
    turn: Turn, start: Start, saver: BaseCheckpointSaver[Any], store: BaseStore
) -> None:
    """Run the graph on the conversation's thread from a start, saving every step,
    with the Copilot's notes in the store, then tell the app how the turn ended. A
    turn that raises is failed with the error in one line, unless its pass has run
    out, when the app can't be told and the failure raises."""
    try:
        graph = copilot_graph(copilot_model(turn.copilot_pass), saver, store)
        config = thread_of(turn.conversation_id)
        context = CopilotContext(
            turn.copilot_pass,
            turn.handler,
            turn.conversation_id,
            turn.turn_id,
            tool_route.from_environment(),
        )
        graph.invoke(start(graph, config), config, context=context, durability="sync")
        tell_the_app(turn, graph.get_state(config))
    except Exception as error:  # the turn fails, and nothing else
        log.warning("Turn %s failed: %s", turn.turn_id, describe(error))
        app_api.fail_turn(turn.copilot_pass, turn.turn_id, describe(error))


def take_turn(turn: Turn, saver: BaseCheckpointSaver[Any], store: BaseStore) -> None:
    """Work a turn's message, after closing any tool call a stopped turn left open,
    in the same input."""

    def start(graph: CopilotGraph, config: RunnableConfig) -> dict[str, Any]:
        message = HumanMessage(turn.record["message"])
        return {"messages": [*left_open(graph, config, turn.before), message]}

    work(turn, start, saver, store)


def resume_of(record: dict[str, Any]) -> dict[str, Any]:
    """The handler's answer to the confirmation, read from the app's record of the
    turn: Confirm with what came of the action and the words on its
    card, or Cancel, with why when the app
    took a Confirm as one."""
    return {
        "answer": record["confirmation_answer"],
        "canceled_because": record["canceled_because"],
        "result": record["confirmation_result"],
        "text": record["confirmation"]["text"],
    }


def waits_for_an_answer(graph: CopilotGraph, config: RunnableConfig) -> bool:
    """Say whether the conversation's graph is paused for the handler's answer to a
    confirmation."""
    return bool(graph.get_state(config).interrupts)


def check_paused(turn: Turn, saver: BaseCheckpointSaver[Any]) -> None:
    """Refuse a turn whose conversation has nothing waiting for an answer."""
    graph = copilot_graph(copilot_model(turn.copilot_pass), saver, None)
    if not waits_for_an_answer(graph, thread_of(turn.conversation_id)):
        raise NotThisTurn(NOTHING_TO_RESUME)


def answer_confirmation(
    turn: Turn, saver: BaseCheckpointSaver[Any], store: BaseStore
) -> None:
    """Carry a paused turn on with the handler's answer to its confirmation."""

    def start(graph: CopilotGraph, config: RunnableConfig) -> Command:
        if not waits_for_an_answer(graph, config):
            raise NotThisTurn(NOTHING_TO_RESUME)
        return Command(resume=resume_of(turn.record))

    work(turn, start, saver, store)
