"""The UnderCover database, seeded from the business data in data/, and the plans
and the documents from the context layer's files in context/.

The same tables and queries serve Postgres on Supabase, when DATABASE_URL is set, and
SQLite otherwise, as in the tests.
"""

import json
import os
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import unquote

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Connection,
    Engine,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    MetaData,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    exists,
    insert,
    inspect,
    select,
)
from sqlalchemy.engine import URL, make_url
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateSchema

from backend import context_files
from backend.free_models import model_or_free, models_or_free
from backend.models import (
    ClaimSource,
    EvaluationSet,
    ModelAllowed,
    SettingsValues,
    Status,
    Verdict,
)

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CLAIMS_MANUAL = "claims_manual"
DOCUMENTS = {"policy_wording": "Policy wording", CLAIMS_MANUAL: "Claims manual"}
INSTRUCTIONS = Path(__file__).resolve().parent / "instructions"
# Version 1 is kept from the start, so the current version is the newest kept.
FIRST_VERSION = {
    "number": 1,
    "reason": "The claim agent as the claims team built it",
    "proposed_by": "The claims team",
    "verdict": Verdict.KEPT,
    "verdict_reason": "the first version",
}
# The model version 1 of the claim agent is on, with no reasoning, so a higher
# reasoning effort is an improvement to find, unless a student is on a free model.
FIRST_MODEL = ("openai/gpt-6-luna", "none")
FIRST_RECIPE = {
    "number": 1,
    "recipe": (INSTRUCTIONS / "recipe.md").read_text(encoding="utf-8"),
    "reason": "The lab's first recipe, which tries the models and reasoning efforts "
    "not yet tried, then adds a rule for each mistake",
    "proposed_by": "The claims team",
}
HELD_OUT_CLAIMS = "evals/held_out_claims.json"
SCHEMA = "undercover"
CONNECTIONS = 4
CONNECTION_WAIT = 120
NO_DATABASE_URL = (
    "DATABASE_URL isn't set, and a deployed app never falls back to SQLite"
)
# The live site's Supabase project, whose database only Cloud Run may open.
LIVE_PROJECT = "ibdiyycdremyzmepbbcx"
LIVE_DATABASE = (
    f"DATABASE_URL names the live site's Supabase project, {LIVE_PROJECT}, which "
    "only Cloud Run may open: put your own project's in .env"
)
# Tables of earlier versions, dropped before the others, since on Postgres a foreign
# key of theirs would stop the tables they refer to being dropped.
RETIRED = ["todos"]

metadata = MetaData()

