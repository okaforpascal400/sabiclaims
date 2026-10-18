"""Voice notes a customer sends, transcribed in code before the intake agent's model
sees anything of them: the audio goes to a model that takes it as a base64
input_audio part, which is how OpenRouter takes audio, in the format its type
names. WhatsApp's voice notes are OGG."""

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage

TRANSCRIBE = (
    "Write out exactly what is said in this voice note, in the language it's "
    "spoken in, and nothing else. If nothing can be made out, write nothing."
)
# The audio formats OpenRouter takes, by the subtype of a voice note's media type.
FORMATS = {
    "ogg": "ogg",
    "opus": "ogg",
    "mpeg": "mp3",
    "mp3": "mp3",
    "wav": "wav",
    "x-wav": "wav",
    "aac": "aac",
    "mp4": "m4a",
    "x-m4a": "m4a",
    "flac": "flac",
    "aiff": "aiff",
}
UNKNOWN_FORMAT = "A voice note of type {mime_type} can't be played"


class UnknownFormat(ValueError):
    """A voice note in a format the transcriber doesn't take."""


def format_of(mime_type: str) -> str:
    """The format OpenRouter names a voice note's audio by, from its media type,
    such as ogg for audio/ogg; codecs=opus."""
    subtype = mime_type.split(";", maxsplit=1)[0].strip().removeprefix("audio/")
    if subtype not in FORMATS:
        raise UnknownFormat(UNKNOWN_FORMAT.format(mime_type=mime_type))
    return FORMATS[subtype]


def transcribe(llm: BaseChatModel, mime_type: str, content: str) -> BaseMessage:
    """Ask the transcriber for the words of a voice note in base64, and return its
    reply, whose text is the transcript and which carries the call's cost."""
    audio = {"data": content, "format": format_of(mime_type)}
    message = [
        {"type": "text", "text": TRANSCRIBE},
        {"type": "input_audio", "input_audio": audio},
    ]
    return llm.invoke([{"role": "user", "content": message}])
