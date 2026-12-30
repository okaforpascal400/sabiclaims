"""The actions the Copilot proposes: each fills in a card from our records and does
nothing until the handler confirms it, then happens once, carried out by the app. A
card that has lapsed is canceled, and the rules on who may do what, and on what may be
paid, stand as they do on the dashboard."""

import threading
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select, update

from backend import held as held_decisions
from backend.copilot import conversations
from backend.database import engine, payments, runs, settings
from backend.dependencies import VIEW_ONLY
from backend.proposals import (
    CHANGED,
    NOTHING_WAITING,
    TOO_OLD,
    WENT_WRONG,
)
from backend.tests.agent_answers import answering
from backend.tests.claim_requests import (
    NOTE,
    held,
    record_call,
    record_decision,
    send_back,
    start,
    take,
)
from backend.tests.copilot_requests import (
    answer,
    conversation_of,
    finish_turn,
    latest,
    pass_in,
    propose,
    record,
    send_message,
    started,
    times_ago,
    waiting_for,
)
from backend.tests.dashboard_reads import read
from backend.tests.rows import business, calculated, count
from backend.tests.run_requests import create_dispatch, start_dispatch
from backend.tests.settings_requests import change_settings
from backend.tests.sign_in import DANA, GUEST, MARCUS, signed_in
from backend.tests.whatsapp_claims import CLAIM, UNDER, approve_tyler, whatsapp_claim

TEXT = "Thanks, Tyler. We have your hotel receipt and will be in touch."
LIMIT = {"setting": "approval_limit", "value": 1500}
ACTIONS = {
    "sign_off_claim": {"claim_id": "CLM-1003"},
    "send_back_claim": {"claim_id": "CLM-1003", "note": NOTE},
    "start_dispatch": {"agents": 4},
    "start_evaluation": {"evaluation_set": "held_out", "tiny": True, "agents": 5},
    "check_success_criteria": {"agents": None},
    "change_settings": {"changes": [LIMIT]},
    "reply_to_customer": {"claim_id": CLAIM, "text": TEXT},
}
EACH = pytest.mark.parametrize(("action", "inputs"), ACTIONS.items(), ids=ACTIONS)


@pytest.fixture
def ready(client):
    """A payout held for sign-off, and a claim that came in on WhatsApp."""
    held(client, "CLM-1003", 3750.0)
    whatsapp_claim(client)


def turn_of(dashboard, conversation_id, email=DANA):
    return latest(conversation_of(dashboard, conversation_id, email).json())


def confirmed(dashboard, conversation_id, turn_id, email=DANA):
    """Confirm a card as the handler, and return the turn."""
    response = answer(dashboard, conversation_id, turn_id, "confirm", signed_in(email))
    assert response.status_code == 202
    return latest(response.json())


def signing_off(dashboard):
    """A conversation waiting for Dana to confirm the sign-off of CLM-1003."""
    return waiting_for(dashboard, "sign_off_claim", claim_id="CLM-1003")


# Nothing before Confirm, and once after it.


@EACH
def test_nothing_happens_before_confirm(ready, dashboard, agent_calls, action, inputs):
    agent_calls.clear()
    before = business()
    conversation_id, _ = waiting_for(dashboard, action, **inputs)
    turn = turn_of(dashboard, conversation_id)
    assert turn["confirmation"]["action"] == action
    assert (turn["status"], turn["confirmation_result"]) == (
        "waiting_for_confirmation",
        None,
    )
    assert business() == before
    assert agent_calls == []


@EACH
def test_after_cancel_nothing_happens(ready, dashboard, agent_calls, action, inputs):
    agent_calls.clear()
    before = business()
    conversation_id, turn_id = waiting_for(dashboard, action, **inputs)
    turn = latest(answer(dashboard, conversation_id, turn_id, "cancel").json())
    assert (turn["confirmation_answer"], turn["confirmation_result"]) == (
        "cancel",
        None,
    )
    assert business() == before
    assert agent_calls == []


