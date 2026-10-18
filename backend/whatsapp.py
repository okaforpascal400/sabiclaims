"""Meta's WhatsApp Cloud API, the one module that talks to it: checking a webhook
request's signature over its raw body with the app secret, answering the
verification request, sending a text, a message with reply buttons or a template,
and downloading a message's media. The Graph API's address and WhatsApp's limits
are written here alone."""

import hashlib
import hmac
from typing import Any

import httpx

from backend.whatsapp_settings import CloudApi

GRAPH_API = "https://graph.facebook.com/v23.0"
SIGNATURE_PREFIX = "sha256="
SUBSCRIBE = "subscribe"
TIMEOUT = 15
# The language the templates are approved in.
TEMPLATE_LANGUAGE = "en_US"
# The longest text message, the longest body of a message with reply buttons, and
# the longest button title WhatsApp takes.
TEXT_LIMIT = 4096
BUTTONS_BODY_LIMIT = 1024
BUTTON_TITLE_LIMIT = 20

# The approved templates our updates go as outside WhatsApp's 24-hour window, by
# the kind of update, each with its approved wording, whose {{1}}, {{2}} and so on
# are its body's parameters in order.
TEMPLATES = {
    "paid": "undercover_claim_paid",
    "held": "undercover_claim_held",
    "declined": "undercover_claim_declined",
    "referred": "undercover_claim_referred",
    "draft_closed": "undercover_draft_closed",
}
TEMPLATE_WORDING = {
    "undercover_claim_paid": (
        "Good news: your UnderCover claim {{1}} is approved, and we've paid you "
        "{{2}}. Reply here if you'd like to see how we worked it out."
    ),
    "undercover_claim_held": (
        "Good news: your UnderCover claim {{1}} is approved. A senior claims "
        "handler is reviewing the payment, and we'll message you here as soon as "
        "it's paid."
    ),
    "undercover_claim_declined": (
        "We're sorry: we can't pay your UnderCover claim {{1}}. The decision relies "
        "on {{2}} of your policy wording. {{3}}"
    ),
    "undercover_claim_referred": (
        "Your UnderCover claim {{1}} needs a closer look, so a claims handler will "
        "review it, usually within a day. {{2}} If they need a document from you, "
        "you can send a photo of it here, in this chat."
    ),
    "undercover_draft_closed": (
        "We've closed the claim you started with UnderCover on {{1}}, as we haven't "
        "heard from you for 30 days. Message us here any time to start again."
    ),
}

meta = httpx.Client(base_url=GRAPH_API, timeout=TIMEOUT)


def template_text(name: str, parameters: list[str]) -> str:
    """A template's wording with its parameters in place, as the customer reads it."""
    text = TEMPLATE_WORDING[name]
    for number, parameter in enumerate(parameters, start=1):
        text = text.replace(f"{{{{{number}}}}}", parameter)
    return text


def pieces_of(text: str) -> list[str]:
    """A text in pieces WhatsApp takes, each at most TEXT_LIMIT long, split between
    lines where it can be and within a line too long on its own."""
    lines = [
        line[start : start + TEXT_LIMIT]
        for line in text.split("\n")
        for start in range(0, max(len(line), 1), TEXT_LIMIT)
    ]
    pieces = [lines[0]]
    for line in lines[1:]:
        if len(pieces[-1]) + 1 + len(line) <= TEXT_LIMIT:
            pieces[-1] += "\n" + line
        else:
            pieces.append(line)
    return pieces


def signature_valid(app_secret: str, body: bytes, signature: str | None) -> bool:
    """Say whether a request's X-Hub-Signature-256 is Meta's over its raw body,
    compared in constant time."""
    if not signature or not signature.startswith(SIGNATURE_PREFIX):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    given = signature.removeprefix(SIGNATURE_PREFIX)
    return hmac.compare_digest(expected.encode(), given.encode(errors="replace"))


def verified(api: CloudApi, mode: str, token: str) -> bool:
    """Say whether Meta's verification request carries our verify token."""
    return mode == SUBSCRIBE and hmac.compare_digest(
        token.encode(errors="replace"), api.verify_token.encode()
    )


def post_message(api: CloudApi, to: str, message: dict[str, Any]) -> str:
    """Send one message to a number and return Meta's id for it."""
    response = meta.post(
        f"/{api.phone_number_id}/messages",
        headers={"Authorization": f"Bearer {api.access_token}"},
        json={"messaging_product": "whatsapp", "to": to, **message},
    )
    response.raise_for_status()
    return response.json()["messages"][0]["id"]


def send_text(api: CloudApi, to: str, text: str) -> str:
    return post_message(api, to, {"type": "text", "text": {"body": text}})


def send_buttons(api: CloudApi, to: str, text: str, buttons: list[str]) -> str:
    """Send a message with a reply button for each title, its id the title."""
    interactive = {
        "type": "button",
        "body": {"text": text},
        "action": {
            "buttons": [
                {"type": "reply", "reply": {"id": title, "title": title}}
                for title in buttons
            ]
        },
    }
    return post_message(api, to, {"type": "interactive", "interactive": interactive})


def send_template(api: CloudApi, to: str, name: str, parameters: list[str]) -> str:
    """Send an approved template with its body's parameters, in order."""
    template = {
        "name": name,
        "language": {"code": TEMPLATE_LANGUAGE},
        "components": [
            {
                "type": "body",
                "parameters": [{"type": "text", "text": p} for p in parameters],
            }
        ],
    }
    return post_message(api, to, {"type": "template", "template": template})


def download_media(api: CloudApi, media_id: str) -> bytes:
    """Download a message's media: its address from the Graph API, then its
    bytes, both with the access token."""
    headers = {"Authorization": f"Bearer {api.access_token}"}
    found = meta.get(f"/{media_id}", headers=headers)
    found.raise_for_status()
    media = meta.get(found.json()["url"], headers=headers)
    media.raise_for_status()
    return media.content
