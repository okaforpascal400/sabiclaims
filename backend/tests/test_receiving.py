"""The one way a WhatsApp message comes in: Meta's webhook, its signature checked
before anything is read, and the phone simulator, both through receive(); the
date of birth asked for and checked in code before the agent hears of a chat; a
message taken once, however often Meta delivers it; and one turn at a time, the
messages that come while a turn works handed to the next."""

import logging
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from backend.chats import ASK_BIRTH_DATE, BIRTH_DATE_GIVEN, REFUSAL
from backend.database import chat_messages, engine, intake_turns
from backend.tests.intake_requests import (
    TYLER,
    complete_draft,
    confirmed,
    draft_path,
    intake,
    press,
    turn_path,
)
from backend.tests.rows import count, everything_recorded, heard
from backend.tests.sign_in import signed_in
from backend.tests.whatsapp_requests import (
    META_ACCESS,
    META_VERIFICATION,
    PHONE_NUMBER_ID,
    MediaRefused,
    button_message,
    deliver,
    delivery,
    photo_message,
    press_button,
    simulate_photo,
    simulate_text,
    text_message,
)
from backend.whatsapp_settings import SETTINGS

TYLERS_DIGITS = "16155550169"
UNKNOWN = "+234 803 555 0199"
FIRST = "hi, my flight home got cancelled and I had to stay the night near SFO"
NOTHING_FOUND = {"transcript": None, "document": None, "screening": None}


def chat_of(dashboard, number: str = TYLER) -> dict:
    return dashboard.get(f"/api/simulator/chats/{number}", headers=signed_in()).json()


def texts(chat: dict) -> list[tuple[str, str]]:
    return [(m["direction"], m["text"]) for m in chat["messages"]]


def turns_asked(agent_calls) -> list[dict]:
    """The intake turns the agent was asked to work."""
    operations = ("take_message", "answer_summary")
    return [call for call in agent_calls if call["operation"] in operations]


def turn_texts(client, chat_id: str, turn_id: str) -> list[str]:
    turn = intake(client, "GET", turn_path(chat_id, turn_id)).json()
    return [message["text"] for message in turn["messages"]]


def take_in_everything(client, chat_id: str, turn_id: str) -> None:
    """Take in every message of a turn, as the intake agent does before its model."""
    turn = intake(client, "GET", turn_path(chat_id, turn_id)).json()
    for message in turn["messages"]:
        path = f"/api/intake/chats/{chat_id}/messages/{message['message_id']}"
        intake(client, "POST", f"{path}/taken-in", NOTHING_FOUND)


def all_turns() -> list[dict]:
    with engine().connect() as db:
        query = select(intake_turns).order_by(intake_turns.c.number)
        return [dict(row) for row in db.execute(query).mappings()]


def confirm_tyler(dashboard) -> None:
    simulate_text(dashboard, TYLER, FIRST)
    simulate_text(dashboard, TYLER, "02/08/1995")


# Meta's webhook.


def test_the_verification_answers_the_challenge_for_our_token(dashboard, cloud_api):
    query = {"hub.mode": "subscribe", "hub.challenge": "12345"}
    right = dashboard.get(
        "/api/whatsapp/webhook", params=query | {"hub.verify_token": META_VERIFICATION}
    )
    assert (right.status_code, right.text) == (200, "12345")
    wrong = dashboard.get(
        "/api/whatsapp/webhook", params=query | {"hub.verify_token": "not ours"}
    )
    assert wrong.status_code == 403


def test_the_webhook_is_off_while_the_simulator_is_on(dashboard):
    assert deliver(dashboard, delivery()).status_code == 404


