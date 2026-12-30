"""The demo's own Copilot, as the app calls it. It works a turn within the request it's
asked in, so something has to hold that request open: on Cloud Run a Cloud Tasks queue,
which calls the private service as the queue's own account, and on the laptop a thread
of the app's. UNDERCOVER_DEMO_COPILOT names where it is, and without it the demo has no
Copilot."""

import base64
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus

import httpx

from backend import google_account
from backend.copilot_service import on_a_turn
from backend.runtime_calls import (
    INVOCATIONS,
    NEVER_SENT,
    MayHaveStarted,
    NotTaken,
    Payload,
    Wording,
)

COPILOT = "UNDERCOVER_DEMO_COPILOT"
# The queue by its full name, projects/.../locations/.../queues/..., and the account
# it calls the service as. Without a queue the app calls the Copilot itself.
QUEUE = "UNDERCOVER_DEMO_QUEUE"
QUEUE_ACCOUNT = "UNDERCOVER_DEMO_QUEUE_ACCOUNT"
TASKS_API = "https://cloudtasks.googleapis.com/v2"
# How long a turn may hold its request, with a cold start: longer than the demo's
# Copilot works on one.
TURN_SECONDS = 180
PING_SECONDS = 5
# As many turns at once as the queue sends.
AT_ONCE = 2
JSON = {"Content-Type": "application/json"}
NOT_REACHED = "The demo Copilot couldn't be reached. Please try again in a moment."
MAY_ANSWER = "The demo Copilot may still answer. Please look again in a moment."
WORDING = Wording(NOT_REACHED, NOT_REACHED, MAY_ANSWER)

log = logging.getLogger(__name__)
copilot = httpx.Client(timeout=TURN_SECONDS)
callers = ThreadPoolExecutor(max_workers=AT_ONCE, thread_name_prefix="demo-copilot")


def address() -> str | None:
    """Where the demo's Copilot is, or none when the demo has none."""
    return os.getenv(COPILOT) or None


def put_on_the_queue(queue: str, url: str, payload: Payload) -> None:
    """Put a turn on the queue, which calls the Copilot with it, signed as the queue's
    account. When the queue's answer is lost, the turn may be on it: raise
    MayHaveStarted, so the message still counts."""
    task = {
        "dispatchDeadline": f"{TURN_SECONDS}s",
        "httpRequest": {
            "httpMethod": "POST",
            "url": url + INVOCATIONS,
            "headers": JSON,
            "body": base64.b64encode(json.dumps(payload).encode()).decode(),
            "oidcToken": {
                "serviceAccountEmail": os.environ[QUEUE_ACCOUNT],
                "audience": url,
            },
        },
    }
    headers = google_account.signed()
    try:
        answer = google_account.google.post(
            f"{TASKS_API}/{queue}/tasks", json={"task": task}, headers=headers
        )
    except NEVER_SENT:
        raise
    except httpx.TransportError as error:  # sent, then timed out or cut off
        log.warning("The queue's answer was lost: %r", error)
        raise MayHaveStarted(WORDING) from error
    answer.raise_for_status()


def call(url: str, payload: Payload) -> None:
    """Call the Copilot on the laptop and wait while it works the turn, which tells
    the app how it ended itself."""
    try:
        copilot.post(url + INVOCATIONS, json=payload).raise_for_status()
    except httpx.HTTPError as error:
        log.warning("The demo's Copilot didn't work a turn: %r", error)


def take_turn(conversation_id: str, turn_id: str, the_pass: str) -> None:
    """Have the demo's Copilot answer a visitor's message, or raise NotTaken when it
    can't be asked, and MayHaveStarted when it may have been."""
    url = os.environ[COPILOT]
    payload = on_a_turn("take_turn", conversation_id, turn_id, the_pass)
    try:
        if queue := os.getenv(QUEUE):
            put_on_the_queue(queue, url, payload)
        else:
            copilot.get(f"{url}/ping", timeout=PING_SECONDS).raise_for_status()
            callers.submit(call, url, payload)
    except (httpx.HTTPError, ValueError, KeyError) as error:
        # Nothing of the task itself, which holds the pass.
        log.warning("The demo's Copilot wasn't asked: %r", error)
        raise NotTaken(HTTPStatus.SERVICE_UNAVAILABLE, WORDING.not_running) from error
