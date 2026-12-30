"""The demo's Copilot as the tests drive it: a visitor sends a message through the app
as the sidebar does, the app asks the stand-in for the demo's Copilot, which keeps the
payload, and the demo's own app works that turn within its request."""

from dataclasses import dataclass, field
from typing import Any

from fastapi.testclient import TestClient

from agent.copilot import demo
from backend.tests.copilot_requests import latest
from backend.tests.demo_requests import QUESTION, a_visitor, read, write


@dataclass
class Demo:
    """Drives visitors' turns through the app and the demo's Copilot, and keeps each
    turn as its visitor reads it."""

    dashboard: TestClient
    payloads: list[dict[str, Any]]
    turns: list[dict[str, Any]] = field(default_factory=list)

    def work(self) -> None:
        """Have the demo's app work the turn the app last asked for."""
        with TestClient(demo.app) as app:
            answered = app.post("/invocations", json=self.payloads[-1])
        assert answered.json() == demo.WORKED, answered.json()

    def ask(
        self,
        message: str = QUESTION,
        conversation_id: str | None = None,
        visitor: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Send a message as a visitor, a new one unless one is given, have it worked,
        and return the turn."""
        headers = visitor or a_visitor()
        sent = write(self.dashboard, headers, message, conversation_id)
        assert sent.status_code == 202, sent.json()
        self.work()
        shown = read(self.dashboard, headers, sent.json()["conversation_id"]).json()
        self.turns.append(latest(shown))
        return self.turns[-1]
