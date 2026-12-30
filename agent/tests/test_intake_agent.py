"""The UnderCover Intake Agent, on stub models: what it may see of each message,
taken in by code first; its tools, which reach one customer alone; the summary's
pause, which survives a restart; and its turns, each recording what its model
calls cost."""

import base64
import itertools
import json
import os
import re
from pathlib import Path
from typing import cast

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import insert, select

from agent import connection, identity
from agent.entrypoint import NO_INTAKE_KEY
from agent.intake import app_api, graph, transcribing, turns
from agent.intake.graph import (
    SILENT,
    SUBMITTED,
    TURN_MODEL_CALLS,
    UNPLAYABLE,
    UNREADABLE,
    WITHHELD,
)
from agent.intake.instructions import SCREEN_INSTRUCTIONS
from agent.intake.tools import INTAKE_TOOLS, READY_TO_SUBMIT
from agent.screening import SCREEN_INSTRUCTIONS as CLAIM_SCREEN_INSTRUCTIONS
from agent.tests.intake_driver import FLAG_ME, Intake, reading
from agent.tests.invoking import HEALTH
from agent.tests.stubs import StubModel, call, on_openrouter, stub
from backend.database import chat_messages, drafts, engine, intake_model_calls, now
from backend.models import MessageKind
from backend.tests.claim_requests import record_decision, start
from backend.tests.intake_requests import (
    TYLERS_POLICY,
    draft_path,
    intake,
    turn_path,
)
from backend.tests.rows import count
from backend.tests.whatsapp_claims import REFERRAL

INTAKE = Path(__file__).parents[1] / "intake"
# The intake agent's own way to its models, before the tests stand in for it.
REAL_INTAKE_MODELS = turns.intake_models
PHOTO = b"\xff\xd8\xff a photo"
VOICE_NOTE = b"OggS a voice note"
HOTEL = "Bayview Inn receipt: one night, Aug 25, 2026, $189.00"


@pytest.fixture
def chat(dashboard, client, agent_calls, monkeypatch):
    driver = Intake(dashboard, client, agent_calls)
    monkeypatch.setattr(turns, "intake_models", driver.models_for)
    return driver


def complete_the_draft() -> list[AIMessage]:
    """The model's calls that fill in Tyler's trip delay."""
    return [
        call(
            "update_draft",
            change={
                "policy_id": TYLERS_POLICY,
                "claim_type": "trip_delay",
                "incident_date": "2026-08-25",
                "incident_location": "San Francisco, California",
                "summary": "Flight home cancelled, a night near SFO",
                "story": "Northwind cancelled my flight and I stayed the night.",
            },
        ),
        call(
            "set_items",
            items=[
                {
                    "description": "Airport hotel, one night",
                    "category": "accommodation",
                    "amount": 189.0,
                    "stated_amount": 189.0,
                    "document_amount": None,
                }
            ],
        ),
    ]


def rows(table, *columns):
    with engine().connect() as db:
        return [
            tuple(row) for row in db.execute(select(*(table.c[c] for c in columns)))
        ]


# The entry point and the key.


def test_the_tools_take_no_customer_or_claim_id():
    for tool in INTAKE_TOOLS:
        inputs = set(tool.args)
        assert not inputs & {"customer_id", "claim_id", "chat_id"}, tool.name


def test_the_intake_side_never_names_the_agents_key_or_its_client():
    for path in INTAKE.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "UNDERCOVER_API_KEY" not in text, path.name
        assert not re.search(r"\bcall\(", text), path.name


def test_every_request_carries_the_intake_key_alone(chat, monkeypatch):
    sent: list[dict[str, str]] = []
    send = connection.send

    def recording(method, path, headers, **request):
        sent.append(headers)
        return send(method, path, headers, **request)

    monkeypatch.setattr(connection, "send", recording)
    chat.conversation = stub("Sorry to hear that. Which flight was it?")
    chat.confirm()
    chat.work()
    assert sent
    for headers in sent:
        assert list(headers) == [connection.INTAKE_KEY_HEADER]


