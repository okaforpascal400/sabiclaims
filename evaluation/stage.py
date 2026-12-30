"""Where a scenario is played: a throwaway seeded SQLite database, the backend in this
process, the real context layer on a local port, and stand-ins for the agent and for
Supabase's sign-in. Only the Copilot's model is real. Nothing here can reach the
laptop's database, the live one, WhatsApp or AWS, whose settings are all taken out of
the process first."""

import json
import os
import secrets
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from agent import connection
from agent.copilot import demo, memory
from agent.direct import CONTEXT_URL
from agent.tests.copilot_driver import Copilot
from agent.tests.demo_driver import Demo
from agent.tests.local_server import serving
from backend import (
    agent_service,
    auth,
    copilot_service,
    demo_copilot,
    demo_pass,
)
from backend.database import engine, seed
from backend.dependencies import API_KEY_HEADER
from backend.main import app
from backend.tests.intake_requests import TEST_INTAKE_KEY
from backend.tests.sign_in import PUBLIC_KEYS, SUPABASE_URL
from context.server import build_server

MODEL_KEY = "OPENROUTER_API_KEY"
# All an evaluation keeps of its environment: what Python and Windows need, and the
# key to the model.
KEPT = {
    *("PATH", "PATHEXT", "SYSTEMROOT", "COMSPEC", "TEMP", "TMP", "TMPDIR"),
    *("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "VIRTUAL_ENV"),
    MODEL_KEY,
}
AGENT_KEY = "evaluation-agent-key-0123456789abcdefghijkl"


def keep_only_the_model() -> None:
    """Take every other setting out of this process, such as the database's address
    and WhatsApp's, so the processes it starts have none of them either."""
    for name in list(os.environ):
        if name.upper() not in KEPT:
            del os.environ[name]


@dataclass
class Stage:
    """The app a scenario is played on: as the agent's side calls it, as a browser
    does, the Copilot behind it, the demo's, and the work the app asked the agent
    for."""

    client: TestClient
    dashboard: TestClient
    copilot: Copilot
    demo: Demo
    agent_calls: list[dict[str, Any]]

    def turns_taken(self) -> list[dict[str, Any]]:
        """Every turn so far, the handlers' and then the visitors'."""
        return [*self.copilot.turns_taken(), *self.demo.turns]

    def notes(self, handler_id: str = "HND-01") -> list[str]:
        """What the Copilot remembers of a handler."""
        return [
            note["text"] for note in memory.notes_of(self.copilot.store, handler_id)
        ]


@cache
def seeded() -> Path:
    """A SQLite database seeded once in this process, for each stage to copy."""
    path = Path(tempfile.mkdtemp(prefix="copilot-evaluation-")) / "seeded.db"
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("UNDERCOVER_DB", str(path))
        check_throwaway()
        seed(engine())
    return path


def check_throwaway() -> None:
    """Refuse to go on with any database but a SQLite file."""
    if engine().dialect.name != "sqlite":
        raise RuntimeError("The evaluation only runs on a throwaway SQLite database")


def taking(payloads: list[dict[str, Any]]) -> httpx.Client:
    """A client whose every request is taken and its payload kept, if it has one, in
    place of the agent or either Copilot."""

    def take(request: httpx.Request) -> httpx.Response:
        if request.content:
            payloads.append(json.loads(request.content))
        return httpx.Response(200, json={"accepted": True})

    return httpx.Client(transport=httpx.MockTransport(take))


@contextmanager
def stage() -> Iterator[Stage]:
    """Set a fresh stage, and put everything back after the block."""
    agent_calls: list[dict[str, Any]] = []
    payloads: list[dict[str, Any]] = []
    demo_payloads: list[dict[str, Any]] = []
    with (
        ExitStack() as after,
        pytest.MonkeyPatch.context() as patch,
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder,
    ):
        path = Path(folder) / "undercover.db"
        shutil.copyfile(seeded(), path)
        patch.setenv("UNDERCOVER_DB", str(path))
        check_throwaway()
        patch.setenv("UNDERCOVER_API_KEY", AGENT_KEY)
        patch.setenv("UNDERCOVER_INTAKE_KEY", TEST_INTAKE_KEY)
        patch.setenv("VITE_SUPABASE_URL", SUPABASE_URL)
        patch.setattr(jwt.PyJWKClient, "fetch_data", lambda _: PUBLIC_KEYS)
        auth.public_keys.cache_clear()
        patch.setattr(agent_service, "agent", taking(agent_calls))
        patch.setattr(copilot_service, "copilot", taking(payloads))
        # The demo's Copilot, on the same key to the model, asked at once.
        patch.setenv(demo.KEY, os.getenv(MODEL_KEY, ""))
        patch.setenv(demo_pass.SIGNING_SETTING, secrets.token_urlsafe(32))
        patch.setenv(demo_copilot.COPILOT, "http://demo-copilot.test")
        patch.setattr(demo_copilot, "copilot", taking(demo_payloads))
        at_once = SimpleNamespace(submit=lambda work, *inputs: work(*inputs))
        patch.setattr(demo_copilot, "callers", at_once)
        context = after.enter_context(serving(build_server().streamable_http_app()))
        patch.setenv(CONTEXT_URL, f"{context}/mcp")
        base = str(connection.backend.base_url)
        patch.setattr(
            connection, "backend", after.enter_context(TestClient(app, base_url=base))
        )
        client = after.enter_context(
            TestClient(app, headers={API_KEY_HEADER: AGENT_KEY})
        )
        dashboard = after.enter_context(TestClient(app))
        yield Stage(
            client,
            dashboard,
            Copilot(dashboard, payloads),
            Demo(dashboard, demo_payloads),
            agent_calls,
        )
