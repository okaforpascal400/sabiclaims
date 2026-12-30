"""A change to some of our settings, as the Copilot proposes one: the whole set of
values with the change made, checked as the Settings page's are, and each setting's
value now and after, named and worded as that page shows them."""

from collections.abc import Callable
from typing import Any, NamedTuple

from fastapi import HTTPException
from pydantic import ValidationError

from backend.models import Fact, SettingChange, SettingName, SettingsValues
from backend.money import dollars

NOTHING_CHANGES = "The settings already have those values"
NOT_ALLOWED = "{name} can't be {value:g}: {problem}"


def share(value: float) -> str:
    """A share as a percentage to a tenth, such as 60%."""
    return f"{round(value * 100, 1):g}%"


def grade(value: float) -> str:
    return f"{value:.2f} of 3"


def count(value: float) -> str:
    return f"{value:g}"


class Shown(NamedTuple):
    """How a setting reads: its name on its own, and its value."""

    name: str
    worded: Callable[[float], str]


SETTINGS: dict[SettingName, Shown] = {
    SettingName.APPROVAL_LIMIT: Shown("Approval limit", dollars),
    SettingName.ACCURACY_OBJECTIVE: Shown("Accuracy objective", share),
    SettingName.GRADE_OBJECTIVE: Shown("Grade objective", grade),
    SettingName.ACCURACY_NOISE: Shown("Noise on accuracy", share),
    SettingName.GRADE_NOISE: Shown("Noise on grade", grade),
    SettingName.COST_NOISE: Shown("Noise on model cost per claim", share),
    SettingName.TIME_NOISE: Shown("Noise on time per claim", share),
    SettingName.ACCURACY_TOLERANCE: Shown("Tolerance on accuracy", share),
    SettingName.GRADE_TOLERANCE: Shown("Tolerance on grade", grade),
    SettingName.COST_TOLERANCE: Shown("Tolerance on model cost per claim", share),
    SettingName.TIME_TOLERANCE: Shown("Tolerance on time per claim", share),
    SettingName.SPENDING_LIMIT: Shown("Spending limit for each round", dollars),
    SettingName.AGENTS: Shown("Claim agents at once", count),
}


def value_of(values: SettingsValues, setting: SettingName) -> float:
    """A setting's value, found by its place."""
    found: Any = values
    for part in setting.split("."):
        found = getattr(found, part)
    return found


def changed(current: SettingsValues, changes: list[SettingChange]) -> SettingsValues:
    """The settings with the changes made, or raise a 422 for a value the Settings
    page wouldn't take, or a 409 when nothing would change."""
    values = SettingsValues(
        **current.model_dump(include=set(SettingsValues.model_fields))
    )
    for change in changes:
        record = values.model_dump()
        *groups, name = change.setting.split(".")
        holder = record
        for group in groups:
            holder = holder[group]
        holder[name] = change.value
        try:
            values = SettingsValues.model_validate(record)
        except ValidationError as error:
            problem = error.errors()[0]["msg"].lower()
            shown = SETTINGS[change.setting].name
            detail = NOT_ALLOWED.format(name=shown, value=change.value, problem=problem)
            raise HTTPException(422, detail) from error
    if not facts(current, values):
        raise HTTPException(409, NOTHING_CHANGES)
    return values


def facts(before: SettingsValues, after: SettingsValues) -> list[Fact]:
    """Each setting that differs, with its value now and after."""
    return [
        Fact(
            label=shown.name,
            value=f"{shown.worded(value_of(before, setting))} now, "
            f"{shown.worded(value_of(after, setting))} after",
        )
        for setting, shown in SETTINGS.items()
        if value_of(before, setting) != value_of(after, setting)
    ]