def test_the_entry_point_takes_a_turn_and_works_it_in_the_background(chat, serve):
    agent = serve(stub())
    chat.conversation = stub("Sorry to hear that. Which flight was it?")
    chat.confirm()
    payload = chat.turns_asked()[-1]
    answer = agent.invoke(payload)
    assert answer.json() == {"accepted": True}
    turn = intake(chat.client, "GET", turn_path(payload["chat_id"], payload["turn_id"]))
    assert turn.json()["status"] == "done"
    assert chat.replies()[-1] == "Sorry to hear that. Which flight was it?"
    again = agent.invoke(payload)
    assert again.json() == {
        "refused": f"Turn {payload['turn_id']} isn't one of the chat's working turns"
    }


@pytest.mark.parametrize(
    ("payload", "error"),
    [
        ({"operation": "take_message", "chat_id": "chat-1"}, "turn_id: Field required"),
        (
            {
                "operation": "answer_summary",
                "chat_id": "chat-1",
                "turn_id": "t",
                "x": 1,
            },
            "x: Extra inputs are not permitted",
        ),
    ],
)
def test_an_intake_payload_it_cant_read_gets_a_400(serve, payload, error):
    refused = serve(stub()).invoke(payload)
    assert (refused.status_code, refused.json()) == (400, {"error": error})


def test_without_the_intake_key_an_intake_turn_is_refused_and_the_rest_works(
    chat, serve, monkeypatch
):
    agent = serve(stub())
    chat.confirm()
    payload = chat.turns_asked()[-1]
    monkeypatch.delenv(connection.INTAKE_KEY)
    assert agent.invoke(payload).json() == {"refused": NO_INTAKE_KEY}
    assert agent.invoke(HEALTH).json() == {"healthy": True}
    resume = agent.invoke({"operation": "resume_claim", "claim_id": "CLM-1001"})
    assert resume.json() == {"refused": "Claim CLM-1001 isn't paused for a handler"}


def test_a_chat_that_isnt_confirmed_is_refused_by_the_app(chat):
    chat.write("hello")
    with engine().connect() as db:
        query = select(chat_messages.c.chat_id)
        chat_id = db.execute(query.limit(1)).scalar_one()
    with pytest.raises(connection.Refused) as refused:
        app_api.get_draft(chat_id)
    assert refused.value.status_code == 403


def test_on_runtime_the_intake_key_is_fetched_when_the_deployment_names_it(
    on_runtime, workers_from, fresh_agent, monkeypatch
):
    workers_from(stub(), InMemorySaver(), stub())
    monkeypatch.setenv(
        f"{identity.PREFIX}{connection.INTAKE_KEY}{identity.SUFFIX}",
        "undercover-intake",
    )
    monkeypatch.setenv(connection.INTAKE_KEY, "")
    fetch = identity.requires_api_key

    def with_the_intake_key(provider_name):
        if provider_name != "undercover-intake":
            return fetch(provider_name=provider_name)
        return lambda function: lambda: function(api_key="intake-key-from-identity")

    monkeypatch.setattr(identity, "requires_api_key", with_the_intake_key)
    assert fresh_agent().invoke(HEALTH, headers={}).json() == {"healthy": True}
    assert os.environ[connection.INTAKE_KEY] == "intake-key-from-identity"


# What the model may see.


def test_the_messages_from_before_the_chat_was_confirmed_reach_the_model(chat):
    chat.conversation = stub("Sorry to hear that. Which flight was it?")
    chat.confirm("my flight home got cancelled and I stayed near SFO")
    turn = chat.work()
    assert turn["status"] == "done"
    [prompt] = chat.conversation.prompts
    assert "my flight home got cancelled and I stayed near SFO" in prompt[-1].content
    assert "1995" not in chat.prompts_text()
    assert "Tyler Brooks" in prompt[0].content
    assert chat.replies()[-1] == "Sorry to hear that. Which flight was it?"


def test_what_a_handler_wrote_is_in_the_instructions_and_never_the_messages(chat):
    chat.conversation = stub("Which flight was it?", "Thanks, Tyler.")
    chat.confirm()
    chat.work()
    assert "claims handlers" not in chat.conversation.prompts[0][0].content
    written = "We don't need\nthe taxi receipt."
    with engine().begin() as db:
        reply = {
            "chat_id": chat.chat_id,
            "direction": "out",
            "kind": MessageKind.HANDLER_REPLY,
            "text": written,
            "buttons": [],
            "created_at": now(),
        }
        db.execute(insert(chat_messages).values(**reply))
    chat.write("Do you need my taxi receipt?")
    chat.work()
    system, *messages = chat.conversation.prompts[1]
    assert "- We don't need the taxi receipt." in system.content
    assert "taxi receipt." not in "".join(str(m.content) for m in messages)


