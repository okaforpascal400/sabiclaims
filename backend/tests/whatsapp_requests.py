"""WhatsApp in the tests: Meta's settings, a stand-in for its Graph API that records
each request, deliveries signed as Meta signs them, and the phone simulator's
requests as a signed-in handler sends them."""

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass, field
from itertools import count

import httpx

from backend.tests.sign_in import signed_in

META_APP_SIGNING = "test-app-secret"
META_VERIFICATION = "test-verify-token"
META_ACCESS = "test-access-token"
PHONE_NUMBER_ID = "1234567890"
CLOUD_API = {
    "WHATSAPP_ACCESS_TOKEN": META_ACCESS,
    "WHATSAPP_PHONE_NUMBER_ID": PHONE_NUMBER_ID,
    "WHATSAPP_APP_SECRET": META_APP_SIGNING,
    "WHATSAPP_VERIFY_TOKEN": META_VERIFICATION,
}
MEDIA_URL = "https://lookaside.example/media/1"
PHOTO = b"\xff\xd8\xff a photo"


class MediaRefused:
    """How the stand-in refuses the media id GONE, as Meta does once media expires."""

    STATUS = "404"


GONE = "gone"


@dataclass
class MetaStandIn:
    """Stands in for the Graph API, answering each send with a new id and each
    media download with its media, PHOTO unless a test says, and keeping every
    request."""

    requests: list[httpx.Request] = field(default_factory=list)
    ids: count = field(default_factory=count)
    media: bytes = PHOTO

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "POST":
            sent = {"messages": [{"id": f"wamid.out-{next(self.ids)}"}]}
            return httpx.Response(200, json=sent)
        if str(request.url) == MEDIA_URL:
            return httpx.Response(200, content=self.media)
        if request.url.path.endswith(f"/{GONE}"):
            return httpx.Response(int(MediaRefused.STATUS))
        return httpx.Response(200, json={"url": MEDIA_URL})

    @property
    def sent(self) -> list[dict]:
        """The bodies of the messages sent."""
        return [json.loads(r.content) for r in self.requests if r.method == "POST"]

    @property
    def downloads(self) -> list[str]:
        return [str(r.url) for r in self.requests if r.method == "GET"]


def signature(body: bytes, secret: str = META_APP_SIGNING) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def delivery(*messages: dict) -> bytes:
    """A delivery of customer messages, as Meta posts it."""
    value = {"messaging_product": "whatsapp", "messages": list(messages)}
    return json.dumps({"entry": [{"changes": [{"value": value}]}]}).encode()


def text_message(number: str, text: str, meta_id: str) -> dict:
    return {"from": number, "id": meta_id, "type": "text", "text": {"body": text}}


def photo_message(number: str, meta_id: str, media_id: str = "media-1") -> dict:
    return {
        "from": number,
        "id": meta_id,
        "type": "image",
        "image": {"id": media_id, "mime_type": "image/jpeg", "caption": "hotel"},
    }


def button_message(number: str, meta_id: str, title: str = "Submit claim") -> dict:
    """A press of one of the summary's reply buttons, as Meta delivers it."""
    reply = {"id": title, "title": title}
    return {
        "from": number,
        "id": meta_id,
        "type": "interactive",
        "interactive": {"type": "button_reply", "button_reply": reply},
    }


def deliver(caller, body: bytes, signed: str | None = None):
    """Post a delivery to the webhook, signed with our app secret unless told."""
    headers = {"X-Hub-Signature-256": signed if signed is not None else signature(body)}
    return caller.post("/api/whatsapp/webhook", content=body, headers=headers)


def simulate_text(caller, number: str, text: str):
    body = {"number": number, "text": text}
    return caller.post("/api/simulator/messages", json=body, headers=signed_in())


def simulate_media(
    caller, number: str, content: bytes, mime_type: str, caption: str | None = None
):
    """Send a photo, a PDF or a voice note as the customer on a number."""
    body = {
        "number": number,
        "mime_type": mime_type,
        "filename": None,
        "caption": caption,
        "content": base64.b64encode(content).decode(),
    }
    return caller.post("/api/simulator/media", json=body, headers=signed_in())


def simulate_photo(caller, number: str, content: bytes, caption: str | None = None):
    return simulate_media(caller, number, content, "image/jpeg", caption)


def press_button(caller, number: str, button: str):
    body = {"number": number, "button": button}
    return caller.post("/api/simulator/buttons", json=body, headers=signed_in())
