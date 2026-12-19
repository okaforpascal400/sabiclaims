"""The Guest Reviewer, the live site's demo login: a view-only handler who may read
everything a handler reads, and is refused anything that would change data or
start the agent's work, whether signed in with Supabase or with a demo pass."""

import pytest

from backend.dependencies import READS, VIEW_ONLY
from backend.tests.claim_requests import decide, start
from backend.tests.gates import HANDLER_OPERATIONS, SHARED_READS
from backend.tests.rows import everything_recorded
from backend.tests.sign_in import DANA, GUEST, demo_pass_headers, signed_in

REFUSED = VIEW_ONLY.format(name="Guest Reviewer")
CHANGES = {
    name: operation
    for name, operation in HANDLER_OPERATIONS.items()
    if operation[0] not in READS
}
# The shared reads a handler can make with nothing started, so not a run's.
QUEUE_READS = {
    name: path for name, path in SHARED_READS.items() if "{run_id}" not in path
}
LOOKS = {
    name: operation
    for name, operation in HANDLER_OPERATIONS.items()
    if operation[0] in READS
}


@pytest.fixture(params=["supabase", "demo pass"])
def as_guest(request, monkeypatch) -> dict[str, str]:
    """The headers of the guest's request, signed in either way."""
    if request.param == "supabase":
        return signed_in(GUEST)
    return demo_pass_headers(monkeypatch)


def test_the_guest_is_a_view_only_handler(client, as_guest):
    me = client.get("/api/me", headers=as_guest).json()
    assert (me["name"], me["view_only"], me["can_approve_over_limit"]) == (
        "Guest Reviewer",
        True,
        False,
    )
    dana = client.get("/api/me", headers=signed_in(DANA)).json()
    assert dana["view_only"] is False


@pytest.mark.parametrize("operation", CHANGES.values(), ids=CHANGES.keys())
def test_the_guest_is_refused_every_change_and_nothing_happens(
    client, agent_calls, as_guest, operation
):
    """Every operation that changes data or starts work, the senior ones too, is
    refused with the same answer before anything is read or written."""
    start(client, "CLM-1002")
    decide(client, "CLM-1002", "approve", 1350.0)
    method, path, body = operation
    before = everything_recorded()
    response = client.request(method, path, json=body, headers=as_guest)
    assert response.status_code == 403
    assert response.json()["detail"] == REFUSED
    assert everything_recorded() == before
    assert agent_calls == []


@pytest.mark.parametrize(("method", "path", "body"), LOOKS.values(), ids=LOOKS.keys())
def test_the_guest_reads_what_any_handler_reads(client, as_guest, method, path, body):
    guest = client.request(method, path, json=body, headers=as_guest)
    dana = client.request(method, path, json=body, headers=signed_in(DANA))
    assert guest.status_code == dana.status_code
    assert guest.status_code != 403


@pytest.mark.parametrize("path", QUEUE_READS.values(), ids=QUEUE_READS.keys())
def test_the_guest_reads_the_queue_and_its_claims(client, as_guest, path):
    assert client.get(path, headers=as_guest).status_code == 200


def test_the_refusal_comes_before_the_senior_check(client, as_guest):
    """A sign-off over the limit is refused for being a demo login, not for the
    limit, so the guest reads one reason for every refusal."""
    start(client, "CLM-1002")
    decide(client, "CLM-1002", "approve", 1350.0)
    refused = client.post("/api/claims/CLM-1002/sign-off", headers=as_guest)
    assert (refused.status_code, refused.json()["detail"]) == (403, REFUSED)