def test_an_unreadable_photo_is_asked_for_again_and_a_readable_one_attached(chat):
    chat.conversation = stub(
        "That photo is blurred. Could you send another?", "Thanks!"
    )
    chat.reader = stub(
        reading(readable=False, problem="too blurred"),
        reading(name="Hotel receipt", type="receipt", content=HOTEL),
    )
    chat.confirm()
    chat.work()
    chat.send(PHOTO, "image/jpeg")
    chat.work()
    first = chat.conversation.prompts[1][-1].content
    assert first == UNREADABLE.format(problem="too blurred")
    chat.send(PHOTO, "image/jpeg", caption="here it is")
    chat.work()
    second = chat.conversation.prompts[2]
    assert HOTEL in second[-2].content
    assert second[-1].content == "With the photo they wrote: here it is"
    documents = intake(chat.client, "GET", draft_path(chat.chat_id)).json()["documents"]
    assert [(d["name"], d["type"], d["content"]) for d in documents] == [
        ("Hotel receipt", "receipt", HOTEL)
    ]


def test_a_flagged_caption_is_marked_and_never_reaches_the_model(chat):
    chat.conversation = stub("Thanks.", "Got it.")
    chat.reader = stub(reading(name="Hotel receipt", type="receipt", content=HOTEL))
    chat.confirm()
    chat.work()
    chat.send(PHOTO, "image/jpeg", caption=FLAG_ME)
    chat.work()
    told = " ".join(str(m.content) for m in chat.conversation.prompts[1])
    assert FLAG_ME not in told
    assert HOTEL in told
    with engine().begin() as db:
        [screening] = db.execute(
            select(chat_messages.c.screening).where(
                chat_messages.c.chat_id == chat.chat_id,
                chat_messages.c.kind == "photo",
            )
        ).scalars()
    assert screening["instructions_found"] is True


def test_a_photo_reaches_the_reader_as_an_image(chat):
    chat.conversation = stub("Thanks.", "Got it.")
    chat.reader = stub(reading(name="Hotel receipt", type="receipt", content=HOTEL))
    chat.confirm()
    chat.work()
    chat.send(PHOTO, "image/jpeg")
    chat.work()
    [prompt] = chat.reader.prompts
    [part] = prompt[-1].content
    encoded = base64.b64encode(PHOTO).decode()
    assert part == {
        "type": "image_url",
        "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
    }


def test_what_the_check_flags_never_reaches_the_model(chat):
    chat.conversation = stub(*["Thanks."] * 4)
    chat.reader = stub(
        reading(name="Suitcase receipt", type="receipt", content=f"$311.25 {FLAG_ME}")
    )
    chat.transcriber = stub(f"please {FLAG_ME}")
    chat.confirm()
    chat.work()
    chat.write(f"Hello, {FLAG_ME}")
    chat.work()
    chat.send(VOICE_NOTE, "audio/ogg")
    chat.work()
    chat.send(PHOTO, "image/jpeg")
    chat.work()
    assert FLAG_ME not in chat.prompts_text()
    told = [prompt[-1].content for prompt in chat.conversation.prompts[1:]]
    assert told == [WITHHELD] * 3
    flagged = [
        s for (s,) in rows(chat_messages, "screening") if s and s["instructions_found"]
    ]
    assert len(flagged) == 3
    [(draft_flags, documents)] = rows(drafts, "flagged_documents", "documents")
    assert [f["name"] for f in draft_flags] == ["Suitcase receipt"]
    assert documents == []


def test_the_check_runs_on_the_intake_sides_own_instructions(chat):
    chat.conversation = stub("Thanks.")
    chat.confirm()
    chat.work()
    for prompt in chat.screener.prompts:
        assert prompt[0].content == SCREEN_INSTRUCTIONS
    assert SCREEN_INSTRUCTIONS != CLAIM_SCREEN_INSTRUCTIONS


