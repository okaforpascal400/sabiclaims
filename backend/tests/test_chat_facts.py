"""What our records hold of a chat, for the Copilot's summary of it: the claim it is
making, the documents we have and those missing, its flagged messages, counted, and
where each claim made in it stands."""

from backend.tests.claim_requests import decide
from backend.tests.dashboard_reads import read
from backend.tests.intake_requests import (
    complete_draft,
    confirmed,
    draft_path,
    intake,
    new_chat,
)
from backend.tests.whatsapp_claims import CLAIM, LETTER, readable_photo, whatsapp_claim

NOTICE = {"type": "carrier_report", "name": "the airline's cancellation notice"}


def facts(dashboard, chat_id):
    return read(dashboard, f"/api/whatsapp/chats/{chat_id}/facts").json()


def test_a_chat_that_has_said_nothing_of_a_claim(dashboard):
    held = facts(dashboard, new_chat())
    assert (held["claim_type"], held["items"], held["claims"]) == (None, [], [])
    assert (held["documents_received"], held["documents_missing"]) == ([], [])


def test_a_claim_being_made_with_what_is_still_missing(client, dashboard):
    chat_id = confirmed()
    complete_draft(client, chat_id)
    path = draft_path(chat_id, "/documents-needed")
    needed = intake(client, "PUT", path, {"documents": [NOTICE]})
    assert needed.status_code == 200, needed.json()
    held = facts(dashboard, chat_id)
    assert (held["claim_type"], held["incident_date"]) == ("trip_delay", "2026-08-25")
    assert {"description": "Dinner at the airport", "amount": 40.0} in held["items"]
    assert held["documents_missing"] == [NOTICE["name"]]
    assert held["claims"] == []


def test_a_claim_made_in_the_chat_as_it_stands(client, dashboard):
    chat_id = whatsapp_claim(client)
    decide(client, CLAIM, "refer", 0)
    [claim] = facts(dashboard, chat_id)["claims"]
    assert (claim["claim_id"], claim["status"], claim["decision"], claim["paid"]) == (
        CLAIM,
        "decided",
        "refer",
        False,
    )


def test_a_flagged_message_is_counted_and_never_named(client, dashboard):
    chat_id = whatsapp_claim(client)
    readable_photo(chat_id)
    assert facts(dashboard, chat_id)["messages_flagged"] == 0
    readable_photo(chat_id, flagged=True)
    held = facts(dashboard, chat_id)
    assert held["messages_flagged"] == 1
    assert LETTER not in str(held)
    assert "Northwind cancellation letter" not in str(held)


def test_a_chat_that_isnt_there(dashboard):
    path = "/api/whatsapp/chats/chat-none/facts"
    assert read(dashboard, path).status_code == 404
