"""The demo's Copilot, driven through the app as a visitor: it answers within the
request that asks for it, with lookups alone and the conversation as the app has it,
works a turn once, stops within its calls and its time, and starts with nothing but its
own key."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.runtime import Runtime
from pydantic import SecretStr

from agent import direct
from agent.copilot import app_api, demo, demo_graph
from agent.copilot.tools import (
    CLAIM_TOOLS,
    CONTEXT_TOOLS,
    COPILOT_TOOLS,
    DEMO_TOOLS,
    WITHHELD,
)
from agent.tests.stubs import USAGE, call, stub
from backend.tests.claim_requests import held
from backend.tests.copilot_requests import latest
from backend.tests.demo_requests import a_visitor, read, write
from backend.tests.rows import business
from backend.tests.whatsapp_claims import (
    CLAIM,
    LETTER,
    readable_photo,
    whatsapp_claim,
)

ROOT = Path(__file__).resolve().parents[2]
CHANGES = {
    *("sign_off_claim", "send_back_claim", "start_dispatch", "start_evaluation"),
    *("check_success_criteria", "change_settings", "reply_to_customer"),
    *("remember", "list_notes", "forget", "wait_for_run"),
}


@pytest.fixture
def visit(dashboard, demo_calls, monkeypatch):
    """Send a visitor's message, have the demo's app work it on the model given, and
    return the turn as the visitor reads it and the app's answer to the request."""
    visitor = a_visitor()

    def ask(model, message="What needs a handler?", conversation_id=None):
        monkeypatch.setattr(demo, "demo_model", lambda copilot_pass: model)
        sent = write(dashboard, visitor, message, conversation_id)
        assert sent.status_code == 202, sent.json()
        with TestClient(demo.app) as app:
            answered = app.post("/invocations", json=demo_calls[-1])
        shown = read(dashboard, visitor, sent.json()["conversation_id"]).json()
        return latest(shown), answered

    return ask


def test_a_visitor_gets_an_answer_from_the_queue(client, visit):
    held(client, "CLM-1003", 3750.0)
    before = business()
    model = stub(call("what_needs_a_handler"), "CLM-1003 waits for a sign-off.")
    turn, answered = visit(model)
    assert answered.json() == {"worked": True}
    assert (turn["status"], turn["answer"], turn["model_calls"]) == (
        "done",
        "CLM-1003 waits for a sign-off.",
        2,
    )
    [card] = turn["steps"]
    assert (card["tool"], card["status"]) == ("what_needs_a_handler", "done")
    assert "CLM-1003" in card["answer"]
    assert turn["cost"] == pytest.approx(2 * USAGE["cost"])
    assert business() == before


def test_it_has_lookups_alone(visit):
    model = stub("Hello.")
    visit(model)
    for tools in model.bound_tools:
        assert {tool.name for tool in tools} & CHANGES == set()
    named = {tool.name for tool in DEMO_TOOLS}
    assert named == {tool.name for tool in COPILOT_TOOLS} - CHANGES
    assert {tool.name for tool in [*CLAIM_TOOLS, *CONTEXT_TOOLS]} <= named


@pytest.mark.parametrize("name", ["sign_off_claim", "remember"])
def test_a_tool_it_doesnt_have_does_nothing(visit, name):
    before = business()
    turn, _ = visit(stub(call(name, claim_id="CLM-1003"), "I can't do that here."))
    assert (turn["status"], turn["steps"], turn["confirmation"]) == ("done", [], None)
    assert business() == before


def test_it_reads_the_conversation_from_the_app(visit, demo_calls):
    visit(stub("Two claims."), "How many claims?")
    conversation_id = demo_calls[-1]["conversation_id"]
    visit(stub(""), "And now?", conversation_id)  # no answer, so it fails
    model = stub("Still two.")
    visit(model, "And today?", conversation_id)
    system, *said = model.prompts[0]
    assert isinstance(system, SystemMessage)
    assert "Guest Reviewer" in system.text
    assert [(type(message), message.text) for message in said] == [
        (HumanMessage, "How many claims?"),
        (AIMessage, "Two claims."),
        (HumanMessage, "And today?"),
    ]


def test_the_eighth_model_call_is_the_last_and_has_no_tools(visit):
    looks = [call("get_settings") for _ in range(7)]
    model = stub(*looks, "This is what I found.")
    turn, _ = visit(model)
    assert (turn["answer"], turn["model_calls"]) == ("This is what I found.", 8)
    assert model.bound_with[-1] == {"tool_choice": "none"}


@pytest.mark.parametrize(
    ("worked", "said"), [(0, "Looking it up."), (60, "This is what I have.")]
)
def test_after_50_seconds_the_next_model_call_is_the_last(worked, said):
    context = demo_graph.DemoContext(
        "a-pass",
        handler={"name": "Guest Reviewer"},
        conversation_id="conversation-1",
        turn_id="turn-1",
        route=direct.from_environment(),
        started=time.monotonic() - worked,
    )
    asked = demo_graph.call_model(
        {"messages": [HumanMessage("Hello")], "model_calls": 0, "cost": 0.0},
        Runtime(context=context),
        looking_up=stub("Looking it up."),
        last=stub("This is what I have."),
    )
    assert asked["messages"][0].text == said


