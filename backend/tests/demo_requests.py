"""Requests the tests send as visitors to the demo, each with a demo pass of their
own, and as the demo's Copilot with the pass the app gave it."""

from backend import demo_pass
from backend.tests.copilot_requests import CONVERSATIONS, TURNS
from backend.tests.sign_in import bearer

DEMO = "/api/demo/copilot"
DEMO_CONVERSATIONS = f"{DEMO}/conversations"
QUESTION = "What needs a handler today?"


def a_visitor(address="203.0.113.7"):
    """The headers of a new visitor's requests from a network address."""
    token, _ = demo_pass.issue()
    return bearer(token) | {"X-Forwarded-For": f"{address}, 198.51.100.1"}


def write(client, visitor, message=QUESTION, conversation_id=None):
    """Send a visitor's message, in a new conversation or the one given."""
    path = DEMO_CONVERSATIONS
    if conversation_id is not None:
        path = f"{path}/{conversation_id}/messages"
    return client.post(path, json={"message": message}, headers=visitor)


def answered(client, demo_calls, visitor, conversation_id=None, cost=0.001):
    """Send a visitor's message and answer it as the demo's Copilot does, and return
    the conversation's id."""
    sent = write(client, visitor, conversation_id=conversation_id)
    assert sent.status_code == 202, sent.json()
    finish(client, demo_calls[-1], cost)
    return sent.json()["conversation_id"]


def record(client, payload, path, body=None):
    """Send one of the demo Copilot's records of the turn it was asked to work."""
    return client.post(
        f"{TURNS}/{payload['turn_id']}/{path}",
        json=body,
        headers=bearer(payload["copilot_pass"]),
    )


def finish(client, payload, cost=0.001):
    body = {"answer": "Nothing does.", "model_calls": 2, "cost": cost}
    finished = record(client, payload, "finish", body)
    assert finished.status_code == 200, finished.json()


def read(client, visitor, conversation_id):
    return client.get(f"{CONVERSATIONS}/{conversation_id}", headers=visitor)


def messages_left(client, visitor):
    return client.get(DEMO, headers=visitor).json()["messages_left"]
