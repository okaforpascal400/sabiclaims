"""The way in to the Copilot where only the agent's port is open, as on Cloud Run: a
body posted on to the Copilot's AgentCore app beside the agent, and its answer given
back as it is. It is handed the body alone, so nothing else of a request, such as the
agent's key, can reach the Copilot."""

import httpx
from starlette.responses import JSONResponse, Response

# The Copilot's AgentCore app beside the agent, on the laptop and on Cloud Run.
COPILOT = "http://127.0.0.1:8081/invocations"
# Longer than the app waits for its own call, so a slow Copilot is one that may have
# started to the app, never one that didn't take the work.
TIMEOUT = 15
JSON = "application/json"
NOT_RUNNING = "The Copilot isn't running"
NO_ANSWER = "The Copilot's answer was lost"

copilot = httpx.Client(timeout=TIMEOUT)


def forward(body: bytes) -> Response:
    """Post a body to the Copilot and return its answer, a 503 when it isn't running,
    or a 504 when its answer was lost, so it may have started."""
    try:
        answer = copilot.post(COPILOT, content=body, headers={"Content-Type": JSON})
    except httpx.ConnectError:
        return JSONResponse({"error": NOT_RUNNING}, 503)
    except httpx.TransportError:  # sent, then timed out or cut off
        return JSONResponse({"error": NO_ANSWER}, 504)
    return Response(answer.content, answer.status_code, media_type=JSON)
