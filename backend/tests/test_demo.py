"""The demo pass: an open route issues a short-lived pass, signed with the backend's
own secret, that signs a visitor in as the view-only Guest Reviewer and nobody
else, with no Supabase sign-in."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from sqlalchemy import update

from backend import demo, demo_pass
from backend.database import engine, handlers
from backend.dependencies import NOT_A_DEMO, NOT_SIGNED_IN
from backend.tests.sign_in import DANA, TEST_SIGNING, bearer

OTHER_SIGNING = "another-signing-text-of-more-than-32-characters"


@pytest.fixture(autouse=True)
def signing(monkeypatch):
    """Sign passes with the tests' own text, in place of Secret Manager's."""
    monkeypatch.setenv(demo_pass.SIGNING_SETTING, TEST_SIGNING)


def issued(client) -> dict[str, str]:
    response = client.post("/api/demo/pass")
    assert response.status_code == 200
    return response.json()


def forged(claims: dict, signing_with: str = TEST_SIGNING) -> str:
    """A token that claims to be a pass, signed as the test says; a claim given as
    None is left out."""
    now = datetime.now(UTC)
    base = {"iss": demo_pass.ISSUER, "iat": now, "exp": now + timedelta(hours=1)}
    given = {
        name: value for name, value in (base | claims).items() if value is not None
    }
    return jwt.encode(
        given,
        signing_with,
        algorithm="HS256",
        headers={"kid": demo_pass.KEY_ID},
    )


def me(client, token: str):
    return client.get("/api/me", headers=bearer(token))


def make_the_guest_view_only(view_only: bool):
    with engine().begin() as db:
        db.execute(
            update(handlers)
            .where(handlers.c.handler_id == demo_pass.GUEST_ID)
            .values(view_only=view_only)
        )


def test_a_pass_signs_in_as_the_view_only_guest_for_four_hours(client):
    before = datetime.now(UTC)
    answer = issued(client)
    expires = datetime.fromisoformat(answer["expires_at"])
    assert timedelta(hours=4) <= expires - before < timedelta(hours=4, seconds=5)
    response = me(client, answer["token"])
    assert response.status_code == 200
    assert (response.json()["handler_id"], response.json()["view_only"]) == (
        "HND-04",
        True,
    )


def test_a_pass_is_the_guests_whatever_the_request_asks(client):
    response = client.post(
        "/api/demo/pass", json={"email": DANA, "handler_id": "HND-01"}
    )
    assert me(client, response.json()["token"]).json()["handler_id"] == "HND-04"


@pytest.mark.parametrize("text", [None, "too-short"], ids=["none", "too short"])
def test_no_signing_text_no_demo(client, monkeypatch, text):
    if text is None:
        monkeypatch.delenv(demo_pass.SIGNING_SETTING)
    else:
        monkeypatch.setenv(demo_pass.SIGNING_SETTING, text)
    response = client.post("/api/demo/pass")
    assert (response.status_code, response.json()["detail"]) == (404, demo.NO_DEMO)


def test_a_guest_who_can_change_things_gets_no_pass_and_old_passes_stop(client):
    token = issued(client)["token"]
    make_the_guest_view_only(False)
    response = client.post("/api/demo/pass")
    assert (response.status_code, response.json()["detail"]) == (404, demo.NO_DEMO)
    refused = me(client, token)
    assert (refused.status_code, refused.json()["detail"]) == (403, NOT_A_DEMO)


def test_an_expired_pass_is_refused(client):
    token, _ = demo_pass.issue(now=datetime.now(UTC) - timedelta(hours=4, minutes=1))
    response = me(client, token)
    assert (response.status_code, response.json()["detail"]) == (401, NOT_SIGNED_IN)


def test_a_pass_still_in_its_four_hours_is_taken(client):
    token, _ = demo_pass.issue(now=datetime.now(UTC) - timedelta(hours=3, minutes=59))
    assert me(client, token).status_code == 200


@pytest.mark.parametrize(
    "token",
    [
        forged({"sub": "HND-04"}, signing_with=OTHER_SIGNING),
        forged({"sub": "HND-01"}),
        forged({"sub": "HND-04", "iss": "someone-else"}),
        forged({"sub": "HND-04", "exp": None}),
        jwt.encode(
            {"iss": demo_pass.ISSUER, "sub": "HND-04"},
            key="",
            algorithm="none",
            headers={"kid": demo_pass.KEY_ID},
        ),
    ],
    ids=["other signing", "another handler", "another issuer", "no expiry", "none"],
)
def test_a_forged_pass_is_refused(client, token):
    response = me(client, token)
    assert (response.status_code, response.json()["detail"]) == (401, NOT_SIGNED_IN)


def test_passes_stop_when_the_signing_text_is_taken_away(client, monkeypatch):
    token = issued(client)["token"]
    monkeypatch.delenv(demo_pass.SIGNING_SETTING)
    assert me(client, token).status_code == 401
