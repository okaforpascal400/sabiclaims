"""The intake evaluation: a handler starts one on the WhatsApp page, and the agent's
stub customer plays each scenario in data/whatsapp/scenarios.json to the intake
agent, through the same receive() as Meta's webhook, in simulated chats of the
evaluation's own, whose claims never enter the queue. The intake side's key reads
the scenarios' messages, never what a careful handler would have made of them,
which the app alone scores."""

import uuid
from functools import partial

from fastapi import APIRouter, HTTPException
from sqlalchemy import Connection, RowMapping, insert, select, update

from backend import agent_service, intake_scoring
from backend.asking import commit_and_ask
from backend.chat_turns import start_turn
from backend.chats import Scenario, find_chat
from backend.database import (
    chats,
    intake_evaluations,
    intake_photos,
    intake_results,
    intake_scenarios,
    now,
)
from backend.dependencies import Database, IntakeKey, SignedInHandler
from backend.drafts import chat_status
from backend.models import (
    FailureRequest,
    IntakeEvaluation,
    IntakeEvaluationWork,
    IntakeScenario,
    MessageKind,
    RunStatus,
    ScenarioMessage,
    ScenarioResult,
    ScenarioScored,
    ScenarioSent,
    StartedTurn,
)
from backend.receiving import Incoming, Media, receive

EVALUATIONS = "/api/intake-evaluations"
EVALUATION = "/api/intake/evaluations/{evaluation_id}"
SCENARIO = EVALUATION + "/scenarios/{scenario_id}"
EVALUATION_NOT_FOUND = "Intake evaluation {evaluation_id} not found"
NOT_RUNNING = "Intake evaluation {evaluation_id} isn't running"
SCENARIO_NOT_FOUND = "Scenario {scenario_id} not found"
PHOTO_NOT_FOUND = "Photo {name} not found"
NO_CHAT = "Scenario {scenario_id} has no chat yet"
ALREADY_SCORED = "Scenario {scenario_id} is already scored"

handlers = APIRouter(dependencies=[SignedInHandler])
intake_side = APIRouter(dependencies=[IntakeKey])


def evaluation_row(db: Connection, evaluation_id: str) -> RowMapping:
    query = select(intake_evaluations).where(
        intake_evaluations.c.evaluation_id == evaluation_id
    )
    row = db.execute(query).mappings().first()
    if row is None:
        raise HTTPException(
            404, EVALUATION_NOT_FOUND.format(evaluation_id=evaluation_id)
        )
    return row


def running(db: Connection, evaluation_id: str) -> RowMapping:
    """An intake evaluation that's running, or a 404, or a 409 for one that ended."""
    row = evaluation_row(db, evaluation_id)
    if row["status"] != RunStatus.RUNNING:
        raise HTTPException(409, NOT_RUNNING.format(evaluation_id=evaluation_id))
    return row


def scenario_row(db: Connection, scenario_id: str) -> RowMapping:
    query = select(intake_scenarios).where(
        intake_scenarios.c.scenario_id == scenario_id
    )
    row = db.execute(query).mappings().first()
    if row is None:
        raise HTTPException(404, SCENARIO_NOT_FOUND.format(scenario_id=scenario_id))
    return row


def evaluation_of(db: Connection, row: RowMapping) -> IntakeEvaluation:
    """An intake evaluation with each scenario's result so far, in the scenarios'
    order."""
    query = (
        select(intake_results, intake_scenarios.c.title)
        .join(intake_scenarios)
        .where(intake_results.c.evaluation_id == row["evaluation_id"])
        .order_by(intake_scenarios.c.position)
    )
    return IntakeEvaluation(
        **row,
        results=[ScenarioResult(**result) for result in db.execute(query).mappings()],
    )


def end(db: Connection, evaluation_id: str, **values: str) -> None:
    """End an intake evaluation that's running, or raise a 409 when another ended
    it first."""
    moved = db.execute(
        update(intake_evaluations)
        .where(
            intake_evaluations.c.evaluation_id == evaluation_id,
            intake_evaluations.c.status == RunStatus.RUNNING,
        )
        .values(finished_at=now(), **values)
    )
    if moved.rowcount != 1:
        raise HTTPException(409, NOT_RUNNING.format(evaluation_id=evaluation_id))


def stop(db: Connection, evaluation_id: str, reason: str) -> None:
    end(db, evaluation_id, status=RunStatus.STOPPED, stopped_because=reason)


@handlers.post(EVALUATIONS, operation_id="start_intake_evaluation", status_code=202)
def start_intake_evaluation(db: Database) -> IntakeEvaluation:
    """Start an intake evaluation of every scenario, and ask the agent to play it."""
    evaluation_id = f"intake-{uuid.uuid4()}"
    db.execute(
        insert(intake_evaluations).values(
            evaluation_id=evaluation_id, status=RunStatus.RUNNING, started_at=now()
        )
    )
    commit_and_ask(
        db,
        partial(agent_service.work_intake_evaluation, evaluation_id),
        lambda reason: stop(db, evaluation_id, reason),
    )
    return evaluation_of(db, evaluation_row(db, evaluation_id))