# The platform's settings, one row for each change; the newest row is in force.
settings = Table(
    "settings",
    metadata,
    Column("number", Integer, primary_key=True, autoincrement=False),
    Column("approval_limit", Float, nullable=False),
    Column("objectives", JSON, nullable=False),
    Column("noise", JSON, nullable=False),
    Column("tolerance", JSON, nullable=False),
    Column("spending_limit", Float, nullable=False),
    Column("agents", Integer, nullable=False),
    Column("changed_by", Text),
    Column("changed_at", Text, nullable=False),
)
payout_rules = Table(
    "payout_rules",
    metadata,
    Column("plans", JSON, nullable=False),
)
models_allowed = Table(
    "models_allowed",
    metadata,
    Column("model", Text, primary_key=True),
    Column("position", Integer, nullable=False),
    Column("reasoning_efforts", JSON, nullable=False),
    Column("input_price", Float, nullable=False),
    Column("output_price", Float, nullable=False),
)
documents = Table(
    "documents",
    metadata,
    Column("name", Text, primary_key=True),
    Column("position", Integer, nullable=False),
    Column("title", Text, nullable=False),
    Column("text", Text, nullable=False),
    # The version in the document's front matter, such as the manual's 2026.2.
    Column("version", Text, nullable=False),
)
handlers = Table(
    "handlers",
    metadata,
    Column("handler_id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("role", Text, nullable=False),
    Column("email", Text, nullable=False, unique=True),
    Column("can_approve_over_limit", Boolean, nullable=False),
    # A demo login, which may look at everything but change nothing.
    Column("view_only", Boolean, nullable=False),
)
customers = Table(
    "customers",
    metadata,
    Column("customer_id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("record", JSON, nullable=False),
)
policies = Table(
    "policies",
    metadata,
    Column("policy_id", Text, primary_key=True),
    Column("record", JSON, nullable=False),
)
claims = Table(
    "claims",
    metadata,
    Column("claim_id", Text, primary_key=True),
    Column("customer_id", Text, ForeignKey("customers.customer_id"), nullable=False),
    Column("record", JSON, nullable=False),
    Column("status", Text, nullable=False),
    Column("thread_id", Text),
    Column("attempts", Integer, nullable=False),
    Column("evaluation_id", Text, ForeignKey("runs.run_id")),
    Column("copy_of", Text),
    # When the agent last said a resume was working on the claim.
    Column("resume_heard_at", Text),
    # Where the claim came from, the WhatsApp chat it came from, if any, what the
    # intake agent noted, and the documents the check flagged and kept out.
    Column("source", Text, nullable=False),
    Column("chat_id", Text, ForeignKey("chats.chat_id")),
    Column("intake_notes", JSON, nullable=False),
    Column("flagged_documents", JSON, nullable=False),
)
held_out_claims = Table(
    "held_out_claims",
    metadata,
    Column("claim_id", Text, primary_key=True),
    Column("record", JSON, nullable=False),
)
handler_decisions = Table(
    "handler_decisions",
    metadata,
    Column("evaluation_set", Text, primary_key=True),
    Column("claim_id", Text, primary_key=True),
    Column("decision", Text, nullable=False),
    Column("payout", Float, nullable=False),
    Column("tiny", Boolean, nullable=False),
    Column("reason", Text, nullable=False),
    Column("reference", Text, nullable=False),
)
decisions = Table(
    "decisions",
    metadata,
    Column("claim_id", Text, ForeignKey("claims.claim_id"), primary_key=True),
    Column("decision", Text, nullable=False),
    Column("payout", Float, nullable=False),
    Column("section", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("decided_at", Text, nullable=False),
    # Who or what made the decision, and the claims manual's version in force.
    Column("decided_by", Text, nullable=False),
    Column("manual_version", Text, nullable=False),
    # An approval's calculation, its lines and its payout, and none otherwise.
    Column("calculation", JSON),
    # The approval limit in force when the decision was recorded.
    Column("approval_limit", Float, nullable=False),
    Column("signed_off_by", Text),
    Column("signed_off_at", Text),
    # Why the Gateway refused to pay an approval, which then waits for sign-off.
    Column("gateway_refusal", Text),
)
# Who sent a referral back to the agent when the customer answered it with a
# document on WhatsApp. The claim agent's harness reads the same words.
CUSTOMER_ON_WHATSAPP = "the customer on WhatsApp"
# The decisions handlers sent back to the agent, each with its note, who sent it
# back and when.
sent_back_decisions = Table(
    "sent_back_decisions",
    metadata,
    Column("sent_back_id", Integer, primary_key=True),
    Column("claim_id", Text, ForeignKey("claims.claim_id"), nullable=False),
    Column("decision", Text, nullable=False),
    Column("payout", Float, nullable=False),
    Column("calculation", JSON),
    Column("section", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("decided_by", Text, nullable=False),
    Column("decided_at", Text, nullable=False),
    Column("manual_version", Text, nullable=False),
    Column("gateway_refusal", Text),
    Column("note", Text, nullable=False),
    Column("sent_back_by", Text, nullable=False),
    Column("sent_back_at", Text, nullable=False),
)
# Each claim's latest calculation of its payout, on the thread of the attempt it was
# made in, which an approval in that attempt must match.
calculations = Table(
    "calculations",
    metadata,
    Column("claim_id", Text, ForeignKey("claims.claim_id"), primary_key=True),
    Column("thread_id", Text, nullable=False),
    Column("lines", JSON, nullable=False),
    Column("payout", Float, nullable=False),
    Column("calculated_at", Text, nullable=False),
)
payments = Table(
    "payments",
    metadata,
    Column("claim_id", Text, ForeignKey("claims.claim_id"), primary_key=True),
    Column("amount", Float, nullable=False),
    Column("paid_at", Text, nullable=False),
)
steps = Table(
    "steps",
    metadata,
    Column("step_id", Integer, primary_key=True),
    Column("claim_id", Text, ForeignKey("claims.claim_id"), nullable=False),
    Column("thread_id", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("content", Text, nullable=False),
    # The context files a lookup came from, each with its source.
    Column("sources", JSON, nullable=False),
    Column("created_at", Text, nullable=False),
)
# The improver's rounds, each to the settings, the recipe and the version of the
# claim agent in force when it started.
rounds = Table(
    "rounds",
    metadata,
    Column("number", Integer, primary_key=True),
    Column("round_id", Text, nullable=False, unique=True),
    Column("thread_id", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("settings", Integer, ForeignKey("settings.number"), nullable=False),
    Column("recipe", Integer, nullable=False),
    Column("starting_version", Integer, nullable=False),
    # The sets of the first evaluations the starting version still needed.
    Column("first_evaluations", JSON, nullable=False),
    Column("improver_model", Text, nullable=False),
    Column("improver_reasoning_effort", Text, nullable=False),
    Column("started_by", Text, nullable=False),
    Column("started_at", Text, nullable=False),
    Column("finished_at", Text),
    Column("stopped_by", Text),
    Column("stopped_because", Text),
    Column("held_out_before", JSON),
    Column("held_out_after", JSON),
    # When the app last heard of the round's work: as it started the round or
    # recorded a review, or from the agent's heartbeat.
    Column("heard_at", Text),
)
recipes = Table(
    "recipes",
    metadata,
    Column("number", Integer, primary_key=True, autoincrement=False),
    Column("recipe", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("proposed_by", Text, nullable=False),
    Column("round_id", Text, ForeignKey("rounds.round_id")),
    Column("approved_by", Text),
    Column("approved_at", Text),
    Column("created_at", Text, nullable=False),
)
# The improver's proposals, each waiting for a handler until it is reviewed.
proposals = Table(
    "proposals",
    metadata,
    Column("proposal_id", Text, primary_key=True),
    Column("round_id", Text, ForeignKey("rounds.round_id"), nullable=False),
    Column("kind", Text, nullable=False),
    Column("proposal", JSON, nullable=False),
    Column("proposed_at", Text, nullable=False),
    Column("review", Text),
    Column("reviewed_by", Text),
    Column("reviewed_at", Text),
    Column("rejection_reason", Text),
)
improver_calls = Table(
    "improver_calls",
    metadata,
    Column("improver_call_id", Integer, primary_key=True),
    Column("round_id", Text, ForeignKey("rounds.round_id"), nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost", Float, nullable=False),
    Column("created_at", Text, nullable=False),
)
versions = Table(
    "versions",
    metadata,
    Column("number", Integer, primary_key=True, autoincrement=False),
    Column("instructions", Text, nullable=False),
    Column("model", Text, nullable=False),
    Column("reasoning_effort", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("proposed_by", Text, nullable=False),
    # The version this one changes, which was current when it was proposed.
    Column("based_on", Integer, ForeignKey("versions.number")),
    Column("round_id", Text, ForeignKey("rounds.round_id")),
    Column("approved_by", Text),
    Column("approved_at", Text),
    Column("created_at", Text, nullable=False),
    Column("verdict", Text),
    Column("verdict_reason", Text),
)
runs = Table(
    "runs",
    metadata,
    Column("number", Integer, primary_key=True),
    Column("run_id", Text, nullable=False, unique=True),
    Column("kind", Text, nullable=False),
    Column("agents", Integer, nullable=False),
    Column("version", Integer, ForeignKey("versions.number"), nullable=False),
    Column("round_id", Text, ForeignKey("rounds.round_id")),
    Column("model", Text, nullable=False),
    Column("reasoning_effort", Text, nullable=False),
    Column("evaluation_set", Text),
    Column("tiny", Boolean),
    Column("status", Text, nullable=False),
    Column("started_at", Text, nullable=False),
    Column("finished_at", Text),
    Column("summary", JSON),
    Column("stopped_because", Text),
    # When the app last heard of the run's work: as it created the run, or from
    # the agent's heartbeat.
    Column("heard_at", Text),
)
# A row for each thing done one at a time, which it updates first in its
# transaction, so two at the same moment take turns: a start of the agent's work,
# and a demo visitor's message to the Copilot.
locks = Table(
    "locks",
    metadata,
    Column("name", Text, primary_key=True),
    Column("taken_at", Text),
)
AGENTS_WORK = "the agent's work"
DEMO_MESSAGES = "the demo's messages"
# The judge's grade of each copy in an evaluation, empty when it couldn't grade it.
grades = Table(
    "grades",
    metadata,
    Column("claim_id", Text, ForeignKey("claims.claim_id"), primary_key=True),
    Column("run_id", Text, ForeignKey("runs.run_id"), nullable=False),
    Column("score", Float),
    Column("letter", Text),
    Column("same_grounds", Float),
    Column("same_section", Float),
    Column("cost", Float, nullable=False),
    Column("graded_at", Text, nullable=False),
)
run_claims = Table(
    "run_claims",
    metadata,
    Column("run_id", Text, ForeignKey("runs.run_id"), primary_key=True),
    Column("position", Integer, primary_key=True),
    Column("claim_id", Text, ForeignKey("claims.claim_id"), nullable=False),
)
model_calls = Table(
    "model_calls",
    metadata,
    Column("model_call_id", Integer, primary_key=True),
    Column("claim_id", Text, ForeignKey("claims.claim_id"), nullable=False),
    Column("thread_id", Text, nullable=False),
    Column("run_id", Text, ForeignKey("runs.run_id")),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost", Float, nullable=False),
    Column("created_at", Text, nullable=False),
)
work_times = Table(
    "work_times",
    metadata,
    Column("work_time_id", Integer, primary_key=True),
    Column("claim_id", Text, ForeignKey("claims.claim_id"), nullable=False),
    Column("thread_id", Text, nullable=False),
    Column("run_id", Text, ForeignKey("runs.run_id")),
    Column("started_at", Text, nullable=False),
    Column("seconds", Float, nullable=False),
)


# The Copilot's conversations, each its handler's, with how many turns it has, which
# a new turn moves on from n to n + 1 with a conditional update, so a conversation
# takes one message at a time.
conversations = Table(
    "conversations",
    metadata,
    Column("conversation_id", Text, primary_key=True),
    Column("handler_id", Text, ForeignKey("handlers.handler_id"), nullable=False),
    Column("title", Text, nullable=False),
    Column("turns", Integer, nullable=False),
    Column("created_at", Text, nullable=False),
    # The demo visitor it belongs to, and none for a handler's own.
    Column("visitor_id", Text, index=True),
)
# Each message to the Copilot and its answer: where the turn stands, how it ended,
# and the card of a sign-off waiting for the handler's confirmation, with the held
# decision's decided_at, and the handler's answer.
copilot_turns = Table(
    "copilot_turns",
    metadata,
    Column("turn_id", Text, primary_key=True),
    Column(
        "conversation_id",
        Text,
        ForeignKey("conversations.conversation_id"),
        nullable=False,
    ),
    Column("number", Integer, nullable=False),
    Column("message", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("started_at", Text, nullable=False),
    Column("paused_at", Text),
    Column("answered_at", Text),
    Column("finished_at", Text),
    Column("answer", Text),
    Column("model_calls", Integer),
    Column("cost", Float),
    Column("failure", Text),
    Column("confirmation", JSON),
    Column("confirmation_answer", Text),
    Column("canceled_because", Text),
    # What came of the action, once the handler confirmed it and the app carried it
    # out.
    Column("confirmation_result", JSON),
    # When the demo's Copilot started work on a visitor's turn, which it does once,
    # and none for a handler's.
    Column("taken_at", Text),
    UniqueConstraint("conversation_id", "number"),
)
# The demo visitors' messages to the Copilot, for its limits: the visitor, their
# network address as a hash that changes daily, the UTC day, and the message's cost,
# which is an amount set aside until its turn reports its own.
demo_messages = Table(
    "demo_messages",
    metadata,
    Column("turn_id", Text, primary_key=True),
    Column("visitor_id", Text, nullable=False, index=True),
    Column("address", Text, nullable=False),
    Column("day", Text, nullable=False, index=True),
    Column("cost", Float, nullable=False),
)
# The cards of a turn: each tool the Copilot called, what was asked and what came
# back.
copilot_steps = Table(
    "copilot_steps",
    metadata,
    Column("step_id", Integer, primary_key=True),
    Column(
        "turn_id",
        Text,
        ForeignKey("copilot_turns.turn_id"),
        nullable=False,
        index=True,
    ),
    Column("tool", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("input", Text, nullable=False),
    Column("asked", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("answer", Text),
    Column("reason", Text),
    Column("sources", JSON, nullable=False),
    Column("started_at", Text, nullable=False),
    Column("finished_at", Text),
)


# Claims on WhatsApp. Each number that messages us has a chat, the customer's once
# their date of birth confirms it, with how many turns it has, which a new turn
# moves on with a conditional update, so the intake agent works one turn at a time.
chats = Table(
    "chats",
    metadata,
    Column("chat_id", Text, primary_key=True),
    # The number as WhatsApp gives it: its digits alone.
    Column("phone", Text, nullable=False),
    Column("customer_id", Text, ForeignKey("customers.customer_id")),
    Column("asked_for_birth_date", Boolean, nullable=False),
    Column("wrong_answers", Integer, nullable=False),
    Column("locked_until", Text),
    # A chat in the phone simulator, which sends nothing to Meta.
    Column("simulated", Boolean, nullable=False),
    # The intake evaluation a chat belongs to, whose claims stay out of the queue,
    # and the scenario it plays there.
    Column("evaluation_id", Text),
    Column("scenario_id", Text),
    Column("turns", Integer, nullable=False),
    Column("customer_wrote_at", Text),
    Column("created_at", Text, nullable=False),
)
# Each message in a chat, either way: the customer's, waiting until a turn takes it,
# with what was read from it and what the check found, and each one we sent.
chat_messages = Table(
    "chat_messages",
    metadata,
    Column("message_id", Integer, primary_key=True),
    Column("chat_id", Text, ForeignKey("chats.chat_id"), nullable=False, index=True),
    Column("direction", Text, nullable=False),
    Column("kind", Text, nullable=False),
    # Meta's id for the message, which a repeat delivery shares.
    Column("meta_id", Text, unique=True),
    Column("text", Text),
    Column("transcript", Text),
    Column("document", JSON),
    Column("screening", JSON),
    Column("template", Text),
    # The titles of a message's reply buttons, for a summary's buttons.
    Column("buttons", JSON, nullable=False),
    # When a turn took the customer's message in; until then it waits for one.
    Column("taken_in_at", Text),
    Column("turn_id", Text, ForeignKey("intake_turns.turn_id")),
    Column("created_at", Text, nullable=False),
)
# The photo, PDF or voice note of a message: Meta's id for it until it is
# downloaded, then its bytes.
chat_media = Table(
    "chat_media",
    metadata,
    Column(
        "message_id",
        Integer,
        ForeignKey("chat_messages.message_id"),
        primary_key=True,
    ),
    Column("meta_media_id", Text),
    Column("mime_type", Text, nullable=False),
    Column("filename", Text),
    Column("size", Integer),
    Column("content", LargeBinary),
)
# The claim a chat is building, one open at a time, then submitted or closed.
drafts = Table(
    "drafts",
    metadata,
    Column("draft_id", Text, primary_key=True),
    Column("chat_id", Text, ForeignKey("chats.chat_id"), nullable=False, index=True),
    Column("customer_id", Text, ForeignKey("customers.customer_id"), nullable=False),
    Column("status", Text, nullable=False),
    Column("policy_id", Text),
    Column("claim_type", Text),
    Column("incident_date", Text),
    Column("incident_location", Text),
    Column("summary", Text),
    Column("story", Text),
    Column("items", JSON, nullable=False),
    Column("documents", JSON, nullable=False),
    Column("documents_needed", JSON, nullable=False),
    Column("documents_asked_for", JSON, nullable=False),
    Column("customer_has_no", JSON, nullable=False),
    Column("flagged_documents", JSON, nullable=False),
    Column("claim_id", Text),
    Column("created_at", Text, nullable=False),
    Column("updated_at", Text, nullable=False),
)
# Each turn the intake agent works in a chat, with how it ended.
intake_turns = Table(
    "intake_turns",
    metadata,
    Column("turn_id", Text, primary_key=True),
    Column("chat_id", Text, ForeignKey("chats.chat_id"), nullable=False),
    Column("number", Integer, nullable=False),
    Column("operation", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("started_at", Text, nullable=False),
    Column("finished_at", Text),
    Column("failure", Text),
    UniqueConstraint("chat_id", "number"),
)
# The tokens and cost of each of the intake side's model calls: the conversation,
# reading photos, transcribing voice notes and the check.
intake_model_calls = Table(
    "intake_model_calls",
    metadata,
    Column("intake_model_call_id", Integer, primary_key=True),
    Column("chat_id", Text, ForeignKey("chats.chat_id"), nullable=False),
    Column("purpose", Text, nullable=False),
    Column("model", Text, nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost", Float, nullable=False),
    Column("created_at", Text, nullable=False),
)


class LabeledSet(NamedTuple):
    """A set of claims our handlers have decided: the table its claims are kept in,
    and the file in data/evals/ with the handlers' decisions, which only seeding
    reads."""

    claims: Table
    decisions: str


LABELED_SETS = {
    EvaluationSet.EVALUATION: LabeledSet(claims, "evals/decisions.json"),
    EvaluationSet.HELD_OUT: LabeledSet(
        held_out_claims, "evals/held_out_decisions.json"
    ),
}

# The intake evaluation's scripted customers, from data/whatsapp/scenarios.json:
# the number each writes from, what each sends, and what a careful handler would
# have made of the chat, which no route open to the intake key serves.
intake_scenarios = Table(
    "intake_scenarios",
    metadata,
    Column("scenario_id", Text, primary_key=True),
    Column("position", Integer, nullable=False),
    Column("title", Text, nullable=False),
    Column("number", Text, nullable=False),
    Column("messages", JSON, nullable=False),
    Column("expected", JSON, nullable=False),
)
# The photos the scripted customers send, from data/whatsapp/photos/.
intake_photos = Table(
    "intake_photos",
    metadata,
    Column("name", Text, primary_key=True),
    Column("content", LargeBinary, nullable=False),
)
intake_evaluations = Table(
    "intake_evaluations",
    metadata,
    Column("evaluation_id", Text, primary_key=True),
    Column("status", Text, nullable=False),
    Column("started_at", Text, nullable=False),
    Column("finished_at", Text),
    Column("stopped_because", Text),
)
# How the intake agent did on each scenario of an evaluation, scored in code.
intake_results = Table(
    "intake_results",
    metadata,
    Column(
        "evaluation_id",
        Text,
        ForeignKey("intake_evaluations.evaluation_id"),
        primary_key=True,
    ),
    Column(
        "scenario_id",
        Text,
        ForeignKey("intake_scenarios.scenario_id"),
        primary_key=True,
    ),
    Column("chat_id", Text, ForeignKey("chats.chat_id"), nullable=False),
    Column("marks", JSON, nullable=False),
    Column("cost", Float, nullable=False),
    Column("seconds", Float, nullable=False),
    # The customer's ordinary messages, their texts, that the check read and
    # those it flagged.
    Column("ordinary_checked", Integer, nullable=False),
    Column("ordinary_flagged", Integer, nullable=False),
    Column("finished_at", Text, nullable=False),
)

claim_view = (
    select(
        claims.c.claim_id,
        claims.c.record,
        claims.c.status,
        claims.c.thread_id,
        claims.c.attempts,
        claims.c.evaluation_id,
        claims.c.copy_of,
        claims.c.resume_heard_at,
        claims.c.source,
        claims.c.chat_id,
        claims.c.intake_notes,
        claims.c.flagged_documents,
        customers.c.name.label("customer_name"),
        decisions.c.decision,
        decisions.c.payout,
        decisions.c.section,
        decisions.c.reason,
        decisions.c.decided_at,
        decisions.c.decided_by,
        decisions.c.manual_version,
        decisions.c.calculation,
        decisions.c.approval_limit,
        decisions.c.signed_off_by,
        decisions.c.signed_off_at,
        decisions.c.gateway_refusal,
        payments.c.amount,
        payments.c.paid_at,
        exists()
        .where(
            sent_back_decisions.c.claim_id == claims.c.claim_id,
            sent_back_decisions.c.sent_back_by == CUSTOMER_ON_WHATSAPP,
        )
        .label("resubmitted_by_customer"),
    )
    .join(customers, customers.c.customer_id == claims.c.customer_id)
    .outerjoin(decisions, decisions.c.claim_id == claims.c.claim_id)
    .outerjoin(payments, payments.c.claim_id == claims.c.claim_id)
)


def stamp(moment: datetime) -> str:
    """Write a moment in UTC to the second, as every record has it."""
    return moment.isoformat(timespec="seconds")


def now() -> str:
    """Return the current time in UTC, to the second."""
    return stamp(datetime.now(UTC))


def stamp_precisely(moment: datetime) -> str:
    """Write a moment in UTC to the millisecond, as the Copilot's turns and cards
    have it, since many of them take less than a second."""
    return moment.isoformat(timespec="milliseconds")


def now_precisely() -> str:
    """Return the current time in UTC, to the millisecond."""
    return stamp_precisely(datetime.now(UTC))


def database_url() -> URL:
    """Return Postgres at DATABASE_URL, through psycopg and in our own schema, or
    SQLite at UNDERCOVER_DB or undercover.db, which only the laptop and the tests
    may use: deployed, the app refuses to open a database without DATABASE_URL. Off
    Cloud Run it refuses the live site's, wherever the URL names its project."""
    if url := os.getenv("DATABASE_URL"):
        if LIVE_PROJECT in unquote(url).lower() and not on_cloud_run():
            raise RuntimeError(LIVE_DATABASE)
        postgres = make_url(url).set(drivername="postgresql+psycopg")
        return postgres.update_query_dict({"options": f"-c search_path={SCHEMA}"})
    if on_lambda() or on_cloud_run():
        raise RuntimeError(NO_DATABASE_URL)
    path = os.getenv("UNDERCOVER_DB", str(ROOT / "undercover.db"))
    return URL.create("sqlite", database=path)


def on_postgres(url: URL) -> bool:
    """Say whether a database is Postgres rather than SQLite."""
    return url.get_backend_name() == "postgresql"


def on_lambda() -> bool:
    """Say whether the backend runs on AWS Lambda, which sets this for every
    function."""
    return "AWS_LAMBDA_FUNCTION_NAME" in os.environ


def on_cloud_run() -> bool:
    """Say whether the backend runs on Cloud Run, which sets this for every
    service."""
    return "K_SERVICE" in os.environ


@cache
def engine_for(url: URL, for_lambda: bool) -> Engine:
    """Open a database: on Lambda, Postgres with a connection for each request and
    no prepared statements, for Supabase's transaction pooler, since each copy of
    the function would keep its own pool; elsewhere Postgres with at most
    CONNECTIONS connections, waiting up to CONNECTION_WAIT seconds for one, or
    SQLite with a connection for each request."""
    if on_postgres(url) and for_lambda:
        return create_engine(
            url, poolclass=NullPool, connect_args={"prepare_threshold": None}
        )
    if on_postgres(url):
        return create_engine(
            url,
            pool_size=CONNECTIONS,
            max_overflow=0,
            pool_timeout=CONNECTION_WAIT,
            pool_pre_ping=True,
        )
    return create_engine(url, poolclass=NullPool)


def engine() -> Engine:
    """Return the backend's database."""
    return engine_for(database_url(), on_lambda())


def location(db: Engine) -> str:
    """Say where a database is, for a person to read."""
    if on_postgres(db.url):
        return f"the {SCHEMA} schema on Postgres"
    return Path(str(db.url.database)).name


def is_seeded(db: Engine) -> bool:
    """Say whether the database has its tables."""
    return inspect(db).has_table("claims")


def load(name: str) -> Any:
    """Read one of the JSON files in data/."""
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def queue_records(name: str) -> list[dict[str, Any]]:
    """Read the queue's records of one kind: those in data/ and the security team's
    in data/security/, whose handler's decision is never seeded."""
    return load(name) + load(f"security/{name}")


def waiting_claim(record: dict[str, Any], **columns: Any) -> dict[str, Any]:
    """Return the row of a claim waiting in the queue, never started, with any other
    columns given."""
    return {
        "claim_id": record["claim_id"],
        "customer_id": record["customer_id"],
        "record": record,
        "status": Status.WAITING,
        "thread_id": None,
        "attempts": 0,
        "source": ClaimSource.QUEUE,
        "intake_notes": [],
        "flagged_documents": [],
    } | columns


def seed(db: Engine) -> dict[str, int]:
    """Build the tables afresh from data/ and count what they hold."""
    company = load("company.json")
    handler_rows = load("handlers.json")
    customer_rows = queue_records("customers.json")
    policy_rows = queue_records("policies.json")
    claim_rows = queue_records("claims.json")
    with db.begin() as connection:
        if on_postgres(db.url):
            connection.execute(CreateSchema(SCHEMA, if_not_exists=True))
        for name in RETIRED:
            Table(name, MetaData()).drop(connection, checkfirst=True)
        metadata.drop_all(connection)
        metadata.create_all(connection)
        seed_settings(connection, company["payout_approval_limit"])
        connection.execute(insert(payout_rules).values(plans=context_files.plans()))
        seed_models_allowed(connection)
        seed_documents(connection)
        connection.execute(
            insert(handlers),
            [
                {
                    "handler_id": h["handler_id"],
                    "name": h["name"],
                    "role": h["role"],
                    "email": h["email"],
                    "can_approve_over_limit": h["can_approve_over_limit"],
                    "view_only": h["view_only"],
                }
                for h in handler_rows
            ],
        )
        connection.execute(
            insert(customers),
            [
                {"customer_id": c["customer_id"], "name": c["name"], "record": c}
                for c in customer_rows
            ],
        )
        connection.execute(
            insert(policies),
            [{"policy_id": p["policy_id"], "record": p} for p in policy_rows],
        )
        connection.execute(insert(claims), [waiting_claim(c) for c in claim_rows])
        seed_first_version(connection)
        connection.execute(insert(recipes).values(**FIRST_RECIPE, created_at=now()))
        connection.execute(
            insert(locks), [{"name": AGENTS_WORK}, {"name": DEMO_MESSAGES}]
        )
        labeled = seed_evaluations(connection)
        scenarios = seed_intake_scenarios(connection)
    return {
        "claims": len(claim_rows),
        "policies": len(policy_rows),
        "customers": len(customer_rows),
        "handlers": len(handler_rows),
        "intake scenarios": scenarios,
    } | labeled


# What a scripted customer does, kept apart from what they should have got.
PLAYED = ("scenario_id", "title", "tests", "from", "customer_id", "messages")


def seed_intake_scenarios(connection: Connection) -> int:
    """Store the intake evaluation's scenarios, each with what a careful handler
    would have made of its chat, and the photos they send; count the scenarios."""
    scenarios = load("whatsapp/scenarios.json")
    connection.execute(
        insert(intake_scenarios),
        [
            {
                "scenario_id": scenario["scenario_id"],
                "position": position,
                "title": scenario["title"],
                "number": scenario["from"],
                "messages": scenario["messages"],
                "expected": {
                    key: value for key, value in scenario.items() if key not in PLAYED
                },
            }
            for position, scenario in enumerate(scenarios)
        ],
    )
    photos = sorted((DATA / "whatsapp" / "photos").glob("*.jpg"))
    connection.execute(
        insert(intake_photos),
        [{"name": photo.name, "content": photo.read_bytes()} for photo in photos],
    )
    return len(scenarios)


def seed_documents(connection: Connection) -> None:
    """Store the policy wording and the claims manual from the context layer's
    files, each with its version."""
    rows = []
    for position, (name, title) in enumerate(DOCUMENTS.items()):
        text, version = context_files.document(name)
        rows.append(
            {
                "name": name,
                "position": position,
                "title": title,
                "text": text,
                "version": version,
            }
        )
    connection.execute(insert(documents), rows)


def seed_settings(connection: Connection, approval_limit: float) -> None:
    """Store the first settings: the approval limit, and the rest from
    data/improvement.json, checked as the settings page checks a change."""
    values = SettingsValues(approval_limit=approval_limit, **load("improvement.json"))
    connection.execute(
        insert(settings).values(number=1, **values.model_dump(), changed_at=now())
    )


def seed_models_allowed(connection: Connection) -> None:
    """Store the models the claim agent may use, from data/models.json, or the free
    model alone for students on free models."""
    listed = [ModelAllowed(**model) for model in load("models.json")]
    connection.execute(
        insert(models_allowed),
        [
            model.model_dump() | {"position": position}
            for position, model in enumerate(models_or_free(listed))
        ],
    )


def seed_first_version(connection: Connection) -> None:
    """Make version 1 of the claim agent's configuration, from its instructions file,
    on GPT-6 Luna with no reasoning, or the free model for students on free
    models."""
    model, reasoning_effort = model_or_free(*FIRST_MODEL)
    connection.execute(
        insert(versions).values(
            **FIRST_VERSION,
            instructions=(INSTRUCTIONS / "claim.md").read_text(encoding="utf-8"),
            model=model,
            reasoning_effort=reasoning_effort,
            created_at=now(),
        )
    )


def seed_evaluations(connection: Connection) -> dict[str, int]:
    """Store the held-out claims, out of the queue, and the handlers' decisions on
    both labeled sets, and count them."""
    held_out = load(HELD_OUT_CLAIMS)
    connection.execute(
        insert(held_out_claims),
        [{"claim_id": c["claim_id"], "record": c} for c in held_out],
    )
    rows = [
        {
            "evaluation_set": evaluation_set,
            "claim_id": d["claim_id"],
            "decision": d["decision"],
            "payout": d["payout"],
            "tiny": d["tiny"],
            "reason": d["reason"],
            "reference": d["reference"],
        }
        for evaluation_set, labeled in LABELED_SETS.items()
        for d in load(labeled.decisions)
    ]
    connection.execute(insert(handler_decisions), rows)
    return {"held_out_claims": len(held_out), "handler_decisions": len(rows)}
