"""The live site's demo login: one open route that signs in to Supabase Auth as the
Guest Reviewer, the view-only handler, and gives the browser that session, so a
visitor sees the app in one click and the guest's password stays on the server.
It only ever issues the guest's session, and only while the guest is view-only."""

import logging
import os

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from backend import auth
from backend.database import handlers
from backend.dependencies import Database
from backend.models import DemoSession

GUEST_EMAIL = "guest@undercover.example"
# The setting that holds the guest's password, which only the server reads.
GUEST_SIGN_IN = "GUEST_PASSWORD"
NO_DEMO = "There's no demo login here"
DEMO_OUT_OF_REACH = "The demo can't be opened right now. Please try again shortly."

log = logging.getLogger(__name__)
router = APIRouter()


@router.post("/api/demo/session", operation_id="start_demo_session")
def start_demo_session(db: Database) -> DemoSession:
    """Sign in as the view-only Guest Reviewer and hand over the session."""
    # A 404 when this app has no demo login: no GUEST_PASSWORD or Supabase settings,
    # or a guest who isn't view-only, so it never hands out a session that can change
    # things.
    password = os.getenv(GUEST_SIGN_IN)
    guest = db.execute(
        select(handlers.c.view_only).where(handlers.c.email == GUEST_EMAIL)
    ).scalar()
    if not password or guest is not True:
        raise HTTPException(404, NO_DEMO)
    try:
        access_token, refresh_token = auth.password_session(GUEST_EMAIL, password)
    except auth.NotConfigured as error:
        raise HTTPException(404, NO_DEMO) from error
    except auth.OutOfReach as error:
        log.warning("The demo sign-in failed: %s", error)
        raise HTTPException(503, DEMO_OUT_OF_REACH) from error
    return DemoSession(access_token=access_token, refresh_token=refresh_token)
