"""The agent's route to the Copilot, for where only the agent's port is open: it
needs the agent's key, passes the body on without it, and gives back the Copilot's
answer; and the app, the agent and the Copilot work a turn through it."""

import httpx
import pytest
from starlette.testclient import TestClient

from agent import entrypoint, forwarding
from agent.tests.copilot_driver import Copilot, ended
from agent.tests.invoking import ACCEPTED, HEALTH, key_headers
from agent.tests.local_server import serving
from agent.tests.stubs import stub
from backend import copilot_service, runtime_calls
from backend.tests.copilot_requests import started

PATH = "/copilot/invocations"


@pytest.fixture
def the_copilot(monkeypatch):
    """Answer what the route passes on with a handler of the test's own, in place of
    the Copilot, keeping each request."""
    passed_on = []

    def answer_with(handler):
        def answer(request):
            passed_on.append(request)
            return handler(request)

        client = httpx.Client(transport=httpx.MockTransport(answer))
        monkeypatch.setattr(forwarding, "copilot", client)
        return passed_on

    return answer_with


@pytest.fixture
def agent():
    with TestClient(entrypoint.app) as client:
        yield client


def test_with_the_key_the_body_is_passed_on_without_it(agent, the_copilot, agent_key):
    passed_on = the_copilot(lambda _: httpx.Response(200, json=ACCEPTED))
    body = b'{"operation": "health",  "extra": 1}'
    answer = agent.post(PATH, content=body, headers=key_headers())
    assert (answer.status_code, answer.json()) == (200, ACCEPTED)
    [request] = passed_on
    assert str(request.url) == "http://127.0.0.1:8081/invocations"
    assert request.content == body
    assert "authorization" not in request.headers
    assert agent_key not in str(request.headers.raw)


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer a-wrong-key"}])
def test_without_the_right_key_nothing_is_passed_on(agent, the_copilot, headers):
    passed_on = the_copilot(lambda _: httpx.Response(200, json=ACCEPTED))
    refused = agent.post(PATH, json=HEALTH, headers=headers)
    assert (refused.status_code, refused.text) == (401, entrypoint.NEEDS_THE_KEY)
    assert passed_on == []


def test_the_copilots_own_refusal_comes_back_as_it_is(agent, the_copilot):
    error = {"error": "The payload names no operation"}
    the_copilot(lambda _: httpx.Response(400, json=error))
    answer = agent.post(PATH, json={}, headers=key_headers())
    assert (answer.status_code, answer.json()) == (400, error)


def test_a_copilot_that_isnt_running_answers_503(agent, the_copilot):
    def unreachable(request):
        raise httpx.ConnectError("Connection refused")

    the_copilot(unreachable)
    answer = agent.post(PATH, json=HEALTH, headers=key_headers())
    assert answer.status_code == 503
    assert answer.json() == {"error": forwarding.NOT_RUNNING}


def test_an_answer_lost_once_the_copilot_has_the_body_answers_504(agent, the_copilot):
    def cut_off(request):
        raise httpx.RemoteProtocolError("Server disconnected")

    the_copilot(cut_off)
    answer = agent.post(PATH, json=HEALTH, headers=key_headers())
    assert answer.status_code == 504


def test_the_route_outwaits_the_app_so_a_slow_copilot_may_have_started():
    assert forwarding.copilot.timeout.read == forwarding.TIMEOUT
    assert forwarding.TIMEOUT > runtime_calls.LAPTOP_TIMEOUT


def test_a_turn_goes_from_the_app_through_the_agent_to_the_copilot(
    copilot: Copilot, copilot_app, monkeypatch
):
    monkeypatch.setattr(copilot_service, "copilot", httpx.Client())
    copilot.model = stub("Nothing needs you.")
    with (
        serving(copilot_app().module.app) as beside,
        serving(entrypoint.app) as the_agent,
    ):
        monkeypatch.setattr(forwarding, "COPILOT", f"{beside}/invocations")
        monkeypatch.setenv(copilot_service.COPILOT, f"{the_agent}/copilot")
        conversation_id = started(copilot.dashboard)["conversation_id"]
        turn = ended(copilot.dashboard, conversation_id)
    assert turn["answer"] == "Nothing needs you."
