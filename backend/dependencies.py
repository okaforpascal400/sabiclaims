"""The FastAPI dependencies the backend's routers share: the database, the gates on
who may call each route (the agent with its key, a signed-in handler, either, or
the intake side with its own key), the handler signed in, the Copilot with its pass,
the view-only handler who may only read, the demo's visitor, who may also write to
the demo's Copilot, and the senior handler an action needs."""

from collections.abc import Callable, Generator
from typing import Annotated, NamedTuple

from fastapi import Depends, Header, HTTPException, Request
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import Connection, RowMapping, select

from backend import api_key, auth, copilot_pass, demo_pass
from backend.database import engine, handlers
from backend.lookups import current_settings
from backend.models import Handler
from backend.money import dollars

SIGN_IN_OUT_OF_REACH = "Sign-in can't be checked: Supabase is out of reach"
NOT_SIGNED_IN = "The sign-in isn't valid. Please sign in again."
NEEDS_THE_KEY = "This needs the agent's API key"
NEEDS_A_SIGN_IN_OR_THE_KEY = "Sign in, or send the agent's API key"
THE_AGENTS_REQUEST = (
    "A request with the agent's API key is the agent's, not a handler's"
)
NEEDS_THE_INTAKE_KEY = "This needs the intake side's key"
NOT_A_DEMO = "The demo login is closed"
NOT_THE_COPILOTS = "The Copilot can't do this itself. It can only propose it."
ANOTHER_CONVERSATION = "A Copilot pass reaches only its own conversation"
ONLY_THE_COPILOTS = "Only the Copilot records its own turns"
ONLY_LOOKS_UP = "The demo's Copilot only looks things up. It can't propose anything."
ONLY_A_VISITORS = "Only a visitor to the demo, with a demo pass, can do this"
VIEW_ONLY = "Demo login: view only. {name} can look at everything but change nothing."
# The methods that only read, the one kind of request a view-only handler may send.
READS = frozenset({"GET", "HEAD", "OPTIONS"})
API_KEY_HEADER = "X-API-Key"
INTAKE_KEY_HEADER = "X-Intake-Key"
# The challenges a 401 carries, for a missing or bad sign-in or key.
BEARER_CHALLENGE = {"WWW-Authenticate": "Bearer"}
API_KEY_CHALLENGE = {"WWW-Authenticate": "APIKey"}


def database() -> Generator[Connection]:
    """Open the database for one request on one connection, and commit at its end.
    A route may commit sooner, as one that asks the agent for something does first,
    so the agent sees it; what it writes afterwards is committed at the end. A
    request that fails is rolled back to its last commit."""
    with engine().connect() as connection:
        yield connection
        connection.commit()


# Committed before the response is sent.
Database = Annotated[Connection, Depends(database, scope="function")]

# Read the agent's key from its header, and a handler's access token from the
# Authorization header; a request without them is left to the gates below.
agent_key_header = APIKeyHeader(name=API_KEY_HEADER, auto_error=False)
intake_key_header = APIKeyHeader(
    name=INTAKE_KEY_HEADER, scheme_name="IntakeKeyHeader", auto_error=False
)
optional_bearer = HTTPBearer(auto_error=False)
# Reads the access token, and refuses a request without one with a 401.
bearer = HTTPBearer()

AgentKeyHeader = Annotated[str | None, Depends(agent_key_header)]


def handler_with(token: str, db: Connection, method: str) -> Handler:
    """Return the handler signed in with a token, a Supabase sign-in, a demo pass or
    a Copilot pass, or raise a 401 when the token isn't valid, or a 403 when no
    handler has its email, a demo pass's guest isn't view-only, or a request from a
    view-only handler or the Copilot would do more than read."""
    if demo_pass.is_a_pass(token):
        return guest_with(token, db, method)
    if copilot_pass.is_a_pass(token):
        handler = the_copilot_with(token, db).handler
        if method not in READS:
            raise HTTPException(403, NOT_THE_COPILOTS)
        return handler
    try:
        email = auth.email_of(token)
    except auth.NotSignedIn as error:
        raise HTTPException(401, NOT_SIGNED_IN, headers=BEARER_CHALLENGE) from error
    except auth.OutOfReach as error:
        raise HTTPException(503, SIGN_IN_OUT_OF_REACH) from error
    row = db.execute(select(handlers).where(handlers.c.email == email)).mappings()
    handler = row.first()
    if handler is None:
        raise HTTPException(403, f"{email} isn't one of our claims handlers")
    return only_reading(handler, method)


