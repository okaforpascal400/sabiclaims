"""The backend's operations on the Copilot's conversations: the dashboard's, which
start a conversation, send a message or answer a confirmation, each giving the
Copilot a new pass to work with, and read the conversations; and the Copilot's
records of each turn, which only its pass may make. An action the handler confirms
is carried out here, by the app."""

import logging
from functools import partial
from http import HTTPStatus

from fastapi import APIRouter, HTTPException
from sqlalchemy import Connection

from backend import (
    conversations,
    copilot_pass,
    copilot_service,
    copilot_switch,
    demo_limits,
    proposals,
)
from backend.asking import commit_and_ask
from backend.copilot_pass import NoKey, Pass
from backend.dependencies import (
    Database,
    FromTheCopilot,
    FromTheHandlersCopilot,
    InItsConversation,
    SignedIn,
    SignedInHandler,
    VisitorId,
)
from backend.free_models import model_or_free
from backend.models import (
    ActionProposal,
    Confirmation,
    ConfirmationAnswer,
    ConfirmationRequest,
    Conversation,
    ConversationSummary,
    CopilotModel,
    CopilotStep,
    CopilotStepRequest,
    CopilotStepResult,
    CopilotTurn,
    Handler,
    MessageRequest,
    TurnFailureRequest,
    TurnFinishRequest,
)
from backend.runtime_calls import MayHaveStarted, NotTaken

router = APIRouter()
log = logging.getLogger(__name__)

NOT_SET_UP = "The Copilot can't sign in: it isn't set up on this app"

# The model the Copilot runs on, unless students on free models have one of their
# own.
COPILOT_MODEL = ("openai/gpt-6-luna", "low")
CONVERSATIONS = "/api/copilot/conversations"
CONVERSATION = CONVERSATIONS + "/{conversation_id}"
TURN = "/api/copilot/turns/{turn_id}"


def pass_for(
    handler: Handler, conversation_id: str, visitor_id: str | None = None
) -> str:
    """A new pass for the Copilot to work for the handler, or for a demo visitor as the
    guest, in one conversation, or raise a 503 when this app has no key to sign it
    with."""
    try:
        return copilot_pass.issue(Pass(handler.handler_id, conversation_id, visitor_id))
    except NoKey as error:
        log.error("The Copilot has no pass: set %s", copilot_pass.SIGNING_SETTING)
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, NOT_SET_UP) from error


def ask_for_the_turn(
    db: Connection, conversation_id: str, turn_id: str, the_pass: str
) -> None:
    """Ask the Copilot to answer a turn with a pass for its handler, which fails the
    turn with the reason when the Copilot didn't take it."""
    commit_and_ask(
        db,
        partial(copilot_service.take_turn, conversation_id, turn_id, the_pass),
        lambda reason: conversations.fail_untaken(db, turn_id, reason),
    )


@router.get(
    CONVERSATIONS, operation_id="list_conversations", dependencies=[InItsConversation]
)
def list_conversations(
    handler: SignedIn, visitor_id: VisitorId, db: Database
) -> list[ConversationSummary]:
    """List the handler's own conversations with the Copilot, newest first."""
    # A demo visitor's are theirs alone, though every visitor is the same guest.
    return conversations.conversations_of(db, handler, visitor_id)


@router.post(CONVERSATIONS, operation_id="start_conversation", status_code=202)
def start_conversation(
    request: MessageRequest, handler: SignedIn, db: Database
) -> Conversation:
    """Start a conversation with the Copilot with a message, which it answers."""
    copilot_switch.check_on()
    conversation_id, turn_id = conversations.start(db, handler, request.message)
    ask_for_the_turn(db, conversation_id, turn_id, pass_for(handler, conversation_id))
    return conversations.conversation(db, conversation_id, handler)


@router.get(
    CONVERSATION, operation_id="get_conversation", dependencies=[InItsConversation]
)
def get_conversation(
    conversation_id: str, handler: SignedIn, visitor_id: VisitorId, db: Database
) -> Conversation:
    """Get one of the handler's conversations, with each turn and its cards."""
    return conversations.conversation(db, conversation_id, handler, visitor_id)


@router.post(CONVERSATION + "/messages", operation_id="send_message", status_code=202)
def send_message(
    conversation_id: str,
    request: MessageRequest,
    handler: SignedIn,
    db: Database,
) -> Conversation:
    """Send the Copilot a message in a conversation once its last turn has ended."""
    copilot_switch.check_on()
    turn_id = conversations.next_turn(db, conversation_id, handler, request.message)
    ask_for_the_turn(db, conversation_id, turn_id, pass_for(handler, conversation_id))
    return conversations.conversation(db, conversation_id, handler)


