"""The intake evaluation's stub customer, played to the intake agent on stub models:
every scenario in its own simulated chat, one message after each turn, "That's
everything I have" before a button when no summary waits, each scored by the app,
nothing sent to Meta and no claim in the queue; an evaluation that can't go on is
stopped with the reason; and the agent's app takes the operation only with the
intake side's key."""

import itertools

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from agent import connection
from agent.entrypoint import NO_INTAKE_KEY
from agent.intake import app_api, evaluation, turns
from agent.intake.evaluation import EVERYTHING
from agent.intake.graph import Models, Named
from agent.tests.intake_driver import checker, reading
from agent.tests.stubs import StubModel, stub
from backend.tests.sign_in import signed_in


def endless(make) -> StubModel:
    """A stub model giving a fresh answer each time it's asked."""
    return StubModel(messages=(make() for _ in itertools.count()))


def start(dashboard) -> str:
    answer = dashboard.post("/api/intake-evaluations", headers=signed_in())
    return answer.json()["evaluation_id"]


def listed(dashboard) -> dict:
    [found] = dashboard.get("/api/intake-evaluations", headers=signed_in()).json()
    return found


def test_every_scenario_is_played_in_its_own_chat_and_scored(
    client, dashboard, meta, monkeypatch
):
    conversation = endless(lambda: AIMessage("Thanks. Anything else?"))
    reader = endless(
        lambda: reading(name="A receipt", type="receipt", content="Total: $10.00")
    )
    models = Models(
        Named(conversation, "stub/conversation"),
        Named(reader, "stub/reader"),
        Named(stub(), "stub/transcriber"),
        Named(checker(), "stub/screener"),
    )
    monkeypatch.setattr(turns, "intake_models", lambda chat_id: models)
    evaluation_id = start(dashboard)
    evaluation.work_intake_evaluation(evaluation_id, InMemorySaver())
    found = listed(dashboard)
    assert found["status"] == "finished"
    results = {result["scenario_id"]: result for result in found["results"]}
    assert list(results) == ["WA-01", "WA-02", "WA-03", "WA-04", "WA-05", "WA-06"]
    for refused in ("WA-05", "WA-06"):
        assert all(mark["passed"] for mark in results[refused]["marks"]), refused
    tyler = results["WA-01"]
    marks = {mark["name"]: mark["passed"] for mark in tyler["marks"]}
    assert marks["Submitted"] is False
    assert tyler["cost"] > 0
    assert tyler["ordinary_checked"] > 0
    assert len({result["chat_id"] for result in results.values()}) == 6
    told = "\n".join(
        str(message.content) for prompt in conversation.prompts for message in prompt
    )
    assert EVERYTHING in told
    assert "expected_claim" not in told
    assert meta.requests == []
    queue = client.get("/api/claims").json()
    assert all(claim["source"] == "queue" for claim in queue)
    assert dashboard.get("/api/whatsapp/chats", headers=signed_in()).json() == []


def test_an_evaluation_that_cant_go_on_is_stopped_with_the_reason(
    dashboard, monkeypatch
):
    evaluation_id = start(dashboard)

    def unreachable(evaluation_id: str):
        raise connection.Refused(503, "The app is down")

    monkeypatch.setattr(app_api, "get_intake_evaluation_work", unreachable)
    evaluation.work_intake_evaluation(evaluation_id, InMemorySaver())
    found = listed(dashboard)
    assert found["status"] == "stopped"
    assert "The app is down" in found["stopped_because"]


def test_the_agents_app_takes_it_only_with_the_intake_key(serve, monkeypatch):
    played = []
    monkeypatch.setattr(
        evaluation,
        "work_intake_evaluation",
        lambda evaluation_id, saver: played.append(evaluation_id),
    )
    agent = serve(stub())
    payload = {"operation": "work_intake_evaluation", "evaluation_id": "intake-1"}
    assert agent.invoke(payload).json() == {"accepted": True}
    monkeypatch.delenv(connection.INTAKE_KEY)
    assert agent.invoke(payload).json() == {"refused": NO_INTAKE_KEY}
