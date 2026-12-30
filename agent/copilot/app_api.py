"""The UnderCover backend's API for the Copilot: one function for each operation it
uses, each taking the Copilot's pass first and sending it, never a handler's sign-in
or the agent's key, and the app's refusal, which each raises. It reads, records the
Copilot's own turn and proposes; nothing in it carries out an action, and the app
refuses a pass that tries. It has no way to the handlers' decisions on the labeled
sets, the rounds or anything only the agent may do."""

from datetime import date
from typing import Any, Literal, TypedDict

from agent import connection
from agent.connection import call_as
from agent.context_tools import Sources

CardKind = Literal["claims", "customers", "context", "work", "memory", "action"]
CardStatus = Literal["done", "refused", "failed"]
# The app's refusal of a request, which each function raises.
Refused = connection.Refused
# A turn the Copilot is still working on, as the app records it.
WORKING = "working"


def get_signed_in_handler(copilot_pass: str) -> dict[str, Any]:
    return call_as(copilot_pass, "GET", "/me")


def get_conversation(copilot_pass: str, conversation_id: str) -> dict[str, Any]:
    return call_as(copilot_pass, "GET", f"/copilot/conversations/{conversation_id}")


def get_copilot_model(copilot_pass: str) -> dict[str, Any]:
    return call_as(copilot_pass, "GET", "/copilot/model")


def start_turn(copilot_pass: str, turn_id: str) -> dict[str, Any]:
    return call_as(copilot_pass, "POST", f"/copilot/turns/{turn_id}/start")


class CardStart(TypedDict):
    """A card as a step starts: its tool, its kind, its main input and what was
    asked."""

    tool: str
    kind: CardKind
    input: str
    asked: str


class CardResult(TypedDict):
    """How a step ended: what came back, or why it was refused or failed, and the
    files an answer came from."""

    status: CardStatus
    answer: str | None
    reason: str | None
    sources: Sources


class ActionResult(TypedDict):
    """What came of an action the handler confirmed, as the app carried it out."""

    status: Literal["done", "refused", "unknown"]
    text: str
    run_id: str | None


def start_copilot_step(
    copilot_pass: str, turn_id: str, card: CardStart
) -> dict[str, Any]:
    path = f"/copilot/turns/{turn_id}/steps"
    return call_as(copilot_pass, "POST", path, json=card)


def finish_copilot_step(
    copilot_pass: str, turn_id: str, step_id: int, result: CardResult
) -> dict[str, Any]:
    path = f"/copilot/turns/{turn_id}/steps/{step_id}/finish"
    return call_as(copilot_pass, "POST", path, json=result)


def finish_turn(
    copilot_pass: str, turn_id: str, answer: str, model_calls: int, cost: float
) -> dict[str, Any]:
    body = {"answer": answer, "model_calls": model_calls, "cost": cost}
    return call_as(copilot_pass, "POST", f"/copilot/turns/{turn_id}/finish", json=body)


def propose_action(
    copilot_pass: str, turn_id: str, proposal: dict[str, Any]
) -> dict[str, Any]:
    path = f"/copilot/turns/{turn_id}/proposal"
    return call_as(copilot_pass, "POST", path, json=proposal)


def pause_turn(copilot_pass: str, turn_id: str) -> dict[str, Any]:
    return call_as(copilot_pass, "POST", f"/copilot/turns/{turn_id}/pause")


def fail_turn(copilot_pass: str, turn_id: str, reason: str) -> dict[str, Any]:
    body = {"reason": reason}
    return call_as(copilot_pass, "POST", f"/copilot/turns/{turn_id}/failure", json=body)


def list_claims(copilot_pass: str) -> list[dict[str, Any]]:
    return call_as(copilot_pass, "GET", "/claims")


def get_claim(copilot_pass: str, claim_id: str) -> dict[str, Any]:
    return call_as(copilot_pass, "GET", f"/claims/{claim_id}")


def list_steps(copilot_pass: str, claim_id: str) -> list[dict[str, Any]]:
    return call_as(copilot_pass, "GET", f"/claims/{claim_id}/steps")


def get_policy(copilot_pass: str, policy_id: str) -> dict[str, Any]:
    return call_as(copilot_pass, "GET", f"/policies/{policy_id}")


def find_customers(copilot_pass: str, name: str) -> list[dict[str, Any]]:
    return call_as(copilot_pass, "GET", "/customers", params={"name": name})


def get_customer(copilot_pass: str, customer_id: str) -> dict[str, Any]:
    return call_as(copilot_pass, "GET", f"/customers/{customer_id}")


def get_latest_dispatch(copilot_pass: str) -> dict[str, Any] | None:
    return call_as(copilot_pass, "GET", "/dispatches/latest")


def list_evaluations(copilot_pass: str) -> list[dict[str, Any]]:
    return call_as(copilot_pass, "GET", "/evaluations")


def get_settings(copilot_pass: str) -> dict[str, Any]:
    return call_as(copilot_pass, "GET", "/settings")


def get_run(copilot_pass: str, run_id: str) -> dict[str, Any]:
    return call_as(copilot_pass, "GET", f"/runs/{run_id}")


def count_payouts_over_limit(copilot_pass: str) -> dict[str, Any]:
    return call_as(copilot_pass, "GET", "/payouts/over-limit")


def count_whatsapp_claims(copilot_pass: str, since: date) -> dict[str, Any]:
    params = {"since": since.isoformat()}
    return call_as(copilot_pass, "GET", "/whatsapp/claims/count", params=params)


def list_chats(copilot_pass: str) -> list[dict[str, Any]]:
    return call_as(copilot_pass, "GET", "/whatsapp/chats")


def get_chat(copilot_pass: str, chat_id: str) -> dict[str, Any]:
    return call_as(copilot_pass, "GET", f"/whatsapp/chats/{chat_id}")


def get_chat_facts(copilot_pass: str, chat_id: str) -> dict[str, Any]:
    return call_as(copilot_pass, "GET", f"/whatsapp/chats/{chat_id}/facts")


def explain_referral(copilot_pass: str, claim_id: str) -> dict[str, Any]:
    return call_as(copilot_pass, "GET", f"/claims/{claim_id}/referral")


def get_chat_for_claim(copilot_pass: str, claim_id: str) -> dict[str, Any]:
    return call_as(copilot_pass, "GET", f"/claims/{claim_id}/chat")