def test_a_step_that_fails_shows_a_visitor_nothing_of_the_error(
    visit, monkeypatch, caplog
):
    def broken(copilot_pass):
        raise RuntimeError("an inner detail")

    monkeypatch.setattr(app_api, "get_settings", broken)
    turn, _ = visit(stub(call("get_settings"), "Never said."))
    [card] = turn["steps"]
    assert (card["status"], card["reason"]) == ("failed", demo.FAILED)
    assert (turn["status"], turn["failure"]) == ("failed", demo.FAILED)
    assert "an inner detail" in caplog.text


def test_a_turn_out_of_time_fails_in_words_for_a_visitor(visit, monkeypatch, caplog):
    monkeypatch.setattr(demo_graph, "GIVE_UP", 0)
    model = stub("Too late.")
    turn, answered = visit(model)
    assert (turn["status"], turn["failure"]) == ("failed", demo.FAILED)
    assert "TookTooLong" in caplog.text
    assert model.prompts == []
    assert answered.status_code == 200


def test_a_turn_delivered_twice_is_worked_once(
    visit, dashboard, demo_calls, monkeypatch
):
    visit(stub("Here it is."))
    model = stub("Again.")
    monkeypatch.setattr(demo, "demo_model", lambda copilot_pass: model)
    with TestClient(demo.app) as app:
        after = app.post("/invocations", json=demo_calls[-1])
        write(dashboard, a_visitor())
        payload = demo_calls[-1]
        app_api.start_turn(payload["copilot_pass"], payload["turn_id"])
        during = app.post("/invocations", json=payload)
    for refused in (after, during):
        assert refused.status_code == 200
        assert "refused" in refused.json()
    assert model.prompts == []


def test_words_the_check_flagged_never_reach_the_model(visit, client):
    chat_id = whatsapp_claim(client)
    readable_photo(chat_id, flagged=True)
    model = stub(call("get_chat_for_claim", claim_id=CLAIM), "One was withheld.")
    turn, _ = visit(model)
    read_by_it = model.prompts[1][-1].text
    assert WITHHELD in read_by_it
    assert LETTER not in read_by_it
    assert LETTER not in turn["steps"][0]["answer"]


def test_its_model_is_on_the_demos_own_key(monkeypatch):
    named = {"model": "openai/gpt-6-luna", "reasoning_effort": "low"}
    monkeypatch.setattr(app_api, "get_copilot_model", lambda copilot_pass: named)
    monkeypatch.setenv("OPENROUTER_API_KEY", "the-agents")
    monkeypatch.delenv(demo.KEY, raising=False)
    with pytest.raises(KeyError):
        demo.demo_model("a-pass")
    monkeypatch.setenv(demo.KEY, "the-demos")
    model = demo.demo_model("a-pass")
    key = model.openai_api_key
    assert isinstance(key, SecretStr)
    assert key.get_secret_value() == "the-demos"
    assert (model.request_timeout, model.max_retries) == (20, 1)


START_IT = """
from fastapi.testclient import TestClient
from agent.copilot import demo
with TestClient(demo.app) as app:
    assert app.get("/ping").status_code == 200
    assert app.post("/invocations", json={"operation": "health"}).json() == {
        "healthy": True
    }
    assert app.post("/invocations", json={"operation": "pay"}).status_code == 400
"""


def test_it_starts_with_only_its_key_and_the_apps_address():
    settings = {"PATH": os.environ["PATH"], demo.KEY: "a-key"}
    settings["UNDERCOVER_API"] = "http://127.0.0.1:1"
    if sys.platform == "win32":  # Windows can't start its sockets without it
        settings["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    started = subprocess.run(  # noqa: S603 - the tests' own Python and code
        [sys.executable, "-c", START_IT],
        cwd=ROOT,
        env=settings,
        capture_output=True,
        text=True,
        check=False,
    )
    assert started.returncode == 0, started.stderr


def context_that_starts_after(monkeypatch, tries):
    """Have the context layer refuse this many tries, as while it starts, with no
    time between them."""
    from_environment = demo.tool_route.from_environment
    asked = []

    def starting():
        asked.append(1)
        if len(asked) <= tries:
            raise ConnectionError("The context layer isn't answering")
        return from_environment()

    monkeypatch.setattr(demo.tool_route, "from_environment", starting)
    monkeypatch.setattr(demo, "ASK_AGAIN", 0)


def test_the_first_turn_waits_for_the_context_layer_to_start(visit, monkeypatch):
    context_that_starts_after(monkeypatch, tries=2)
    turn, _ = visit(stub("Hello."))
    assert (turn["status"], turn["answer"]) == ("done", "Hello.")


def test_a_turn_fails_when_the_context_layer_never_starts(visit, monkeypatch):
    context_that_starts_after(monkeypatch, tries=1000)
    monkeypatch.setattr(demo, "CONTEXT_WAIT", 0)
    turn, _ = visit(stub("Hello."))
    assert (turn["status"], turn["failure"]) == ("failed", demo.FAILED)
