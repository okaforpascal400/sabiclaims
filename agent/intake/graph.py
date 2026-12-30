"""The intake agent's graph, written by hand like the Copilot's. Each turn's new
messages are taken in by code before the model sees them: voice notes transcribed,
photos and PDFs read, and everything checked for hidden instructions, so a flagged
item never reaches the model. Then the model and LangGraph's ToolNode loop. When
the model asks for the summary, the app writes and sends it, and the graph pauses
for the customer's answer in a node of its own; Submit claim submits in code. The
graph saves its state after every step on the chat's thread."""

import operator
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Annotated, Any, TypedDict, cast

from langchain.tools import ToolException
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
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
from langgraph.types import Command, Overwrite, interrupt

from agent.intake import app_api, reading, transcribing
from agent.intake.instructions import SCREEN_INSTRUCTIONS, instructions_for
from agent.intake.tools import (
    INTAKE_TOOLS,
    READY_TO_SUBMIT,
    IntakeContext,
    ReadyToSubmit,
)
from agent.openrouter import usage_of
from agent.refusals import REFUSED
from agent.routes import GatewayRefused
from agent.screening import Screening, screen

TURN_MODEL_CALLS = 15
BEGIN = "begin"
TAKE_IN = "take_in"
AGENT = "agent"
TOOLS = "tools"
SHOW_SUMMARY = "show_summary"
CONFIRM = "confirm"
SUBMIT = "submit"
SUBMIT_ANSWER = "submit"
SUBMITTED_STATUS = "submitted"
# The kinds of the customer's messages, as the app records them.
VOICE = "voice"
BUTTON = "button"
ATTACHED = ("photo", "document")
# What the model is told of each kind of message, written in code.
WITHHELD = "The customer sent an item we couldn't use."
UNREADABLE = "The customer sent a photo we couldn't read: {problem}."
CANT_TELL = "it couldn't be made out"
UNPLAYABLE = "The customer sent a voice note we couldn't play."
SILENT = "The customer sent a voice note with nothing we could make out."
VOICE_NOTE = "Voice note: {transcript}"
PRESSED = "The customer pressed {title}."
DOCUMENT = (
    "The customer sent a photo: {name} ({type}). We've attached it to the claim. "
    "It says:\n{content}"
)
READ_NOT_ATTACHED = (
    "The customer sent a photo, message {message_id}: {name} ({type}). It isn't "
    "attached to anything. It says:\n{content}"
)
CAPTION = "With the photo they wrote: {caption}"
ONE_STEP = REFUSED.format(reason="one step at a time")
SHOWN = "The summary and its buttons are with the customer. Wait for their answer."
SUBMITTED = (
    "Thank you. Your claim {claim_id} is with our claims team. We'll message you "
    "here when it's decided, usually within a day."
)
# The app's, the Gateway's and a tool's own refusals, which go back to the model.
REFUSALS = (app_api.Refused, GatewayRefused, ToolException)

IntakeGraph = CompiledStateGraph["IntakeState", IntakeContext, Any, Any]


class TooManyModelCalls(Exception):
    """The intake agent made as many model calls in a turn as it may."""


@dataclass(frozen=True)
class Named:
    """A model, and its name on OpenRouter, which each call's cost is recorded by."""

    llm: BaseChatModel
    model: str


@dataclass(frozen=True)
class Models:
    """The models the app names for the intake side: the conversation, the reader of
    photos and PDFs, the transcriber of voice notes and the check."""

    conversation: Named
    reader: Named
    transcriber: Named
    screener: Named


class IntakeState(TypedDict):
    """What the graph keeps for a chat, saved after every step: its messages, the
    turn's model calls, and the customer's answer to the summary."""

    messages: Annotated[list[AnyMessage], add_messages]
    model_calls: Annotated[int, operator.add]
    answer: str


def begin(state: IntakeState) -> dict[str, Any]:
    """Start a turn's count of model calls again from zero."""
    return {"model_calls": Overwrite(0), "answer": ""}


