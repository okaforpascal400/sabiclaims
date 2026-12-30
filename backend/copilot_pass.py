"""The Copilot pass: a short-lived token the backend signs with its own secret, which
lets the Copilot work for one handler in one conversation, in place of the handler's
own sign-in, which never leaves the backend. A pass reads what its handler reads and
records the Copilot's own turn; the gates in dependencies.py refuse it anything
else. A demo visitor's names the visitor, and can't propose an action either."""

import os
import secrets
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

import jwt

from backend.database import on_cloud_run, on_lambda

# The setting that holds the secret the backend signs passes with.
SIGNING_SETTING = "COPILOT_PASS_KEY"
# Longer than a turn may work, so a turn never outlives its pass.
LIFETIME = timedelta(minutes=40)
# A pass names itself in its header, so it's never taken for another sign-in.
KEY_ID = "undercover-copilot-pass"
ISSUER = "undercover-copilot"
ALGORITHM = "HS256"
# The shortest secret a pass is signed with: 32 bytes, as HS256 needs.
SHORTEST_KEY = 32
# The laptop's secret when none is set, made up as the backend starts.
LAPTOP_KEY = secrets.token_hex(SHORTEST_KEY)


class NoKey(Exception):
    """This app is deployed and has no secret to sign Copilot passes with."""


class NotAPass(Exception):
    """The token claims to be a Copilot pass but isn't a valid, unexpired one."""


class Pass(NamedTuple):
    """Who the Copilot works for, and the one conversation it works in, with the
    demo visitor it belongs to when it works for the guest."""

    handler_id: str
    conversation_id: str
    visitor_id: str | None = None


def key() -> str:
    """The secret passes are signed with, or raise NoKey when it's too short to sign
    with safely, or missing anywhere but on the laptop."""
    secret = os.getenv(SIGNING_SETTING, "")
    if not secret and not (on_cloud_run() or on_lambda()):
        return LAPTOP_KEY
    if len(secret) < SHORTEST_KEY:
        raise NoKey
    return secret


def issue(allowed: Pass, now: datetime | None = None) -> str:
    """Sign a pass for a handler's conversation."""
    issued = now or datetime.now(UTC)
    claims = {
        "iss": ISSUER,
        "sub": allowed.handler_id,
        "conversation": allowed.conversation_id,
        "iat": issued,
        "exp": issued + LIFETIME,
    }
    if allowed.visitor_id:
        claims["visitor"] = allowed.visitor_id
    return jwt.encode(claims, key(), algorithm=ALGORITHM, headers={"kid": KEY_ID})


def is_a_pass(token: str) -> bool:
    """Whether a token says it's a Copilot pass, before anything is checked."""
    try:
        return jwt.get_unverified_header(token).get("kid") == KEY_ID
    except jwt.PyJWTError:
        return False


def read(token: str) -> Pass:
    """Return what a valid, unexpired pass allows, or raise NotAPass."""
    try:
        claims = jwt.decode(
            token,
            key(),
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            options={"require": ["exp", "iat", "iss", "sub", "conversation"]},
        )
    except (jwt.PyJWTError, NoKey) as error:
        raise NotAPass(str(error)) from error
    return Pass(claims["sub"], claims["conversation"], claims.get("visitor"))
