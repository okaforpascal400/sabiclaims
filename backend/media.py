"""The photos, PDFs and voice notes customers send on WhatsApp, kept in our own
table: at most MEDIA_LIMIT each, so one fits in a response from Lambda once base64
makes it a third bigger, and downloaded from Meta once, when first read."""

import httpx
from fastapi import HTTPException
from sqlalchemy import Connection, RowMapping, select, update

from backend import whatsapp
from backend.database import chat_media, chat_messages
from backend.whatsapp_settings import cloud_api

MEDIA_LIMIT = 4 * 1024 * 1024
TOO_BIG = "A photo, PDF or voice note can be at most 4 MB"
NO_MEDIA = "Message {message_id} has no photo, PDF or voice note in this chat"
NOT_DOWNLOADED = "The media can't be downloaded: WhatsApp isn't set up"
DOWNLOAD_FAILED = "The media couldn't be downloaded from WhatsApp: {error}"


def refuse_if_too_big(content: bytes) -> None:
    if len(content) > MEDIA_LIMIT:
        raise HTTPException(413, TOO_BIG)


def media_row(db: Connection, chat_id: str, message_id: int) -> RowMapping:
    """A chat's message's media, or a 404."""
    query = (
        select(chat_media)
        .join(chat_messages)
        .where(
            chat_media.c.message_id == message_id, chat_messages.c.chat_id == chat_id
        )
    )
    row = db.execute(query).mappings().first()
    if row is None:
        raise HTTPException(404, NO_MEDIA.format(message_id=message_id))
    return row


def media_of(db: Connection, chat_id: str, message_id: int) -> RowMapping:
    """A chat's message's media with its bytes, downloaded from Meta the first time
    and kept, or a 413 for media over the limit."""
    row = media_row(db, chat_id, message_id)
    if row["content"] is not None:
        return row
    api = cloud_api()
    if api is None or row["meta_media_id"] is None:
        raise HTTPException(409, NOT_DOWNLOADED)
    try:
        content = whatsapp.download_media(api, row["meta_media_id"])
    except httpx.HTTPError as error:
        raise HTTPException(502, DOWNLOAD_FAILED.format(error=error)) from error
    refuse_if_too_big(content)
    db.execute(
        update(chat_media)
        .where(chat_media.c.message_id == message_id)
        .values(content=content, size=len(content))
    )
    return media_row(db, chat_id, message_id)
