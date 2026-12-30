"""Working a turn of the intake agent on a chat, like the Copilot's: the turn checked
with the app first, then its models, graph and context built, any tool call a
stopped turn left open closed, the graph run on the chat's thread, and the app told
how the turn ended: the reply sent and the turn finished, paused at the summary, or
failed."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command, StateSnapshot

from agent import tool_route
from agent.console import describe
from agent.intake import app_api
from agent.intake.graph import (
    BUTTON,
    SUBMIT_ANSWER,
    SUBMITTED_STATUS,
    IntakeGraph,
    Models,
    Named,
    intake_graph,
)
from agent.intake.tools import IntakeContext
from agent.openrouter import chat_model

log = logging.getLogger(__name__)

STOPPED_STEP = "This step stopped before it finished"
NOT_THE_TURN = "Turn {turn_id} isn't one of the chat's working turns"
NO_REPLY = "The intake agent finished without a reply"
SUBMIT_CLAIM = "Submit claim"
CHANGE = "change"

Start = Callable[[IntakeGraph, RunnableConfig], dict[str, Any] | Command]


# The operation that works a turn on the customer's messages, as the app names it.
TAKE_MESSAGE = "take_message"


class NotThisTurn(Exception):
    """The turn the app asked for isn't one the intake agent will work, and why."""


class NoReply(Exception):
    """The model's last reply had no text to send the customer."""


@dataclass
class Turn:
    """A turn the app asked the intake agent to work: the chat, its customer's name
    and the app's record of the turn, with the customer's messages."""

    chat_id: str
    customer_name: str
    record: dict[str, Any]
    submitted: bool = False

    @property
    def turn_id(self) -> str:
        return self.record["turn_id"]


def the_turn(chat_id: str, turn_id: str) -> Turn:
    """Read the chat and the turn from the app before any model call. The app
    refuses a chat that isn't confirmed; a turn that isn't working is refused
    here."""
    chat = app_api.get_intake_chat(chat_id)
    record = app_api.get_intake_turn(chat_id, turn_id)
    if record["status"] != app_api.WORKING:
        raise NotThisTurn(NOT_THE_TURN.format(turn_id=turn_id))
    submitted = chat["status"] == SUBMITTED_STATUS
    return Turn(chat_id, chat["customer_name"], record, submitted)


def named(choice: dict[str, Any]) -> Named:
    return Named(
        chat_model(choice["model"], choice["reasoning_effort"]), choice["model"]
    )


def intake_models(chat_id: str) -> Models:
    """The models the app names for the intake side, each at its reasoning effort."""
    chosen = app_api.get_intake_models(chat_id)
    return Models(
        named(chosen["conversation"]),
        named(chosen["reader"]),
        named(chosen["transcriber"]),
        named(chosen["screener"]),
    )


def thread_of(chat_id: str) -> RunnableConfig:
    """The chat's thread, where its graph saves its state, one tool call at a
    time."""
    return {"configurable": {"thread_id": chat_id}, "max_concurrency": 1}


def left_open(graph: IntakeGraph, config: RunnableConfig) -> list[ToolMessage]:
    """An answer for every tool call a stopped turn left open, so the model never
    sees a call without its answer."""
    messages = graph.get_state(config).values.get("messages", [])
    answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    return [
        ToolMessage(STOPPED_STEP, tool_call_id=asked["id"], status="error")
        for message in messages
        if isinstance(message, AIMessage)
        for asked in message.tool_calls
        if asked["id"] not in answered
    ]


def tell_the_app(turn: Turn, saved: StateSnapshot) -> None:
    """Tell the app how the turn ended: paused at the summary, which the app has
    sent, or with the model's reply, sent to the customer; either way the turn is
    finished, which opens the next for any message that came meanwhile."""
    if not saved.interrupts:
        reply = saved.values["messages"][-1]
        if not isinstance(reply, AIMessage) or not reply.text:
            raise NoReply(NO_REPLY)
        app_api.send_reply(turn.chat_id, turn.turn_id, reply.text)
    app_api.finish_intake_turn(turn.chat_id, turn.turn_id)


def work(turn: Turn, start: Start, saver: BaseCheckpointSaver[Any]) -> None:
    """Run the graph on the chat's thread from a start, saving every step, then tell
    the app how the turn ended. A turn that raises is failed with the error in one
    line, and its messages not taken in wait for the next."""
    try:
        graph = intake_graph(intake_models(turn.chat_id), saver)
        config = thread_of(turn.chat_id)
        context = IntakeContext(
            turn.chat_id,
            turn.customer_name,
            turn.turn_id,
            tool_route.from_environment(),
            turn.submitted,
            turn.record["handler_replies"],
        )
        graph.invoke(start(graph, config), config, context=context, durability="sync")
        tell_the_app(turn, graph.get_state(config))
    except Exception as error:  # the turn fails, and nothing else
        log.warning("Intake turn %s failed: %s", turn.turn_id, describe(error))
        app_api.fail_intake_turn(turn.chat_id, turn.turn_id, describe(error))


def new_messages(graph: IntakeGraph, config: RunnableConfig) -> dict[str, Any]:
    """A turn's start on the customer's messages, which the graph takes in itself,
    after closing any tool call a stopped turn left open."""
    return {"messages": left_open(graph, config)}


def take_message(turn: Turn, saver: BaseCheckpointSaver[Any]) -> None:
    """Work a turn on the customer's messages."""
    work(turn, new_messages, saver)


def answer_of(record: dict[str, Any]) -> str:
    """The customer's answer to the summary, read from the turn: Submit claim when
    every message is a press and the last is Submit claim; anything else, even a
    typed message, counts as Change something."""
    messages = record["messages"]
    pressed = [m for m in messages if m["kind"] == BUTTON]
    if (
        messages
        and len(pressed) == len(messages)
        and pressed[-1]["text"] == SUBMIT_CLAIM
    ):
        return SUBMIT_ANSWER
    return CHANGE


def waits_for_an_answer(graph: IntakeGraph, config: RunnableConfig) -> bool:
    """Say whether the chat's graph is paused for the customer's answer to the
    summary."""
    return bool(graph.get_state(config).interrupts)


def work_turn(turn: Turn, operation: str, saver: BaseCheckpointSaver[Any]) -> None:
    """Work a turn as the operation the app started it for asks."""
    if operation == TAKE_MESSAGE:
        take_message(turn, saver)
    else:
        answer_summary(turn, saver)


def answer_summary(turn: Turn, saver: BaseCheckpointSaver[Any]) -> None:
    """Carry the chat on from its summary with the customer's answer. A chat whose
    graph isn't paused there, as when its state was lost, takes the answer as a
    message."""

    def start(graph: IntakeGraph, config: RunnableConfig) -> dict[str, Any] | Command:
        if not waits_for_an_answer(graph, config):
            return new_messages(graph, config)
        return Command(resume=answer_of(turn.record))

    work(turn, start, saver)