@pytest.mark.parametrize(
    ("body", "signed"),
    [
        (delivery(text_message(TYLERS_DIGITS, "hi", "wamid.1")), "sha256=0000"),
        (delivery(text_message(TYLERS_DIGITS, "hi", "wamid.1")), ""),
        (b"not json at all", "sha256=0000"),
    ],
    ids=["a wrong signature", "no signature", "not JSON"],
)
@pytest.mark.usefixtures("cloud_api")
def test_a_delivery_meta_didnt_sign_is_refused_and_nothing_read(
    dashboard, caplog, agent_calls, body, signed
):
    before = everything_recorded()
    with caplog.at_level(logging.WARNING):
        refused = deliver(dashboard, body, signed)
    assert refused.status_code == 403
    assert "A webhook request was refused" in caplog.text
    assert everything_recorded() == before
    assert agent_calls == []


def test_a_signed_delivery_is_taken_and_answered_through_meta(
    dashboard, cloud_api, meta
):
    body = delivery(text_message(TYLERS_DIGITS, FIRST, "wamid.1"))
    answer = deliver(dashboard, body)
    assert (answer.status_code, answer.json()) == (200, {"received": 1})
    [sent] = meta.sent
    assert sent["to"] == TYLERS_DIGITS
    assert sent["text"]["body"] == ASK_BIRTH_DATE
    [request] = [r for r in meta.requests if r.method == "POST"]
    assert request.url.path == f"/v23.0/{PHONE_NUMBER_ID}/messages"
    assert request.headers["Authorization"] == f"Bearer {META_ACCESS}"


def test_a_message_delivered_twice_is_taken_once(dashboard, cloud_api, agent_calls):
    deliver(dashboard, delivery(text_message(TYLERS_DIGITS, FIRST, "wamid.1")))
    answer = delivery(text_message(TYLERS_DIGITS, "02/08/1995", "wamid.2"))
    deliver(dashboard, answer)
    deliver(dashboard, answer)
    with engine().connect() as db:
        query = select(chat_messages.c.text).where(chat_messages.c.direction == "in")
        assert list(db.execute(query).scalars()) == [FIRST, BIRTH_DATE_GIVEN]
    assert len(turns_asked(agent_calls)) == 1


def test_a_media_message_is_downloaded_once_when_first_read(
    client, dashboard, cloud_api, meta, agent_calls
):
    deliver(dashboard, delivery(text_message(TYLERS_DIGITS, FIRST, "wamid.1")))
    deliver(dashboard, delivery(text_message(TYLERS_DIGITS, "02/08/1995", "wamid.2")))
    deliver(dashboard, delivery(photo_message(TYLERS_DIGITS, "wamid.3")))
    chat_id = agent_calls[0]["chat_id"]
    with engine().connect() as db:
        query = select(chat_messages.c.message_id).where(
            chat_messages.c.kind == "photo"
        )
        photo = db.execute(query).scalar_one()
    path = f"/api/intake/chats/{chat_id}/messages/{photo}/media"
    for _ in range(2):
        media = intake(client, "GET", path).json()
        assert media["mime_type"] == "image/jpeg"
        assert media["content"] == "/9j/IGEgcGhvdG8="
    assert meta.downloads == [
        "https://graph.facebook.com/v23.0/media-1",
        "https://lookaside.example/media/1",
    ]


def test_a_message_kind_we_dont_take_is_left_out(dashboard, cloud_api):
    sticker = {"from": TYLERS_DIGITS, "id": "wamid.9", "type": "sticker"}
    answer = deliver(dashboard, delivery(sticker))
    assert answer.json() == {"received": 0}
    assert count(chat_messages) == 0


# Who is messaging, in code, before the agent hears of the chat.


@pytest.mark.parametrize("number", [TYLER, UNKNOWN])
def test_every_new_chat_is_asked_for_a_date_of_birth(dashboard, agent_calls, number):
    simulate_text(dashboard, number, FIRST)
    assert texts(chat_of(dashboard, number)) == [
        ("in", FIRST),
        ("out", ASK_BIRTH_DATE),
    ]
    assert agent_calls == []