@EACH
def test_after_confirm_it_happens_and_a_second_confirm_does_nothing(
    ready, dashboard, copilot_calls, action, inputs
):
    before = business()
    conversation_id, turn_id = waiting_for(dashboard, action, **inputs)
    turn = confirmed(dashboard, conversation_id, turn_id)
    assert turn["confirmation_result"]["status"] == "done", turn
    after = business()
    assert after != before
    assert copilot_calls[-1]["operation"] == "answer_confirmation"
    assert answer(dashboard, conversation_id, turn_id).status_code == 409
    assert business() == after


def test_two_confirms_at_once_pay_once(ready, dashboard):
    conversation_id, turn_id = signing_off(dashboard)
    together = threading.Barrier(2)
    answers = []

    def press():
        together.wait()
        answers.append(answer(dashboard, conversation_id, turn_id).status_code)

    pressing = [threading.Thread(target=press) for _ in range(2)]
    for thread in pressing:
        thread.start()
    for thread in pressing:
        thread.join()
    assert sorted(answers) == [202, 409]
    assert count(payments) == 1


def test_a_turn_proposes_one_action(ready, dashboard):
    turn_id = latest(started(dashboard))["turn_id"]
    assert propose(dashboard, turn_id, "start_dispatch", agents=4).status_code == 200
    second = propose(dashboard, turn_id, claim_id="CLM-1003")
    assert (second.status_code, second.json()["detail"]) == (
        409,
        conversations.ONE_A_TURN,
    )


def test_a_proposal_shows_only_once_the_turn_is_paused_on_it(ready, dashboard):
    conversation = started(dashboard)
    turn_id = latest(conversation)["turn_id"]
    assert record(dashboard, turn_id, "pause").status_code == 409
    propose(dashboard, turn_id, claim_id="CLM-1003")
    assert turn_of(dashboard, conversation["conversation_id"])["confirmation"] is None
    paused = record(dashboard, turn_id, "pause").json()
    assert paused["confirmation"]["claim_id"] == "CLM-1003"


def test_the_card_never_shows_what_it_rests_on(ready, dashboard):
    conversation_id, _ = signing_off(dashboard)
    assert set(turn_of(dashboard, conversation_id)["confirmation"]) == {
        "action",
        "claim_id",
        "facts",
        "text",
    }


# What each card shows.


def facts(card):
    return {fact["label"]: fact["value"] for fact in card["facts"]}


def test_a_dispatchs_card_counts_the_claims_and_the_cost_so_far(client, dashboard):
    turn_id = latest(started(dashboard))["turn_id"]
    card = propose(dashboard, turn_id, "start_dispatch", agents=None).json()
    assert facts(card) == {
        "Claims": str(len(client.get("/api/claims").json())),
        "Claim agents at once": "25",
        "Estimated cost": "Not known until a claim has been worked",
    }
    run_id = create_dispatch(client).json()["run_id"]
    start(client, "CLM-1003")
    record_call(client, "CLM-1003", run_id, cost=0.5)
    client.post(f"/api/runs/{run_id}/failure", json={"reason": "It broke"})
    other = latest(started(dashboard))["turn_id"]
    shown = facts(propose(dashboard, other, "start_dispatch", agents=2).json())
    assert shown["Estimated cost"] == f"About ${0.5 * int(shown['Claims']):,.2f}"
    assert shown["Claim agents at once"] == "2"


def test_an_evaluations_card_names_its_set(dashboard):
    turn_id = latest(started(dashboard))["turn_id"]
    card = propose(
        dashboard,
        turn_id,
        "start_evaluation",
        evaluation_set="evaluation",
        tiny=True,
        agents=None,
    ).json()
    assert facts(card)["Set"] == "The evaluation set's tiny claims"
    assert facts(card)["Claims"] == "5"
    other = latest(started(dashboard))["turn_id"]
    whole = propose(dashboard, other, "check_success_criteria", agents=None).json()
    assert facts(whole)["Set"] == "The held-out set"
    assert int(facts(whole)["Claims"]) > 5


def test_the_criteria_check_runs_with_the_agents_its_card_showed(dashboard):
    turn = waiting_for(dashboard, "check_success_criteria", agents=None)
    shown = read(dashboard, "/api/settings").json()["current"]["agents"]
    with engine().begin() as db:
        db.execute(update(settings).values(agents=shown - 1))
    confirmed(dashboard, *turn)
    with engine().connect() as db:
        assert db.execute(select(runs.c.agents)).scalar_one() == shown