def guest_with(token: str, db: Connection, method: str) -> Handler:
    """Return the guest a demo pass signs in, or raise a 401 for a pass that isn't
    valid, or a 403 if the guest isn't there or isn't view-only, so a pass never
    signs in anyone who can change things."""
    try:
        demo_pass.visitor_of(token)
    except demo_pass.NotAPass as error:
        raise HTTPException(401, NOT_SIGNED_IN, headers=BEARER_CHALLENGE) from error
    query = select(handlers).where(handlers.c.handler_id == demo_pass.GUEST_ID)
    handler = db.execute(query).mappings().first()
    if handler is None or not handler["view_only"]:
        raise HTTPException(403, NOT_A_DEMO)
    return only_reading(handler, method)


class TheCopilot(NamedTuple):
    """The Copilot as its pass lets it in: the handler it works for and the one
    conversation it works in, with the demo visitor it belongs to when it's the
    demo's."""

    handler: Handler
    conversation_id: str
    visitor_id: str | None


def the_copilot_with(token: str, db: Connection) -> TheCopilot:
    """Return who a Copilot pass works for and where, or raise a 401 for a pass that
    isn't valid or whose handler is gone, or a 403 for a view-only handler, who
    never gets one but as a demo visitor, or a visitor's pass for anyone else."""
    try:
        allowed = copilot_pass.read(token)
    except copilot_pass.NotAPass as error:
        raise HTTPException(401, NOT_SIGNED_IN, headers=BEARER_CHALLENGE) from error
    query = select(handlers).where(handlers.c.handler_id == allowed.handler_id)
    row = db.execute(query).mappings().first()
    if row is None:
        raise HTTPException(401, NOT_SIGNED_IN, headers=BEARER_CHALLENGE)
    if allowed.visitor_id is None:
        handler = only_reading(row, "POST")
    elif row["view_only"]:
        handler = Handler(**row)
    else:
        raise HTTPException(403, NOT_A_DEMO)
    return TheCopilot(handler, allowed.conversation_id, allowed.visitor_id)


def only_reading(handler: RowMapping, method: str) -> Handler:
    """Return the handler, or raise a 403 when a view-only handler's request would
    do more than read."""
    if handler["view_only"] and method not in READS:
        raise HTTPException(403, VIEW_ONLY.format(name=handler["name"]))
    return Handler(**handler)


def signed_in_handler(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer)],
    db: Database,
    key: Annotated[
        str | None, Header(alias=API_KEY_HEADER, include_in_schema=False)
    ] = None,
) -> Handler:
    """Return the handler signed in with the request's token. A request that also
    carries the agent's key is the agent's, and is refused with a 403, so the key
    never stands in for a handler, whatever else the request carries. A handler's
    route doesn't offer the key in the API document."""
    handler = handler_with(credentials.credentials, db, request.method)
    if api_key.is_the_agents(key):
        raise HTTPException(403, THE_AGENTS_REQUEST)
    return handler


def the_copilot(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer)],
    db: Database,
    key: Annotated[
        str | None, Header(alias=API_KEY_HEADER, include_in_schema=False)
    ] = None,
) -> TheCopilot:
    """Let through the Copilot with its pass, and refuse any other request with a
    403, a handler's own sign-in included, so nobody else writes the Copilot's
    records."""
    if api_key.is_the_agents(key) or not copilot_pass.is_a_pass(
        credentials.credentials
    ):
        raise HTTPException(403, ONLY_THE_COPILOTS)
    return the_copilot_with(credentials.credentials, db)


def the_handlers_copilot(
    copilot: Annotated[TheCopilot, Depends(the_copilot)],
) -> TheCopilot:
    """Let through the Copilot working for a handler, who can confirm what it
    proposes, and refuse the demo's with a 403."""
    if copilot.visitor_id is not None:
        raise HTTPException(403, ONLY_LOOKS_UP)
    return copilot


def the_visitor(
    handler: Annotated[Handler, Depends(signed_in_handler)],
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer)],
) -> str | None:
    """Return the demo visitor a request comes from, or whose conversation the
    Copilot's pass is for, or none for a handler's own sign-in."""
    token = credentials.credentials
    if demo_pass.is_a_pass(token):
        return demo_pass.visitor_of(token)
    if copilot_pass.is_a_pass(token):
        return copilot_pass.read(token).visitor_id
    return None


