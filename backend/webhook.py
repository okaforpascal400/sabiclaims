"""Meta's webhook for our WhatsApp number: the verification request, answered with
the challenge for our verify token, and each delivery, whose signature is checked
over the raw body before anything in it is read. A delivery that fails the check is
refused and logged; one that passes has each customer message handed to
receiving.receive(), and Meta is answered at once, as the work goes on with the
agent."""

import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from backend import whatsapp
from backend.dependencies import Database
from backend.models import MessageKind, Received
from backend.receiving import Incoming, Media, receive
from backend.whatsapp_settings import CloudApi, cloud_api

log = logging.getLogger(__name__)

router = APIRouter()

WEBHOOK = "/api/whatsapp/webhook"
SIGNATURE_HEADER = "X-Hub-Signature-256"
NOT_SET_UP = "WhatsApp isn't set up: the phone simulator is on"
BAD_SIGNATURE = "The signature isn't Meta's"
NOT_OUR_VERIFICATION = "The verify token isn't ours"
# The kinds of media message, and the kind each is kept as.
MEDIA_KINDS = {
    "image": MessageKind.PHOTO,
    "document": MessageKind.DOCUMENT,
    "audio": MessageKind.VOICE,
}


def the_cloud_api() -> CloudApi:
    """The Cloud API's settings, or a 404 while the simulator is on."""
    api = cloud_api()
    if api is None:
        raise HTTPException(404, NOT_SET_UP)
    return api


def incoming(message: dict[str, Any]) -> Incoming | None:
    """A customer's message as the app keeps it, or none for a kind it doesn't
    take, such as a sticker or a location."""
    kind, meta_id = message["type"], message["id"]
    if kind == "text":
        return Incoming(MessageKind.TEXT, message["text"]["body"], meta_id)
    if kind == "interactive" and "button_reply" in message["interactive"]:
        title = message["interactive"]["button_reply"]["title"]
        return Incoming(MessageKind.BUTTON, title, meta_id)
    if kind in MEDIA_KINDS:
        media = message[kind]
        stored = Media(media["mime_type"], media.get("filename"), media["id"])
        return Incoming(MEDIA_KINDS[kind], media.get("caption"), meta_id, stored)
    return None


def messages_in(delivery: dict[str, Any]) -> list[dict[str, Any]]:
    """The customer messages in a delivery, leaving out status updates."""
    return [
        message
        for entry in delivery.get("entry", [])
        for change in entry.get("changes", [])
        for message in change.get("value", {}).get("messages", [])
    ]


@router.get(WEBHOOK, operation_id="verify_webhook", response_class=PlainTextResponse)
def verify_webhook(
    mode: Annotated[str, Query(alias="hub.mode")],
    token: Annotated[str, Query(alias="hub.verify_token")],
    challenge: Annotated[str, Query(alias="hub.challenge")],
) -> str:
    """Answer Meta's verification request with its challenge, for our verify token."""
    if not whatsapp.verified(the_cloud_api(), mode, token):
        raise HTTPException(403, NOT_OUR_VERIFICATION)
    return challenge


async def raw_body(request: Request) -> bytes:
    """A request's body as it came, which the signature is over."""
    return await request.body()


def signature_of(request: Request) -> str | None:
    """Meta's signature of a delivery, left out of the API document, since only
    Meta sends it."""
    return request.headers.get(SIGNATURE_HEADER)


@router.post(WEBHOOK, operation_id="receive_webhook")
def receive_webhook(
    body: Annotated[bytes, Depends(raw_body)],
    signature: Annotated[str | None, Depends(signature_of)],
    db: Database,
) -> Received:
    """Take Meta's delivery of messages, once its signature is checked."""
    api = the_cloud_api()
    if not whatsapp.signature_valid(api.app_secret, body, signature):
        log.warning("A webhook request was refused: %s", BAD_SIGNATURE)
        raise HTTPException(403, BAD_SIGNATURE)
    received = 0
    for message in messages_in(json.loads(body)):
        if (kept := incoming(message)) is not None:
            receive(db, message["from"], kept, simulated=False)
            received += 1
    return Received(received=received)