def test_the_settings_card_shows_each_value_now_and_after(dashboard):
    turn_id = latest(started(dashboard))["turn_id"]
    changes = [LIMIT, {"setting": "objectives.accuracy", "value": 0.7}]
    card = propose(dashboard, turn_id, "change_settings", changes=changes).json()
    assert facts(card) == {
        "Approval limit": "$1,000.00 now, $1,500.00 after",
        "Accuracy objective": "60% now, 70% after",
    }


def test_the_settings_change_as_the_card_showed_and_nothing_else(dashboard):
    before = read(dashboard, "/api/settings").json()["current"]
    confirmed(dashboard, *waiting_for(dashboard, "change_settings", changes=[LIMIT]))
    after = read(dashboard, "/api/settings").json()["current"]
    assert after["approval_limit"] == 1500
    assert after["changed_by"] == "Dana Whitfield"
    own = {"approval_limit", "number", "changed_by", "changed_at"}
    assert {k: v for k, v in after.items() if k not in own} == {
        k: v for k, v in before.items() if k not in own
    }


@pytest.mark.parametrize(
    ("change", "status", "said"),
    [
        ({"setting": "approval_limit", "value": 1000}, 409, "already have"),
        ({"setting": "approval_limit", "value": -5}, 422, "Approval limit can't be -5"),
        ({"setting": "objectives.accuracy", "value": 70}, 422, "Accuracy objective"),
        ({"setting": "agents", "value": 2.5}, 422, "Claim agents at once can't be 2.5"),
    ],
)
def test_a_change_the_settings_page_wouldnt_take_is_refused(
    dashboard, change, status, said
):
    turn_id = latest(started(dashboard))["turn_id"]
    refused = propose(dashboard, turn_id, "change_settings", changes=[change])
    assert refused.status_code == status
    assert said in refused.json()["detail"]


# When a card lapses.


def decided_again(client, dashboard):
    send_back(client, "CLM-1003")
    take(client, "CLM-1003")
    calculated("CLM-1003", 3750.0)
    record_decision(
        client, "CLM-1003", decision="approve", payout=3750.0, reason="Looked again."
    )


def queue_changed(client, dashboard):
    client.post("/api/claims/CLM-1001/start", json={"thread_id": "t-1"})
    record_decision(client, "CLM-1001")


def settings_changed(client, dashboard):
    change_settings(client, spending_limit=0.75)


def customer_wrote(client, dashboard):
    dashboard.post(
        "/api/simulator/messages",
        json={"number": "+1 615 555 0169", "text": "Any news?"},
        headers=signed_in(),
    )


@pytest.mark.parametrize(
    ("action", "change"),
    [
        ("sign_off_claim", decided_again),
        ("send_back_claim", decided_again),
        ("start_dispatch", queue_changed),
        ("change_settings", settings_changed),
        ("reply_to_customer", customer_wrote),
    ],
)
def test_a_card_whose_facts_changed_is_canceled(
    ready, client, dashboard, action, change
):
    conversation_id, turn_id = waiting_for(dashboard, action, **ACTIONS[action])
    change(client, dashboard)
    before = business()
    turn = confirmed(dashboard, conversation_id, turn_id)
    assert (turn["confirmation_answer"], turn["canceled_because"]) == (
        "cancel",
        CHANGED[action],
    )
    assert turn["confirmation_result"] is None
    assert business() == before


@EACH
def test_a_card_lapses_after_24_hours(ready, dashboard, action, inputs):
    conversation_id, turn_id = waiting_for(dashboard, action, **inputs)
    times_ago(turn_id, paused_at=timedelta(hours=24, minutes=1))
    before = business()
    turn = confirmed(dashboard, conversation_id, turn_id)
    assert (turn["confirmation_answer"], turn["canceled_because"]) == (
        "cancel",
        TOO_OLD,
    )
    assert business() == before


def test_a_dispatch_confirmed_while_another_runs_is_canceled_saying_so(dashboard):
    conversation_id, turn_id = waiting_for(dashboard, "start_dispatch", agents=4)
    assert start_dispatch(dashboard).status_code == 202
    turn = confirmed(dashboard, conversation_id, turn_id)
    assert turn["canceled_because"] == "A dispatch is running"
    assert count(runs) == 1


