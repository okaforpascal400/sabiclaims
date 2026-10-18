"""The chats as the team sees them: the WhatsApp page's list, one chat with its
messages, a message's photo, the chat a claim came in on, the claims that came in on
WhatsApp since a day, and whether the phone simulator is on."""

from datetime import UTC, date, datetime, timedelta

from backend.chats import Scenario, chat_for
from backend.database import engine
from backend.tests.intake_requests import TYLER
from backend.tests.sign_in import signed_in
from backend.tests.whatsapp_claims import CLAIM, whatsapp_claim
from backend.tests.whatsapp_requests import PHOTO, simulate_photo, simulate_text

MAYA = "+1 201 555 0143"
TODAY = datetime.now(UTC).date()


def read(dashboard, path: str):
    return dashboard.get(path, headers=signed_in())


def test_the_chats_the_latest_written_first_without_an_evaluations(client, dashboard):
    chat_id = whatsapp_claim(client)
    simulate_text(dashboard, MAYA, "hello")
    with engine().begin() as db:
        chat_for(db, "+1 303 555 0109", True, Scenario("intake-1", "WA-01"))
    maya, tyler = read(dashboard, "/api/whatsapp/chats").json()
    assert maya == {
        "chat_id": maya["chat_id"],
        "phone": "12015550143",
        "customer_name": None,
        "status": "confirming",
        "simulated": True,
        "summary": None,
        "claim_id": None,
        "customer_wrote_at": maya["customer_wrote_at"],
    }
    assert (tyler["chat_id"], tyler["customer_name"]) == (chat_id, "Tyler Brooks")
    assert (tyler["status"], tyler["claim_id"]) == ("submitted", CLAIM)
    assert tyler["summary"] == "Flight home cancelled, a night near SFO"


def test_a_chat_with_its_messages_and_the_claim_it_became(client, dashboard):
    chat_id = whatsapp_claim(client)
    chat = read(dashboard, f"/api/whatsapp/chats/{chat_id}").json()
    assert (chat["customer_name"], chat["status"]) == ("Tyler Brooks", "submitted")
    assert chat["claim_id"] == CLAIM
    assert [m["kind"] for m in chat["messages"]][-3:] == [
        "summary",
        "buttons",
        "button",
    ]
    assert read(dashboard, "/api/whatsapp/chats/chat-none").status_code == 404


def test_a_messages_photo_as_it_was_sent(dashboard):
    simulate_photo(dashboard, TYLER, PHOTO)
    chat = read(dashboard, f"/api/simulator/chats/{TYLER}").json()
    [photo] = [m for m in chat["messages"] if m["kind"] == "photo"]
    path = f"/api/whatsapp/chats/{chat['chat_id']}/messages/{photo['message_id']}"
    media = read(dashboard, f"{path}/media")
    assert (media.content, media.headers["content-type"]) == (PHOTO, "image/jpeg")
    elsewhere = f"/api/whatsapp/chats/chat-none/messages/{photo['message_id']}/media"
    assert read(dashboard, elsewhere).status_code == 404


def test_the_chat_a_claim_came_in_on(client, dashboard):
    chat_id = whatsapp_claim(client)
    assert read(dashboard, f"/api/claims/{CLAIM}/chat").json()["chat_id"] == chat_id
    from_the_queue = read(dashboard, "/api/claims/CLM-1001/chat")
    assert (from_the_queue.status_code, from_the_queue.json()["detail"]) == (
        404,
        "Claim CLM-1001 didn't come in on WhatsApp",
    )
    assert read(dashboard, "/api/claims/CLM-9999/chat").status_code == 404


def test_the_claims_that_came_in_on_whatsapp_since_a_day(client, dashboard):
    whatsapp_claim(client)
    counted = read(dashboard, f"/api/whatsapp/claims/count?since={TODAY}").json()
    assert counted == {"since": TODAY.isoformat(), "count": 1, "claim_ids": [CLAIM]}
    tomorrow = TODAY + timedelta(days=1)
    later = read(dashboard, f"/api/whatsapp/claims/count?since={tomorrow}").json()
    assert (later["count"], later["claim_ids"]) == (0, [])
    a_year_ago = date(TODAY.year - 1, 1, 1)
    since = read(dashboard, f"/api/whatsapp/claims/count?since={a_year_ago}").json()
    assert since["claim_ids"] == [CLAIM]
    assert read(dashboard, "/api/whatsapp/claims/count").status_code == 422


def test_whether_the_simulator_is_on(dashboard):
    assert read(dashboard, "/api/whatsapp/mode").json() == {"simulator": True}


def test_the_simulator_is_off_while_whatsapp_is_set_up(dashboard, cloud_api):
    assert read(dashboard, "/api/whatsapp/mode").json() == {"simulator": False}
