"""The WhatsApp settings: with all four set, the app uses Meta's Cloud API and the
phone simulator is off; with none, the simulator is on; with some, the app refuses
to start and says which are missing. This is the one place that reads them."""

import os
from dataclasses import dataclass, field

# In the order CloudApi takes them.
SETTINGS = (
    "WHATSAPP_ACCESS_TOKEN",
    "WHATSAPP_PHONE_NUMBER_ID",
    "WHATSAPP_APP_SECRET",
    "WHATSAPP_VERIFY_TOKEN",
)
INCOMPLETE = "The WhatsApp settings are incomplete: {missing} {verb} missing"


class Incomplete(RuntimeError):
    """Some of the WhatsApp settings are set, but not all."""


@dataclass(frozen=True)
class CloudApi:
    """What the app needs to use Meta's Cloud API."""

    access_token: str = field(repr=False)
    phone_number_id: str
    app_secret: str = field(repr=False)
    verify_token: str = field(repr=False)


def listed(names: list[str]) -> str:
    """Names in a sentence: A, B and C."""
    return ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else names[0]


def cloud_api() -> CloudApi | None:
    """The Cloud API's settings when all four are set, or none when none are, read
    now. Raise Incomplete, naming the missing ones, when only some are."""
    values = [os.getenv(name, "") for name in SETTINGS]
    if not any(values):
        return None
    missing = [name for name, value in zip(SETTINGS, values, strict=True) if not value]
    if missing:
        verb = "is" if len(missing) == 1 else "are"
        raise Incomplete(INCOMPLETE.format(missing=listed(missing), verb=verb))
    return CloudApi(*values)


def simulator_on() -> bool:
    """Say whether the phone simulator is on: when no WhatsApp settings are set."""
    return cloud_api() is None