def test_the_answer_is_kept_only_as_given_and_confirms_the_chat(dashboard, agent_calls):
    confirm_tyler(dashboard)
    chat = chat_of(dashboard)
    assert texts(chat) == [
        ("in", FIRST),
        ("out", ASK_BIRTH_DATE),
        ("in", BIRTH_DATE_GIVEN),
    ]
    assert "1995" not in str(chat)
    assert chat["customer_name"] == "Tyler Brooks"
    [call] = turns_asked(agent_calls)
    assert (call["operation"], call["chat_id"]) == ("take_message", chat["chat_id"])
    assert chat["messages"][0]["turn_id"] == call["turn_id"]
    assert chat["messages"][2]["turn_id"] is None


def test_the_agent_gets_the_messages_from_before_the_chat_was_confirmed(
    client, dashboard, agent_calls
):
    confirm_tyler(dashboard)
    [call] = turns_asked(agent_calls)
    assert turn_texts(client, call["chat_id"], call["turn_id"]) == [FIRST]


@pytest.mark.parametrize(
    ("number", "answer"),
    [(UNKNOWN, "14/03/1988"), (UNKNOWN, "1988-03-14"), (TYLER, "01/01/1990")],
    ids=["a number we don't know", "Maya Patel's date", "a wrong date"],
)
def test_a_number_we_dont_know_and_a_wrong_date_get_the_same_refusal(
    dashboard, agent_calls, number, answer
):
    simulate_text(dashboard, number, FIRST)
    simulate_text(dashboard, number, answer)
    chat = chat_of(dashboard, number)
    assert texts(chat)[-1] == ("out", REFUSAL)
    assert chat["customer_name"] is None
    assert agent_calls == []


def test_a_locked_chat_gets_the_refusal_even_for_the_right_date(dashboard, agent_calls):
    simulate_text(dashboard, TYLER, "hey I need to make a claim")
    for answer in ("01/01/1990", "1995", "08/02/1996", "02/08/1995"):
        simulate_text(dashboard, TYLER, answer)
    chat = chat_of(dashboard)
    assert [t for d, t in texts(chat) if d == "out"] == [ASK_BIRTH_DATE] + [REFUSAL] * 4
    assert chat["customer_name"] is None
    assert agent_calls == []


def test_a_photo_while_the_question_waits_is_kept_and_the_question_asked_again(
    client, dashboard, agent_calls
):
    simulate_text(dashboard, TYLER, FIRST)
    simulate_photo(dashboard, TYLER, b"photo", "the hotel")
    assert [t for d, t in texts(chat_of(dashboard)) if d == "out"] == [
        ASK_BIRTH_DATE,
        ASK_BIRTH_DATE,
    ]
    simulate_text(dashboard, TYLER, "02/08/1995")
    [call] = turns_asked(agent_calls)
    assert turn_texts(client, call["chat_id"], call["turn_id"]) == [
        FIRST,
        "the hotel",
    ]


# One turn at a time.


def test_a_message_while_a_turn_works_waits_for_the_next(
    client, dashboard, agent_calls
):
    confirm_tyler(dashboard)
    [first] = turns_asked(agent_calls)
    simulate_text(dashboard, TYLER, "it was NW 1184")
    simulate_text(dashboard, TYLER, "on Aug 25")
    assert len(turns_asked(agent_calls)) == 1
    chat_id, turn_id = first["chat_id"], first["turn_id"]
    take_in_everything(client, chat_id, turn_id)
    intake(client, "POST", turn_path(chat_id, turn_id, "/finish"))
    [_, second] = turns_asked(agent_calls)
    turn = intake(client, "GET", turn_path(chat_id, second["turn_id"])).json()
    assert [m["text"] for m in turn["messages"]] == ["it was NW 1184", "on Aug 25"]
    assert turn["number"] == 2


def test_a_turn_with_nothing_waiting_just_ends(client, dashboard, agent_calls):
    confirm_tyler(dashboard)
    [call] = turns_asked(agent_calls)
    take_in_everything(client, call["chat_id"], call["turn_id"])
    finished = intake(
        client, "POST", turn_path(call["chat_id"], call["turn_id"], "/finish")
    )
    assert finished.json()["status"] == "done"
    assert all(message["taken_in"] for message in finished.json()["messages"])
    assert len(turns_asked(agent_calls)) == 1
    assert count(intake_turns) == 1


