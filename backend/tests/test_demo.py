"""The demo login: an open route that signs in to Supabase Auth as the view-only
Guest Reviewer, and only ever as them, with a password the browser never sees."""

import json

import httpx
import pytest
from sqlalchemy import update

from backend import auth, demo
from backend.database import engine, handlers
from backend.tests.sign_in import DANA

SESSION = {"access_token": "guest-access", "refresh_token": "guest-refresh"}


@pytest.fixture
def supabase_auth(monkeypatch):
    """Stand in for Supabase Auth, answering a password sign-in with a session, and
    keep every request it gets."""
    asked: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(200, json=SESSION | {"expires_in": 3600})

    monkeypatch.setenv("GUEST_PASSWORD", "the-guests-password")
    monkeypatch.setenv("VITE_SUPABASE_PUBLISHABLE_KEY", "publishable-key")
    monkeypatch.setattr(
        auth, "supabase", httpx.Client(transport=httpx.MockTransport(answer))
    )
    return asked


def test_the_demo_signs_in_as_the_guest_and_hands_over_the_session(
    client, supabase_auth
):
    response = client.post("/api/demo/session")
    assert response.status_code == 200
    assert response.json() == SESSION
    [sign_in] = supabase_auth
    assert str(sign_in.url) == (
        "https://supabase.test/auth/v1/token?grant_type=password"
    )
    assert sign_in.headers["apikey"] == "publishable-key"
    assert json.loads(sign_in.content) == {
        "email": "guest@undercover.example",
        "password": "the-guests-password",
    }


def test_the_demo_only_ever_signs_in_as_the_guest(client, supabase_auth):
    """Whatever a request asks for, the route signs in as the guest."""
    client.post("/api/demo/session", json={"email": DANA, "password": "guess"})
    [sign_in] = supabase_auth
    assert json.loads(sign_in.content)["email"] == "guest@undercover.example"


def test_no_guest_password_no_demo(client, supabase_auth, monkeypatch):
    monkeypatch.delenv("GUEST_PASSWORD")
    response = client.post("/api/demo/session")
    assert (response.status_code, response.json()["detail"]) == (404, demo.NO_DEMO)
    assert supabase_auth == []


def test_a_guest_who_can_change_things_gets_no_demo(client, supabase_auth):
    with engine().begin() as db:
        db.execute(
            update(handlers)
            .where(handlers.c.email == demo.GUEST_EMAIL)
            .values(view_only=False)
        )
    response = client.post("/api/demo/session")
    assert (response.status_code, response.json()["detail"]) == (404, demo.NO_DEMO)
    assert supabase_auth == []


def test_supabase_refusing_the_guest_says_the_demo_cant_open(client, monkeypatch):
    monkeypatch.setenv("GUEST_PASSWORD", "a-password-supabase-refuses")
    monkeypatch.setenv("VITE_SUPABASE_PUBLISHABLE_KEY", "publishable-key")
    refusing = httpx.MockTransport(
        lambda _: httpx.Response(400, json={"error_code": "invalid_credentials"})
    )
    monkeypatch.setattr(auth, "supabase", httpx.Client(transport=refusing))
    response = client.post("/api/demo/session")
    assert (response.status_code, response.json()["detail"]) == (
        503,
        demo.DEMO_OUT_OF_REACH,
    )


def test_no_publishable_key_no_demo(client, supabase_auth, monkeypatch):
    monkeypatch.delenv("VITE_SUPABASE_PUBLISHABLE_KEY")
    response = client.post("/api/demo/session")
    assert (response.status_code, response.json()["detail"]) == (404, demo.NO_DEMO)
    assert supabase_auth == []


def test_an_answer_without_a_session_says_the_demo_cant_open(client, monkeypatch):
    monkeypatch.setenv("GUEST_PASSWORD", "the-guests-password")
    monkeypatch.setenv("VITE_SUPABASE_PUBLISHABLE_KEY", "publishable-key")
    odd = httpx.MockTransport(lambda _: httpx.Response(200, json={"user": {}}))
    monkeypatch.setattr(auth, "supabase", httpx.Client(transport=odd))
    response = client.post("/api/demo/session")
    assert (response.status_code, response.json()["detail"]) == (
        503,
        demo.DEMO_OUT_OF_REACH,
    )
