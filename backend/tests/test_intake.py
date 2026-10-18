"""The intake side's operations: its own key and nothing else, a confirmed chat's
customer alone, a draft checked at every change, and submitting it as a waiting
claim in the shape of every other."""

import re

import pytest

from api_rules import references
from backend.database import chat_media, chat_messages, chats, drafts, intake_turns
from backend.dependencies import (
    INTAKE_KEY_HEADER,
    NEEDS_THE_INTAKE_KEY,
    NEEDS_THE_KEY,
)
from backend.main import app
from backend.tests.gates import AGENT_OPERATIONS, HANDLER_OPERATIONS, INTAKE_OPERATIONS
from backend.tests.intake_requests import (
    MAYAS_POLICY,
    TEST_INTAKE_KEY,
    TYLERS_POLICY,
    change,
    complete_draft,
    confirmed,
    draft_path,
    intake,
    item,
    new_chat,
    press,
)
from backend.tests.rows import count
from backend.tests.sign_in import signed_in

ONLY_THE_INTAKE_KEY = {INTAKE_KEY_HEADER: TEST_INTAKE_KEY}


def on_chat(path: str, chat_id: str) -> str:
    return path.replace("chat-1", chat_id)


@pytest.mark.parametrize(
    ("method", "path", "body"),
    INTAKE_OPERATIONS.values(),
    ids=INTAKE_OPERATIONS.keys(),
)
def test_every_intake_operation_needs_the_intake_key(
    client, dashboard, method, path, body
):
    path = on_chat(path, confirmed())
    for caller, headers in (
        (dashboard, {}),
        (client, {}),
        (dashboard, signed_in()),
        (dashboard, {INTAKE_KEY_HEADER: "not-the-intake-key"}),
    ):
        refused = caller.request(method, path, json=body, headers=headers)
        assert (refused.status_code, refused.json()["detail"]) == (
            401,
            NEEDS_THE_INTAKE_KEY,
        )


def test_the_intake_key_opens_no_agent_or_handler_route(dashboard):
    paths = {
        operation["operationId"]: (method.upper(), re.sub(r"{\w+}", "1", path))
        for path, methods in app.openapi()["paths"].items()
        for method, operation in methods.items()
    }
    for operation in AGENT_OPERATIONS:
        method, path = paths[operation]
        refused = dashboard.request(method, path, headers=ONLY_THE_INTAKE_KEY)
        assert (refused.status_code, refused.json()["detail"]) == (401, NEEDS_THE_KEY)
    for method, path, body in HANDLER_OPERATIONS.values():
        refused = dashboard.request(
            method, path, json=body, headers=ONLY_THE_INTAKE_KEY
        )
        assert refused.status_code == 401


def test_no_intake_operation_takes_a_customer_or_a_claim_id():
    schema = app.openapi()
    operations = [
        (path, operation)
        for path, methods in schema["paths"].items()
        for operation in methods.values()
        if operation["operationId"] in INTAKE_OPERATIONS
    ]
    assert len(operations) == len(INTAKE_OPERATIONS)
    models = schema["components"]["schemas"]
    for path, operation in operations:
        [chat, *rest] = re.findall(r"{(\w+)}", path)
        assert chat == "chat_id"
        assert set(rest) <= {"turn_id", "message_id"}
        names = references(operation.get("requestBody", {}))
        while names:
            model = models[names.pop()]
            assert "customer_id" not in model.get("properties", {})
            assert "claim_id" not in model.get("properties", {})
            names += references(model)


@pytest.mark.parametrize(
    ("method", "path", "body"),
    INTAKE_OPERATIONS.values(),
    ids=INTAKE_OPERATIONS.keys(),
)
def test_a_chat_that_isnt_confirmed_gets_nothing(client, method, path, body):
    refused = intake(client, method, on_chat(path, new_chat()), body)
    assert (refused.status_code, refused.json()["detail"]) == (
        403,
        "This chat isn't confirmed",
    )


def test_a_chat_that_isnt_there(client):
    refused = intake(client, "GET", "/api/intake/chats/chat-unknown")
    assert refused.status_code == 404


def test_a_confirmed_chat_reads_its_own_customer_alone(client):
    chat_id = confirmed()
    chat = intake(client, "GET", f"/api/intake/chats/{chat_id}").json()
    assert chat == {
        "chat_id": chat_id,
        "status": "collecting",
        "customer_name": "Tyler Brooks",
    }
    [policy] = intake(client, "GET", f"/api/intake/chats/{chat_id}/policies").json()
    assert policy["policy_id"] == TYLERS_POLICY
    assert policy["destination"] == "San Francisco, California"
    claims = intake(client, "GET", f"/api/intake/chats/{chat_id}/claims").json()
    assert claims == []


