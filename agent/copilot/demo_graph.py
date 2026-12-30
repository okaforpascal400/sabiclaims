"""The graph of the demo's Copilot: a node that asks the model, the ToolNode with the
demo's lookups, and the loop between them. It has no action to propose, no pause and no
memory, and saves nothing. It makes a few model calls in a turn, within a time, and the
last of them has no tools, so a visitor gets an answer from what it has."""

import operator
import time
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, AnyMessage, BaseMessage, SystemMessage
from langchain_core.runnables import Runnable
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from langgraph.runtime import Runtime

from agent.copilot.graph import with_card
from agent.copilot.tools import DEMO_TOOLS, CopilotContext
from agent.openrouter import usage_of

TURN_MODEL_CALLS = 8
# In seconds from the request that brought the turn: after LAST_CALL_AFTER the next
# model call is the last, and after GIVE_UP none is made. With a last call that is tried
# twice, or a lookup that hangs, and a cold start before it, that ends within the 180
# seconds the queue waits.
LAST_CALL_AFTER = 50
GIVE_UP = 75
# All a visitor reads of a turn or a step that failed. What went wrong is in the log.
FAILED = "Something went wrong. Please ask again."
AGENT = "agent"
TOOLS = "tools"
INSTRUCTIONS = (Path(__file__).parent / "demo_instructions.md").read_text(
    encoding="utf-8"
)

DemoGraph = CompiledStateGraph["DemoState", "DemoContext", Any, Any]


class TookTooLong(Exception):
    """The turn ran out of time before the Copilot had an answer."""


class DemoState(TypedDict):
    """A turn's messages, with those of the turns before it, its model calls and their
    cost."""

    messages: Annotated[list[AnyMessage], add_messages]
    model_calls: Annotated[int, operator.add]
    cost: Annotated[float, operator.add]


@dataclass
class DemoContext(CopilotContext):
    """What the demo's tools read, and when the turn's request came, on this process's
    clock."""

    started: float


Model = Runnable[LanguageModelInput, BaseMessage]


def call_model(
    state: DemoState, runtime: Runtime[DemoContext], looking_up: Model, last: Model
) -> dict[str, Any]:
    """Ask the model for its next step, or for its answer on the turn's last call."""
    worked = time.monotonic() - runtime.context.started
    if worked >= GIVE_UP:
        raise TookTooLong(f"No answer after {worked:.0f} seconds")
    calls = state["model_calls"] + 1
    model = (
        last if calls >= TURN_MODEL_CALLS or worked >= LAST_CALL_AFTER else looking_up
    )
    system = SystemMessage(INSTRUCTIONS.format(name=runtime.context.handler["name"]))
    reply = model.invoke([system, *state["messages"]])
    return {"messages": [reply], "model_calls": 1, "cost": usage_of(reply).cost}


def after_agent(state: DemoState) -> str:
    """Run the lookups the model asks for, until its last call, or end the turn."""
    reply = state["messages"][-1]
    asks = isinstance(reply, AIMessage) and bool(reply.tool_calls)
    return TOOLS if asks and state["model_calls"] < TURN_MODEL_CALLS else END


def for_a_visitor(error: Exception) -> str:
    return FAILED


def demo_graph(llm: BaseChatModel) -> DemoGraph:
    """Build the demo's graph on its model."""
    recorded = partial(with_card, why_failed=for_a_visitor)
    tools = ToolNode(DEMO_TOOLS, handle_tool_errors=False, wrap_tool_call=recorded)
    looking_up = llm.bind_tools(DEMO_TOOLS, parallel_tool_calls=False)
    last = llm.bind_tools(DEMO_TOOLS, tool_choice="none")
    builder = StateGraph(DemoState, context_schema=DemoContext)
    builder.add_node(AGENT, partial(call_model, looking_up=looking_up, last=last))
    builder.add_node(TOOLS, tools)
    builder.add_edge(START, AGENT)
    builder.add_conditional_edges(AGENT, after_agent, [TOOLS, END])
    builder.add_edge(TOOLS, AGENT)
    return builder.compile()
