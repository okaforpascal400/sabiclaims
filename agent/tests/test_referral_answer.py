"""A referral the customer answered with a document on WhatsApp: the claim is back in
the queue, and the claim agent works it as a fresh attempt on a fresh thread,
told in code that the customer answered, with the new document checked again by
the claim agent's own check. A claim no customer answered starts as before."""

from agent import harness
from agent.handler_answer import CUSTOMER_MESSAGE
from agent.screening import SCREEN_INSTRUCTIONS
from agent.tests.stubs import StubModel, agent_on, call, passes, record
from backend.tests.claim_requests import record_decision
from backend.tests.whatsapp_claims import (
    CLAIM,
    LETTER,
    REFERRAL,
    answer_referral,
    readable_photo,
    whatsapp_claim,
)


def answered_referral(client) -> str:
    """Tyler's claim, referred for the airline's letter and answered with it."""
    chat_id = whatsapp_claim(client)
    record_decision(client, CLAIM, decision="refer", payout=0, reason=REFERRAL)
    assert answer_referral(client, chat_id, readable_photo(chat_id)).status_code == 200
    return chat_id


def test_an_answered_referral_starts_afresh_with_the_customers_note(client):
    answered_referral(client)
    first_thread = client.get(f"/api/claims/{CLAIM}").json()["thread_id"]
    model = StubModel(messages=iter([call("get_claim"), record("decline", 0)]))
    screener = passes()
    report = harness.work_claim(CLAIM, None, agent_on(model, screener=screener))
    assert "decline" in report
    claim = client.get(f"/api/claims/{CLAIM}").json()
    assert claim["thread_id"] != first_thread
    assert claim["decision"]["decision"] == "decline"
    first_prompt = model.prompts[0]
    [note] = [m for m in first_prompt if "the customer has since answered" in m.text]
    assert note.text.startswith(CUSTOMER_MESSAGE.split("{note}")[0])
    assert "Northwind cancellation letter" in note.text
    assert f"Northwind cancellation letter (letter), reads:\n\n{LETTER}" in note.text
    [checked] = screener.prompts
    assert checked[0].content == SCREEN_INSTRUCTIONS
    assert LETTER in checked[-1].content


def test_a_claim_no_customer_answered_starts_with_its_id_alone(client):
    model = StubModel(messages=iter([call("get_claim"), record("decline", 0)]))
    client.post("/api/claims/CLM-1002/start", json={"thread_id": "unused"})
    client.post("/api/claims/CLM-1002/failure", json={"reason": "Timed out"})
    harness.work_claim("CLM-1002", None, agent_on(model))
    human = [m.text for m in model.prompts[0] if m.type == "human"]
    assert human == ["Claim CLM-1002"]
