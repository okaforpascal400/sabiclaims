"""The intake side's operations, each on one confirmed chat and for the intake side's
key alone: the chat's customer, their active policies and their claims' status,
the chat's draft, and submitting it; the turns it works, the customer's messages
and their media, and its replies. Every path names the chat and nothing else, so
the intake side can reach no other customer's records."""

import base64
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import Connection, RowMapping, select, update

from backend import chat_turns, drafts, outbox, whatsapp
from backend.chats import confirmed_chat
from backend.configuration import SCREENING_MODEL
from backend.database import (
    chat_media,
    chat_messages,
    claims,
    customers,
    intake_model_calls,
    now,
    policies,
)
from backend.dependencies import Database, IntakeKey
from backend.free_models import media_model_or_free, model_or_free
from backend.intake_summary import BUTTONS_TEXT, summary_of
from backend.media import media_of
from backend.models import (
    AttachRequest,
    Direction,
    DocumentsNeededRequest,
    Draft,
    DraftChange,
    FailureRequest,
    FlagRequest,
    IntakeChat,
    IntakeMessage,
    IntakeModels,
    IntakeTurn,
    IntakeTurnStatus,
    ItemsRequest,
    MediaInfo,
    MessageKind,
    MessageMedia,
    MissingDocumentRequest,
    MyClaim,
    MyPolicy,
    NamedModel,
    ReplyRequest,
    Summary,
    SummaryButton,
    TakenInRequest,
    UsageRecorded,
    UsageRequest,
)
from backend.outbox import Outgoing

router = APIRouter(dependencies=[IntakeKey])

CHAT = "/api/intake/chats/{chat_id}"
DRAFT = CHAT + "/draft"
TURN = CHAT + "/turns/{turn_id}"
MESSAGE = CHAT + "/messages/{message_id}"
MESSAGE_NOT_FOUND = "Message {message_id} isn't one of this chat's customer's"
NOT_IN_A_WORKING_TURN = "Message {message_id} isn't in a turn that is working"
# The intake side's models: the conversation and the reader of photos and PDFs,
# which takes images; and the transcriber, since the conversation's model takes
# no audio.
CONVERSATION_MODEL = ("openai/gpt-6-luna", "low")
READER_MODEL = ("openai/gpt-6-luna", "low")
TRANSCRIBER_MODEL = ("google/gemini-3.5-flash-lite", "minimal")


def the_chat(chat_id: str, db: Database) -> RowMapping:
    """The confirmed chat a request names."""
    return confirmed_chat(db, chat_id)


Chat = Annotated[RowMapping, Depends(the_chat)]


def claim_of(db: Connection, claim_id: str) -> MyClaim:
    query = select(claims.c.record, claims.c.status).where(
        claims.c.claim_id == claim_id
    )
    row = db.execute(query).mappings().one()
    return MyClaim(**row["record"] | {"status": row["status"]})


@router.get(CHAT, operation_id="get_intake_chat")
def get_intake_chat(chat: Chat, db: Database) -> IntakeChat:
    """Get a confirmed chat, with where it stands and its customer's name."""
    query = select(customers.c.name).where(
        customers.c.customer_id == chat["customer_id"]
    )
    return IntakeChat(
        chat_id=chat["chat_id"],
        status=drafts.chat_status(db, chat),
        customer_name=db.execute(query).scalar_one(),
    )


@router.get(CHAT + "/policies", operation_id="list_my_policies")
def list_my_policies(chat: Chat, db: Database) -> list[MyPolicy]:
    """List the chat's customer's active policies, each with its trip."""
    query = (
        select(policies.c.record)
        .where(policies.c.record["customer_id"].as_string() == chat["customer_id"])
        .order_by(policies.c.policy_id)
    )
    return [
        MyPolicy(**policy, **policy["trip"])
        for policy in db.execute(query).scalars()
        if policy["status"] == drafts.ACTIVE
    ]


@router.get(CHAT + "/claims", operation_id="list_my_claims")
def list_my_claims(chat: Chat, db: Database) -> list[MyClaim]:
    """List the chat's customer's claims in our queue, each with its status."""
    query = (
        select(claims.c.record, claims.c.status)
        .where(
            claims.c.customer_id == chat["customer_id"],
            claims.c.evaluation_id.is_(None),
        )
        .order_by(claims.c.claim_id)
    )
    return [
        MyClaim(**row["record"] | {"status": row["status"]})
        for row in db.execute(query).mappings()
    ]


