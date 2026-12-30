"""The app's words for its records, as the claim agent, the Copilot and the intake
agent read them: where a claim stands, the kinds of decision and run, where a run
stands, the labeled sets an evaluation works, and the kinds of document."""

from enum import StrEnum
from typing import Literal

DecisionKind = Literal["approve", "decline", "refer"]
APPROVE: DecisionKind = "approve"
REFER: DecisionKind = "refer"
RunKind = Literal["dispatch", "evaluation"]
DISPATCH: RunKind = "dispatch"
EVALUATION: RunKind = "evaluation"
RunStatus = Literal["running", "finished", "stopped"]
RUNNING: RunStatus = "running"
STOPPED: RunStatus = "stopped"
# Who decides a claim the check for hidden instructions flags, and how that check's
# step on the claim starts.
CHECK_DECIDES = "Security check"
INSTRUCTIONS_FOUND = "Instructions found."
EvaluationSet = Literal["evaluation", "held_out"]
# The data dictionary's kinds of document.
DocumentType = Literal[
    "carrier_report",
    "invoice",
    "letter",
    "medical_record",
    "other",
    "police_report",
    "receipt",
    "repair_report",
]


class Status(StrEnum):
    """Where a claim stands."""

    WAITING = "waiting"
    IN_PROGRESS = "in_progress"
    WAITING_FOR_SIGN_OFF = "waiting_for_sign_off"
    SENT_BACK = "sent_back"
    DECIDED = "decided"
    LEFT_FOR_HANDLER = "left_for_handler"
