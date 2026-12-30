"""Requests the backend's tests send about the Copilot's conversations: a handler's,
from the sidebar, and the Copilot's own records of a turn, which it sends with its
pass."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from backend import copilot_pass
from backend.copilot_pass import Pass
from backend.database import copilot_turns, engine, handlers, stamp_precisely
from backend.tests.sign_in import DANA, bearer, signed_in

CONVERSATIONS = "/api/copilot/conversations"
TURNS = "/api/copilot/turns"
QUESTION = "What needs me today?"


def start_conversation(client, message=QUESTION, email=DANA, access_token=None):
    """Start a conversation as a handler, with a new sign-in for the email or the
    access token given."""
    headers = bearer(access_token) if access_token else signed_in(email)
    return client.post(CONVERSATIONS, json={"message": message}, headers=headers)


def conversation_of(client, conversation_id, email=DANA):
    return client.get(f"{CONVERSATIONS}/{conversation_id}", headers=signed_in(email))


def send_message(
    client, conversation_id, message="And the latest dispatch?", email=DANA
):
    return client.post(
        f"{CONVERSATIONS}/{conversation_id}/messages",
        json={"message": message},
        headers=signed_in(email),
    )


def answer(client, conversation_id, turn_id, answer="confirm", headers=None):
    """Answer a turn's confirmation card, as Dana Whitfield unless the headers say
    otherwise."""
    return client.post(
        f"{CONVERSATIONS}/{conversation_id}/confirmation",
        json={"turn_id": turn_id, "answer": answer, "text": None},
        headers=headers or signed_in(),
    )


def confirm_edited(client, conversation_id, turn_id, text, headers=None):
    """Confirm a reply's card with the text the handler left on it."""
    return client.post(
        f"{CONVERSATIONS}/{conversation_id}/confirmation",
        json={"turn_id": turn_id, "answer": "confirm", "text": text},
        headers=headers or signed_in(),
    )


def list_conversations(client, email=DANA):
    return client.get(CONVERSATIONS, headers=signed_in(email))


def started(client, message=QUESTION, email=DANA):
    """Start a conversation as a handler does, and return it."""
    return start_conversation(client, message, email).json()


def latest(conversation):
    """A conversation's latest turn."""
    return conversation["turns"][-1]


def pass_in(conversation_id, email=DANA):
    """The headers of the Copilot's requests: a pass for the handler with this email,
    in one conversation."""
    query = select(handlers.c.handler_id).where(handlers.c.email == email)
    with engine().connect() as db:
        handler_id = db.execute(query).scalar_one()
    return bearer(copilot_pass.issue(Pass(handler_id, conversation_id)))


def as_the_copilot(turn_id, email=DANA):
    """The headers of the Copilot's requests on a turn, with a pass for the
    conversation it's in."""
    query = select(copilot_turns.c.conversation_id).where(
        copilot_turns.c.turn_id == turn_id
    )
    with engine().connect() as db:
        conversation_id = db.execute(query).scalar_one()
    return pass_in(conversation_id, email)


def record(client, turn_id, path, body=None, email=DANA):
    """Send one of the Copilot's records of a turn, with its pass."""
    headers = as_the_copilot(turn_id, email)
    return client.post(f"{TURNS}/{turn_id}/{path}", json=body, headers=headers)


def start_step(client, turn_id, tool="get_claim", input="CLM-1012", email=DANA):
    body = {"tool": tool, "kind": "claims", "input": input, "asked": '{"claim_id": 1}'}
    return record(client, turn_id, "steps", body, email)


def finish_step(client, turn_id, step_id, status="done", email=DANA, **result):
    body = {"status": status, "answer": "{}", "reason": None, "sources": []} | result
    return record(client, turn_id, f"steps/{step_id}/finish", body, email)


def finish_turn(client, turn_id, email=DANA, answer="Nothing needs you today."):
    body = {"answer": answer, "model_calls": 4, "cost": 0.0021}
    return record(client, turn_id, "finish", body, email)


def propose(client, turn_id, action="sign_off_claim", email=DANA, **inputs):
    if action == "reply_to_customer":
        inputs = {"claim_id": None, "chat_id": None, **inputs}
    return record(client, turn_id, "proposal", {"action": action, **inputs}, email)


def pause_turn(client, turn_id, claim_id="CLM-1003", email=DANA):
    """Propose a sign-off and pause on it, as the Copilot does, and return the
    refusal, if any, or the turn."""
    proposed = propose(client, turn_id, email=email, claim_id=claim_id)
    return (
        proposed if proposed.is_error else record(client, turn_id, "pause", None, email)
    )


def fail_turn(client, turn_id, reason="RuntimeError: It broke", email=DANA):
    return record(client, turn_id, "failure", {"reason": reason}, email)


def waiting_for(client, action, email=DANA, **inputs):
    """A conversation whose turn waits for the handler to confirm an action, and the
    turn's id."""
    conversation = started(client, "Please do it", email)
    turn_id = latest(conversation)["turn_id"]
    proposed = propose(client, turn_id, action, email, **inputs)
    assert proposed.status_code == 200, proposed.json()
    assert record(client, turn_id, "pause", None, email).status_code == 200
    return conversation["conversation_id"], turn_id


def times_ago(turn_id, **ago: timedelta):
    """Set a turn's times straight in its table, each that long ago, such as its
    start 21 minutes back."""
    moments = {
        column: stamp_precisely(datetime.now(UTC) - before)
        for column, before in ago.items()
    }
    with engine().begin() as db:
        db.execute(
            update(copilot_turns)
            .where(copilot_turns.c.turn_id == turn_id)
            .values(moments)
        )
