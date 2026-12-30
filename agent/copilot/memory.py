"""The Copilot's memory of each handler: the short notes it keeps on how they like to
work, in LangGraph's Postgres store on the Copilot's connection pool, each handler's
under a namespace of their own. Every function takes the one handler's id, which
comes from the Copilot's pass, and reaches no other's notes."""

from hashlib import sha256
from typing import TypedDict

import psycopg
from langgraph.store.base import BaseStore
from langgraph.store.postgres import PostgresStore

from agent.checkpoints import Pool

HANDLERS = "handlers"
MOST_NOTES = 50
LONGEST_NOTE = 300
# Two conversations saving at once could pass MOST_NOTES, and no note may be hidden.
MOST_READ = 2 * MOST_NOTES
# What the store raises when it can't be reached or can't answer.
UNREACHABLE = psycopg.Error


class Note(TypedDict):
    """One thing the Copilot remembers of a handler."""

    note_id: str
    text: str


class TooManyNotes(Exception):
    """The handler has as many notes as the Copilot keeps."""


def store_on(pool: Pool) -> BaseStore:
    """A store of the turn's own on the process's pool."""
    return PostgresStore(pool)


def set_up(pool: Pool) -> None:
    """Make the store's table in our own schema, once."""
    PostgresStore(pool).setup()


def id_of(text: str) -> str:
    """A note's id, made from its text, so the same note saved twice is one."""
    return sha256(text.encode()).hexdigest()[:8]


def notes_of(store: BaseStore, handler_id: str) -> list[Note]:
    """One handler's notes, the oldest first."""
    found = store.search((HANDLERS, handler_id), limit=MOST_READ)
    return [
        {"note_id": item.key, "text": item.value["text"]}
        for item in sorted(found, key=lambda item: item.created_at)
    ]


def remember(store: BaseStore, handler_id: str, text: str) -> Note:
    """Save a note on a handler, on one line, or raise TooManyNotes when they have
    MOST_NOTES others."""
    text = " ".join(text.split())
    note: Note = {"note_id": id_of(text), "text": text}
    others = [n for n in notes_of(store, handler_id) if n != note]
    if len(others) >= MOST_NOTES:
        raise TooManyNotes
    store.put((HANDLERS, handler_id), note["note_id"], {"text": text})
    return note


def forget(store: BaseStore, handler_id: str, note_id: str) -> Note | None:
    """Delete one of a handler's notes and return it, or None when they have none
    with that id."""
    for note in notes_of(store, handler_id):
        if note["note_id"] == note_id:
            store.delete((HANDLERS, handler_id), note_id)
            return note
    return None


def clear(store: BaseStore, handler_id: str) -> int:
    """Delete every note of one handler's, and count them."""
    notes = notes_of(store, handler_id)
    for note in notes:
        store.delete((HANDLERS, handler_id), note["note_id"])
    return len(notes)
