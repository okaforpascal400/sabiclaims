"""A visitor to the demo and its Copilot: they may start a conversation and write in
it, and nothing else; each visitor's conversations are theirs alone, though all are the
same guest; and the demo's Copilot works each turn once."""

import base64
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import update

from backend import copilot_pass, demo_copilot, google_account
from backend.copilot_pass import Pass
from backend.database import copilot_turns, engine, stamp_precisely
from backend.demo import NO_COPILOT
from backend.dependencies import ONLY_A_VISITORS, VIEW_ONLY
from backend.tests.copilot_requests import (
    CONVERSATIONS,
    answer,
    latest,
    list_conversations,
    pass_in,
    start_conversation,
)
from backend.tests.demo_requests import (
    DEMO,
    a_visitor,
    answered,
    messages_left,
    read,
    record,
    write,
)
from backend.tests.gates import VISITOR_OPERATIONS
from backend.tests.rows import business, everything_recorded
from backend.tests.sign_in import DANA, GUEST, signed_in

QUEUE = "projects/a-project/locations/europe-west3/queues/a-queue"
QUEUE_ACCOUNT = "the-queue@a-project.iam.gserviceaccount.com"
SERVICE = "https://demo-copilot.test"


def test_a_visitor_writes_and_reads_the_answer(dashboard, demo_calls):
    before = business()
    visitor = a_visitor()
    conversation_id = answered(dashboard, demo_calls, visitor)
    [payload] = demo_calls
    assert payload["operation"] == "take_turn"
    given = copilot_pass.read(payload["copilot_pass"])
    assert given == Pass("HND-04", conversation_id, given.visitor_id)
    assert given.visitor_id
    answered(dashboard, demo_calls, visitor, conversation_id)
    turns = read(dashboard, visitor, conversation_id).json()["turns"]
    assert [turn["answer"] for turn in turns] == ["Nothing does.", "Nothing does."]
    assert business() == before


def test_a_visitor_reads_no_other_visitors_conversation(dashboard, demo_calls):
    one, two = a_visitor(), a_visitor()
    theirs = answered(dashboard, demo_calls, one)
    assert read(dashboard, two, theirs).status_code == 404
    assert write(dashboard, two, conversation_id=theirs).status_code == 404
    assert dashboard.get(CONVERSATIONS, headers=two).json() == []
    [mine] = dashboard.get(CONVERSATIONS, headers=one).json()
    assert mine["conversation_id"] == theirs
    for email in (GUEST, DANA):
        assert read(dashboard, signed_in(email), theirs).status_code == 404
        assert list_conversations(dashboard, email).json() == []


def test_a_visitors_copilot_reads_its_own_conversation(dashboard, demo_calls):
    answered(dashboard, demo_calls, a_visitor())
    write(dashboard, a_visitor())
    [one, two] = demo_calls
    headers = {"Authorization": f"Bearer {two['copilot_pass']}"}
    assert read(dashboard, headers, two["conversation_id"]).status_code == 200
    assert read(dashboard, headers, one["conversation_id"]).status_code == 403


def test_a_visitor_still_cant_use_the_handlers_copilot(
    dashboard, demo_calls, copilot_calls
):
    visitor = a_visitor()
    conversation_id = answered(dashboard, demo_calls, visitor)
    turn = latest(read(dashboard, visitor, conversation_id).json())
    refused = answer(
        dashboard, conversation_id, turn["turn_id"], "confirm", headers=visitor
    )
    message = {"message": "Hello"}
    started = dashboard.post(CONVERSATIONS, json=message, headers=visitor)
    for response in (refused, started):
        assert (response.status_code, response.json()["detail"]) == (
            403,
            VIEW_ONLY.format(name="Guest Reviewer"),
        )
    assert copilot_calls == []


@pytest.mark.parametrize(
    ("method", "path", "body"),
    VISITOR_OPERATIONS.values(),
    ids=VISITOR_OPERATIONS.keys(),
)
def test_only_a_demo_pass_is_a_visitors(dashboard, demo_calls, method, path, body):
    before = everything_recorded()
    for headers in (signed_in(DANA), signed_in(GUEST), pass_in("conversation-1")):
        refused = dashboard.request(method, path, json=body, headers=headers)
        assert (refused.status_code, refused.json()["detail"]) == (403, ONLY_A_VISITORS)
    assert everything_recorded() == before


def test_the_demos_copilot_works_a_turn_once(dashboard, demo_calls):
    """As when the queue delivers a message twice."""
    visitor = a_visitor()
    sent = write(dashboard, visitor).json()
    assert latest(sent)["taken_at"] is None
    [payload] = demo_calls
    assert record(dashboard, payload, "start").json()["taken_at"]
    again = record(dashboard, payload, "start")
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "Turn 1 has been taken already",
    )


def test_without_its_setting_the_demo_has_no_copilot(
    dashboard, demo_calls, monkeypatch
):
    visitor = a_visitor()
    assert dashboard.get(DEMO, headers=visitor).json() == {
        "on": True,
        "messages_left": 10,
        "message_length": 500,
    }
    monkeypatch.delenv(demo_copilot.COPILOT)
    assert dashboard.get(DEMO, headers=visitor).json()["on"] is False
    refused = write(dashboard, visitor)
    assert (refused.status_code, refused.json()["detail"]) == (503, NO_COPILOT)
    assert demo_calls == []