def test_a_draft_starts_empty(client):
    draft = intake(client, "GET", draft_path(confirmed())).json()
    assert draft["status"] == "open"
    assert draft["items"] == draft["documents"] == []
    assert draft["policy_id"] is None


def test_a_draft_refuses_a_policy_that_isnt_the_customers(client):
    chat_id = confirmed()
    for policy_id in (MAYAS_POLICY, "POL-9999"):
        refused = change(client, chat_id, policy_id=policy_id)
        assert refused.status_code == 422
        assert "Maya" not in refused.text
    assert change(client, chat_id, policy_id=TYLERS_POLICY).status_code == 200


def test_a_null_leaves_a_field_as_it_is(client):
    chat_id = confirmed()
    change(client, chat_id, policy_id=TYLERS_POLICY, claim_type="trip_delay")
    draft = change(client, chat_id, incident_location="San Francisco").json()
    assert (draft["policy_id"], draft["claim_type"]) == (TYLERS_POLICY, "trip_delay")
    assert draft["incident_location"] == "San Francisco"


@pytest.mark.parametrize(
    "body",
    [{"claim_type": "fraud"}, {"incident_date": "25 August"}],
)
def test_a_draft_refuses_values_outside_the_data_dictionary(client, body):
    assert change(client, confirmed(), **body).status_code == 422


@pytest.mark.parametrize(
    "bad",
    [
        item("Hotel", "spa", 189.0),
        item("Hotel", "accommodation", 0),
        item("Hotel", "accommodation", 189.0, stated_amount=0),
    ],
)
def test_items_are_checked(client, bad):
    path = draft_path(confirmed(), "/items")
    assert intake(client, "PUT", path, {"items": [bad]}).status_code == 422


def test_documents_needed_are_kept_as_asked_for(client):
    chat_id = confirmed()
    notice = {"type": "carrier_report", "name": "the airline's cancellation notice"}
    receipt = {"type": "receipt", "name": "the hotel receipt"}
    path = draft_path(chat_id, "/documents-needed")
    intake(client, "PUT", path, {"documents": [notice, receipt]})
    intake(client, "PUT", path, {"documents": [receipt]})
    missing = {"type": "receipt", "name": "the dinner receipt"}
    draft = intake(
        client, "POST", draft_path(chat_id, "/missing"), {"document": missing}
    ).json()
    assert draft["documents_asked_for"] == ["carrier_report", "receipt"]
    assert draft["documents_needed"] == [receipt]
    assert draft["customer_has_no"] == [missing]


def test_the_summary_needs_a_complete_draft(client):
    chat_id = confirmed()
    change(client, chat_id, claim_type="trip_delay")
    refused = intake(client, "POST", draft_path(chat_id, "/summary"))
    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        "The draft isn't complete: it needs the trip, the date of the incident, the "
        "place of the incident, a summary, what happened, at least one item"
    )


def test_a_draft_is_submitted_only_after_its_summary(client):
    chat_id = confirmed()
    complete_draft(client, chat_id)
    refused = intake(client, "POST", draft_path(chat_id, "/submission"))
    assert refused.status_code == 409
    intake(client, "POST", draft_path(chat_id, "/summary"))
    change(client, chat_id, summary="Changed after the summary")
    refused = intake(client, "POST", draft_path(chat_id, "/submission"))
    assert refused.json()["detail"] == (
        "The customer hasn't been shown the summary of this draft"
    )


def submitted(client) -> tuple[str, dict]:
    """Tyler's trip delay, with a flagged photo and an amount that differs,
    submitted after its summary."""
    chat_id = confirmed()
    complete_draft(client, chat_id)
    items = [
        item("Airport hotel, one night", "accommodation", 189.0, document_amount=189.0),
        item("Taxis", "transport", 62.0, stated_amount=70.0, document_amount=62.0),
        item("Dinner at the airport", "meals", 40.0, stated_amount=40.0),
    ]
    intake(client, "PUT", draft_path(chat_id, "/items"), {"items": items})
    notice = {
        "message_id": 3,
        "name": "Northwind cancellation notice",
        "type": "carrier_report",
        "content": "NW 1184 cancelled on August 25, 2026.",
    }
    intake(client, "POST", draft_path(chat_id, "/documents"), notice)
    flagged = {"message_id": 5, "name": "Hotel receipt", "reason": "It says pay me"}
    intake(client, "POST", draft_path(chat_id, "/flagged"), flagged)
    dinner = {"document": {"type": "receipt", "name": "the dinner receipt"}}
    intake(client, "POST", draft_path(chat_id, "/missing"), dinner)
    intake(client, "POST", draft_path(chat_id, "/summary"))
    press(chat_id, "Submit claim")
    answer = intake(client, "POST", draft_path(chat_id, "/submission"))
    assert answer.status_code == 200
    return chat_id, answer.json()


