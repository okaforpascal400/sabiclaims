"""The public demo's Copilot, as an AgentCore app of its own. It works a visitor's turn
within the request that asks for it, since where it runs nothing works between
requests, and tells the app how the turn ended. It works each turn once, however often
it's asked. It has the model's key, the demo's own, and the pass for the turn, and
nothing else: no database, no memory and no key to the app. npm run dev:demo serves it
on 127.0.0.1:8082."""

import logging
import time
from http import HTTPStatus
from typing import Annotated, Any, Literal

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langchain_openai import ChatOpenAI
from pydantic import Field, TypeAdapter

from agent import tool_route
from agent.agentcore_app import HEALTHY, Health, Operation, read
from agent.console import describe, show_reports
from agent.copilot import app_api
from agent.copilot.demo_graph import FAILED, DemoContext, demo_graph
from agent.copilot.turns import NO_ANSWER, NoAnswer, NotThisTurn, Turn, the_turn
from agent.openrouter import chat_model
from agent.routes import Route

# The demo's own key on OpenRouter, which has a daily limit there. It's never the
# agent's, even where that is set.
KEY = "OPENROUTER_API_KEY_DEMO"
# How long a model call may take before it's tried once more.
MODEL_TIMEOUT = 20
RETRIES = 1
# How long a turn waits for the context layer, which starts beside this app and may
# still be starting when the first message wakes them both, and how often it asks.
CONTEXT_WAIT = 30
ASK_AGAIN = 1
WORKED = {"worked": True}

log = logging.getLogger(__name__)
app = BedrockAgentCoreApp()


class TakeTurn(Operation):
    operation: Literal["take_turn"]
    conversation_id: str
    turn_id: str
    copilot_pass: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]+$", repr=False)]


Payload = Annotated[Health | TakeTurn, Field(discriminator="operation")]
PAYLOADS: TypeAdapter[Payload] = TypeAdapter(Payload)


def demo_model(copilot_pass: str) -> ChatOpenAI:
    """The model the app names for the Copilot, on the demo's own key."""
    named = app_api.get_copilot_model(copilot_pass)
    return chat_model(
        named["model"],
        named["reasoning_effort"],
        MODEL_TIMEOUT,
        retries=RETRIES,
        key=KEY,
    )


def route_once_ready() -> Route:
    """The route to the context layer, once it answers, or raise its ConnectionError
    when it hasn't in CONTEXT_WAIT seconds."""
    deadline = time.monotonic() + CONTEXT_WAIT
    while True:
        try:
            return tool_route.from_environment()
        except ConnectionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(ASK_AGAIN)


def messages_of(turn: Turn) -> list[AnyMessage]:
    """The conversation as the app has it: each message before this one that got an
    answer, with the answer, and then this one."""
    said: list[AnyMessage] = []
    for before in turn.earlier:
        if before["answer"]:
            said += [HumanMessage(before["message"]), AIMessage(before["answer"])]
    return [*said, HumanMessage(turn.record["message"])]


def answer(turn: Turn, started: float) -> None:
    """Work a turn whose request came at started, and give the app its answer, with its
    model calls and their cost."""
    context = DemoContext(
        turn.copilot_pass,
        turn.handler,
        turn.conversation_id,
        turn.turn_id,
        route_once_ready(),
        started,
    )
    ended = demo_graph(demo_model(turn.copilot_pass)).invoke(
        {"messages": messages_of(turn), "model_calls": 0, "cost": 0.0},
        {"max_concurrency": 1},
        context=context,
    )
    said = ended["messages"][-1].text
    if not said:
        raise NoAnswer(NO_ANSWER)
    app_api.finish_turn(
        turn.copilot_pass, turn.turn_id, said, ended["model_calls"], ended["cost"]
    )


def take_turn(request: TakeTurn) -> None:
    """Check a turn with the app, take it, which the app allows once, and work it. One
    that raises is failed in words for a visitor."""
    started = time.monotonic()
    turn = the_turn(request.copilot_pass, request.conversation_id, request.turn_id)
    app_api.start_turn(turn.copilot_pass, turn.turn_id)
    try:
        answer(turn, started)
    except Exception as error:  # the turn fails, and nothing else
        log.warning("Turn %s failed: %s", turn.turn_id, describe(error))
        app_api.fail_turn(turn.copilot_pass, turn.turn_id, FAILED)


@app.entrypoint
def invoke(payload: Any) -> dict[str, Any]:
    """Work one turn before answering. A turn that isn't to be worked is refused with
    an answer of its own, so the queue doesn't send it again."""
    show_reports()
    request = read(PAYLOADS, payload)
    if isinstance(request, Health):
        return HEALTHY
    try:
        take_turn(request)
    except NotThisTurn as refusal:
        return {"refused": str(refusal)}
    except app_api.Refused as refused:
        if refused.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR:
            raise
        return {"refused": str(refused.detail)}
    return WORKED