@router.get(DRAFT, operation_id="get_draft")
def get_draft(chat: Chat, db: Database) -> Draft:
    """Get the chat's open draft, started empty when it has none."""
    return drafts.to_draft(drafts.open_draft(db, chat))


@router.put(DRAFT, operation_id="update_draft")
def update_draft(request: DraftChange, chat: Chat, db: Database) -> Draft:
    """Change what the draft holds of the claim; a null leaves a field as it is."""
    return drafts.change(db, chat, request)


@router.put(DRAFT + "/items", operation_id="set_items")
def set_items(request: ItemsRequest, chat: Chat, db: Database) -> Draft:
    """Set every item claimed on the draft, each with its amounts."""
    return drafts.set_items(db, chat, request.items)


@router.put(DRAFT + "/documents-needed", operation_id="note_documents_needed")
def note_documents_needed(
    request: DocumentsNeededRequest, chat: Chat, db: Database
) -> Draft:
    """Set the documents the draft still needs, each recorded as asked for."""
    return drafts.note_needed(db, chat, request.documents)


@router.post(DRAFT + "/missing", operation_id="record_customer_has_no")
def record_customer_has_no(
    request: MissingDocumentRequest, chat: Chat, db: Database
) -> Draft:
    """Record a document the customer says they don't have."""
    return drafts.note_missing(db, chat, request.document)


@router.post(DRAFT + "/documents", operation_id="attach_document")
def attach_document(request: AttachRequest, chat: Chat, db: Database) -> Draft:
    """Attach a document read from one of the customer's photos to the draft."""
    return drafts.attach(db, chat, request)


@router.post(DRAFT + "/flagged", operation_id="flag_document")
def flag_document(request: FlagRequest, chat: Chat, db: Database) -> Draft:
    """Keep a document the check flagged out of the draft, with the check's reason."""
    return drafts.flag(db, chat, request)


@router.post(DRAFT + "/summary", operation_id="show_summary")
def show_summary(chat: Chat, db: Database) -> Summary:
    """Send the customer the summary of a complete draft, with its two buttons."""
    draft = drafts.summary_shown(db, chat)
    text = summary_of(db, drafts.draft_row(db, draft.draft_id))
    for piece in whatsapp.pieces_of(text):
        outbox.send(db, chat, Outgoing(MessageKind.SUMMARY, piece))
    buttons = (SummaryButton.SUBMIT, SummaryButton.CHANGE)
    outbox.send(db, chat, Outgoing(MessageKind.BUTTONS, BUTTONS_TEXT, buttons))
    return Summary(text=text)


@router.post(DRAFT + "/submission", operation_id="submit_draft")
def submit_draft(chat: Chat, db: Database) -> MyClaim:
    """Submit the draft whose summary the customer saw as a waiting claim."""
    return claim_of(db, drafts.submit(db, chat))


def turn_of(db: Connection, turn: RowMapping) -> IntakeTurn:
    """A turn with the customer's messages it takes, in the order they came."""
    query = (
        select(
            chat_messages,
            chat_media.c.mime_type,
            chat_media.c.filename,
            chat_media.c.size,
        )
        .outerjoin(chat_media)
        .where(chat_messages.c.turn_id == turn["turn_id"])
        .order_by(chat_messages.c.message_id)
    )
    messages = [
        IntakeMessage(
            message_id=row["message_id"],
            kind=row["kind"],
            text=row["text"],
            media=MediaInfo(**row) if row["mime_type"] else None,
            taken_in=row["taken_in_at"] is not None,
        )
        for row in db.execute(query).mappings()
    ]
    return IntakeTurn(
        turn_id=turn["turn_id"],
        number=turn["number"],
        operation=turn["operation"],
        status=chat_turns.status_of(turn),
        messages=messages,
    )


@router.get(TURN, operation_id="get_intake_turn")
def get_intake_turn(chat: Chat, turn_id: str, db: Database) -> IntakeTurn:
    """Get one of the chat's turns, with the customer's messages it takes."""
    return turn_of(db, chat_turns.turn_in(db, chat["chat_id"], turn_id))