# Who may do what.


@pytest.mark.parametrize(
    ("action", "said"),
    [
        ("sign_off_claim", "can sign this off. Marcus Oyelaran can't."),
        ("send_back_claim", "can send this back. Marcus Oyelaran can't."),
        ("change_settings", "can change the settings. Marcus Oyelaran can't."),
    ],
)
def test_marcus_gets_no_card_for_a_senior_handlers_action(
    ready, dashboard, action, said
):
    conversation = started(dashboard, email=MARCUS)
    turn_id = latest(conversation)["turn_id"]
    refused = propose(dashboard, turn_id, action, MARCUS, **ACTIONS[action])
    assert refused.status_code == 403
    assert refused.json()["detail"].endswith(said)
    turn = turn_of(dashboard, conversation["conversation_id"], MARCUS)
    assert (turn["status"], turn["confirmation"]) == ("working", None)


def test_marcus_may_start_a_dispatch(dashboard):
    conversation = waiting_for(dashboard, "start_dispatch", MARCUS, agents=4)
    turn = confirmed(dashboard, *conversation, MARCUS)
    assert turn["confirmation_result"]["text"] == "Dispatch 1 started"


def test_a_handler_who_lost_the_permission_since_the_card_cant_confirm(
    ready, dashboard
):
    conversation_id, turn_id = signing_off(dashboard)
    with engine().begin() as db:
        db.exec_driver_sql("UPDATE handlers SET can_approve_over_limit = 0")
    turn = confirmed(dashboard, conversation_id, turn_id)
    assert turn["confirmation_answer"] == "cancel"
    assert "can sign this off" in turn["canceled_because"]
    assert count(payments) == 0


def test_the_guest_cant_confirm(ready, dashboard):
    conversation_id, turn_id = signing_off(dashboard)
    refused = answer(dashboard, conversation_id, turn_id, "confirm", signed_in(GUEST))
    assert (refused.status_code, refused.json()["detail"]) == (
        403,
        VIEW_ONLY.format(name="Guest Reviewer"),
    )
    assert count(payments) == 0


def test_a_pass_cant_confirm_its_own_proposal(ready, dashboard):
    conversation_id, turn_id = signing_off(dashboard)
    refused = answer(
        dashboard, conversation_id, turn_id, "confirm", pass_in(conversation_id)
    )
    assert refused.status_code == 403
    assert count(payments) == 0


# What may be paid.


def test_dana_confirms_a_payout_over_the_limit_and_it_is_paid_in_her_name(
    ready, client, dashboard
):
    conversation = signing_off(dashboard)
    turn = confirmed(dashboard, *conversation)
    assert turn["confirmation_result"]["text"] == "Signed off and paid $3,750.00"
    claim = client.get("/api/claims/CLM-1003").json()
    assert claim["decision"]["signed_off_by"] == "Dana Whitfield"
    assert claim["payment"]["amount"] == 3750.0


def test_a_claim_the_waiting_period_check_referred_cant_be_signed_off(
    client, dashboard
):
    approve_tyler(client, UNDER)
    turn_id = latest(started(dashboard))["turn_id"]
    refused = propose(dashboard, turn_id, claim_id=CLAIM)
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        f"Claim {CLAIM} is not waiting for sign-off",
    )


def contradicts_itself(client, claim_id="CLM-1003"):
    """Approve a claim over the limit with a reason that says the opposite."""
    calculated(claim_id, 3750.0)
    return record_decision(
        client,
        claim_id,
        decision="approve",
        payout=3750.0,
        reason="The delay was too short, so the claim is not payable.",
    ).json()


def test_a_claim_the_decision_check_referred_cant_be_signed_off(client, dashboard):
    client.post("/api/claims/CLM-1003/start", json={"thread_id": "t-1"})
    assert contradicts_itself(client)["decision"]["decision"] == "refer"
    turn_id = latest(started(dashboard))["turn_id"]
    assert propose(dashboard, turn_id, claim_id="CLM-1003").status_code == 409


