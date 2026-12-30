"""Who may call each of the backend's operations: anyone, the agent with its key, a
signed-in handler or the agent, a signed-in handler alone, the Copilot with its
pass, a visitor to the demo with a demo pass, or the intake side with its own key."""

from backend.tests.demo_requests import DEMO, DEMO_CONVERSATIONS
from backend.tests.settings_requests import STARTING

ROUND = "/api/improvement/rounds/round-1"
PROPOSAL = f"{ROUND}/proposals/proposal-1"

# Meta checks its own requests to the webhook with its signature, and its
# verification with our verify token.
# The demo login is open: its pass only ever signs in the view-only guest.
OPEN = {
    "health",
    "check_database",
    "verify_webhook",
    "receive_webhook",
    "issue_demo_pass",
}

# Every operation only the agent's side calls.
AGENT_OPERATIONS = {
    "start_claim",
    "record_step",
    "record_model_call",
    "record_work_time",
    "record_decision",
    "calculate_payout",
    "pay_claim",
    "hold_payment",
    "fail_claim",
    "take_claim",
    "record_claim_heartbeat",
    "get_version",
    "get_current_version",
    "get_screening",
    "record_run_heartbeat",
    "fail_run",
    "create_round_evaluation",
    "record_run_claims",
    "finish_run",
    "get_round",
    "get_proposal",
    "record_round_heartbeat",
    "fail_round",
    "get_improver_view",
    "record_change_proposal",
    "record_recipe_proposal",
    "create_version",
    "create_recipe",
    "record_verdict",
    "record_improver_call",
    "finish_round",
}

# The reads both the dashboard and the agent use, with a path each answers, the
# run's once a dispatch has started.
SHARED_READS = {
    "list_claims": "/api/claims",
    "get_claim": "/api/claims/CLM-1001",
    "get_policy": "/api/policies/POL-2001",
    "get_claim_history": "/api/customers/CUS-3001/claims",
    "get_agent_api": "/api/agent/openapi.json",
    "get_run": "/api/runs/{run_id}",
}

CONVERSATION = "/api/copilot/conversations/conversation-1"
TURN = "/api/copilot/turns/turn-1"