@router.post(TURN + "/replies", operation_id="send_reply")
def send_reply(
    request: ReplyRequest, chat: Chat, turn_id: str, db: Database
) -> IntakeTurn:
    """Send the customer a reply in a turn that is working."""
    turn = chat_turns.working_turn(db, chat["chat_id"], turn_id)
    outbox.send(db, chat, Outgoing(MessageKind.REPLY, request.text))
    return turn_of(db, turn)


@router.post(TURN + "/finish", operation_id="finish_intake_turn")
def finish_intake_turn(chat: Chat, turn_id: str, db: Database) -> IntakeTurn:
    """Finish a working turn, opening the next for any message that came meanwhile."""
    turn = chat_turns.working_turn(db, chat["chat_id"], turn_id)
    chat_turns.finish(db, turn)
    return turn_of(db, chat_turns.turn_in(db, chat["chat_id"], turn_id))


@router.post(TURN + "/failure", operation_id="fail_intake_turn")
def fail_intake_turn(
    request: FailureRequest, chat: Chat, turn_id: str, db: Database
) -> IntakeTurn:
    """Fail a working turn with why; its messages wait for the customer's next."""
    chat_turns.working_turn(db, chat["chat_id"], turn_id)
    chat_turns.fail(db, turn_id, request.reason)
    return turn_of(db, chat_turns.turn_in(db, chat["chat_id"], turn_id))


def customers_message(db: Connection, chat_id: str, message_id: int) -> RowMapping:
    """One of the customer's messages in a chat, or raise a 404."""
    query = select(chat_messages).where(
        chat_messages.c.message_id == message_id,
        chat_messages.c.chat_id == chat_id,
        chat_messages.c.direction == Direction.IN,
    )
    message = db.execute(query).mappings().first()
    if message is None:
        raise HTTPException(404, MESSAGE_NOT_FOUND.format(message_id=message_id))
    return message


@router.post(MESSAGE + "/taken-in", operation_id="take_in_message")
def take_in_message(
    request: TakenInRequest, chat: Chat, message_id: int, db: Database
) -> IntakeMessage:
    """Record a message as taken in, with what was read from it and the check."""
    message = customers_message(db, chat["chat_id"], message_id)
    if message["turn_id"] is None:
        raise HTTPException(409, NOT_IN_A_WORKING_TURN.format(message_id=message_id))
    turn = chat_turns.turn_in(db, chat["chat_id"], message["turn_id"])
    if chat_turns.status_of(turn) != IntakeTurnStatus.WORKING:
        raise HTTPException(409, NOT_IN_A_WORKING_TURN.format(message_id=message_id))
    db.execute(
        update(chat_messages)
        .where(chat_messages.c.message_id == message_id)
        .values(**request.model_dump(), taken_in_at=now())
    )
    [taken] = [m for m in turn_of(db, turn).messages if m.message_id == message_id]
    return taken


@router.get(MESSAGE + "/media", operation_id="get_message_media")
def get_message_media(chat: Chat, message_id: int, db: Database) -> MessageMedia:
    """Get the photo, PDF or voice note of one of the customer's messages."""
    media = media_of(db, chat["chat_id"], message_id)
    return MessageMedia(
        mime_type=media["mime_type"],
        filename=media["filename"],
        content=base64.b64encode(media["content"]).decode(),
    )


def named(model: str, reasoning_effort: str) -> NamedModel:
    return NamedModel(model=model, reasoning_effort=reasoning_effort)


@router.get(CHAT + "/models", operation_id="get_intake_models")
def get_intake_models(chat: Chat) -> IntakeModels:
    """Get the models the intake side runs on, each with its reasoning effort."""
    return IntakeModels(
        conversation=named(*model_or_free(*CONVERSATION_MODEL)),
        reader=named(*media_model_or_free(*READER_MODEL)),
        transcriber=named(*media_model_or_free(*TRANSCRIBER_MODEL)),
        screener=named(*model_or_free(*SCREENING_MODEL)),
    )


@router.post(CHAT + "/model-usage", operation_id="record_intake_usage")
def record_intake_usage(
    request: UsageRequest, chat: Chat, db: Database
) -> UsageRecorded:
    """Record the tokens and cost of one of the intake side's model calls."""
    recorded = db.execute(
        intake_model_calls.insert()
        .values(**request.model_dump(), chat_id=chat["chat_id"], created_at=now())
        .returning(intake_model_calls.c.intake_model_call_id)
    ).scalar_one()
    return UsageRecorded(intake_model_call_id=recorded)
