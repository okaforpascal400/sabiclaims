"""The Copilot's pass, in place of the handler's sign-in: it reads what its handler
reads, in its own conversation only, records its own turn and does nothing else. No
route that changes something takes it, a new one included, and nobody else can write
the Copilot's records."""

import re
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from sqlalchemy import update

from backend import copilot_pass
from backend.copilot_pass import ALGORITHM, ISSUER, KEY_ID, LAPTOP_KEY, NoKey, Pass
from backend.database import engine, handlers
from backend.dependencies import (
    ANOTHER_CONVERSATION,
    API_KEY_HEADER,
    NOT_A_DEMO,
    NOT_THE_COPILOTS,
    ONLY_LOOKS_UP,
    ONLY_THE_COPILOTS,
    READS,
)
from backend.main import app
from backend.tests.claim_requests import held
from backend.tests.copilot_requests import (
    CONVERSATIONS,
    TURNS,
    conversation_of,
    latest,
    list_conversations,
    pass_in,
    start_conversation,
    started,
)
from backend.tests.gates import (
    COPILOT_OPERATIONS,
    HANDLER_OPERATIONS,
    OPEN,
    PROPOSING,
)
from backend.tests.rows import everything_recorded
from backend.tests.sign_in import (
    DANA,
    GUEST,
    MARCUS,
    bearer,
    demo_pass_headers,
    signed_in,
)

DANAS = Pass("HND-01", "conversation-1")
A_VISITORS = Pass("HND-04", "conversation-1", "visitor-1")
# Every route that changes something but the Copilot's own records and those open to
# anyone, read from the app itself, so one added later is here too.
CHANGES = [
    pytest.param(method.upper(), re.sub(r"{\w+}", "1", path), id=name)
    for path, methods in app.openapi()["paths"].items()
    for method, operation in methods.items()
    if (name := operation["operationId"]) not in OPEN | set(COPILOT_OPERATIONS)
    and method.upper() not in READS
]


def claims_of(**changes):
    """The claims of a pass of Dana's, with some changed."""
    issued = datetime.now(UTC)
    return {
        "iss": ISSUER,
        "sub": "HND-01",
        "conversation": "conversation-1",
        "iat": issued,
        "exp": issued + timedelta(minutes=5),
    } | changes


def signed(claims, key=LAPTOP_KEY):
    return jwt.encode(claims, key, algorithm=ALGORITHM, headers={"kid": KEY_ID})


@pytest.mark.parametrize(("method", "path"), CHANGES)
def test_a_pass_is_refused_every_change(client, dashboard, agent_calls, method, path):
    """Even with a claim held for sign-off and Dana's pass, who may sign it off."""
    held(client, "CLM-1003", 3750.0)
    before = everything_recorded()
    refused = dashboard.request(method, path, headers=pass_in("conversation-1"))
    assert refused.status_code in {401, 403}
    assert everything_recorded() == before
    assert agent_calls == []


@pytest.mark.parametrize(("method", "path"), CHANGES)
def test_a_visitors_pass_is_refused_every_change(dashboard, agent_calls, method, path):
    before = everything_recorded()
    headers = bearer(copilot_pass.issue(A_VISITORS))
    refused = dashboard.request(method, path, headers=headers)
    assert refused.status_code in {401, 403}
    assert everything_recorded() == before
    assert agent_calls == []


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [operation for operation in HANDLER_OPERATIONS.values() if operation[0] != "GET"],
)
def test_a_handlers_change_with_a_body_it_would_accept_is_refused_a_pass(
    dashboard, method, path, body
):
    headers = pass_in("conversation-1")
    refused = dashboard.request(method, path, json=body, headers=headers)
    assert (refused.status_code, refused.json()["detail"]) == (403, NOT_THE_COPILOTS)


@pytest.fixture(params=["Dana", "the guest", "a demo pass", "the agent"])
def not_the_copilot(request, agent_key, monkeypatch):
    """The headers of someone who isn't the Copilot: a handler, the guest signed in
    either way, or the agent's side with its key beside a pass."""
    match request.param:
        case "Dana":
            return signed_in(DANA)
        case "the guest":
            return signed_in(GUEST)
        case "a demo pass":
            return demo_pass_headers(monkeypatch)
    return pass_in("conversation-1") | {API_KEY_HEADER: agent_key}


@pytest.mark.parametrize(
    ("method", "path", "body"),
    COPILOT_OPERATIONS.values(),
    ids=COPILOT_OPERATIONS.keys(),
)
def test_only_a_pass_writes_the_copilots_records(
    dashboard, not_the_copilot, method, path, body
):
    refused = dashboard.request(method, path, json=body, headers=not_the_copilot)
    assert (refused.status_code, refused.json()["detail"]) == (403, ONLY_THE_COPILOTS)


def test_a_pass_reads_what_its_handler_reads(dashboard):
    headers = pass_in("conversation-1", MARCUS)
    assert dashboard.get("/api/me", headers=headers).json()["email"] == MARCUS
    for path in ("/api/claims", "/api/settings", "/api/copilot/model"):
        assert dashboard.get(path, headers=headers).status_code == 200


