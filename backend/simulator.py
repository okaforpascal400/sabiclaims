"""The phone simulator's operations, for a signed-in handler, and only while no
WhatsApp settings are set, so it never reaches a real customer: our customers to
play, the photos in data/whatsapp/photos/, and a customer's message, photo or press
of a summary's button, each taken through receiving.receive() as Meta's webhook
takes a message, in a chat marked as simulated."""

import base64
import binascii
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select

from backend import whatsapp_views
from backend.database import DATA, customers
from backend.dependencies import Database, SignedInHandler
from backend.media import refuse_if_too_big
from backend.models import (
    ChatView,
    MessageKind,
    SimulatedButton,
    SimulatedMedia,
    SimulatedText,
    SimulatorCustomer,
)
from backend.receiving import Incoming, Media, receive
from backend.whatsapp_settings import simulator_on

PHOTOS = DATA / "whatsapp" / "photos"
SIMULATOR = "/api/simulator"
SIMULATOR_OFF = "The phone simulator is off while WhatsApp is set up"
NOT_BASE64 = "The content isn't base64"
PHOTO_NOT_FOUND = "Photo {name} not found"
KINDS = {"image": MessageKind.PHOTO, "audio": MessageKind.VOICE}


def the_simulator() -> None:
    """Refuse every simulator operation with a 404 while WhatsApp is set up."""
    if not simulator_on():
        raise HTTPException(404, SIMULATOR_OFF)


router = APIRouter(dependencies=[Depends(the_simulator), SignedInHandler])


def photo_path(name: str) -> Path:
    """One of the photos in data/whatsapp/photos/, by its name alone, or a 404."""
    path = PHOTOS / name
    if path.parent != PHOTOS or not path.is_file():
        raise HTTPException(404, PHOTO_NOT_FOUND.format(name=name))
    return path


@router.get(SIMULATOR + "/customers", operation_id="list_simulator_customers")
def list_simulator_customers(db: Database) -> list[SimulatorCustomer]:
    """List the customers a handler can play, with the number each writes from."""
    query = select(customers.c.record).order_by(customers.c.name)
    return [SimulatorCustomer(**record) for record in db.execute(query).scalars()]


@router.get(SIMULATOR + "/photos", operation_id="list_simulator_photos")
def list_simulator_photos() -> list[str]:
    """List the photos in data/whatsapp/photos/ a customer can send."""
    return sorted(path.name for path in PHOTOS.glob("*.jpg"))


@router.get(
    SIMULATOR + "/photos/{name}",
    operation_id="get_simulator_photo",
    response_class=Response,
)
def get_simulator_photo(name: str) -> Response:
    """Get one of the photos in data/whatsapp/photos/."""
    return Response(photo_path(name).read_bytes(), media_type="image/jpeg")


@router.get(SIMULATOR + "/chats/{number}", operation_id="get_simulator_chat")
def get_simulator_chat(number: str, db: Database) -> ChatView:
    """Get a number's simulated chat, as its phone shows it."""
    return whatsapp_views.chat_of_number(db, number)


@router.post(
    SIMULATOR + "/messages", operation_id="send_simulated_text", status_code=202
)
def send_simulated_text(request: SimulatedText, db: Database) -> ChatView:
    """Send a message as the customer on a number, as WhatsApp would bring it."""
    incoming = Incoming(MessageKind.TEXT, request.text)
    receive(db, request.number, incoming, simulated=True)
    return whatsapp_views.chat_of_number(db, request.number)


@router.post(SIMULATOR + "/media", operation_id="send_simulated_media", status_code=202)
def send_simulated_media(request: SimulatedMedia, db: Database) -> ChatView:
    """Send a photo, a PDF or a voice note as the customer, at most 4 MB."""
    try:
        content = base64.b64decode(request.content, validate=True)
    except binascii.Error as error:
        raise HTTPException(422, NOT_BASE64) from error
    refuse_if_too_big(content)
    kind = KINDS.get(request.mime_type.split("/")[0], MessageKind.DOCUMENT)
    media = Media(request.mime_type, request.filename, content=content)
    receive(db, request.number, Incoming(kind, request.caption, media=media), True)
    return whatsapp_views.chat_of_number(db, request.number)


@router.post(
    SIMULATOR + "/buttons", operation_id="press_simulated_button", status_code=202
)
def press_simulated_button(request: SimulatedButton, db: Database) -> ChatView:
    """Press one of a summary's buttons as the customer."""
    incoming = Incoming(MessageKind.BUTTON, request.button)
    receive(db, request.number, incoming, simulated=True)
    return whatsapp_views.chat_of_number(db, request.number)