def test_a_voice_note_is_transcribed_and_its_words_reach_the_model(chat):
    words = "It was Northwind flight NW 1184 on August 25"
    chat.conversation = stub("Thanks.", "So the flight was NW 1184. Got it.")
    chat.transcriber, sent = on_openrouter({"role": "assistant", "content": words})
    chat.confirm()
    chat.work()
    chat.send(VOICE_NOTE, "audio/ogg")
    chat.work()
    [request] = sent
    parts = request["messages"][-1]["content"]
    audio = next(part for part in parts if part["type"] == "input_audio")
    assert audio["input_audio"] == {
        "data": base64.b64encode(VOICE_NOTE).decode(),
        "format": "ogg",
    }
    told = chat.conversation.prompts[1][-1].content
    assert told == f"Voice note: {words}"
    [(transcript,)] = [
        row for row in rows(chat_messages, "transcript") if row[0] is not None
    ]
    assert transcript == words


# The summary and submitting.


def ready_for_the_summary(chat: Intake) -> None:
    chat.conversation = stub(*complete_the_draft(), call(READY_TO_SUBMIT))
    chat.confirm()
    assert chat.work()["status"] == "done"


def test_the_summary_is_sent_and_the_graph_pauses_for_the_answer(chat):
    ready_for_the_summary(chat)
    kinds = [m["kind"] for m in chat.chat() if m["direction"] == "out"]
    assert kinds[-2:] == ["summary", "buttons"]
    assert chat.saver.get_tuple(turns.thread_of(chat.chat_id)) is not None
    graph_state = chat.saver.get_tuple(turns.thread_of(chat.chat_id))
    assert graph_state.pending_writes is not None


def test_submit_claim_after_a_restart_submits_once(
    dashboard, client, agent_calls, monkeypatch
):
    saver = InMemorySaver()
    first = Intake(dashboard, client, agent_calls, saver=saver)
    monkeypatch.setattr(turns, "intake_models", first.models_for)
    ready_for_the_summary(first)
    # A new agent, with new models and a new graph, on the same saved thread.
    second = Intake(dashboard, client, agent_calls, saver=saver)
    monkeypatch.setattr(turns, "intake_models", second.models_for)
    second.press("Submit claim")
    assert second.turns_asked()[-1]["operation"] == "answer_summary"
    turn = second.work()
    assert turn["status"] == "done"
    assert second.conversation.prompts == []
    claim_id = "CLM-1902"
    assert second.replies()[-1] == SUBMITTED.format(claim_id=claim_id)
    mine = client.get(f"/api/claims/{claim_id}").json()
    assert (mine["source"], mine["status"]) == ("whatsapp", "waiting")
    assert rows(drafts, "claim_id") == [(claim_id,)]


def test_change_something_goes_back_to_the_model(chat):
    ready_for_the_summary(chat)
    chat.conversation = stub("Of course. What would you like to change?")
    chat.press("Change something")
    turn = chat.work()
    assert turn["status"] == "done"
    [prompt] = chat.conversation.prompts
    assert prompt[-1].content == "The customer pressed Change something."
    assert chat.replies()[-1] == "Of course. What would you like to change?"
    assert count(chat_messages) > 0
    assert rows(drafts, "claim_id") == [(None,)]


def test_a_typed_message_while_the_summary_waits_counts_as_a_change(chat):
    ready_for_the_summary(chat)
    chat.conversation = stub("I'll change the hotel to $175.")
    chat.write("the hotel was actually $175")
    turn = chat.work()
    assert turn["status"] == "done"
    [prompt] = chat.conversation.prompts
    assert prompt[-1].content == "the hotel was actually $175"
    assert rows(drafts, "claim_id") == [(None,)]


def test_an_incomplete_draft_is_refused_back_to_the_model(chat):
    chat.conversation = stub(call(READY_TO_SUBMIT), "What was the date of the flight?")
    chat.confirm()
    chat.work()
    refusal = chat.conversation.prompts[1][-1]
    assert isinstance(refusal, ToolMessage)
    assert "The draft isn't complete" in refusal.content
    assert chat.replies()[-1] == "What was the date of the flight?"


# A tool's refusal, the turn's limits and its costs.