def record(chat_id: str, purpose: app_api.Purpose, named: Named, reply: BaseMessage):
    """Record a model call's tokens and cost with the app."""
    tokens = usage_of(reply)
    app_api.record_usage(
        chat_id,
        {
            "purpose": purpose,
            "model": named.model,
            "input_tokens": tokens.input_tokens,
            "output_tokens": tokens.output_tokens,
            "cost": tokens.cost,
        },
    )


def flagged(screening: Screening | None) -> bool:
    return screening is not None and screening.instructions_found


@dataclass
class TakingIn:
    """One of the customer's messages as code takes it in: what the app records of
    it, and what the model is told, if anything."""

    chat_id: str
    message: dict[str, Any]
    models: Models
    submitted: bool = False

    @property
    def message_id(self) -> int:
        return self.message["message_id"]

    def check(self, text: str) -> Screening | None:
        """Check a text for hidden instructions, recording the call, and return the
        check's answer, or a flag when its answer can't be read: an item the check
        can't clear isn't used."""
        reply, screening = screen(self.models.screener.llm, text, SCREEN_INSTRUCTIONS)
        record(self.chat_id, "screening", self.models.screener, reply)
        return screening or Screening(
            reason="The check's answer couldn't be read", instructions_found=True
        )

    def taken(
        self,
        transcript: str | None = None,
        document: dict[str, Any] | None = None,
        screening: Screening | None = None,
    ) -> None:
        app_api.take_in_message(
            self.chat_id,
            self.message_id,
            {
                "transcript": transcript,
                "document": document,
                "screening": screening and screening.model_dump(),
            },
        )

    def text(self) -> list[str]:
        screening = self.check(self.message["text"] or "")
        self.taken(screening=screening)
        return (
            [WITHHELD]
            if screening and screening.instructions_found
            else [self.message["text"]]
        )

    def media(self) -> dict[str, Any]:
        return app_api.get_message_media(self.chat_id, self.message_id)

    def voice(self) -> list[str]:
        media = self.media()
        try:
            reply = transcribing.transcribe(
                self.models.transcriber.llm, media["mime_type"], media["content"]
            )
        except transcribing.UnknownFormat:
            self.taken()
            return [UNPLAYABLE]
        record(self.chat_id, "transcribing", self.models.transcriber, reply)
        transcript = reply.text.strip()
        if not transcript:
            self.taken(transcript="")
            return [SILENT]
        screening = self.check(transcript)
        self.taken(transcript=transcript, screening=screening)
        if screening and screening.instructions_found:
            return [WITHHELD]
        return [VOICE_NOTE.format(transcript=transcript)]

    def attached(self) -> list[str]:
        media = self.media()
        reply, read = reading.read(
            self.models.reader.llm,
            media["mime_type"],
            media["filename"],
            media["content"],
        )
        record(self.chat_id, "reading", self.models.reader, reply)
        caption = self.message["text"]
        captioned = self.check(caption) if caption else None
        told = self.document(read, captioned)
        if caption and not flagged(captioned):
            told.append(CAPTION.format(caption=caption))
        return told

    def document(
        self, read: reading.Reading | None, captioned: Screening | None
    ) -> list[str]:
        """Attach a readable document the check passes; keep one it flags out of
        the draft; and tell the model only why one couldn't be read. The message
        is recorded with its caption's check when that flagged it, so a flagged
        caption is marked too."""
        if read is None or not read.readable or not (read.name and read.type):
            problem = (read and read.problem) or CANT_TELL
            self.taken(document=read and read.model_dump(), screening=captioned)
            return [UNREADABLE.format(problem=problem)]
        screening = self.check(f"{read.name}\n{read.content or ''}")
        kept = captioned if flagged(captioned) else screening
        self.taken(document=read.model_dump(), screening=kept)
        if screening and screening.instructions_found:
            flag = {
                "message_id": self.message_id,
                "name": read.name,
                "reason": screening.reason,
            }
            app_api.flag_document(self.chat_id, flag)
            return [WITHHELD]
        content = read.content or ""
        if self.submitted:
            return [
                READ_NOT_ATTACHED.format(
                    message_id=self.message_id,
                    name=read.name,
                    type=read.type,
                    content=content,
                )
            ]
        attached = {
            "message_id": self.message_id,
            "name": read.name,
            "type": read.type,
            "content": content,
        }
        app_api.attach_document(self.chat_id, attached)
        return [DOCUMENT.format(name=read.name, type=read.type, content=content)]

    def button(self) -> list[str]:
        """A press of one of the summary's buttons, whose title is one we sent."""
        self.taken()
        return [PRESSED.format(title=self.message["text"])]

    def told(self) -> list[str]:
        """What the model is told of the message, once the app has recorded it."""
        kind = self.message["kind"]
        if kind == VOICE:
            return self.voice()
        if kind in ATTACHED:
            return self.attached()
        if kind == BUTTON:
            return self.button()
        return self.text()


