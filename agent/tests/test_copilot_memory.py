"""The Copilot's memory of each handler: notes it saves, lists and forgets with a
card for each, read into its instructions in every conversation of that handler's
and never in another's."""

import logging
from contextlib import nullcontext

import psycopg
import pytest
from langgraph.store.base import BaseStore
from langgraph.store.memory import InMemoryStore

from agent.copilot import clear_notes, memory
from agent.tests.copilot_driver import Copilot
from agent.tests.stubs import call, stub
from backend.tests.sign_in import MARCUS

PREFERENCE = "Keep my answers to three bullet points"


class Unreachable(InMemoryStore):
    """A store whose database can't be reached."""

    def batch(self, ops):
        raise psycopg.OperationalError("connection refused")


def told_to_the_model(copilot: Copilot, prompt: int = 0) -> str:
    """The instructions a model call was given."""
    return copilot.model.prompts[prompt][0].text


def saving_it():
    """The model's call to save the preference in the handler's own words."""
    return call("remember", their_words=PREFERENCE)


def cards_of(turn):
    return [(c["tool"], c["kind"], c["input"], c["status"]) for c in turn["steps"]]


def texts(store: BaseStore, handler_id: str) -> list[str]:
    return [note["text"] for note in memory.notes_of(store, handler_id)]


def dana_told_it(copilot: Copilot) -> str:
    """Dana tells the Copilot a preference, which it saves; the note's id."""
    copilot.model = stub(saving_it(), "I'll remember that.")
    copilot.ask(PREFERENCE)
    [note] = memory.notes_of(copilot.store, "HND-01")
    return note["note_id"]


def test_a_note_saved_in_one_conversation_is_read_in_another(copilot: Copilot):
    copilot.model = stub(saving_it(), "I'll remember that.")
    first = copilot.ask(PREFERENCE)
    [turn] = first["turns"]
    assert cards_of(turn) == [("remember", "memory", PREFERENCE, "done")]
    assert "saved_just_now" in turn["steps"][0]["answer"]
    assert "Nothing yet." in told_to_the_model(copilot)
    assert PREFERENCE in told_to_the_model(copilot, 1)
    copilot.model = stub("- One\n- Two\n- Three")
    second = copilot.ask("What needs me today?")
    assert second["conversation_id"] != first["conversation_id"]
    assert PREFERENCE in told_to_the_model(copilot)
    assert second["turns"][0]["steps"] == []


def test_one_handlers_notes_never_reach_another(copilot: Copilot):
    note_id = dana_told_it(copilot)
    copilot.model = stub(
        call("list_notes"), call("forget", note_id=note_id), "I know nothing yet."
    )
    [turn] = copilot.ask("What do you remember about me?", email=MARCUS)["turns"]
    listed, forgotten = turn["steps"]
    assert listed["answer"] == "[]"
    assert (forgotten["status"], forgotten["reason"]) == (
        "refused",
        f"there's no note {note_id}",
    )
    for prompt in copilot.model.prompts:
        assert PREFERENCE not in repr(prompt)
    assert texts(copilot.store, "HND-01") == [PREFERENCE]
    assert texts(copilot.store, "HND-02") == []


def test_no_tool_lets_the_model_name_a_handler(copilot: Copilot):
    copilot.ask("Hello")
    [bound] = copilot.model.bound_tools
    notes = [t for t in bound if getattr(t, "name", "") in memory_tools()]
    assert {t.name: set(t.tool_call_schema.model_fields) for t in notes} == {
        "remember": {"their_words"},
        "list_notes": set(),
        "forget": {"note_id"},
    }


def memory_tools() -> set[str]:
    return {"remember", "list_notes", "forget"}


def test_forgetting_a_note(copilot: Copilot):
    note_id = dana_told_it(copilot)
    copilot.model = stub(
        call("list_notes"), call("forget", note_id=note_id), "Forgotten."
    )
    [turn] = copilot.ask("Forget that")["turns"]
    listed, forgotten = turn["steps"]
    assert PREFERENCE in listed["answer"]
    assert (forgotten["kind"], forgotten["status"]) == ("memory", "done")
    assert PREFERENCE in forgotten["answer"]
    assert texts(copilot.store, "HND-01") == []
    assert PREFERENCE not in told_to_the_model(copilot, 2)


