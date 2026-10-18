"""The two keys the backend checks: the agent's, which the agent's side sends with
every request, the app sends the agent's AgentCore app on the laptop, and the
backend reads from UNDERCOVER_API_KEY; and the intake side's, which the intake
agent sends with its requests on a chat, read from UNDERCOVER_INTAKE_KEY. Neither
stands in for the other."""

import os
import secrets

AGENTS_KEY = "UNDERCOVER_API_KEY"
INTAKE_KEY = "UNDERCOVER_INTAKE_KEY"


def the_agents_key() -> str:
    """The agent's key, or nothing when none is set."""
    return os.getenv(AGENTS_KEY, "")


def matches(key: str | None, setting: str) -> bool:
    """Say whether a request's key is the one a setting holds, compared in constant
    time. With no key set, no key is."""
    expected = os.getenv(setting, "")
    if not expected or key is None:
        return False
    return secrets.compare_digest(key.encode(), expected.encode())


def is_the_agents(key: str | None) -> bool:
    """Say whether a request's key is the agent's."""
    return matches(key, AGENTS_KEY)


def is_the_intake_key(key: str | None) -> bool:
    """Say whether a request's key is the intake side's."""
    return matches(key, INTAKE_KEY)
