"""The live site's demo login: one open route that issues a demo pass, which signs a
visitor in as the Guest Reviewer, the view-only handler, for a few hours. It needs
no Supabase sign-in and holds no password, and a pass can only mean the guest."""

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from backend import demo_pass
from backend.database import handlers
from backend.dependencies import Database
from backend.models import DemoPass

NO_DEMO = "There's no demo login here"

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