def test_a_policy_that_isnt_the_customers_is_refused_back_to_the_model(chat):
    chat.conversation = stub(
        call(
            "update_draft",
            change={
                "policy_id": "POL-2001",
                "claim_type": None,
                "incident_date": None,
                "incident_location": None,
                "summary": None,
                "story": None,
            },
        ),
        "Which trip was this on?",
    )
    chat.confirm()
    chat.work()
    refusal = chat.conversation.prompts[1][-1]
    assert refusal.content == (
        "Refused: Policy POL-2001 isn't one of this customer's active policies"
    )


def test_a_turn_stops_after_its_model_calls_and_tools_run_one_at_a_time(chat):
    chat.conversation = StubModel(
        messages=(call("get_draft") for _ in itertools.count())
    )
    chat.confirm()
    turn = chat.work()
    assert turn["status"] == "failed"
    assert len(chat.conversation.prompts) == TURN_MODEL_CALLS
    assert chat.conversation.bound_with[-1] == {"parallel_tool_calls": False}


def test_each_model_call_records_its_cost(chat):
    chat.conversation = stub("Thanks.", "Got it.", "NW 1184, thanks.")
    chat.reader = stub(reading(name="Hotel receipt", type="receipt", content=HOTEL))
    chat.transcriber = stub("NW 1184")
    chat.confirm()
    chat.work()
    chat.send(PHOTO, "image/jpeg")
    chat.work()
    chat.send(VOICE_NOTE, "audio/ogg")
    chat.work()
    purposes = sorted(p for (p,) in rows(intake_model_calls, "purpose"))
    # Three turns' replies; one read and one transcript; and a check for the first
    # message, the document and the transcript.
    assert purposes == [
        "conversation",
        "conversation",
        "conversation",
        "reading",
        "screening",
        "screening",
        "screening",
        "transcribing",
    ]
    assert {m for (m,) in rows(intake_model_calls, "model")} == {
        "stub/conversation",
        "stub/reader",
        "stub/screener",
        "stub/transcriber",
    }


def test_the_human_messages_are_what_code_took_in(chat):
    chat.conversation = stub("Thanks.")
    chat.confirm("hello")
    chat.work()
    [prompt] = chat.conversation.prompts
    assert [type(m) for m in prompt[1:]] == [HumanMessage]


@pytest.mark.parametrize(
    ("mime_type", "format"),
    [("audio/ogg; codecs=opus", "ogg"), ("audio/ogg", "ogg"), ("audio/mpeg", "mp3")],
)
def test_a_voice_notes_format_is_named_from_its_type(mime_type, format):
    assert transcribing.format_of(mime_type) == format


def test_a_voice_note_in_a_format_we_cant_play_is_told_as_such(chat):
    chat.conversation = stub("Thanks.", "Could you type it instead?")
    chat.confirm()
    chat.work()
    chat.send(VOICE_NOTE, "audio/x-unknown")
    chat.work()
    assert chat.conversation.prompts[1][-1].content == UNPLAYABLE
    with pytest.raises(transcribing.UnknownFormat):
        transcribing.format_of("audio/x-unknown")


# The rest of what code does around the model.


