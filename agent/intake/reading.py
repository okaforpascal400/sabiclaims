"""Photos and PDFs a customer sends, read into documents by a vision model in code,
before the intake agent's model sees anything of them: Structured Outputs in a
strict tool call, as the check uses, with amounts copied as printed and a photo it
can't read marked so rather than guessed at."""

from typing import Any, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from pydantic import BaseModel, Field

from agent.app_terms import DocumentType

PDF = "application/pdf"
READ_INSTRUCTIONS = (
    "You read photos and PDFs that customers of UnderCover Travel Insurance send "
    "with a claim.\n"
    "Say whether the document can be read. If it's too blurred, too dark, cut off "
    "or not a document at all, say it can't be read and why, and don't guess at "
    "anything in it.\n"
    "If it can be read, name it in a few plain words, such as Hotel receipt from "
    "the Bayview Inn, give its type, and copy what it says: every name, date, "
    "item and amount exactly as printed, with the currency."
)


class Reading(BaseModel):
    """What was read from a photo or a PDF."""

    readable: bool = Field(description="True if the document can be read")
    problem: str | None = Field(
        description="Why it can't be read, such as too blurred, or null"
    )
    name: str | None = Field(description="The document in a few plain words, or null")
    type: DocumentType | None = Field(
        description="The kind of document, or null. Anything an airline, train, bus "
        "or ferry company issued about a delay, a cancellation, a rebooking or "
        "baggage, such as a disruption notice, is a carrier_report"
    )
    content: str | None = Field(
        description="What it says, with every amount as printed, or null"
    )


def attachment(mime_type: str, filename: str | None, content: str) -> dict[str, Any]:
    """A photo or a PDF as a part of a model's input, from its base64."""
    data = f"data:{mime_type};base64,{content}"
    if mime_type == PDF:
        return {
            "type": "file",
            "file": {"filename": filename or "document.pdf", "file_data": data},
        }
    return {"type": "image_url", "image_url": {"url": data}}


def read(
    llm: BaseChatModel, mime_type: str, filename: str | None, content: str
) -> tuple[BaseMessage, Reading | None]:
    """Ask the vision model what a photo or a PDF says, and return its reply, which
    carries the call's cost, and what it read, or none when its answer can't be
    read."""
    reader = llm.with_structured_output(
        Reading, method="function_calling", strict=True, include_raw=True
    )
    messages = [
        {"role": "system", "content": READ_INSTRUCTIONS},
        {"role": "user", "content": [attachment(mime_type, filename, content)]},
    ]
    result = cast(dict[str, Any], reader.invoke(messages))
    return result["raw"], result["parsed"]