def take_in(
    state: IntakeState, runtime: Runtime[IntakeContext], models: Models
) -> dict[str, Any]:
    """Take in, in code, every message of the turn not yet taken in, in the order
    they came, and give the model what it may see of each."""
    context = runtime.context
    turn = app_api.get_intake_turn(context.chat_id, context.turn_id)
    told = [
        HumanMessage(line)
        for message in turn["messages"]
        if not message["taken_in"]
        for line in TakingIn(context.chat_id, message, models, context.submitted).told()
    ]
    return {"messages": told}


def call_model(
    state: IntakeState,
    runtime: Runtime[IntakeContext],
    llm: Runnable[LanguageModelInput, BaseMessage],
    named: Named,
) -> dict[str, Any]:
    """Ask the model for its next step, up to TURN_MODEL_CALLS times in a turn,
    with the instructions for this customer, built for each call and never saved,
    and record the call's cost."""
    calls = state["model_calls"]
    if calls >= TURN_MODEL_CALLS:
        message = f"The intake agent made {calls} model calls without finishing"
        raise TooManyModelCalls(message)
    context = runtime.context
    system = SystemMessage(
        instructions_for(context.customer_name, context.handler_replies)
    )
    reply = llm.invoke([system, *state["messages"]])
    record(context.chat_id, "conversation", named, reply)
    return {"messages": [reply], "model_calls": 1}


def after_agent(state: IntakeState) -> str:
    """Show the summary the model asks for, run the tools it asks for, or end the
    turn with its reply."""
    reply = state["messages"][-1]
    if not isinstance(reply, AIMessage) or not reply.tool_calls:
        return END
    if any(call["name"] == READY_TO_SUBMIT for call in reply.tool_calls):
        return SHOW_SUMMARY
    return TOOLS


def refusal_answer(refusal: Exception) -> str:
    """A refusal as the model is told it."""
    if isinstance(refusal, app_api.Refused | GatewayRefused):
        return refusal.answer
    return REFUSED.format(reason=refusal)


def answering_refusals(
    request: ToolCallRequest,
    execute: Callable[[ToolCallRequest], ToolMessage | Command],
) -> ToolMessage | Command:
    """Run a tool, and give a refusal back to the model; any other error stops the
    turn."""
    try:
        return execute(request)
    except REFUSALS as refusal:
        return ToolMessage(
            refusal_answer(refusal),
            tool_call_id=request.tool_call["id"],
            name=request.tool_call["name"],
            status="error",
        )


