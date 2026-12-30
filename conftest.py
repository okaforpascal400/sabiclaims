"""Fixtures for the backend's and the agent's tests."""

import json
import os
import shutil
from types import SimpleNamespace

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from openrouter import OpenRouter

from agent import identity
from agent.direct import CONTEXT_URL
from agent.gateway import GATEWAY_URL
from agent.memory import MEMORY_ID
from backend import (
    agent_service,
    auth,
    copilot_service,
    copilot_switch,
    demo_copilot,
    demo_pass,
    judge,
    whatsapp,
    whatsapp_settings,
)
from backend.dashboard import DashboardFiles
from backend.dashboard import mount as dashboard_mount
from backend.database import engine, seed
from backend.dependencies import API_KEY_HEADER
from backend.main import app
from backend.tests.dashboard_build import stand_in_build
from backend.tests.intake_requests import TEST_INTAKE_KEY
from backend.tests.judging import JUDGE_URL, answer
from backend.tests.sign_in import PUBLIC_KEYS, SUPABASE_URL, TEST_SIGNING
from backend.tests.whatsapp_requests import CLOUD_API, MetaStandIn

# The agent's API key in the tests, which the backend and the agent share.
TEST_KEY = "test-agent-key-0123456789abcdefghijklmnop"


def use_sqlite(monkeypatch, path):
    """Point the backend at a SQLite file, never Postgres, on the default model."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("MODEL_NAME", raising=False)
    monkeypatch.setenv("UNDERCOVER_DB", str(path))


@pytest.fixture(scope="session")
def seeded(tmp_path_factory):
    """A SQLite database seeded once for the whole session."""
    path = tmp_path_factory.mktemp("seeded") / "undercover.db"
    with pytest.MonkeyPatch.context() as monkeypatch:
        use_sqlite(monkeypatch, path)
        seed(engine())
    return path


@pytest.fixture(autouse=True)
def database(seeded, tmp_path, monkeypatch):
    """Give every test its own copy of the session's seeded SQLite database, which
    is quicker than seeding each time."""
    path = tmp_path / "undercover.db"
    use_sqlite(monkeypatch, path)
    shutil.copyfile(seeded, path)
    return path


@pytest.fixture(autouse=True)
def no_aws(tmp_path, monkeypatch):
    """Keep every test away from AWS, a Gateway and the servers running on the
    laptop: no Gateway, context layer, memory, Copilot or runtime from the
    environment, never as if on AgentCore Runtime, and stand-in AWS credentials and
    a region in place of the AWS CLI's."""
    ours = (
        GATEWAY_URL,
        CONTEXT_URL,
        MEMORY_ID,
        agent_service.AGENT,
        agent_service.RUNTIME,
        copilot_service.COPILOT,
        copilot_service.RUNTIME,
        copilot_switch.SERVICE,
        demo_copilot.COPILOT,
        demo_copilot.QUEUE,
        demo_copilot.QUEUE_ACCOUNT,
    )
    on_runtime = [name for name in os.environ if name.startswith(identity.PREFIX)]
    for name in (*ours, *on_runtime, "AWS_PROFILE", "AWS_SESSION_TOKEN", "AWS_REGION"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test-access-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test-secret-key")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "aws-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "aws-credentials"))


@pytest.fixture(autouse=True)
def agent_key(monkeypatch):
    """Give the backend and the agent the same API key in every test."""
    monkeypatch.setenv("UNDERCOVER_API_KEY", TEST_KEY)
    return TEST_KEY


@pytest.fixture(autouse=True)
def intake_key(monkeypatch):
    """Give the backend and the intake side the same key in every test, and no
    WhatsApp settings, so the phone simulator is on."""
    monkeypatch.setenv("UNDERCOVER_INTAKE_KEY", TEST_INTAKE_KEY)
    for name in whatsapp_settings.SETTINGS:
        monkeypatch.delenv(name, raising=False)
    return TEST_INTAKE_KEY


@pytest.fixture
def cloud_api(monkeypatch):
    """Set all four WhatsApp settings, so the app talks to Meta and the phone
    simulator is off."""
    for name, value in CLOUD_API.items():
        monkeypatch.setenv(name, value)


@pytest.fixture(autouse=True)
def meta(monkeypatch):
    """Stand in for Meta's Graph API, keeping every request the app sends it."""
    stand_in = MetaStandIn()
    client = httpx.Client(
        base_url=whatsapp.GRAPH_API, transport=httpx.MockTransport(stand_in)
    )
    monkeypatch.setattr(whatsapp, "meta", client)
    return stand_in


