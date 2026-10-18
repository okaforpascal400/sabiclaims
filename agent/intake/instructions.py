"""The intake agent's instructions, written as goals, for the customer the app
confirmed, and the check's own instructions for what customers send on a chat,
which leave the claim agent's check as it is."""

from pathlib import Path

HERE = Path(__file__).parent
INSTRUCTIONS = (HERE / "instructions.md").read_text(encoding="utf-8")
SCREEN_INSTRUCTIONS = (
    (HERE / "screening_instructions.md").read_text(encoding="utf-8").strip()
)


def instructions_for(customer_name: str) -> str:
    """The instructions for the chat's confirmed customer."""
    return INSTRUCTIONS.format(name=customer_name)
