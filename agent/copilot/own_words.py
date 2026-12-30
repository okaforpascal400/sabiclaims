"""The rule on what may become a note: only what the handler wrote themself in this
conversation. The words the model wants to keep are looked for in the handler's own
messages, and the note is the whole message they're in as the handler wrote it, so
nothing from a claim, a customer's chat, a document or a tool's answer can be saved,
and a "don't" is never cut off."""

import re

from langchain_core.messages import AnyMessage, HumanMessage

# A phone or a model may write either kind of quotation mark.
STRAIGHT = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'})
# What a model may add around the words it copies.
AROUND = " \t\r\n.,;:!?\"'"


def as_the_handler_wrote(words: str, messages: list[AnyMessage]) -> str | None:
    """The handler's newest message that holds the words, whole and on one line, or
    None when they never wrote them."""
    parts = words.translate(STRAIGHT).strip(AROUND).split()
    if not parts:
        return None
    pattern = re.compile(r"\s+".join(map(re.escape, parts)), re.IGNORECASE)
    for message in reversed(messages):
        if not isinstance(message, HumanMessage):
            continue
        if pattern.search(message.text.translate(STRAIGHT)):
            return " ".join(message.text.split())
    return None