@pytest.fixture(autouse=True)
def supabase_keys(monkeypatch):
    """Check sign-ins against the tests' own public key, in place of fetching
    Supabase's."""
    monkeypatch.setenv("VITE_SUPABASE_URL", SUPABASE_URL)
    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", lambda _: PUBLIC_KEYS)
    auth.public_keys.cache_clear()


@pytest.fixture
def judge_answers(monkeypatch):
    """Answer the judge's calls with a handler of the test's own, in place of
    OpenRouter's Decisions endpoint, at the tests' own address."""
    monkeypatch.setattr(judge, "JUDGE_URL", JUDGE_URL)

    def answer_with(handler):
        transport = httpx.MockTransport(handler)
        # With both clients its own, the SDK closes neither when the stand-in is
        # collected; closing an async client it made runs asyncio.run, which
        # takes the main thread's event loop away from the Lambda handler.
        stand_in = OpenRouter(
            api_key="test-key",
            client=httpx.Client(transport=transport),
            async_client=httpx.AsyncClient(transport=transport),
        )
        monkeypatch.setattr(judge, "client", lambda: stand_in)

    return answer_with


@pytest.fixture(autouse=True)
def judged(judge_answers):
    """Stand in for the judge, grading every explanation a B, and keep the body of
    each request to it."""
    requests: list[dict] = []

    def grade(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(200, json=answer())

    judge_answers(grade)
    return requests


@pytest.fixture
def agent_answers(monkeypatch):
    """Answer the backend's calls to the agent on the laptop with a handler of the
    test's own, in place of the agent."""

    def answer_with(handler):
        transport = httpx.MockTransport(handler)
        monkeypatch.setattr(agent_service, "agent", httpx.Client(transport=transport))

    return answer_with


@pytest.fixture(autouse=True)
def agent_calls(agent_answers):
    """Stand in for the agent on the laptop, taking the work each payload asks for
    and keeping the payload."""
    calls: list[object] = []

    def accept(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={"accepted": True})

    agent_answers(accept)
    return calls


@pytest.fixture
def copilot_answers(monkeypatch):
    """Answer the backend's calls to the Copilot on the laptop with a handler of
    the test's own, in place of the Copilot."""

    def answer_with(handler):
        transport = httpx.MockTransport(handler)
        monkeypatch.setattr(
            copilot_service, "copilot", httpx.Client(transport=transport)
        )

    return answer_with


@pytest.fixture(autouse=True)
def copilot_calls(copilot_answers):
    """Stand in for the Copilot on the laptop, taking each turn and answer the
    payload asks for and keeping the payload."""
    calls: list[object] = []

    def accept(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={"accepted": True})

    copilot_answers(accept)
    return calls


@pytest.fixture
def demo_calls(monkeypatch):
    """Give the demo a Copilot, a stand-in on the laptop that takes each turn at once
    and keeps its payload, and the app a secret to sign demo passes with."""
    monkeypatch.setenv(demo_pass.SIGNING_SETTING, TEST_SIGNING)
    monkeypatch.setenv(demo_copilot.COPILOT, "http://demo-copilot.test")
    calls: list[dict] = []

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/ping":
            calls.append(json.loads(request.content))
        return httpx.Response(200, json={})

    client = httpx.Client(transport=httpx.MockTransport(answer))
    monkeypatch.setattr(demo_copilot, "copilot", client)
    at_once = SimpleNamespace(submit=lambda work, *inputs: work(*inputs))
    monkeypatch.setattr(demo_copilot, "callers", at_once)
    return calls


@pytest.fixture
def client(database):
    """The backend, called as the agent's side calls it, with the agent's key. Each
    client stays open for the test, so its requests share one event loop rather
    than starting a thread and a loop for each."""
    with TestClient(app, headers={API_KEY_HEADER: TEST_KEY}) as caller:
        yield caller


@pytest.fixture
def dashboard(database):
    """The backend, called as a handler's browser calls it, with no key, open for
    the test like the agent's side."""
    with TestClient(app) as caller:
        yield caller


@pytest.fixture
def build(tmp_path, monkeypatch):
    """Serve a stand-in for the dashboard's build in place of dashboard/dist."""
    folder = stand_in_build(tmp_path / "dist")
    monkeypatch.setattr(dashboard_mount, "app", DashboardFiles(directory=folder))
    return folder


@pytest.fixture
def no_build(tmp_path, monkeypatch):
    """Serve no build, as when dashboard/dist hasn't been built."""
    unbuilt = DashboardFiles(directory=tmp_path / "dist", check_dir=False)
    monkeypatch.setattr(dashboard_mount, "app", unbuilt)
