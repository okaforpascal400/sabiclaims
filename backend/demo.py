"""The live site's demo login: one open route that issues a demo pass, which signs a
visitor in as the Guest Reviewer, the view-only handler, for a few hours. It needs
no Supabase sign-in and holds no password, and a pass can only mean the guest. With
its pass a visitor may also write to the demo's own Copilot, within its limits: the one
thing the guest may do besides look."""

from functools import partial
from http import HTTPStatus

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import Connection, select

from backend import conversations, demo_copilot, demo_limits, demo_pass
from backend.asking import commit_and_ask
from backend.copilot import pass_for
from backend.database import handlers
from backend.dependencies import Database, FromAVisitor, Visitor
from backend.models import (
    DEMO_MESSAGE_LENGTH,
    Conversation,
    DemoCopilot,
    DemoMessageRequest,
    DemoPass,
)

NO_DEMO = "There's no demo login here"
NO_COPILOT = "The demo has no Copilot right now"
DEMO_COPILOT = "/api/demo/copilot"
DEMO_CONVERSATIONS = DEMO_COPILOT + "/conversations"

router = APIRouter()


@router.post("/api/demo/pass", operation_id="issue_demo_pass")
def issue_demo_pass(db: Database) -> DemoPass:
    """Issue a pass that signs the visitor in as the view-only Guest Reviewer."""
    # A 404 when this app has no demo login: no DEMO_PASS_KEY, or a guest who isn't
    # view-only, so a pass never signs in anyone who can change things.
    guest = db.execute(
        select(handlers.c.view_only).where(handlers.c.handler_id == demo_pass.GUEST_ID)
    ).scalar()
    if guest is not True:
        raise HTTPException(404, NO_DEMO)
    try:
        token, expires = demo_pass.issue()
    except demo_pass.NoDemo as error:
        raise HTTPException(404, NO_DEMO) from error
    return DemoPass(token=token, expires_at=expires.isoformat())


@router.get(DEMO_COPILOT, operation_id="get_demo_copilot")
def get_demo_copilot(visitor: FromAVisitor, db: Database) -> DemoCopilot:
    """Get whether the demo has a Copilot, and the messages the visitor has left."""
    return DemoCopilot(
        on=demo_copilot.address() is not None,
        messages_left=demo_limits.left_for(db, visitor.visitor_id),
        message_length=DEMO_MESSAGE_LENGTH,
    )


def check_allowed(db: Connection, visitor: Visitor, request: Request) -> str:
    """Refuse a message while the demo has no Copilot, or over a limit, and return
    the visitor's address as the limits keep it."""
    if demo_copilot.address() is None:
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, NO_COPILOT)
    address = demo_limits.address_of(request)
    demo_limits.check(db, visitor.visitor_id, address)
    return address


def ask_for_the_turn(
    db: Connection, visitor: Visitor, address: str, conversation_id: str, turn_id: str
) -> Conversation:
    """Count a visitor's message and ask the demo's Copilot to answer it. One it never
    got fails with the reason and isn't counted."""

    def undo(reason: str) -> None:
        conversations.fail_untaken(db, turn_id, reason)
        demo_limits.give_back(db, turn_id)

    guest, visitor_id = visitor
    demo_limits.set_aside(db, turn_id, visitor_id, address)
    the_pass = pass_for(guest, conversation_id, visitor_id)
    ask = partial(demo_copilot.take_turn, conversation_id, turn_id, the_pass)
    commit_and_ask(db, ask, undo)
    return conversations.conversation(db, conversation_id, guest, visitor_id)


@router.post(
    DEMO_CONVERSATIONS, operation_id="start_demo_conversation", status_code=202
)
def start_demo_conversation(
    message: DemoMessageRequest, visitor: FromAVisitor, db: Database, request: Request
) -> Conversation:
    """Start a visitor's conversation with the demo's Copilot with a message."""
    address = check_allowed(db, visitor, request)
    demo_limits.clear_old(db)
    conversation_id, turn_id = conversations.start(
        db, visitor.guest, message.message, visitor.visitor_id
    )
    return ask_for_the_turn(db, visitor, address, conversation_id, turn_id)


@router.post(
    DEMO_CONVERSATIONS + "/{conversation_id}/messages",
    operation_id="send_demo_message",
    status_code=202,
)
def send_demo_message(
    conversation_id: str,
    message: DemoMessageRequest,
    visitor: FromAVisitor,
    db: Database,
    request: Request,
) -> Conversation:
    """Send the demo's Copilot a message once a conversation's last turn has ended."""
    address = check_allowed(db, visitor, request)
    turn_id = conversations.next_turn(
        db, conversation_id, visitor.guest, message.message, visitor.visitor_id
    )
    return ask_for_the_turn(db, visitor, address, conversation_id, turn_id)
