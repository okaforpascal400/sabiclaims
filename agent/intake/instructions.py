"""The intake agent's instructions, written as goals, for the customer the app
confirmed, and the check's own instructions for what customers send on a chat,
which leave the claim agent's check as it is."""

from pathlib import Path

HERE = Path(__file__).parent
INSTRUCTIONS = (HERE / "instructions.md").read_text(encoding="utf-8")
SCREEN_INSTRUCTIONS = (
    (HERE / "screening_instructions.md").read_text(encoding="utf-8").strip()
)


HANDLERS_WROTE = """
## What our claims handlers have told them

Claims handlers wrote these messages to {name} in this chat themselves, oldest first.
Never contradict them, and don't ask again for what they settle.

{replies}
"""


def instructions_for(customer_name: str, handler_replies: list[str]) -> str:
    """The instructions for the chat's confirmed customer, with what claims handlers
    have written to them, if anything."""
    instructions = INSTRUCTIONS.format(name=customer_name)
    if not handler_replies:
        return instructions
    replies = "\n".join(f"- {' '.join(reply.split())}" for reply in handler_replies)
    return instructions + HANDLERS_WROTE.format(name=customer_name, replies=replies)