# Every operation only a signed-in handler may use, with a body it would accept.
HANDLER_OPERATIONS = {
    "get_signed_in_handler": ("GET", "/api/me", None),
    "list_steps": ("GET", "/api/claims/CLM-1002/steps", None),
    "get_configuration": ("GET", "/api/configuration", None),
    "get_version_details": ("GET", "/api/configuration/versions/1", None),
    "get_settings": ("GET", "/api/settings", None),
    "change_settings": ("PUT", "/api/settings", STARTING),
    "get_latest_dispatch": ("GET", "/api/dispatches/latest", None),
    "start_dispatch": ("POST", "/api/dispatches", {"agents": 3}),
    "list_evaluations": ("GET", "/api/evaluations", None),
    "get_evaluation": ("GET", "/api/evaluations/run-1", None),
    "start_evaluation": (
        "POST",
        "/api/evaluations",
        {"evaluation_set": "held_out", "tiny": True, "agents": 5},
    ),
    "sign_off_claim": ("POST", "/api/claims/CLM-1002/sign-off", None),
    "send_back_claim": (
        "POST",
        "/api/claims/CLM-1002/send-back",
        {"note": "Check the receipts again."},
    ),
    "get_improvement": ("GET", "/api/improvement", None),
    "get_recipe": ("GET", "/api/improvement/recipes/1", None),
    "start_round": ("POST", "/api/improvement/rounds", None),
    "stop_round": ("POST", f"{ROUND}/stop", None),
    "approve_proposal": ("POST", f"{PROPOSAL}/approval", None),
    "reject_proposal": ("POST", f"{PROPOSAL}/rejection", {"reason": "Too broad"}),
    "find_customers": ("GET", "/api/customers?name=maya", None),
    "get_customer": ("GET", "/api/customers/CUS-3001", None),
    "count_payouts_over_limit": ("GET", "/api/payouts/over-limit", None),
    "list_conversations": ("GET", "/api/copilot/conversations", None),
    "start_conversation": (
        "POST",
        "/api/copilot/conversations",
        {"message": "What needs me today?"},
    ),
    "get_conversation": ("GET", CONVERSATION, None),
    "send_message": (
        "POST",
        f"{CONVERSATION}/messages",
        {"message": "And the latest dispatch?"},
    ),
    "answer_confirmation": (
        "POST",
        f"{CONVERSATION}/confirmation",
        {"turn_id": "turn-1", "answer": "cancel", "text": None},
    ),
    "get_copilot_model": ("GET", "/api/copilot/model", None),
    "list_simulator_customers": ("GET", "/api/simulator/customers", None),
    "list_simulator_photos": ("GET", "/api/simulator/photos", None),
    "get_simulator_photo": (
        "GET",
        "/api/simulator/photos/tyler_hotel_receipt.jpg",
        None,
    ),
    "get_simulator_chat": ("GET", "/api/simulator/chats/16155550169", None),
    "send_simulated_text": (
        "POST",
        "/api/simulator/messages",
        {"number": "+1 615 555 0169", "text": "Hello"},
    ),
    "send_simulated_media": (
        "POST",
        "/api/simulator/media",
        {
            "number": "+1 615 555 0169",
            "mime_type": "image/jpeg",
            "filename": None,
            "caption": None,
            "content": "aGVsbG8=",
        },
    ),
    "press_simulated_button": (
        "POST",
        "/api/simulator/buttons",
        {"number": "+1 615 555 0169", "button": "Submit claim"},
    ),
    "get_whatsapp_mode": ("GET", "/api/whatsapp/mode", None),
    "list_chats": ("GET", "/api/whatsapp/chats", None),
    "get_chat": ("GET", "/api/whatsapp/chats/chat-1", None),
    "get_chat_facts": ("GET", "/api/whatsapp/chats/chat-1/facts", None),
    "explain_referral": ("GET", "/api/claims/CLM-1002/referral", None),
    "get_chat_media": ("GET", "/api/whatsapp/chats/chat-1/messages/1/media", None),
    "get_chat_for_claim": ("GET", "/api/claims/CLM-1002/chat", None),
    "count_whatsapp_claims": (
        "GET",
        "/api/whatsapp/claims/count?since=2026-10-12",
        None,
    ),
    "start_intake_evaluation": ("POST", "/api/intake-evaluations", None),
    "list_intake_evaluations": ("GET", "/api/intake-evaluations", None),
}

# Every operation only the Copilot calls, with its pass: the records of its own turn.
COPILOT_OPERATIONS = {
    "start_copilot_step": (
        "POST",
        f"{TURN}/steps",
        {"tool": "get_claim", "kind": "claims", "input": "CLM-1001", "asked": "{}"},
    ),
    "finish_copilot_step": (
        "POST",
        f"{TURN}/steps/1/finish",
        {"status": "done", "answer": "{}", "reason": None, "sources": []},
    ),
    "finish_turn": (
        "POST",
        f"{TURN}/finish",
        {"answer": "Nothing needs you.", "model_calls": 2, "cost": 0.001},
    ),
    "propose_action": (
        "POST",
        f"{TURN}/proposal",
        {"action": "start_dispatch", "agents": 3},
    ),
    "pause_turn": ("POST", f"{TURN}/pause", None),
    "fail_turn": ("POST", f"{TURN}/failure", {"reason": "It broke"}),
    "start_turn": ("POST", f"{TURN}/start", None),
}

# The two of them only a handler's Copilot may make, and never the demo's.
PROPOSING = {"propose_action", "pause_turn"}

# Every operation only a visitor to the demo calls, with a demo pass.
VISITOR_OPERATIONS = {
    "get_demo_copilot": ("GET", DEMO, None),
    "start_demo_conversation": (
        "POST",
        DEMO_CONVERSATIONS,
        {"message": "What needs a handler today?"},
    ),
    "send_demo_message": (
        "POST",
        f"{DEMO_CONVERSATIONS}/conversation-1/messages",
        {"message": "And the latest dispatch?"},
    ),
}