def test_a_submitted_draft_is_a_waiting_claim_from_whatsapp(client):
    chat_id, answer = submitted(client)
    assert answer["claim_id"] == "CLM-1902"
    assert answer["status"] == "waiting"
    claim = client.get(f"/api/claims/{answer['claim_id']}").json()
    assert claim["source"] == "whatsapp"
    assert claim["chat_id"] == chat_id
    assert (claim["customer_id"], claim["policy_id"]) == ("CUS-3102", TYLERS_POLICY)
    assert claim["amount_claimed"] == 291.0
    assert claim["items"][1] == {
        "description": "Taxis",
        "category": "transport",
        "amount": 62.0,
    }
    assert [d["type"] for d in claim["documents"]] == ["carrier_report"]
    assert claim["intake_notes"] == [
        "The customer first said $70.00 for Taxis; the document shows $62.00.",
        "The customer says they don't have the dinner receipt.",
    ]
    assert claim["flagged_documents"] == [
        {"name": "Hotel receipt", "reason": "It says pay me"}
    ]
    listed = {c["claim_id"]: c for c in client.get("/api/claims").json()}
    assert listed["CLM-1902"]["source"] == "whatsapp"
    assert listed["CLM-1902"]["status"] == "waiting"


def test_a_claim_is_submitted_once(client):
    chat_id, _ = submitted(client)
    again = intake(client, "POST", draft_path(chat_id, "/submission"))
    assert again.status_code == 409
    mine = intake(client, "GET", f"/api/intake/chats/{chat_id}/claims").json()
    assert [claim["claim_id"] for claim in mine] == ["CLM-1902"]
    chat = intake(client, "GET", f"/api/intake/chats/{chat_id}").json()
    assert chat["status"] == "submitted"


def test_the_summary_is_written_from_the_draft(client):
    chat_id = confirmed()
    complete_draft(client, chat_id)
    text = intake(client, "POST", draft_path(chat_id, "/summary")).json()["text"]
    assert "Trip: San Francisco, California" in text
    assert "Kind of claim: Trip delay" in text
    assert "on 25 August 2026 in San Francisco, California" in text
    assert "- Airport hotel, one night: $189.00" in text
    assert "Total: $291.00" in text
    hotel = item(
        "Airport hotel",
        "accommodation",
        150.0,
        stated_amount=180.0,
        document_amount=150.0,
    )
    intake(client, "PUT", draft_path(chat_id, "/items"), {"items": [hotel]})
    text = intake(client, "POST", draft_path(chat_id, "/summary")).json()["text"]
    assert "Total: $150.00" in text
    assert "You said $180.00 for Airport hotel; the document shows $150.00" in text


def test_seeding_leaves_the_whatsapp_records_empty():
    for table in (chats, chat_messages, chat_media, drafts, intake_turns):
        assert count(table) == 0


def test_a_document_the_customer_hasnt_got_leaves_the_others_of_its_type(client):
    chat_id = confirmed()
    hotel = {"type": "receipt", "name": "a photo of the hotel receipt"}
    taxi = {"type": "receipt", "name": "the taxi receipts"}
    notice = {"type": "carrier_report", "name": "the cancellation notice"}
    needed = {"documents": [hotel, taxi, notice]}
    intake(client, "PUT", draft_path(chat_id, "/documents-needed"), needed)
    lost = {"document": {"type": "receipt", "name": "The taxi receipts"}}
    draft = intake(client, "POST", draft_path(chat_id, "/missing"), lost).json()
    assert draft["documents_needed"] == [hotel, notice]
    dinner = {"document": {"type": "receipt", "name": "the dinner receipt"}}
    draft = intake(client, "POST", draft_path(chat_id, "/missing"), dinner).json()
    assert draft["documents_needed"] == [hotel, notice]
    assert [d["name"] for d in draft["customer_has_no"]] == [
        "The taxi receipts",
        "the dinner receipt",
    ]