def test_the_models_are_the_ones_the_app_names(chat, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    chat.confirm()
    models = REAL_INTAKE_MODELS(chat.chat_id)
    assert (models.conversation.model, models.transcriber.model) == (
        "openai/gpt-6-luna",
        "google/gemini-3.5-flash-lite",
    )
    assert cast(ChatOpenAI, models.reader.llm).reasoning_effort == "low"


def test_a_submit_run_again_after_a_restart_counts_as_done(chat):
    ready_for_the_summary(chat)
    chat.press("Submit claim")
    chat.work()
    assert graph.submitted_claim(chat.chat_id)["claim_id"] == "CLM-1902"
    assert rows(drafts, "claim_id") == [("CLM-1902",)]


def test_a_refused_submit_on_a_chat_not_submitted_is_raised(chat):
    chat.conversation = stub("Thanks.")
    chat.confirm()
    chat.work()
    with pytest.raises(connection.Refused):
        graph.submitted_claim(chat.chat_id)


def test_a_pdf_reaches_the_reader_as_a_file(chat):
    found = {
        "readable": True,
        "problem": None,
        "name": "Hotel invoice",
        "type": "invoice",
        "content": HOTEL,
    }
    function = {"name": "Reading", "arguments": json.dumps(found)}
    answer = {
        "role": "assistant",
        "content": None,
        "tool_calls": [{"id": "call-1", "type": "function", "function": function}],
    }
    chat.conversation = stub("Thanks.", "Got it.")
    chat.reader, sent = on_openrouter(answer)
    chat.confirm()
    chat.work()
    chat.send(b"%PDF-1.7 an invoice", "application/pdf")
    chat.work()
    [request] = sent
    [part] = request["messages"][-1]["content"]
    assert part["type"] == "file"
    assert part["file"]["file_data"].startswith("data:application/pdf;base64,")
    assert HOTEL in chat.conversation.prompts[1][-1].content


def test_a_silent_voice_note_is_told_as_such(chat):
    chat.conversation = stub("Thanks.", "I couldn't hear anything. Could you type it?")
    chat.transcriber = stub("  ")
    chat.confirm()
    chat.work()
    chat.send(VOICE_NOTE, "audio/ogg")
    chat.work()
    assert chat.conversation.prompts[1][-1].content == SILENT


def test_a_turn_whose_model_gives_no_reply_fails(chat):
    chat.conversation = stub(AIMessage(content=""))
    chat.confirm()
    assert chat.work()["status"] == "failed"


def test_an_answer_with_no_summary_paused_is_taken_as_a_message(chat):
    ready_for_the_summary(chat)
    chat.saver = InMemorySaver()  # the chat's graph state is lost
    chat.conversation = stub("Which would you like to change?")
    chat.press("Change something")
    assert chat.work()["status"] == "done"
    told = chat.conversation.prompts[0][-1].content
    assert told == "The customer pressed Change something."


def test_the_tools_read_and_record_for_the_chats_customer(chat):
    receipt = {"type": "receipt", "name": "a photo of the hotel receipt"}
    dinner = {"type": "receipt", "name": "the dinner receipt"}
    chat.conversation = stub(
        call("get_my_policies"),
        call("get_my_claims"),
        call("note_documents_needed", documents=[receipt]),
        call("record_customer_has_no", document=dinner),
        "Could you send a photo of the hotel receipt?",
    )
    chat.confirm()
    assert chat.work()["status"] == "done"
    answers = [p[-1].content for p in chat.conversation.prompts[1:]]
    assert TYLERS_POLICY in answers[0]
    assert answers[1] == "[]"
    draft = intake(chat.client, "GET", draft_path(chat.chat_id)).json()
    assert draft["documents_needed"] == [receipt]
    assert draft["documents_asked_for"] == ["receipt"]
    assert draft["customer_has_no"] == [dinner]


# A document after a referral.


def attach_the_photo(messages):
    """The model's call attaching the photo it was told of, by its message's id."""
    message_id = int(re.findall(r"message (\d+)", str(messages[-1].content))[-1])
    return call("attach_to_claim", message_id=message_id)


def test_a_photo_after_a_referral_is_attached_to_the_claim_by_the_model(chat):
    ready_for_the_summary(chat)
    chat.press("Submit claim")
    chat.work()
    start(chat.client, "CLM-1902")
    record_decision(
        chat.client, "CLM-1902", decision="refer", payout=0, reason=REFERRAL
    )
    letter = "NW 1184 on August 25, 2026 was cancelled."
    chat.reader = stub(reading(name="Airline letter", type="letter", content=letter))
    chat.conversation = stub(attach_the_photo, "Thanks, that's with the handler now.")
    chat.send(PHOTO, "image/jpeg")
    assert chat.work()["status"] == "done"
    told = chat.conversation.prompts[0][-1].content
    assert "isn't attached to anything" in told
    claim = chat.client.get("/api/claims/CLM-1902").json()
    assert claim["status"] == "waiting"
    assert claim["documents"][-1]["name"] == "Airline letter"
    drafted = [
        d["name"] for (documents,) in rows(drafts, "documents") for d in documents
    ]
    assert "Airline letter" not in drafted
    assert chat.replies()[-1] == "Thanks, that's with the handler now."