def test_a_pass_reads_its_own_conversation_and_no_other(dashboard):
    own, other = started(dashboard), started(dashboard, "How did it go?")
    headers = pass_in(own["conversation_id"])
    path = f"{CONVERSATIONS}/{own['conversation_id']}"
    assert dashboard.get(path, headers=headers).status_code == 200
    for refused in (
        dashboard.get(f"{CONVERSATIONS}/{other['conversation_id']}", headers=headers),
        dashboard.get(CONVERSATIONS, headers=headers),
    ):
        assert (refused.status_code, refused.json()["detail"]) == (
            403,
            ANOTHER_CONVERSATION,
        )


def test_a_pass_records_no_turn_of_another_conversation(dashboard):
    own, other = started(dashboard), started(dashboard, "How did it go?")
    refused = dashboard.post(
        f"{TURNS}/{latest(other)['turn_id']}/failure",
        json={"reason": "It broke"},
        headers=pass_in(own["conversation_id"]),
    )
    assert refused.status_code == 404


@pytest.mark.parametrize(
    "token",
    [
        copilot_pass.issue(DANAS, datetime.now(UTC) - timedelta(minutes=41)),
        signed(claims_of(), "another-key-of-48-characters-that-we-never-used!!"),
        signed(claims_of(iss="undercover-demo")),
        signed(claims_of(sub="HND-99")),
        signed({k: v for k, v in claims_of().items() if k != "conversation"}),
    ],
    ids=["expired", "forged", "another issuer", "nobody", "no conversation"],
)
def test_a_pass_that_isnt_valid_opens_nothing(dashboard, token):
    assert dashboard.get("/api/claims", headers=bearer(token)).status_code == 401
    path = f"{TURNS}/turn-1/pause"
    assert dashboard.post(path, headers=bearer(token)).status_code == 401


def test_a_pass_outlives_the_longest_turn():
    given = copilot_pass.issue(DANAS, datetime.now(UTC) - timedelta(minutes=39))
    assert copilot_pass.read(given) == DANAS


def test_a_view_only_handlers_pass_records_nothing(dashboard):
    """The guest gets no pass, and one made for them would be refused all the same."""
    conversation = started(dashboard)
    headers = pass_in(conversation["conversation_id"])
    with engine().begin() as db:
        db.execute(
            update(handlers).where(handlers.c.email == DANA).values(view_only=True)
        )
    path = f"{TURNS}/{latest(conversation)['turn_id']}/failure"
    refused = dashboard.post(path, json={"reason": "It broke"}, headers=headers)
    assert refused.status_code == 403


@pytest.mark.parametrize("operation", sorted(PROPOSING))
def test_a_visitors_pass_proposes_nothing(dashboard, operation):
    method, path, body = COPILOT_OPERATIONS[operation]
    headers = bearer(copilot_pass.issue(A_VISITORS))
    refused = dashboard.request(method, path, json=body, headers=headers)
    assert (refused.status_code, refused.json()["detail"]) == (403, ONLY_LOOKS_UP)


def test_a_visitors_pass_for_anyone_but_the_guest_opens_nothing(dashboard):
    headers = bearer(copilot_pass.issue(DANAS._replace(visitor_id="visitor-1")))
    refused = dashboard.get("/api/claims", headers=headers)
    assert (refused.status_code, refused.json()["detail"]) == (403, NOT_A_DEMO)


@pytest.mark.parametrize("setting", ["K_SERVICE", "AWS_LAMBDA_FUNCTION_NAME"])
@pytest.mark.parametrize("key", [None, "too-short"])
def test_deployed_with_no_key_there_is_no_pass(monkeypatch, setting, key):
    monkeypatch.setenv(setting, "undercover-backend")
    if key:
        monkeypatch.setenv(copilot_pass.SIGNING_SETTING, key)
    with pytest.raises(NoKey):
        copilot_pass.issue(DANAS)


def test_with_no_key_a_message_is_refused_and_nothing_kept(
    dashboard, copilot_calls, monkeypatch
):
    monkeypatch.setenv(copilot_pass.SIGNING_SETTING, "too-short")
    refused = start_conversation(dashboard)
    assert refused.status_code == 503
    assert "isn't set up" in refused.json()["detail"]
    assert copilot_calls == []
    monkeypatch.delenv(copilot_pass.SIGNING_SETTING)
    assert list_conversations(dashboard).json() == []


def test_a_key_that_is_set_signs_the_passes(dashboard, copilot_calls, monkeypatch):
    key = "the-tests-own-copilot-pass-signing-of-48-chars!!"
    monkeypatch.setenv(copilot_pass.SIGNING_SETTING, key)
    conversation = started(dashboard)
    given = copilot_calls[0]["copilot_pass"]
    assert jwt.decode(given, key, algorithms=[ALGORITHM])["sub"] == "HND-01"
    assert conversation_of(dashboard, conversation["conversation_id"]).is_success