def test_a_message_that_comes_as_a_turn_ends_is_never_lost(
    client, dashboard, agent_calls
):
    """The customer writes after the turn has taken in its messages and before it
    finishes: the message is held, and the finish opens the next turn with it."""
    confirm_tyler(dashboard)
    [call] = turns_asked(agent_calls)
    chat_id, turn_id = call["chat_id"], call["turn_id"]
    take_in_everything(client, chat_id, turn_id)
    simulate_text(dashboard, TYLER, "one more thing")
    intake(client, "POST", turn_path(chat_id, turn_id, "/finish"))
    [_, second] = turns_asked(agent_calls)
    assert turn_texts(client, chat_id, second["turn_id"]) == ["one more thing"]


def test_a_message_a_turn_took_but_never_took_in_waits_for_the_next(
    client, dashboard, agent_calls
):
    confirm_tyler(dashboard)
    [call] = turns_asked(agent_calls)
    failed = intake(
        client,
        "POST",
        turn_path(call["chat_id"], call["turn_id"], "/failure"),
        {"reason": "The model didn't answer"},
    )
    assert failed.json()["status"] == "failed"
    simulate_text(dashboard, TYLER, "hello?")
    [_, second] = turns_asked(agent_calls)
    assert turn_texts(client, call["chat_id"], second["turn_id"]) == [FIRST, "hello?"]


