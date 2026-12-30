"""The three success criteria we agreed when the pilot started, checked in code:
the evaluation of the whole held-out set that the app started once the handler
confirmed, waited for, its measures, our accuracy objective, and the app's count of
payouts over the limit, then the table of figures and one line on whether all
three are met. Every figure is worked out here, never by the model."""

import math
from typing import Any, NamedTuple

from agent.copilot import app_api, waiting
from agent.copilot.app_api import ActionResult

STRAIGHT_THROUGH_TARGET = 0.70
COULDNT_START = "The evaluation couldn't start: {reason}"
STOPPED_PARTWAY = "The evaluation stopped: {reason}"
NONE_PAID = "None paid over the limit yet"
SIGNED_OFF = "{signed_off} of {paid} signed off"
HEADER = "| Criterion | Target | Figure | Met |\n| --- | --- | --- | --- |"
MET = {True: "Yes", False: "No", None: "Not known"}
VERDICTS = {
    3: "All three are met.",
    2: "Two of the three are met.",
    1: "One of the three is met.",
    0: "None of the three is met.",
}
ONLY_THE_THIRD = (
    "Only the third can be judged without the evaluation's figures, and it {is_met}."
)


class Row(NamedTuple):
    """A criterion, its target, its figure and whether it's met, or None when that
    isn't known."""

    criterion: str
    target: str
    figure: str
    met: bool | None


class Figures(NamedTuple):
    """The evaluation's straight-through share and accuracy."""

    straight_through: float
    accuracy: float


def percent(share: float) -> str:
    """A share as a whole percentage, as the Scoreboard shows it: 0.8 as 80%."""
    return f"{math.floor(share * 100 + 0.5)}%"


def as_set(share: float) -> str:
    """A share as Settings shows it, a percentage to a tenth: 0.705 as 70.5%."""
    return f"{math.floor(share * 1000 + 0.5) / 10:g}%"


# The straight-through target as the Copilot says it.
STRAIGHT_THROUGH = percent(STRAIGHT_THROUGH_TARGET)


def figures_of(went: dict[str, Any]) -> Figures | str:
    """The evaluation's figures from how it went, or why there are none: it
    stopped partway or is still going."""
    if measures := went.get("measures"):
        return Figures(measures["straight_through"], measures["accuracy"])
    if why := went.get("stopped_because"):
        return STOPPED_PARTWAY.format(reason=why)
    return went["note"]


def shares(
    figures: Figures | str, objective: float
) -> tuple[tuple[str, bool | None], tuple[str, bool | None]]:
    """The straight-through share's and the accuracy's figures and whether each
    meets its target, or why there are none."""
    if isinstance(figures, str):
        return (figures, None), (figures, None)
    return (
        (
            percent(figures.straight_through),
            figures.straight_through >= STRAIGHT_THROUGH_TARGET,
        ),
        (percent(figures.accuracy), figures.accuracy >= objective),
    )


def rows(figures: Figures | str, objective: float, over: dict[str, Any]) -> list[Row]:
    """The three criteria with their targets and figures."""
    straight_through, accuracy = shares(figures, objective)
    paid, signed_off = over["paid_over_the_limit"], over["signed_off"]
    over_the_limit = (
        NONE_PAID if paid == 0 else SIGNED_OFF.format(signed_off=signed_off, paid=paid)
    )
    return [
        Row("Straight through", f"At least {STRAIGHT_THROUGH}", *straight_through),
        Row(
            "Accuracy",
            f"At least {as_set(objective)}, our accuracy objective in Settings",
            *accuracy,
        ),
        Row(
            "Over the limit",
            "Every payout over the approval limit signed off by a handler",
            over_the_limit,
            signed_off == paid,
        ),
    ]


def verdict(table: list[Row]) -> str:
    """One line on whether all three are met."""
    known = [row.met for row in table if row.met is not None]
    if len(known) < len(table):
        return ONLY_THE_THIRD.format(is_met="is met" if table[-1].met else "isn't met")
    return VERDICTS[sum(known)]


def answer(table: list[Row]) -> str:
    """The table of the criteria and the line on whether all three are met."""
    lines = [
        f"| {row.criterion} | {row.target} | {row.figure} | {MET[row.met]} |"
        for row in table
    ]
    return "\n".join([HEADER, *lines]) + f"\n\n{verdict(table)}"


def evaluated(copilot_pass: str, started: ActionResult) -> Figures | str:
    """Wait for the evaluation the app started once the handler confirmed, and read
    its figures, or say why there are none, as when the app couldn't start it."""
    if started["run_id"] is None:
        return COULDNT_START.format(reason=started["text"])
    run = waiting.wait_for(copilot_pass, started["run_id"])
    return figures_of(waiting.how_it_went(copilot_pass, run))


def check(copilot_pass: str, started: ActionResult) -> str:
    """Check the three criteria with the evaluation the app started for them, given
    as what came of starting it, and give the answer."""
    objective = app_api.get_settings(copilot_pass)["current"]["objectives"]["accuracy"]
    figures = evaluated(copilot_pass, started)
    over = app_api.count_payouts_over_limit(copilot_pass)
    return answer(rows(figures, objective, over))