def test_the_most_notes_a_handler_has(copilot: Copilot):
    for number in range(memory.MOST_NOTES):
        memory.remember(copilot.store, "HND-01", f"Note {number}")
    copilot.model = stub(call("remember", their_words="one more"), "I can't.")
    [turn] = copilot.ask("Remember one more")["turns"]
    [card] = turn["steps"]
    assert (card["status"], card["reason"]) == (
        "refused",
        "there are 50 notes already, so forget one first",
    )
    assert "Remember one more" not in texts(copilot.store, "HND-01")
    memory.remember(copilot.store, "HND-01", "Note 7")
    assert len(texts(copilot.store, "HND-01")) == memory.MOST_NOTES
    memory.remember(copilot.store, "HND-02", "Another handler's first")
    assert texts(copilot.store, "HND-02") == ["Another handler's first"]


def test_a_note_too_long_isnt_saved(copilot: Copilot):
    copilot.model = stub(call("remember", their_words="a" * 301), "That's too long.")
    [turn] = copilot.ask("a" * 301)["turns"]
    [card] = turn["steps"]
    assert (card["status"], turn["status"]) == ("refused", "done")
    assert "over 300 characters" in card["reason"]
    assert texts(copilot.store, "HND-01") == []
    copilot.model = stub(call("remember", their_words="a" * 300), "Saved.")
    copilot.ask("a" * 300)
    assert texts(copilot.store, "HND-01") == ["a" * 300]


def test_the_same_note_twice_is_one_note_on_one_line():
    store = InMemoryStore()
    first = memory.remember(store, "HND-01", "Amounts\n\n## first")
    assert memory.remember(store, "HND-01", "Amounts ## first") == first
    assert memory.notes_of(store, "HND-01") == [first]
    assert first["text"] == "Amounts ## first"


def test_a_memory_that_cant_be_reached(copilot: Copilot, caplog):
    copilot.store = Unreachable()
    copilot.model = stub(saving_it(), "I couldn't save that.")
    [turn] = copilot.ask(PREFERENCE)["turns"]
    [card] = turn["steps"]
    assert (card["status"], card["reason"]) == (
        "refused",
        "the memory can't be reached",
    )
    assert (turn["status"], turn["answer"]) == ("done", "I couldn't save that.")
    assert "Nothing yet." in told_to_the_model(copilot)
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings[0].startswith("The Copilot's memory wasn't read: OperationalError")


def test_notes_arent_saved_in_the_conversations_state(copilot: Copilot):
    dana_told_it(copilot)
    copilot.model = stub("Hello.")
    conversation_id = copilot.ask("Hello")["conversation_id"]
    assert PREFERENCE not in repr(copilot.graph_state(conversation_id).values)


@pytest.fixture
def one_pool(monkeypatch):
    """The command's pool, opened on nothing, with its store in memory."""
    store, pool, set_up = InMemoryStore(), object(), []
    monkeypatch.setattr(clear_notes, "checkpoint_pool", lambda: nullcontext(pool))
    monkeypatch.setattr(memory, "set_up", set_up.append)
    monkeypatch.setattr(memory, "store_on", {pool: store}.get)
    yield store
    assert set_up == [pool]


def test_clearing_one_handlers_notes(one_pool, capsys):
    memory.remember(one_pool, "HND-01", "Short answers")
    memory.remember(one_pool, "HND-01", "Amounts first")
    memory.remember(one_pool, "HND-010", "Someone else's")
    clear_notes.main(["HND-01"])
    assert capsys.readouterr().out == "HND-01  2 notes cleared\n"
    assert texts(one_pool, "HND-01") == []
    assert texts(one_pool, "HND-010") == ["Someone else's"]


def test_clearing_a_handler_with_no_notes_says_so(one_pool, capsys):
    clear_notes.main(["hnd-05"])
    assert capsys.readouterr().out == (
        "hnd-05  has no notes: is that the handler's id?\n"
    )