def test_after_a_send_back_an_approval_that_fails_a_check_is_referred_not_paid(
    ready, client, dashboard
):
    sent = ACTIONS["send_back_claim"]
    turn = confirmed(dashboard, *waiting_for(dashboard, "send_back_claim", **sent))
    assert turn["confirmation_result"]["status"] == "done"
    claim = client.get("/api/claims/CLM-1003").json()
    assert (claim["status"], claim["sent_back_decisions"][0]["note"]) == (
        "sent_back",
        NOTE,
    )
    assert claim["sent_back_decisions"][0]["sent_back_by"] == "Dana Whitfield"
    take(client, "CLM-1003")
    again = contradicts_itself(client)
    assert again["decision"]["decision"] == "refer"
    turn_id = latest(started(dashboard))["turn_id"]
    assert propose(dashboard, turn_id, claim_id="CLM-1003").status_code == 409
    assert count(payments) == 0


def test_a_dispatch_with_nothing_waiting_is_refused(client, dashboard):
    for claim in client.get("/api/claims").json():
        client.post(f"/api/claims/{claim['claim_id']}/start", json={"thread_id": "t"})
        record_decision(client, claim["claim_id"])
    turn_id = latest(started(dashboard))["turn_id"]
    refused = propose(dashboard, turn_id, "start_dispatch", agents=4)
    assert (refused.status_code, refused.json()["detail"]) == (409, NOTHING_WAITING)


@pytest.mark.parametrize("action", ["start_dispatch", "start_evaluation"])
def test_work_isnt_proposed_while_other_work_goes_on(client, dashboard, action):
    create_dispatch(client)
    turn_id = latest(started(dashboard))["turn_id"]
    refused = propose(dashboard, turn_id, action, **ACTIONS[action])
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "A dispatch is running",
    )


# When something goes wrong after Confirm.


def test_the_copilot_stopping_after_confirm_leaves_the_action_done(
    ready, client, dashboard, copilot_answers
):
    conversation_id, turn_id = signing_off(dashboard)
    copilot_answers(lambda request: httpx.Response(200, json={"refused": "Busy"}))
    turn = confirmed(dashboard, conversation_id, turn_id)
    assert (turn["status"], turn["failure"]) == ("failed", "Busy")
    assert (turn["confirmation_answer"], turn["confirmation_result"]["status"]) == (
        "confirm",
        "done",
    )
    assert count(payments) == 1
    copilot_answers(lambda request: httpx.Response(200, json={"accepted": True}))
    assert send_message(dashboard, conversation_id).status_code == 202


def test_a_dispatch_the_agent_refuses_says_why_and_starts_nothing(
    dashboard, agent_answers
):
    conversation = waiting_for(dashboard, "start_dispatch", agents=4)
    agent_answers(answering(200, b'{"refused": "Busy"}'))
    result = confirmed(dashboard, *conversation)["confirmation_result"]
    assert (result["status"], result["text"], result["run_id"]) == (
        "refused",
        "Busy",
        None,
    )


def test_an_answer_lost_partway_is_not_known(dashboard, agent_answers):
    conversation = waiting_for(dashboard, "start_dispatch", agents=4)
    agent_answers(answering(504, b"The answer was lost"))
    result = confirmed(dashboard, *conversation)["confirmation_result"]
    assert result["status"] == "unknown"


def test_an_action_that_breaks_is_not_known_and_changes_nothing(
    ready, dashboard, monkeypatch
):
    conversation = signing_off(dashboard)

    def broken(*_):
        raise RuntimeError

    monkeypatch.setattr(held_decisions, "record_payment", broken)
    result = confirmed(dashboard, *conversation)["confirmation_result"]
    assert (result["status"], result["text"]) == ("unknown", WENT_WRONG)
    assert count(payments) == 0


def test_a_finished_turn_keeps_what_was_confirmed(dashboard):
    conversation_id, turn_id = waiting_for(
        dashboard, "change_settings", changes=[LIMIT]
    )
    confirmed(dashboard, conversation_id, turn_id)
    finish_turn(dashboard, turn_id)
    turn = turn_of(dashboard, conversation_id)
    assert (turn["status"], turn["confirmation_result"]["text"]) == (
        "done",
        "The settings are changed",
    )
    with engine().connect() as db:
        limits = db.execute(select(settings.c.approval_limit)).scalars()
        assert list(limits) == [1000, 1500]