@handlers.get(EVALUATIONS, operation_id="list_intake_evaluations")
def list_intake_evaluations(db: Database) -> list[IntakeEvaluation]:
    """List the intake evaluations, newest first, each with its scenarios' marks."""
    query = select(intake_evaluations).order_by(intake_evaluations.c.started_at.desc())
    return [evaluation_of(db, row) for row in db.execute(query).mappings()]


@intake_side.get(EVALUATION, operation_id="get_intake_evaluation_work")
def get_intake_evaluation_work(
    evaluation_id: str, db: Database
) -> IntakeEvaluationWork:
    """Get a running intake evaluation's scenarios, each customer's messages alone."""
    running(db, evaluation_id)
    query = select(intake_scenarios).order_by(intake_scenarios.c.position)
    return IntakeEvaluationWork(
        evaluation_id=evaluation_id,
        scenarios=[
            IntakeScenario(
                scenario_id=row["scenario_id"],
                number=row["number"],
                messages=[
                    ScenarioMessage(
                        text=message.get("text"),
                        photo=message.get("photo"),
                        button=message.get("button"),
                    )
                    for message in row["messages"]
                ],
            )
            for row in db.execute(query).mappings()
        ],
    )


def incoming_of(db: Connection, message: ScenarioMessage) -> Incoming:
    """A scripted customer's message as WhatsApp would bring it: a photo from
    data/whatsapp/photos/ with its caption, a press of a button, or a text."""
    if message.button is not None:
        return Incoming(MessageKind.BUTTON, message.button)
    if message.photo is None:
        return Incoming(MessageKind.TEXT, message.text)
    name = message.photo.rsplit("/", 1)[-1]
    query = select(intake_photos.c.content).where(intake_photos.c.name == name)
    content = db.execute(query).scalar_one_or_none()
    if content is None:
        raise HTTPException(404, PHOTO_NOT_FOUND.format(name=name))
    media = Media("image/jpeg", name, content=content)
    return Incoming(MessageKind.PHOTO, message.text, media=media)


@intake_side.post(SCENARIO + "/messages", operation_id="send_scenario_message")
def send_scenario_message(
    evaluation_id: str, scenario_id: str, message: ScenarioMessage, db: Database
) -> ScenarioSent:
    """Send a scripted customer's message, and start the turn it needs, if any."""
    running(db, evaluation_id)
    number = scenario_row(db, scenario_id)["number"]
    scenario = Scenario(evaluation_id, scenario_id)
    chat = find_chat(db, receive(db, number, incoming_of(db, message), True, scenario))
    started = start_turn(db, chat["chat_id"])
    return ScenarioSent(
        chat_id=chat["chat_id"],
        status=chat_status(db, chat),
        turn=StartedTurn(turn_id=started[0], operation=started[1]) if started else None,
    )


@intake_side.post(SCENARIO + "/result", operation_id="record_scenario_result")
def record_scenario_result(
    evaluation_id: str, scenario_id: str, db: Database
) -> ScenarioScored:
    """Score a scenario's chat as it ended, in code, and keep its result."""
    running(db, evaluation_id)
    scenario = scenario_row(db, scenario_id)
    query = select(chats).where(
        chats.c.evaluation_id == evaluation_id, chats.c.scenario_id == scenario_id
    )
    chat = db.execute(query).mappings().first()
    if chat is None:
        raise HTTPException(409, NO_CHAT.format(scenario_id=scenario_id))
    scored = select(intake_results.c.scenario_id).where(
        intake_results.c.evaluation_id == evaluation_id,
        intake_results.c.scenario_id == scenario_id,
    )
    if db.execute(scored).first() is not None:
        raise HTTPException(409, ALREADY_SCORED.format(scenario_id=scenario_id))
    result = intake_scoring.score(db, scenario["expected"], chat)
    db.execute(
        insert(intake_results).values(
            evaluation_id=evaluation_id,
            scenario_id=scenario_id,
            chat_id=chat["chat_id"],
            finished_at=now(),
            **result,
        )
    )
    # The marks name what was expected, so the intake side gets none back.
    return ScenarioScored(scenario_id=scenario_id)


@intake_side.post(EVALUATION + "/finish", operation_id="finish_intake_evaluation")
def finish_intake_evaluation(evaluation_id: str, db: Database) -> IntakeEvaluation:
    """Finish an intake evaluation once every scenario is scored."""
    evaluation_row(db, evaluation_id)
    end(db, evaluation_id, status=RunStatus.FINISHED)
    return evaluation_of(db, evaluation_row(db, evaluation_id))


@intake_side.post(EVALUATION + "/failure", operation_id="fail_intake_evaluation")
def fail_intake_evaluation(
    evaluation_id: str, request: FailureRequest, db: Database
) -> IntakeEvaluation:
    """Stop an intake evaluation that couldn't go on, with the reason."""
    evaluation_row(db, evaluation_id)
    stop(db, evaluation_id, request.reason)
    return evaluation_of(db, evaluation_row(db, evaluation_id))
