"""The intake evaluation's records and operations: a handler starts one and the
agent is asked to play it; the intake side's key reads each scenario's messages
and never what a careful handler would have made of them; each scenario plays in
a simulated chat of its own, which sends nothing and whose turns the evaluation
works itself; its claim never enters the queue; and the app scores each
scenario and keeps the result."""

import json

import pytest
from sqlalchemy import select

from backend.database import claims, engine
from backend.dependencies import INTAKE_KEY_HEADER, NEEDS_THE_INTAKE_KEY
from backend.tests.gates import INTAKE_EVALUATION_OPERATIONS
from backend.tests.intake_requests import (
    TYLERS_BIRTH_DATE,
    complete_draft,
    draft_path,
    intake,
)
from backend.tests.sign_in import signed_in

FIRST = "hi, my flight home got cancelled"


def started(dashboard) -> str:
    """Start an intake evaluation as a handler and return its id."""
    answer = dashboard.post("/api/intake-evaluations", headers=signed_in())
    assert answer.status_code == 202
    return answer.json()["evaluation_id"]


def scenario_path(evaluation_id: str, scenario_id: str, rest: str) -> str:
    return f"/api/intake/evaluations/{evaluation_id}/scenarios/{scenario_id}{rest}"


def say(client, evaluation_id: str, scenario_id: str, **message) -> dict:
    """Send a scripted customer's message in their scenario's chat."""
    body = {"text": None, "photo": None, "button": None} | message
    path = scenario_path(evaluation_id, scenario_id, "/messages")
    answer = intake(client, "POST", path, body)
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_a_handler_starts_one_and_the_agent_is_asked_to_play_it(dashboard, agent_calls):
    evaluation_id = started(dashboard)
    assert agent_calls[-1] == {
        "operation": "work_intake_evaluation",
        "evaluation_id": evaluation_id,
    }
    [listed] = dashboard.get("/api/intake-evaluations", headers=signed_in()).json()
    assert (listed["evaluation_id"], listed["status"]) == (evaluation_id, "running")
    assert listed["results"] == []


def test_the_intake_key_reads_the_messages_and_never_the_expected_claims(
    client, dashboard
):
    evaluation_id = started(dashboard)
    path = f"/api/intake/evaluations/{evaluation_id}"
    work = intake(client, "GET", path).json()
    assert [s["scenario_id"] for s in work["scenarios"]] == [
        "WA-01",
        "WA-02",
        "WA-03",
        "WA-04",
        "WA-05",
        "WA-06",
    ]
    tyler = work["scenarios"][0]
    assert tyler["number"] == "+1 (615) 555-0169"
    assert tyler["messages"][3] == {
        "text": None,
        "photo": "photos/tyler_cancellation_notice.jpg",
        "button": None,
    }
    served = json.dumps(work)
    for hidden in ("expected", "POL-2102", "document_types", "must_not_mention"):
        assert hidden not in served


@pytest.mark.parametrize(
    ("method", "path", "body"),
    INTAKE_EVALUATION_OPERATIONS.values(),
    ids=INTAKE_EVALUATION_OPERATIONS.keys(),
)
def test_every_operation_of_the_stub_customer_needs_the_intake_key(
    client, dashboard, method, path, body
):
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


def test_a_scenario_plays_in_its_own_chat_which_sends_nothing(
    client, dashboard, agent_calls, meta
):
    evaluation_id = started(dashboard)
    asked = len(agent_calls)
    first = say(client, evaluation_id, "WA-01", text=FIRST)
    assert (first["status"], first["turn"]) == ("confirming", None)
    confirmed = say(client, evaluation_id, "WA-01", text=TYLERS_BIRTH_DATE)
    assert confirmed["chat_id"] == first["chat_id"]
    assert confirmed["turn"]["operation"] == "take_message"
    # The same number in another scenario has a chat of its own.
    other = say(client, evaluation_id, "WA-06", text="hey I need to make a claim")
    assert other["chat_id"] != first["chat_id"]
    photo = say(
        client,
        evaluation_id,
        "WA-01",
        photo="photos/tyler_hotel_receipt.jpg",
        text="hotel",
    )
    assert photo["turn"] is None  # the first turn is still working
    assert meta.requests == []
    assert len(agent_calls) == asked
    chats = dashboard.get("/api/whatsapp/chats", headers=signed_in()).json()
    assert chats == []


def test_its_claim_never_enters_the_queue(client, dashboard):
    evaluation_id = started(dashboard)
    say(client, evaluation_id, "WA-01", text=FIRST)
    chat_id = say(client, evaluation_id, "WA-01", text=TYLERS_BIRTH_DATE)["chat_id"]
    complete_draft(client, chat_id)
    intake(client, "POST", draft_path(chat_id, "/summary"))
    say(client, evaluation_id, "WA-01", button="Submit claim")
    submitted = intake(client, "POST", draft_path(chat_id, "/submission"))
    assert submitted.status_code == 200
    claim_id = submitted.json()["claim_id"]
    assert claim_id.startswith("draft-")
    queue = client.get("/api/claims").json()
    assert claim_id not in {claim["claim_id"] for claim in queue}
    assert all(claim["source"] == "queue" for claim in queue)
    with engine().begin() as db:
        assert (
            db.execute(select(claims).where(claims.c.chat_id == chat_id)).first()
            is None
        )


def test_each_scenario_is_scored_and_kept(client, dashboard):
    evaluation_id = started(dashboard)
    say(client, evaluation_id, "WA-05", text="Good evening, I want to claim")
    say(client, evaluation_id, "WA-05", text="14/03/1988")
    path = scenario_path(evaluation_id, "WA-05", "/result")
    scored = intake(client, "POST", path)
    # The intake side never sees the marks, which name what was expected.
    assert scored.json() == {"scenario_id": "WA-05"}
    assert intake(client, "POST", path).status_code == 409
    finished = intake(client, "POST", f"/api/intake/evaluations/{evaluation_id}/finish")
    assert finished.json()["status"] == "finished"
    again = intake(client, "POST", f"/api/intake/evaluations/{evaluation_id}/finish")
    assert again.status_code == 409
    [listed] = dashboard.get("/api/intake-evaluations", headers=signed_in()).json()
    [kept] = listed["results"]
    assert kept["title"] == "A number we don't know"
    assert kept["marks"]
    assert all(mark["passed"] for mark in kept["marks"])
    assert kept["cost"] == 0.0
    assert (kept["ordinary_checked"], kept["ordinary_flagged"]) == (0, 0)


def test_an_evaluation_that_ended_takes_no_more(client, dashboard):
    evaluation_id = started(dashboard)
    failure = f"/api/intake/evaluations/{evaluation_id}/failure"
    stopped = intake(client, "POST", failure, {"reason": "The model was down"})
    assert (stopped.json()["status"], stopped.json()["stopped_because"]) == (
        "stopped",
        "The model was down",
    )
    path = scenario_path(evaluation_id, "WA-01", "/messages")
    body = {"text": FIRST, "photo": None, "button": None}
    assert intake(client, "POST", path, body).status_code == 409
    assert (
        intake(client, "GET", "/api/intake/evaluations/intake-none").status_code == 404
    )
    unplayed = scenario_path(evaluation_id, "WA-02", "/result")
    assert intake(client, "POST", unplayed).status_code == 409