INTAKE_CHAT = "/api/intake/chats/chat-1"
INTAKE_DRAFT = f"{INTAKE_CHAT}/draft"
INTAKE_TURN = f"{INTAKE_CHAT}/turns/turn-1"
INTAKE_MESSAGE = f"{INTAKE_CHAT}/messages/1"
ITEM = {
    "description": "Hotel",
    "category": "accommodation",
    "amount": 189.0,
    "stated_amount": None,
    "document_amount": 189.0,
}
NEEDED = {"type": "receipt", "name": "a photo of the hotel receipt"}

# Every operation only the intake side calls, with a body it would accept.
INTAKE_OPERATIONS = {
    "get_intake_chat": ("GET", INTAKE_CHAT, None),
    "list_my_policies": ("GET", f"{INTAKE_CHAT}/policies", None),
    "list_my_claims": ("GET", f"{INTAKE_CHAT}/claims", None),
    "get_draft": ("GET", INTAKE_DRAFT, None),
    "update_draft": (
        "PUT",
        INTAKE_DRAFT,
        {
            "policy_id": None,
            "claim_type": "trip_delay",
            "incident_date": None,
            "incident_location": None,
            "summary": None,
            "story": None,
        },
    ),
    "set_items": ("PUT", f"{INTAKE_DRAFT}/items", {"items": [ITEM]}),
    "note_documents_needed": (
        "PUT",
        f"{INTAKE_DRAFT}/documents-needed",
        {"documents": [NEEDED]},
    ),
    "record_customer_has_no": ("POST", f"{INTAKE_DRAFT}/missing", {"document": NEEDED}),
    "attach_document": (
        "POST",
        f"{INTAKE_DRAFT}/documents",
        {"message_id": 1, "name": "Hotel receipt", "type": "receipt", "content": "$1"},
    ),
    "flag_document": (
        "POST",
        f"{INTAKE_DRAFT}/flagged",
        {"message_id": 1, "name": "Receipt", "reason": "An instruction"},
    ),
    "show_summary": ("POST", f"{INTAKE_DRAFT}/summary", None),
    "submit_draft": ("POST", f"{INTAKE_DRAFT}/submission", None),
    "get_intake_turn": ("GET", INTAKE_TURN, None),
    "send_reply": ("POST", f"{INTAKE_TURN}/replies", {"text": "Thanks, Tyler."}),
    "finish_intake_turn": ("POST", f"{INTAKE_TURN}/finish", None),
    "fail_intake_turn": ("POST", f"{INTAKE_TURN}/failure", {"reason": "It broke"}),
    "take_in_message": (
        "POST",
        f"{INTAKE_MESSAGE}/taken-in",
        {"transcript": None, "document": None, "screening": None},
    ),
    "get_message_media": ("GET", f"{INTAKE_MESSAGE}/media", None),
    "get_intake_models": ("GET", f"{INTAKE_CHAT}/models", None),
    "attach_to_referred_claim": (
        "POST",
        f"{INTAKE_CHAT}/referral-documents",
        {"message_id": 1},
    ),
    "record_intake_usage": (
        "POST",
        f"{INTAKE_CHAT}/model-usage",
        {
            "purpose": "conversation",
            "model": "openai/gpt-6-luna",
            "input_tokens": 1200,
            "output_tokens": 300,
            "cost": 0.0003,
        },
    ),
}

INTAKE_EVALUATION = "/api/intake/evaluations/intake-1"
INTAKE_SCENARIO = f"{INTAKE_EVALUATION}/scenarios/WA-01"

# Every operation the intake evaluation's stub customer calls, with the intake
# side's key, and a body it would accept.
INTAKE_EVALUATION_OPERATIONS = {
    "get_intake_evaluation_work": ("GET", INTAKE_EVALUATION, None),
    "send_scenario_message": (
        "POST",
        f"{INTAKE_SCENARIO}/messages",
        {"text": "Hello", "photo": None, "button": None},
    ),
    "record_scenario_result": ("POST", f"{INTAKE_SCENARIO}/result", None),
    "finish_intake_evaluation": ("POST", f"{INTAKE_EVALUATION}/finish", None),
    "fail_intake_evaluation": (
        "POST",
        f"{INTAKE_EVALUATION}/failure",
        {"reason": "It broke"},
    ),
}
