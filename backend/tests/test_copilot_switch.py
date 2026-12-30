"""Whether the Copilot is on where it runs beside the agent on Cloud Run: a message
to it is refused, and nothing recorded, while the agent's service keeps no copy
running or when Google can't say; and the answer is kept for 30 seconds. Google is a
stand-in."""

from types import SimpleNamespace

import httpx
import pytest

from backend import copilot_switch, google_account
from backend.copilot_switch import NOT_KNOWN, OFF
from backend.tests.copilot_requests import (
    answer,
    latest,
    list_conversations,
    send_message,
    start_conversation,
    started,
)

AGENT = "projects/a-project/locations/europe-west3/services/the-agent"
ON = {"template": {"scaling": {"minInstanceCount": 1, "maxInstanceCount": 1}}}
SCALED_TO_ZERO = {"template": {"scaling": {"maxInstanceCount": 1}}}


@pytest.fixture
def google(monkeypatch):
    """Stand in for Google: the metadata server's token, then the service as each
    test says it is, keeping every read of it, on a clock the test moves."""
    stand_in = SimpleNamespace(service=ON, status=200, reads=[], now=1000.0)

    def respond(request):
        if request.url.host == "metadata.google.internal":
            assert request.headers["Metadata-Flavor"] == "Google"
            return httpx.Response(200, json={"access_token": "a-token"})
        assert request.headers["Authorization"] == "Bearer a-token"
        stand_in.reads.append(str(request.url))
        return httpx.Response(stand_in.status, json=stand_in.service)

    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(google_account, "google", client)
    monkeypatch.setattr(copilot_switch, "last_read", copilot_switch.LastRead())
    clock = SimpleNamespace(monotonic=lambda: stand_in.now)
    monkeypatch.setattr(copilot_switch, "time", clock)
    monkeypatch.setenv(copilot_switch.SERVICE, AGENT)
    return stand_in


def refusal(response):
    return response.status_code, response.json()["detail"]


def test_a_message_goes_through_while_the_agent_is_on(dashboard, google):
    assert start_conversation(dashboard).status_code == 202
    assert google.reads == [f"https://run.googleapis.com/v2/{AGENT}"]


@pytest.mark.parametrize("service", [SCALED_TO_ZERO, {"template": {}}])
def test_a_first_message_is_refused_and_not_recorded_while_its_off(
    dashboard, google, copilot_calls, service
):
    google.service = service
    assert refusal(start_conversation(dashboard)) == (503, OFF)
    assert list_conversations(dashboard).json() == []
    assert copilot_calls == []


def test_a_message_or_an_answer_in_a_conversation_is_refused_while_its_off(
    dashboard, google, copilot_calls
):
    conversation = started(dashboard)
    conversation_id = conversation["conversation_id"]
    google.service = SCALED_TO_ZERO
    google.now += 30
    assert refusal(send_message(dashboard, conversation_id)) == (503, OFF)
    turn_id = latest(conversation)["turn_id"]
    assert refusal(answer(dashboard, conversation_id, turn_id)) == (503, OFF)
    assert len(copilot_calls) == 1


def test_the_answer_is_kept_for_30_seconds(dashboard, google):
    started(dashboard)
    google.service = SCALED_TO_ZERO
    google.now += 29
    assert start_conversation(dashboard).status_code == 202
    assert len(google.reads) == 1
    google.now += 1
    assert refusal(start_conversation(dashboard)) == (503, OFF)
    assert len(google.reads) == 2


def test_when_google_cant_say_a_message_is_refused_and_the_next_asks_again(
    dashboard, google, copilot_calls
):
    google.status = 403
    assert refusal(start_conversation(dashboard)) == (503, NOT_KNOWN)
    assert copilot_calls == []
    google.status = 200
    assert start_conversation(dashboard).status_code == 202


def test_out_of_reach_a_message_is_refused(dashboard, google, monkeypatch):
    def unreachable(request):
        raise httpx.ConnectError("No route to Google")

    client = httpx.Client(transport=httpx.MockTransport(unreachable))
    monkeypatch.setattr(google_account, "google", client)
    assert refusal(start_conversation(dashboard)) == (503, NOT_KNOWN)


def test_without_the_setting_google_is_never_asked(dashboard, google, monkeypatch):
    monkeypatch.delenv(copilot_switch.SERVICE)
    google.service = SCALED_TO_ZERO
    assert start_conversation(dashboard).status_code == 202
    assert google.reads == []