@pytest.mark.parametrize(("length", "status"), [(500, 202), (501, 422)])
def test_a_message_is_at_most_500_characters(dashboard, demo_calls, length, status):
    visitor = a_visitor()
    assert write(dashboard, visitor, "x" * length).status_code == status
    conversation_id = answered(dashboard, demo_calls, visitor)
    sent = write(dashboard, visitor, "x" * length, conversation_id)
    assert sent.status_code == status


def test_a_turn_whose_copilot_died_stops_after_4_minutes(dashboard, demo_calls):
    visitor = a_visitor()
    conversation_id = write(dashboard, visitor).json()["conversation_id"]
    [payload] = demo_calls
    record(dashboard, payload, "start")
    for minutes, status in ((3, "working"), (5, "stopped")):
        taken = stamp_precisely(datetime.now(UTC) - timedelta(minutes=minutes))
        with engine().begin() as db:
            db.execute(update(copilot_turns).values(taken_at=taken))
        shown = read(dashboard, visitor, conversation_id).json()
        assert latest(shown)["status"] == status
    late = record(dashboard, payload, "failure", {"reason": "It broke"})
    assert late.status_code == 409
    assert write(dashboard, visitor, conversation_id=conversation_id).status_code == 202


def test_the_handlers_copilot_is_asked_as_before(dashboard, demo_calls, copilot_calls):
    assert start_conversation(dashboard).status_code == 202
    assert (len(copilot_calls), demo_calls) == (1, [])


def test_a_message_the_copilot_never_got_isnt_counted(
    dashboard, demo_calls, monkeypatch
):
    def off(request):
        raise httpx.ConnectError("Nothing is there", request=request)

    client = httpx.Client(transport=httpx.MockTransport(off))
    monkeypatch.setattr(demo_copilot, "copilot", client)
    visitor = a_visitor()
    refused = write(dashboard, visitor)
    assert (refused.status_code, refused.json()["detail"]) == (
        503,
        demo_copilot.NOT_REACHED,
    )
    assert messages_left(dashboard, visitor) == 10
    [conversation] = dashboard.get(CONVERSATIONS, headers=visitor).json()
    turn = latest(read(dashboard, visitor, conversation["conversation_id"]).json())
    assert turn["status"] == "failed"


@pytest.fixture
def tasks(demo_calls, monkeypatch):
    """Stand in for Google: the metadata server's token, and the queue, which keeps
    each task put on it, and answers with the status a test gives, or not at all
    when that is None."""
    monkeypatch.setenv(demo_copilot.COPILOT, SERVICE)
    monkeypatch.setenv(demo_copilot.QUEUE, QUEUE)
    monkeypatch.setenv(demo_copilot.QUEUE_ACCOUNT, QUEUE_ACCOUNT)
    stand_in = {"status": 200, "tasks": []}

    def respond(request):
        if request.url.host == "metadata.google.internal":
            return httpx.Response(200, json={"access_token": "a-token"})
        assert request.headers["Authorization"] == "Bearer a-token"
        assert str(request.url) == f"https://cloudtasks.googleapis.com/v2/{QUEUE}/tasks"
        stand_in["tasks"].append(json.loads(request.content)["task"])
        if stand_in["status"] is None:
            raise httpx.ReadTimeout("No answer", request=request)
        return httpx.Response(stand_in["status"], json={})

    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(google_account, "google", client)
    return stand_in


def test_on_cloud_run_the_queue_calls_the_private_service(dashboard, demo_calls, tasks):
    sent = write(dashboard, a_visitor())
    assert sent.status_code == 202
    [task] = tasks["tasks"]
    request = task["httpRequest"]
    assert (request["url"], task["dispatchDeadline"]) == (
        f"{SERVICE}/invocations",
        "180s",
    )
    assert request["oidcToken"] == {
        "serviceAccountEmail": QUEUE_ACCOUNT,
        "audience": SERVICE,
    }
    payload = json.loads(base64.b64decode(request["body"]))
    assert payload["turn_id"] == latest(sent.json())["turn_id"]
    assert demo_calls == []


def test_a_message_that_may_be_on_the_queue_still_counts(dashboard, tasks):
    tasks["status"] = None
    visitor = a_visitor()
    sent = write(dashboard, visitor)
    assert (sent.status_code, sent.json()["detail"]) == (503, demo_copilot.MAY_ANSWER)
    assert messages_left(dashboard, visitor) == 9
    [conversation] = dashboard.get(CONVERSATIONS, headers=visitor).json()
    shown = read(dashboard, visitor, conversation["conversation_id"]).json()
    assert latest(shown)["status"] == "working"


def test_a_queue_that_refuses_loses_no_message_and_logs_no_pass(
    dashboard, tasks, caplog
):
    tasks["status"] = 403
    visitor = a_visitor()
    assert write(dashboard, visitor).status_code == 503
    assert messages_left(dashboard, visitor) == 10
    assert "wasn't asked" in caplog.text
    assert "eyJ" not in caplog.text