@router.post(
    CONVERSATION + "/confirmation", operation_id="answer_confirmation", status_code=202
)
def answer_confirmation(
    conversation_id: str,
    request: ConfirmationRequest,
    handler: SignedIn,
    db: Database,
) -> Conversation:
    """Confirm or cancel the waiting action, a reply as the handler left its text."""
    copilot_switch.check_on()
    turn_id = request.turn_id
    turn = conversations.waiting_turn(db, conversation_id, turn_id, handler)
    if request.text is not None and request.answer == ConfirmationAnswer.CONFIRM:
        turn = conversations.keep_edit(db, handler, turn, request.text)
    the_pass = pass_for(handler, conversation_id)
    recorded = conversations.record_answer(db, handler, turn, request.answer)
    ask = partial(
        copilot_service.answer_confirmation, conversation_id, turn_id, the_pass
    )
    if recorded == ConfirmationAnswer.CANCEL:
        commit_and_ask(db, ask, lambda reason: conversations.undo_answer(db, turn_id))
        return conversations.conversation(db, conversation_id, handler)
    # Committed before anything is done, so a second Confirm finds it answered.
    db.commit()
    result = proposals.carry_out(db, handler, turn)
    conversations.record_result(db, turn_id, result)
    try:
        commit_and_ask(
            db, ask, lambda reason: conversations.fail_untaken(db, turn_id, reason)
        )
    except (NotTaken, MayHaveStarted) as error:
        # The action's result stands on the card, whatever became of the Copilot.
        log.warning("The Copilot wasn't told of turn %s: %s", turn_id, error.detail)
    return conversations.conversation(db, conversation_id, handler)


@router.get(
    "/api/copilot/model",
    operation_id="get_copilot_model",
    dependencies=[SignedInHandler],
)
def get_copilot_model() -> CopilotModel:
    """Get the model the Copilot runs on and its reasoning effort."""
    model, reasoning_effort = model_or_free(*COPILOT_MODEL)
    return CopilotModel(model=model, reasoning_effort=reasoning_effort)


@router.post(TURN + "/start", operation_id="start_turn")
def start_turn(turn_id: str, copilot: FromTheCopilot, db: Database) -> CopilotTurn:
    """Record that the demo's Copilot starts work on a turn, which it does once."""
    conversations.take(db, conversations.working_turn(db, turn_id, copilot))
    return conversations.turn_view(db, turn_id)


@router.post(TURN + "/steps", operation_id="start_copilot_step")
def start_copilot_step(
    turn_id: str, request: CopilotStepRequest, copilot: FromTheCopilot, db: Database
) -> CopilotStep:
    """Record a card for a tool the Copilot starts on a turn that is working."""
    turn = conversations.working_turn(db, turn_id, copilot)
    return conversations.step_view(db, conversations.add_step(db, turn, request))


@router.post(TURN + "/steps/{step_id}/finish", operation_id="finish_copilot_step")
def finish_copilot_step(
    turn_id: str,
    step_id: int,
    request: CopilotStepResult,
    copilot: FromTheCopilot,
    db: Database,
) -> CopilotStep:
    """Finish a card of a working turn with what came back, or why not."""
    turn = conversations.working_turn(db, turn_id, copilot)
    conversations.finish_step(db, turn, step_id, request)
    return conversations.step_view(db, step_id)


@router.post(TURN + "/finish", operation_id="finish_turn")
def finish_turn(
    turn_id: str, request: TurnFinishRequest, copilot: FromTheCopilot, db: Database
) -> CopilotTurn:
    """Record the answer to a working turn, with its model calls and their cost."""
    conversations.finish(db, conversations.working_turn(db, turn_id, copilot), request)
    if copilot.visitor_id is not None:
        demo_limits.settle(db, turn_id, request.cost)
    return conversations.turn_view(db, turn_id)


@router.post(TURN + "/proposal", operation_id="propose_action")
def propose_action(
    turn_id: str,
    proposal: ActionProposal,
    copilot: FromTheHandlersCopilot,
    db: Database,
) -> Confirmation:
    """Propose a working turn's one action, and get the card the handler will see."""
    turn = conversations.working_turn(db, turn_id, copilot)
    card = proposals.card_of(db, copilot.handler, proposal)
    conversations.propose(db, turn, card)
    return card.shown


@router.post(TURN + "/pause", operation_id="pause_turn")
def pause_turn(
    turn_id: str, copilot: FromTheHandlersCopilot, db: Database
) -> CopilotTurn:
    """Show the handler the card a working turn proposed, and wait for them."""
    conversations.pause(db, conversations.working_turn(db, turn_id, copilot))
    return conversations.turn_view(db, turn_id)


@router.post(TURN + "/failure", operation_id="fail_turn")
def fail_turn(
    turn_id: str, request: TurnFailureRequest, copilot: FromTheCopilot, db: Database
) -> CopilotTurn:
    """Record that a working turn failed, with what went wrong."""
    turn = conversations.working_turn(db, turn_id, copilot)
    conversations.fail(db, turn, request.reason)
    return conversations.turn_view(db, turn_id)
