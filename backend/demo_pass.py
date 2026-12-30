"""The demo pass: a short-lived token the backend signs with its own secret, which
signs a visitor to the live site in as the Guest Reviewer, the view-only demo
login, with no Supabase session at all. A pass can only ever mean the guest. Each has
an id of its own, the visitor's, which keeps their conversations with the Copilot from
other visitors and counts their messages."""

import os
import uuid
from datetime import UTC, datetime, timedelta

import jwt

GUEST_ID = "HND-04"
# The setting that holds the secret the backend signs passes with.
SIGNING_SETTING = "DEMO_PASS_KEY"
LIFETIME = timedelta(hours=4)
# A pass names itself in its header, so it's never taken for a Supabase sign-in.
KEY_ID = "undercover-demo-pass"
ISSUER = "undercover-demo"
ALGORITHM = "HS256"
# The shortest secret a pass is signed with: 32 bytes, as HS256 needs.
SHORTEST_KEY = 32


class NoDemo(Exception):
    """This app has no secret to sign demo passes with."""


class NotAPass(Exception):
    """The token claims to be a demo pass but isn't a valid, unexpired one."""


def key() -> str:
    """The secret passes are signed with, or raise NoDemo when it's missing or too
    short to sign with safely."""
    secret = os.getenv(SIGNING_SETTING, "")
    if len(secret) < SHORTEST_KEY:
        raise NoDemo
    return secret


def issue(now: datetime | None = None) -> tuple[str, datetime]:
    """Sign a pass for the guest, and return it with the moment it expires."""
    issued = now or datetime.now(UTC)
    expires = issued + LIFETIME
    claims = {
        "iss": ISSUER,
        "sub": GUEST_ID,
        "jti": str(uuid.uuid4()),
        "iat": issued,
        "exp": expires,
    }
    token = jwt.encode(claims, key(), algorithm=ALGORITHM, headers={"kid": KEY_ID})
    return token, expires


def is_a_pass(token: str) -> bool:
    """Whether a token says it's a demo pass, before anything is checked."""
    try:
        return jwt.get_unverified_header(token).get("kid") == KEY_ID
    except jwt.PyJWTError:
        return False


def visitor_of(token: str) -> str:
    """Return the id of the visitor a valid, unexpired pass signs in as the guest, or
    raise NotAPass."""
    try:
        claims = jwt.decode(
            token,
            key(),
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            options={"require": ["exp", "iat", "iss", "sub", "jti"]},
        )
    except (jwt.PyJWTError, NoDemo) as error:
        raise NotAPass(str(error)) from error
    if claims["sub"] != GUEST_ID:
        raise NotAPass(f"a pass for {claims['sub']}")
    return claims["jti"]
