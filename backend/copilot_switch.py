"""Whether the Copilot is on, where it runs beside the agent on Cloud Run: it is off
while the agent's service keeps no copy running. A message to it then would wake a
copy that may be stopped partway through the turn, so the app refuses one first. The
service's minimum copies are read from the Cloud Run Admin API as the backend's own
account, and kept for a short while."""

import logging
import os
import time
from dataclasses import dataclass
from http import HTTPStatus

import httpx
from fastapi import HTTPException

# The agent's service by its full name, projects/.../locations/.../services/... Where
# it isn't set, as on the laptop, the Copilot is never off.
SERVICE = "UNDERCOVER_AGENT_SERVICE"
ADMIN_API = "https://run.googleapis.com/v2"
# Where Cloud Run tells a service about its own account.
ACCOUNT = (
    "http://metadata.google.internal/computeMetadata/v1/instance/"
    "service-accounts/default"
)
TIMEOUT = 5
KEPT_SECONDS = 30
OFF = "The Copilot is off. Turn the agent on to use it."
NOT_KNOWN = "The app can't tell whether the Copilot is on. Try again in a moment."

google = httpx.Client(timeout=TIMEOUT)
log = logging.getLogger(__name__)


@dataclass
class LastRead:
    """Whether the Copilot was on when last read, kept until its time runs out."""

    on: bool = False
    until: float = 0


last_read = LastRead()


def token() -> str:
    """An access token for the backend's own account."""
    response = google.get(f"{ACCOUNT}/token", headers={"Metadata-Flavor": "Google"})
    return response.raise_for_status().json()["access_token"]


def minimum_copies(service: str) -> int:
    """The copies the service keeps running, which the API leaves out when it's 0."""
    headers = {"Authorization": f"Bearer {token()}"}
    response = google.get(f"{ADMIN_API}/{service}", headers=headers)
    template = response.raise_for_status().json()["template"]
    return template.get("scaling", {}).get("minInstanceCount", 0)


def is_on(service: str) -> bool:
    """Say whether the service keeps a copy running, as read within the last
    KEPT_SECONDS."""
    if time.monotonic() >= last_read.until:
        last_read.on = minimum_copies(service) > 0
        last_read.until = time.monotonic() + KEPT_SECONDS
    return last_read.on


def check_on() -> None:
    """Refuse with a 503 while the Copilot is off, or when Google can't say, which
    is logged and asked again the next time."""
    service = os.getenv(SERVICE)
    if not service:
        return
    try:
        on = is_on(service)
    except (httpx.HTTPError, ValueError, KeyError) as error:
        log.warning("The agent's minimum copies weren't read: %r", error)
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, NOT_KNOWN) from error
    if not on:
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, OFF)
