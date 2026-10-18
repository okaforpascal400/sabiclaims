"""The models the app names for the intake side, on the paid route and the free one,
and the cost of each of its model calls, kept with the chat."""

from sqlalchemy import select

from backend.database import engine, intake_model_calls
from backend.free_models import DEFAULT_FREE_MEDIA_MODEL
from backend.tests.intake_requests import confirmed, intake

USAGE = {
    "purpose": "reading",
    "model": "openai/gpt-6-luna",
    "input_tokens": 1300,
    "output_tokens": 120,
    "cost": 0.00019,
}


def models_of(client) -> dict:
    return intake(client, "GET", f"/api/intake/chats/{confirmed()}/models").json()


def test_the_intake_side_runs_on_luna_with_gemini_for_voice_notes(client):
    assert models_of(client) == {
        "conversation": {"model": "openai/gpt-6-luna", "reasoning_effort": "low"},
        "reader": {"model": "openai/gpt-6-luna", "reasoning_effort": "low"},
        "transcriber": {
            "model": "google/gemini-3.5-flash-lite",
            "reasoning_effort": "minimal",
        },
        "screener": {"model": "openai/gpt-6-luna", "reasoning_effort": "none"},
    }


def test_on_the_free_route_photos_and_voice_notes_take_a_free_media_model(
    client, monkeypatch
):
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    monkeypatch.delenv("FREE_MEDIA_MODEL", raising=False)
    models = models_of(client)
    free = {"model": "openrouter/free", "reasoning_effort": "default"}
    media = {"model": DEFAULT_FREE_MEDIA_MODEL, "reasoning_effort": "default"}
    assert models == {
        "conversation": free,
        "reader": media,
        "transcriber": media,
        "screener": free,
    }
    monkeypatch.setenv("FREE_MEDIA_MODEL", "nvidia/nemotron-3-nano-omni:free")
    assert models_of(client)["reader"]["model"] == "nvidia/nemotron-3-nano-omni:free"


def test_each_model_call_is_kept_with_its_chat(client):
    chat_id = confirmed()
    path = f"/api/intake/chats/{chat_id}/model-usage"
    assert intake(client, "POST", path, USAGE).status_code == 200
    with engine().connect() as db:
        row = db.execute(select(intake_model_calls)).mappings().one()
    assert row["chat_id"] == chat_id
    assert {key: row[key] for key in USAGE} == USAGE


def test_a_model_call_needs_a_known_purpose_and_no_negative_cost(client):
    path = f"/api/intake/chats/{confirmed()}/model-usage"
    for bad in ({"purpose": "dancing"}, {"cost": -1}):
        assert intake(client, "POST", path, USAGE | bad).status_code == 422
