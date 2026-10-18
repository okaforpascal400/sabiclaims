"""The intake evaluation's stub customer: it plays each scenario in
data/whatsapp/scenarios.json to the intake agent, one message at a time, through
the same path as the phone simulator, and works each turn the app starts before
it sends the next, as a customer waits for a reply. At a button press with no
summary waiting, it says it has nothing more, so the summary comes. The app
scores each scenario; the stub never learns what was expected."""

import logging
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver

from agent.console import describe
from agent.intake import app_api, turns
from agent.intake.app_api import ScenarioMessage

log = logging.getLogger(__name__)

EVERYTHING = "That's everything I have"


def send(
    evaluation_id: str,
    scenario_id: str,
    message: ScenarioMessage,
    saver: BaseCheckpointSaver[Any],
) -> str:
    """Send one message, work the turn it starts, if any, and say where the chat
    stands afterwards."""
    sent = app_api.send_scenario_message(evaluation_id, scenario_id, message)
    if sent["turn"] is None:
        return sent["status"]
    turn = turns.the_turn(sent["chat_id"], sent["turn"]["turn_id"])
    turns.work_turn(turn, sent["turn"]["operation"], saver)
    return app_api.get_intake_chat(sent["chat_id"])["status"]


def play(
    evaluation_id: str, scenario: dict[str, Any], saver: BaseCheckpointSaver[Any]
) -> None:
    """Play one scenario's messages in order, then have the app score it."""
    scenario_id = scenario["scenario_id"]
    status = None
    for message in scenario["messages"]:
        if message["button"] and status != app_api.WAITING_TO_SUBMIT:
            nothing_more: ScenarioMessage = {
                "text": EVERYTHING,
                "photo": None,
                "button": None,
            }
            status = send(evaluation_id, scenario_id, nothing_more, saver)
        status = send(evaluation_id, scenario_id, message, saver)
    app_api.record_scenario_result(evaluation_id, scenario_id)


def work_intake_evaluation(evaluation_id: str, saver: BaseCheckpointSaver[Any]) -> None:
    """Play every scenario of an intake evaluation the app started, then finish
    it, or stop it with the reason when it can't go on."""
    try:
        work = app_api.get_intake_evaluation_work(evaluation_id)
        for scenario in work["scenarios"]:
            play(evaluation_id, scenario, saver)
        app_api.finish_intake_evaluation(evaluation_id)
    except Exception as error:  # the evaluation stops, and nothing else
        log.warning("Intake evaluation %s stopped: %s", evaluation_id, describe(error))
        app_api.fail_intake_evaluation(evaluation_id, describe(error))
