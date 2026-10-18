"""Every message we send on WhatsApp: recorded on its chat first, so the dashboard and
the simulator show exactly what was sent, then sent through Meta's Cloud API, unless
the chat is simulated or WhatsApp isn't set up, when nothing leaves the app. A send
Meta refuses is logged, and the message stays recorded without Meta's id for it. An
update the customer didn't ask for goes as a text inside WhatsApp's 24-hour window,
measured from their last message, and as its approved template outside it."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import Connection, RowMapping, insert, update

from backend import whatsapp
from backend.database import chat_messages, now
from backend.models import Direction, MessageKind
from backend.whatsapp_settings import cloud_api

log = logging.getLogger(__name__)

WINDOW = timedelta(hours=24)


@dataclass(frozen=True)
class Template:
    """An approved template, sent outside WhatsApp's 24-hour window, with its body's
    parameters in order."""

    name: str
    parameters: list[str]


@dataclass(frozen=True)
class Outgoing:
    """A message to send: its kind and text, and its reply buttons or the template
    it goes as, if any."""

    kind: MessageKind
    text: str
    buttons: tuple[str, ...] = ()
    template: Template | None = None


def send(db: Connection, chat: RowMapping, message: Outgoing) -> int:
    """Record a message to a chat's customer, send it unless the chat is simulated,
    and return its id. A template is recorded with its text, as the customer reads
    it, and its name."""
    kind, text, buttons, template = (
        message.kind,
        message.text,
        list(message.buttons),
        message.template,
    )
    message_id = db.execute(
        insert(chat_messages)
        .values(
            chat_id=chat["chat_id"],
            direction=Direction.OUT,
            kind=kind,
            text=text,
            buttons=buttons,
            template=template and template.name,
            created_at=now(),
        )
        .returning(chat_messages.c.message_id)
    ).scalar_one()
    api = cloud_api()
    if chat["simulated"] or api is None:
        return message_id
    try:
        if template:
            meta_id = whatsapp.send_template(
                api, chat["phone"], template.name, template.parameters
            )
        elif buttons:
            meta_id = whatsapp.send_buttons(api, chat["phone"], text, buttons)
        else:
            meta_id = whatsapp.send_text(api, chat["phone"], text)
    except httpx.HTTPError as error:
        log.warning(
            "Message %s to %s wasn't sent: %s", message_id, chat["chat_id"], error
        )
        return message_id
    db.execute(
        update(chat_messages)
        .where(chat_messages.c.message_id == message_id)
        .values(meta_id=meta_id)
    )
    return message_id


def in_the_window(chat: RowMapping, moment: datetime) -> bool:
    """Say whether the customer wrote within WhatsApp's 24-hour window."""
    wrote = chat["customer_wrote_at"]
    return wrote is not None and datetime.fromisoformat(wrote) > moment - WINDOW


def send_update(db: Connection, chat: RowMapping, text: str, template: Template) -> int:
    """Send the customer an update: the text inside the 24-hour window, or else the
    approved template, recorded as its wording reads with its parameters."""
    if in_the_window(chat, datetime.now(UTC)):
        return send(db, chat, Outgoing(MessageKind.REPLY, text))
    worded = whatsapp.template_text(template.name, template.parameters)
    return send(db, chat, Outgoing(MessageKind.TEMPLATE, worded, template=template))
