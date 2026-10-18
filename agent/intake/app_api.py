"""The UnderCover backend's API for the intake agent: one function for each operation
it uses, each on one chat and sent with the intake side's key alone, never the
agent's, and the app's refusal, which each raises. Every path names the chat, so
it has no way to another customer's records."""

from typing import Any, Literal, TypedDict

from agent import connection
from agent.connection import call_as_intake

# The app's refusal of a request, which each function raises.
Refused = connection.Refused
# A turn the intake agent is still working on, as the app records it.
WORKING = "working"
Purpose = Literal["conversation", "reading", "transcribing", "screening"]


def chat_path(chat_id: str, rest: str = "") -> str:
    return f"/intake/chats/{chat_id}{rest}"


def get_intake_chat(chat_id: str) -> dict[str, Any]:
    return call_as_intake("GET", chat_path(chat_id))


def get_intake_models(chat_id: str) -> dict[str, Any]:
    return call_as_intake("GET", chat_path(chat_id, "/models"))


def get_intake_turn(chat_id: str, turn_id: str) -> dict[str, Any]:
    return call_as_intake("GET", chat_path(chat_id, f"/turns/{turn_id}"))


def get_message_media(chat_id: str, message_id: int) -> dict[str, Any]:
    return call_as_intake("GET", chat_path(chat_id, f"/messages/{message_id}/media"))


class TakenIn(TypedDict):
    """What the intake agent made of a message before its model saw it."""

    transcript: str | None
    document: dict[str, Any] | None
    screening: dict[str, Any] | None


def take_in_message(chat_id: str, message_id: int, taken: TakenIn) -> dict[str, Any]:
    path = chat_path(chat_id, f"/messages/{message_id}/taken-in")
    return call_as_intake("POST", path, json=taken)


class Usage(TypedDict):
    """One model call's purpose, model, tokens and cost."""

    purpose: Purpose
    model: str
    input_tokens: int
    output_tokens: int
    cost: float


def record_usage(chat_id: str, usage: Usage) -> dict[str, Any]:
    return call_as_intake("POST", chat_path(chat_id, "/model-usage"), json=usage)


def send_reply(chat_id: str, turn_id: str, text: str) -> dict[str, Any]:
    path = chat_path(chat_id, f"/turns/{turn_id}/replies")
    return call_as_intake("POST", path, json={"text": text})


def finish_intake_turn(chat_id: str, turn_id: str) -> dict[str, Any]:
    return call_as_intake("POST", chat_path(chat_id, f"/turns/{turn_id}/finish"))


def fail_intake_turn(chat_id: str, turn_id: str, reason: str) -> dict[str, Any]:
    path = chat_path(chat_id, f"/turns/{turn_id}/failure")
    return call_as_intake("POST", path, json={"reason": reason})


def list_my_policies(chat_id: str) -> list[dict[str, Any]]:
    return call_as_intake("GET", chat_path(chat_id, "/policies"))


def list_my_claims(chat_id: str) -> list[dict[str, Any]]:
    return call_as_intake("GET", chat_path(chat_id, "/claims"))


def get_draft(chat_id: str) -> dict[str, Any]:
    return call_as_intake("GET", chat_path(chat_id, "/draft"))


def update_draft(chat_id: str, change: dict[str, Any]) -> dict[str, Any]:
    return call_as_intake("PUT", chat_path(chat_id, "/draft"), json=change)


def set_items(chat_id: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    path = chat_path(chat_id, "/draft/items")
    return call_as_intake("PUT", path, json={"items": items})


def note_documents_needed(
    chat_id: str, documents: list[dict[str, Any]]
) -> dict[str, Any]:
    path = chat_path(chat_id, "/draft/documents-needed")
    return call_as_intake("PUT", path, json={"documents": documents})


def record_customer_has_no(chat_id: str, document: dict[str, Any]) -> dict[str, Any]:
    path = chat_path(chat_id, "/draft/missing")
    return call_as_intake("POST", path, json={"document": document})


def attach_document(chat_id: str, document: dict[str, Any]) -> dict[str, Any]:
    path = chat_path(chat_id, "/draft/documents")
    return call_as_intake("POST", path, json=document)


def flag_document(chat_id: str, flag: dict[str, Any]) -> dict[str, Any]:
    return call_as_intake("POST", chat_path(chat_id, "/draft/flagged"), json=flag)


def show_summary(chat_id: str) -> dict[str, Any]:
    return call_as_intake("POST", chat_path(chat_id, "/draft/summary"))


def attach_to_referred_claim(chat_id: str, message_id: int) -> dict[str, Any]:
    path = chat_path(chat_id, "/referral-documents")
    return call_as_intake("POST", path, json={"message_id": message_id})


def submit_draft(chat_id: str) -> dict[str, Any]:
    return call_as_intake("POST", chat_path(chat_id, "/draft/submission"))