def show_summary(state: IntakeState, runtime: Runtime[IntakeContext]) -> Command:
    """Ask the app to write the summary from the draft and send it with its two
    buttons, then pause for the customer's answer. A draft that isn't complete is
    refused, and the reason goes back to the model, as does any other call in the
    same reply, one step at a time."""
    reply = cast(AIMessage, state["messages"][-1])
    asked = next(call for call in reply.tool_calls if call["name"] == READY_TO_SUBMIT)
    answers: list[AnyMessage] = [
        ToolMessage(ONE_STEP, tool_call_id=call["id"], status="error")
        for call in reply.tool_calls
        if call is not asked
    ]
    try:
        app_api.show_summary(runtime.context.chat_id)
    except app_api.Refused as refused:
        answer = ToolMessage(refused.answer, tool_call_id=asked["id"], status="error")
        return Command(update={"messages": [*answers, answer]}, goto=AGENT)
    shown = ToolMessage(SHOWN, tool_call_id=asked["id"])
    return Command(update={"messages": [*answers, shown]}, goto=CONFIRM)


def confirm(state: IntakeState) -> Command:
    """Pause until the customer answers the summary. A resume runs this node again
    from the top, so nothing goes before the interrupt. The answer starts a turn of
    its own, with its count of model calls from zero."""
    answer = interrupt({"waiting_for": "the customer's answer to the summary"})
    goto = SUBMIT if answer == SUBMIT_ANSWER else TAKE_IN
    return Command(update={"answer": answer, "model_calls": Overwrite(0)}, goto=goto)


def submitted_claim(chat_id: str) -> dict[str, Any]:
    """Submit the draft through the app and return its claim. A draft already
    submitted, as a submit run again after a restart finds it, counts as done; any
    other refusal is raised."""
    try:
        return app_api.submit_draft(chat_id)
    except app_api.Refused:
        if app_api.get_intake_chat(chat_id)["status"] != SUBMITTED_STATUS:
            raise
        return app_api.list_my_claims(chat_id)[-1]


def submit(state: IntakeState, runtime: Runtime[IntakeContext]) -> dict[str, Any]:
    """Submit the claim on the customer's Submit claim, take in the press, and end
    the turn with a reply written in code."""
    context = runtime.context
    turn = app_api.get_intake_turn(context.chat_id, context.turn_id)
    for message in turn["messages"]:
        if not message["taken_in"]:
            app_api.take_in_message(
                context.chat_id,
                message["message_id"],
                {"transcript": None, "document": None, "screening": None},
            )
    claim = submitted_claim(context.chat_id)
    pressed = HumanMessage(PRESSED.format(title="Submit claim"))
    return {
        "messages": [pressed, AIMessage(SUBMITTED.format(claim_id=claim["claim_id"]))]
    }


def intake_graph(models: Models, saver: BaseCheckpointSaver[Any]) -> IntakeGraph:
    """Build the intake agent's graph on its models, which saves its state after
    every step with the saver given."""
    tools = ToolNode(
        INTAKE_TOOLS, handle_tool_errors=False, wrap_tool_call=answering_refusals
    )
    bound = models.conversation.llm.bind_tools(
        [*INTAKE_TOOLS, ReadyToSubmit], parallel_tool_calls=False
    )
    builder = StateGraph(IntakeState, context_schema=IntakeContext)
    builder.add_node(BEGIN, begin)
    builder.add_node(TAKE_IN, partial(take_in, models=models))
    builder.add_node(AGENT, partial(call_model, llm=bound, named=models.conversation))
    builder.add_node(TOOLS, tools)
    builder.add_node(SHOW_SUMMARY, show_summary, destinations=(AGENT, CONFIRM))
    builder.add_node(CONFIRM, confirm, destinations=(SUBMIT, TAKE_IN))
    builder.add_node(SUBMIT, submit)
    builder.add_edge(START, BEGIN)
    builder.add_edge(BEGIN, TAKE_IN)
    builder.add_edge(TAKE_IN, AGENT)
    builder.add_conditional_edges(
        AGENT, after_agent, {TOOLS: TOOLS, SHOW_SUMMARY: SHOW_SUMMARY, END: END}
    )
    builder.add_edge(TOOLS, AGENT)
    builder.add_edge(SUBMIT, END)
    return builder.compile(checkpointer=saver)