class Visitor(NamedTuple):
    """A visitor to the demo, signed in as the view-only guest."""

    guest: Handler
    visitor_id: str


def a_visitor(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer)],
    db: Database,
    key: Annotated[
        str | None, Header(alias=API_KEY_HEADER, include_in_schema=False)
    ] = None,
) -> Visitor:
    """Let through a visitor with a demo pass, to write to the demo's Copilot, and
    refuse any other request with a 403, a handler's own sign-in included."""
    token = credentials.credentials
    if api_key.is_the_agents(key) or not demo_pass.is_a_pass(token):
        raise HTTPException(403, ONLY_A_VISITORS)
    guest = guest_with(token, db, "GET")
    return Visitor(guest, demo_pass.visitor_of(token))


def in_its_conversation(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer)],
    db: Database,
) -> None:
    """Refuse the Copilot any conversation but its pass's, and the list of them. A
    handler's own sign-in passes."""
    if not copilot_pass.is_a_pass(credentials.credentials):
        return
    own = the_copilot_with(credentials.credentials, db).conversation_id
    if request.path_params.get("conversation_id") != own:
        raise HTTPException(403, ANOTHER_CONVERSATION)


def the_agent(key: AgentKeyHeader) -> None:
    """Let through a request with the agent's key, and refuse any other with a 401."""
    if not api_key.is_the_agents(key):
        raise HTTPException(401, NEEDS_THE_KEY, headers=API_KEY_CHALLENGE)


def the_intake_side(
    key: Annotated[str | None, Depends(intake_key_header)],
) -> None:
    """Let through a request with the intake side's key, and refuse any other with a
    401, whatever else it carries."""
    if not api_key.is_the_intake_key(key):
        raise HTTPException(401, NEEDS_THE_INTAKE_KEY, headers=API_KEY_CHALLENGE)


def handler_or_agent(
    request: Request,
    key: AgentKeyHeader,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(optional_bearer)
    ],
    db: Database,
) -> None:
    """Let through a request with the agent's key or a signed-in handler's token, and
    refuse one with neither with a 401."""
    if api_key.is_the_agents(key):
        return
    if credentials is None:
        raise HTTPException(401, NEEDS_A_SIGN_IN_OR_THE_KEY, headers=BEARER_CHALLENGE)
    handler_with(credentials.credentials, db, request.method)


# The gates of the routes that don't take the handler as a parameter, for a
# route's dependencies: one only the agent's side calls, one both the dashboard
# and the agent call, one only the dashboard calls, and one only the intake side
# calls. A route that needs the handler takes SignedIn, or senior(action), as a
# parameter instead, one only the Copilot calls takes FromTheCopilot, or
# FromTheHandlersCopilot when the demo's may not, and one only a demo visitor calls
# takes FromAVisitor.
AgentKey = Depends(the_agent)
IntakeKey = Depends(the_intake_side)
HandlerOrAgent = Depends(handler_or_agent)
SignedInHandler = Depends(signed_in_handler)
SignedIn = Annotated[Handler, Depends(signed_in_handler)]
FromTheCopilot = Annotated[TheCopilot, Depends(the_copilot)]
FromTheHandlersCopilot = Annotated[TheCopilot, Depends(the_handlers_copilot)]
FromAVisitor = Annotated[Visitor, Depends(a_visitor)]
VisitorId = Annotated[str | None, Depends(the_visitor)]
InItsConversation = Depends(in_its_conversation)


def senior(action: str) -> Callable[[Handler, Connection], Handler]:
    """Make the dependency for an action only a handler who can sign off payouts
    over the limit may take: it returns the signed-in handler, or raises a 403 that
    names the action and says why."""

    def senior_handler(handler: SignedIn, db: Database) -> Handler:
        refuse_unless_senior(db, handler, action)
        return handler

    return senior_handler


def refuse_unless_senior(db: Connection, handler: Handler, action: str) -> None:
    """Raise a 403 that names the action and says why, unless the handler can sign
    off payouts over the limit."""
    if not handler.can_approve_over_limit:
        limit = dollars(current_settings(db).approval_limit)
        raise HTTPException(
            403,
            f"Only a handler who can sign off payouts over {limit} can {action}. "
            f"{handler.name} can't.",
        )