def test_when_the_agent_isnt_running_the_message_waits_for_the_next(
    client, dashboard, agent_answers
):
    simulate_text(dashboard, TYLER, FIRST)

    def not_running(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    agent_answers(not_running)
    assert simulate_text(dashboard, TYLER, "02/08/1995").status_code == 202
    [turn] = all_turns()
    assert turn["status"] == "failed"
    asked: list[dict] = []

    def accept(request: httpx.Request) -> httpx.Response:
        asked.append(httpx.Response(200, content=request.content).json())
        return httpx.Response(200, json={"accepted": True})

    agent_answers(accept)
    simulate_text(dashboard, TYLER, "hello?")
    [call] = asked
    assert call["operation"] == "take_message"
    assert turn_texts(client, call["chat_id"], call["turn_id"]) == [FIRST, "hello?"]


def test_the_webhook_answers_meta_when_the_agent_isnt_running(
    dashboard, cloud_api, agent_answers
):
    def not_running(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    agent_answers(not_running)
    deliver(dashboard, delivery(text_message(TYLERS_DIGITS, FIRST, "wamid.1")))
    answer = deliver(
        dashboard, delivery(text_message(TYLERS_DIGITS, "02/08/1995", "wamid.2"))
    )
    assert answer.status_code == 200
    assert [turn["status"] for turn in all_turns()] == ["failed"]


def test_a_turn_working_for_20_minutes_reads_as_stopped(client, dashboard, agent_calls):
    confirm_tyler(dashboard)
    [first] = turns_asked(agent_calls)
    chat_id = first["chat_id"]
    simulate_text(dashboard, TYLER, "are you there?")
    heard(
        intake_turns, "turn_id", first["turn_id"], timedelta(minutes=21), "started_at"
    )
    stopped = intake(client, "GET", turn_path(chat_id, first["turn_id"])).json()
    assert stopped["status"] == "stopped"
    simulate_text(dashboard, TYLER, "hello?")
    [_, second] = turns_asked(agent_calls)
    assert turn_texts(client, chat_id, second["turn_id"]) == [
        FIRST,
        "are you there?",
        "hello?",
    ]
    late = intake(client, "POST", turn_path(chat_id, first["turn_id"], "/finish"))
    assert late.status_code == 409


def test_only_a_working_turn_takes_in_its_messages(client, dashboard, agent_calls):
    confirm_tyler(dashboard)
    [call] = turns_asked(agent_calls)
    chat_id, turn_id = call["chat_id"], call["turn_id"]
    take_in_everything(client, chat_id, turn_id)
    intake(client, "POST", turn_path(chat_id, turn_id, "/finish"))
    [message] = intake(client, "GET", turn_path(chat_id, turn_id)).json()["messages"]
    path = f"/api/intake/chats/{chat_id}/messages/{message['message_id']}/taken-in"
    assert intake(client, "POST", path, NOTHING_FOUND).status_code == 409


def test_a_turn_and_a_message_belong_to_their_chat(client, dashboard, agent_calls):
    confirm_tyler(dashboard)
    [call] = turns_asked(agent_calls)
    mayas = confirmed("+1 201 555 0143", "1988-03-14")
    assert intake(client, "GET", turn_path(mayas, call["turn_id"])).status_code == 404
    tylers = intake(client, "GET", turn_path(call["chat_id"], call["turn_id"])).json()
    message = tylers["messages"][0]["message_id"]
    path = f"/api/intake/chats/{mayas}/messages/{message}"
    assert intake(client, "POST", f"{path}/taken-in", NOTHING_FOUND).status_code == 404
    assert intake(client, "GET", f"{path}/media").status_code == 404


def test_a_message_no_turn_took_isnt_taken_in(client):
    chat_id = confirmed()
    message = press(chat_id, "Submit claim")
    path = f"/api/intake/chats/{chat_id}/messages/{message}/taken-in"
    assert intake(client, "POST", path, NOTHING_FOUND).status_code == 409


# The summary's buttons.


def test_a_press_while_the_summary_waits_asks_the_agent_to_answer_it(
    client, dashboard, agent_calls
):
    confirm_tyler(dashboard)
    [first] = turns_asked(agent_calls)
    chat_id = first["chat_id"]
    complete_draft(client, chat_id)
    intake(client, "POST", draft_path(chat_id, "/summary"))
    take_in_everything(client, chat_id, first["turn_id"])
    intake(client, "POST", turn_path(chat_id, first["turn_id"], "/finish"))
    assert press_button(dashboard, TYLER, "Submit claim").status_code == 202
    [_, second] = turns_asked(agent_calls)
    assert second["operation"] == "answer_summary"
    assert turn_texts(client, chat_id, second["turn_id"]) == ["Submit claim"]


def test_a_button_press_from_meta_is_kept_as_its_title(dashboard, cloud_api):
    deliver(dashboard, delivery(text_message(TYLERS_DIGITS, FIRST, "wamid.1")))
    deliver(dashboard, delivery(text_message(TYLERS_DIGITS, "02/08/1995", "wamid.2")))
    answer = deliver(dashboard, delivery(button_message(TYLERS_DIGITS, "wamid.3")))
    assert answer.json() == {"received": 1}
    with engine().connect() as db:
        query = select(chat_messages.c.kind, chat_messages.c.text).where(
            chat_messages.c.meta_id == "wamid.3"
        )
        assert db.execute(query).one() == ("button", "Submit claim")


# Media we can't serve.


def test_media_meta_wont_hand_over_is_a_502(
    client, dashboard, cloud_api, meta, agent_calls
):
    deliver(dashboard, delivery(text_message(TYLERS_DIGITS, FIRST, "wamid.1")))
    deliver(dashboard, delivery(text_message(TYLERS_DIGITS, "02/08/1995", "wamid.2")))
    deliver(dashboard, delivery(photo_message(TYLERS_DIGITS, "wamid.3", "gone")))
    path = photo_path(agent_calls[0]["chat_id"])
    refused = intake(client, "GET", path)
    assert refused.status_code == 502
    assert MediaRefused.STATUS in refused.json()["detail"]


def test_media_from_meta_cant_be_read_once_whatsapp_is_off(
    client, dashboard, cloud_api, agent_calls, monkeypatch
):
    deliver(dashboard, delivery(text_message(TYLERS_DIGITS, FIRST, "wamid.1")))
    deliver(dashboard, delivery(text_message(TYLERS_DIGITS, "02/08/1995", "wamid.2")))
    deliver(dashboard, delivery(photo_message(TYLERS_DIGITS, "wamid.3")))
    for name in SETTINGS:
        monkeypatch.delenv(name)
    refused = intake(client, "GET", photo_path(agent_calls[0]["chat_id"]))
    assert refused.status_code == 409


def test_media_from_meta_over_4_mb_is_refused(
    client, dashboard, cloud_api, meta, agent_calls
):
    meta.media = b"x" * (4 * 1024 * 1024 + 1)
    deliver(dashboard, delivery(text_message(TYLERS_DIGITS, FIRST, "wamid.1")))
    deliver(dashboard, delivery(text_message(TYLERS_DIGITS, "02/08/1995", "wamid.2")))
    deliver(dashboard, delivery(photo_message(TYLERS_DIGITS, "wamid.3")))
    refused = intake(client, "GET", photo_path(agent_calls[0]["chat_id"]))
    assert refused.status_code == 413


def photo_path(chat_id: str) -> str:
    """The path to the media of the chat's one photo."""
    with engine().connect() as db:
        query = select(chat_messages.c.message_id).where(
            chat_messages.c.chat_id == chat_id, chat_messages.c.kind == "photo"
        )
        photo = db.execute(query).scalar_one()
    return f"/api/intake/chats/{chat_id}/messages/{photo}/media"


# The simulator.


def test_the_simulator_is_off_while_whatsapp_is_set_up(dashboard, cloud_api):
    for path in ("/api/simulator/customers", "/api/simulator/photos"):
        assert dashboard.get(path, headers=signed_in()).status_code == 404
    assert simulate_text(dashboard, TYLER, "hi").status_code == 404


def test_the_simulator_needs_a_signed_in_handler(dashboard):
    refused = dashboard.post(
        "/api/simulator/messages", json={"number": TYLER, "text": "hi"}
    )
    assert refused.status_code == 401
    assert count(chat_messages) == 0


def test_the_simulator_marks_its_chats_simulated_and_sends_nothing(dashboard, meta):
    simulate_text(dashboard, TYLER, FIRST)
    assert chat_of(dashboard)["simulated"] is True
    assert meta.requests == []


def test_the_simulator_lists_customers_and_the_scenarios_photos(dashboard):
    customers = dashboard.get("/api/simulator/customers", headers=signed_in()).json()
    tyler = next(c for c in customers if c["name"] == "Tyler Brooks")
    assert tyler == {
        "customer_id": "CUS-3102",
        "name": "Tyler Brooks",
        "phone": "+1 615 555 0169",
    }
    photos = dashboard.get("/api/simulator/photos", headers=signed_in()).json()
    assert "tyler_hotel_receipt.jpg" in photos
    photo = dashboard.get(
        "/api/simulator/photos/tyler_hotel_receipt.jpg", headers=signed_in()
    )
    assert photo.headers["content-type"] == "image/jpeg"
    outside = dashboard.get("/api/simulator/photos/..%2FREADME.md", headers=signed_in())
    assert outside.status_code == 404


def test_a_number_that_hasnt_written_has_an_empty_chat(dashboard):
    chat = chat_of(dashboard)
    assert (chat["chat_id"], chat["messages"]) == (None, [])


def test_a_photo_over_4_mb_is_refused(dashboard):
    refused = simulate_photo(dashboard, TYLER, b"x" * (4 * 1024 * 1024 + 1))
    assert refused.status_code == 413
    assert count(chat_messages) == 0


def test_a_photo_that_isnt_base64_is_refused(dashboard):
    body = {
        "number": TYLER,
        "mime_type": "image/jpeg",
        "filename": None,
        "caption": None,
        "content": "not base64!",
    }
    refused = dashboard.post("/api/simulator/media", json=body, headers=signed_in())
    assert refused.status_code == 422
    assert count(chat_messages) == 0
