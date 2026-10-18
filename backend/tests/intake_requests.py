"""Requests the intake side sends on a chat, with its key, and chats made and
confirmed straight in the app's records."""

from datetime import UTC, datetime

from backend.chats import answer_birth_date, chat_for
from backend.database import engine
from backend.dependencies import API_KEY_HEADER, INTAKE_KEY_HEADER
from backend.models import MessageKind
from backend.receiving import Incoming, keep

# Tyler Brooks, born 2 August 1995, whose one policy is POL-2102.
TYLER = "+1 615 555 0169"
TYLERS_BIRTH_DATE = "1995-08-02"
TYLERS_POLICY = "POL-2102"
# Maya Patel's policy, which isn't Tyler's.
MAYAS_POLICY = "POL-2001"
# The intake side's key in the tests, which the backend and the intake side share.
TEST_INTAKE_KEY = "test-intake-key-0123456789abcdefghijklmn"


def intake_headers() -> dict[str, str]:
    """The headers of the intake side's requests: its own key, and never the
    agent's, even when the test's client sends the agent's by default."""
    return {INTAKE_KEY_HEADER: TEST_INTAKE_KEY, API_KEY_HEADER: ""}


def new_chat(number: str = TYLER, simulated: bool = True) -> str:
    """A chat for a number, made as its first message would make it."""
    with engine().begin() as db:
        return chat_for(db, number, simulated)["chat_id"]


def confirmed(number: str = TYLER, birth_date: str = TYLERS_BIRTH_DATE) -> str:
    """A chat for a number, confirmed with a date of birth."""
    chat_id = new_chat(number)
    with engine().begin() as db:
        chat = chat_for(db, number, True)
        answer_birth_date(db, chat, birth_date, datetime.now(UTC))
    return chat_id


def press(chat_id: str, button: str) -> int:
    """Record the customer's press of one of the summary's buttons, straight in the
    app's records, with no turn, and return its message's id."""
    with engine().begin() as db:
        return keep(db, chat_id, Incoming(MessageKind.BUTTON, button), button)


def turn_path(chat_id: str, turn_id: str, rest: str = "") -> str:
    return f"/api/intake/chats/{chat_id}/turns/{turn_id}{rest}"


def intake(caller, method: str, path: str, body=None):
    """Send one of the intake side's requests."""
    return caller.request(method, path, json=body, headers=intake_headers())


def draft_path(chat_id: str, rest: str = "") -> str:
    return f"/api/intake/chats/{chat_id}/draft{rest}"


def change(caller, chat_id: str, **fields):
    """Change the draft's fields, leaving the rest as they are."""
    body = (
        dict.fromkeys(
            (
                "policy_id",
                "claim_type",
                "incident_date",
                "incident_location",
                "summary",
                "story",
            )
        )
        | fields
    )
    return intake(caller, "PUT", draft_path(chat_id), body)


def item(description: str, category: str, amount: float, **amounts) -> dict:
    return {
        "description": description,
        "category": category,
        "amount": amount,
        "stated_amount": None,
        "document_amount": None,
    } | amounts


def complete_draft(caller, chat_id: str) -> None:
    """Fill in a trip delay's draft for Tyler, ready for its summary."""
    change(
        caller,
        chat_id,
        policy_id=TYLERS_POLICY,
        claim_type="trip_delay",
        incident_date="2026-08-25",
        incident_location="San Francisco, California",
        summary="Flight home cancelled, a night near SFO",
        story="Northwind cancelled NW 1184 on Aug 25 and put me on the 7:10.",
    )
    items = [
        item("Airport hotel, one night", "accommodation", 189.0, document_amount=189.0),
        item("Taxis there and back", "transport", 62.0, document_amount=62.0),
        item("Dinner at the airport", "meals", 40.0, stated_amount=40.0),
    ]
    intake(caller, "PUT", draft_path(chat_id, "/items"), {"items": items})
