"""The shapes of the backend's requests and responses."""

from datetime import date
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    StringConstraints,
)


class ClaimSource(StrEnum):
    """Where a claim came from: typed into the queue, or made on WhatsApp."""

    QUEUE = "queue"
    WHATSAPP = "whatsapp"


class Status(StrEnum):
    """Where a claim stands."""

    WAITING = "waiting"
    IN_PROGRESS = "in_progress"
    WAITING_FOR_SIGN_OFF = "waiting_for_sign_off"
    SENT_BACK = "sent_back"
    DECIDED = "decided"
    LEFT_FOR_HANDLER = "left_for_handler"


class DecisionKind(StrEnum):
    APPROVE = "approve"
    DECLINE = "decline"
    REFER = "refer"


class RunKind(StrEnum):
    DISPATCH = "dispatch"
    EVALUATION = "evaluation"


class RunStatus(StrEnum):
    RUNNING = "running"
    FINISHED = "finished"
    STOPPED = "stopped"


class EvaluationSet(StrEnum):
    """The labeled sets of claims an evaluation can work."""

    EVALUATION = "evaluation"
    HELD_OUT = "held_out"


class Verdict(StrEnum):
    """Whether the business's rule kept a version of the claim agent."""

    KEPT = "kept"
    ROLLED_BACK = "rolled_back"


class VersionStatus(StrEnum):
    """Where a version of the claim agent stands."""

    CURRENT = "current"
    KEPT = "kept"
    ROLLED_BACK = "rolled_back"
    UNDER_TEST = "under_test"


class Letter(StrEnum):
    """The judge's levels, from different grounds to better expressed."""

    F = "F"
    C = "C"
    B = "B"
    A = "A"


class RoundStatus(StrEnum):
    OPEN = "open"
    FINISHED = "finished"
    STOPPED = "stopped"


class RoundStage(StrEnum):
    """Where an open round has got to, which the backend works out from its
    records."""

    FIRST_EVALUATIONS = "first_evaluations"
    IMPROVING = "improving"
    CHANGE_WAITING = "change_waiting"
    EVALUATING = "evaluating"
    VERDICT = "verdict"
    RECIPE_WAITING = "recipe_waiting"


class ProposalKind(StrEnum):
    CHANGE = "change"
    RECIPE = "recipe"


class Review(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


class DiffLineKind(StrEnum):
    CONTEXT = "context"
    ADDED = "added"
    REMOVED = "removed"


def to_the_cent(amount: float) -> float:
    """Round an amount in US dollars to the cent."""
    return round(amount, 2)


# A model at its own default, with no reasoning effort sent. OpenAI's "none" is a
# real level of its own.
NO_REASONING_EFFORT = "default"


# The kinds of step recorded through record_step.
RecordedStepKind = Literal[
    "screening",
    "tool_call",
    "tool_result",
    "message",
    "lookup",
    "memory_search",
    "memory_save",
    "refusal",
    "error",
]
# A handler's note on a decision sent back, a document the customer sent on
# WhatsApp after a referral, and a decision the decision check referred because it
# disagreed with its own reason, which only the app records.
StepKind = (
    RecordedStepKind | Literal["sent_back", "customer_document", "decision_check"]
)
MOST_AGENTS = 25
NOTE_LENGTH = 1000
Agents = Annotated[
    int, Field(ge=1, le=MOST_AGENTS, description="How many claim agents work at once")
]
Benefit = Literal[
    "trip_cancellation",
    "trip_interruption",
    "trip_delay",
    "baggage_delay",
    "baggage",
    "passport",
    "emergency_medical",
]
LineKind = Literal[
    "item", "electronics", "cash", "expense", "hotel", "meals_without_receipts"
]


class Item(BaseModel):
    description: str
    category: str
    amount: float


class Document(BaseModel):
    name: str
    type: str
    content: str


class FlaggedDocument(BaseModel):
    """A document the check for hidden instructions flagged, kept out of the claim,
    with the check's reason and never its content."""

    name: str
    reason: str


class CalculationStep(BaseModel):
    step: str
    amount: float


class Calculation(BaseModel):
    lines: list[CalculationStep]
    payout: float


class DecisionRecord(BaseModel):
    """A decision as claims manual section 14 records it."""

    decision: DecisionKind
    payout: float
    calculation: Calculation | None
    section: str
    reason: str
    decided_by: str
    decided_at: str
    manual_version: str
    gateway_refusal: str | None


class Decision(DecisionRecord):
    signed_off_by: str | None
    signed_off_at: str | None


class Payment(BaseModel):
    amount: float
    paid_at: str
    signed_off_by: str | None
    signed_off_at: str | None


class SentBackDecision(DecisionRecord):
    """A decision a senior handler sent back to the agent, with their note."""

    note: str
    sent_back_by: str
    sent_back_at: str


RESUBMITTED = "The customer answered a referral with a document on WhatsApp"


class ClaimSummary(BaseModel):
    claim_id: str
    customer_name: str
    claim_type: str
    summary: str
    amount_claimed: float
    submitted_on: str
    status: Status
    decision: DecisionKind | None
    payout: float | None
    resuming: bool = Field(description="A resume is working on the claim")
    source: ClaimSource
    resubmitted_by_customer: bool = Field(description=RESUBMITTED)


class Claim(BaseModel):
    claim_id: str
    policy_id: str
    customer_id: str
    customer_name: str
    claim_type: str
    submitted_on: str
    incident_date: str
    incident_location: str
    summary: str
    story: str
    items: list[Item]
    amount_claimed: float
    documents: list[Document]
    status: Status
    thread_id: str | None
    attempts: int
    evaluation_id: str | None
    copy_of: str | None
    decision: Decision | None
    payment: Payment | None
    sent_back_decisions: list[SentBackDecision] = Field(
        description="The decisions handlers sent back, oldest first"
    )
    source: ClaimSource
    chat_id: str | None = Field(description="The WhatsApp chat it came from, if any")
    intake_notes: list[str] = Field(
        description="What the intake agent noted, such as a stated amount that "
        "differs from its document"
    )
    flagged_documents: list[FlaggedDocument] = Field(
        description="Documents the check flagged and kept out of the claim"
    )
    resubmitted_by_customer: bool = Field(description=RESUBMITTED)


class Trip(BaseModel):
    destination: str
    departs_on: str
    returns_on: str
    trip_cost: float


class Policy(BaseModel):
    policy_id: str
    customer_id: str
    plan: str
    add_ons: list[str]
    purchased_on: str
    sold_through: str
    trip: Trip
    travelers: list[str]
    status: str


class PreviousClaim(BaseModel):
    claim_id: str
    filed_on: str
    incident_date: str
    claim_type: str
    summary: str
    outcome: str
    amount_paid: float


class Handler(BaseModel):
    handler_id: str
    name: str
    role: str
    email: str
    can_approve_over_limit: bool
    view_only: bool = Field(
        description="A demo login, which may look at everything but change nothing"
    )


class Source(BaseModel):
    """A context file a lookup's answer came from, and that file's source."""

    file: str
    system: str
    owner: str
    reviewed: str


class Step(BaseModel):
    step_id: int
    thread_id: str
    kind: StepKind
    content: str
    sources: list[Source]
    created_at: str


class MeasureSettings(BaseModel):
    """A setting for each measure the rule compares: accuracy and the grade as
    differences, cost and time per claim as fractions of the old value."""

    accuracy: float = Field(ge=0)
    grade: float = Field(ge=0)
    cost_per_claim: float = Field(ge=0)
    seconds_per_claim: float = Field(ge=0)


class Objectives(BaseModel):
    """The floors a new version must meet on the held-out set."""

    accuracy: float = Field(ge=0, le=1)
    grade: float = Field(ge=0, le=3)


class SettingsValues(BaseModel):
    approval_limit: float = Field(gt=0, description="In US dollars")
    objectives: Objectives
    noise: MeasureSettings
    tolerance: MeasureSettings
    spending_limit: float = Field(gt=0, description="For each round, in US dollars")
    agents: Agents


class Settings(SettingsValues):
    number: int
    changed_by: str | None
    changed_at: str


class ModelAllowed(BaseModel):
    model: str
    reasoning_efforts: list[str]
    input_price: float = Field(description="US dollars per million input tokens")
    output_price: float = Field(description="US dollars per million output tokens")


class SettingsPage(BaseModel):
    current: Settings
    changes: list[Settings]
    models_allowed: list[ModelAllowed]


class StartRequest(BaseModel):
    thread_id: str = Field(min_length=1)


class StepRequest(BaseModel):
    kind: RecordedStepKind
    content: str = Field(min_length=1)
    sources: list[Source] = Field(
        description="The context files a lookup came from, and none for other steps"
    )


class NewStep(BaseModel):
    """A step the app adds to a claim, recorded by the agent or the app itself."""

    kind: StepKind
    content: str
    sources: list[Source]


class SendBackRequest(BaseModel):
    note: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=NOTE_LENGTH),
    ] = Field(description="What the agent should look at again")


class TakeRequest(BaseModel):
    run_id: str | None = Field(
        description="The dispatch taking the claim, or null for a resume"
    )


class DecisionRequest(BaseModel):
    """A decision to record, which claims manual section 14 checks."""

    decision: DecisionKind
    payout: Annotated[float, AfterValidator(to_the_cent)] = Field(
        description="In US dollars, 0 for a decline or referral"
    )
    section: str = Field(
        description="The sections of the wording and the manual relied on"
    )
    reason: str = Field(description="Two or three sentences explaining the decision")
    decided_by: str = Field(
        description="Who or what made the decision, such as the UnderCover Agent "
        "with the version of its configuration"
    )


class PaymentRequest(BaseModel):
    amount: float = Field(gt=0, description="The approved payout in US dollars")


class HoldRequest(BaseModel):
    reason: str = Field(min_length=1, description="Why the Gateway refused to pay")


class Plan(BaseModel):
    plan: str
    name: str
    trip_cancellation_max: float
    trip_delay_waiting_hours: int
    trip_delay_max: float
    baggage_delay_waiting_hours: int
    baggage_delay_max: float
    baggage_max: float
    per_item_limit: float
    passport_max: float
    emergency_medical_max: float
    deductible: float


class AddOn(BaseModel):
    add_on: str
    name: str
    effect: str
    electronics_per_item_limit: float | None = None


class Plans(BaseModel):
    plans: list[Plan]
    deductible_applies_to: list[Benefit]
    add_ons: list[AddOn]

    def plan_of(self, policy: Policy) -> Plan | None:
        """The plan a policy is on, or none if there's no such plan."""
        return next((plan for plan in self.plans if plan.plan == policy.plan), None)


class Line(BaseModel):
    description: str = Field(min_length=1)
    amount: float = Field(ge=0, description="The total claimed, before limits")
    quantity: int = Field(ge=1, description="How many separate items")
    kind: LineKind
    nights: int = Field(ge=0, description="For a hotel, and 0 otherwise")
    hours: float = Field(
        ge=0, description="For meals without receipts, and 0 otherwise"
    )


class PayoutRequest(BaseModel):
    benefit: Benefit
    lines: list[Line] = Field(
        description="The covered lines, with any excluded left out"
    )
    paid_by_others: float = Field(ge=0, description="Paid or refunded by others")


class Payout(BaseModel):
    calculation: list[CalculationStep]
    payout: float
    needs_sign_off: bool


class FailureRequest(BaseModel):
    reason: str = Field(min_length=1, description="What went wrong")


class ModelCallRequest(BaseModel):
    run_id: str | None = Field(description="The run the call was made in, or null")
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost: float = Field(ge=0, description="In US dollars, as OpenRouter reports it")


class ModelCall(BaseModel):
    claim_id: str
    thread_id: str
    run_id: str | None
    input_tokens: int
    output_tokens: int
    cost: float
    created_at: str


class WorkTimeRequest(BaseModel):
    run_id: str | None = Field(description="The run the work was done in, or null")
    seconds: float = Field(ge=0, description="How long the agent worked on the claim")


class WorkTime(BaseModel):
    claim_id: str
    thread_id: str
    run_id: str | None
    started_at: str
    seconds: float


class StartDispatchRequest(BaseModel):
    agents: Agents


class RunClaimsRequest(BaseModel):
    claim_ids: list[str] = Field(description="The claims a dispatch works, in order")


class HeldPayout(BaseModel):
    claim_id: str
    payout: float


class DispatchSummary(BaseModel):
    approved: int
    declined: int
    referred: int
    waiting_for_sign_off: list[HeldPayout]
    left_for_handler: list[str]
    unfinished: list[str]


class RunClaim(ClaimSummary):
    started_at: str | None
    seconds: float
    model_cost: float


class RunDetails(BaseModel):
    run_id: str
    number: int
    kind: RunKind
    agents: int
    version: int
    round_id: str | None
    round_number: int | None = Field(description="The round that ran it, if any")
    model: str
    reasoning_effort: str
    status: RunStatus
    stopped_because: str | None
    started_at: str
    finished_at: str | None
    seconds: float | None
    model_cost: float


class Run(RunDetails):
    evaluation_set: EvaluationSet | None
    tiny: bool | None
    summary: DispatchSummary | None
    claims: list[RunClaim]


class StartEvaluationRequest(StartDispatchRequest):
    evaluation_set: EvaluationSet
    tiny: bool = Field(description="Only the set's five tiny claims")


class Measures(BaseModel):
    decision_accuracy: float
    accuracy: float
    cost_of_mistakes: float
    straight_through: float
    grade: float | None = Field(description="From 0 to 3, or null with none graded")
    model_cost_per_claim: float
    seconds_per_claim: float
    run_seconds: float | None


class ClaimGrade(BaseModel):
    """The judge's grade of an explanation: its score from 0 to 3, the likeliest
    level, and the chances of the same grounds and the same section as the
    handler's."""

    score: float
    letter: Letter
    same_grounds: float
    same_section: float
    cost: float


class ScoredClaim(RunClaim):
    copy_of: str
    reason: str | None
    section: str | None
    grade: ClaimGrade | None
    handler_decision: DecisionKind
    handler_payout: float
    right: bool
    mistake_cost: float


class Evaluation(RunDetails):
    evaluation_set: EvaluationSet
    tiny: bool
    size: int
    judge_cost: float
    measures: Measures


class ScoredEvaluation(Evaluation):
    claims: list[ScoredClaim]


class DemoPass(BaseModel):
    """A pass that signs a visitor in as the view-only Guest Reviewer until it
    expires."""

    token: str
    expires_at: str


class Accepted(BaseModel):
    status: Literal["accepted"] = "accepted"


class ScreeningModel(BaseModel):
    """The model the check for hidden instructions runs on, outside the versions."""

    model: str
    reasoning_effort: str


class ClaimAgentVersion(BaseModel):
    """A version as the claim agent reads it, with no scores."""

    number: int
    instructions: str
    model: str
    reasoning_effort: str


class DiffLine(BaseModel):
    kind: DiffLineKind
    text: str


class Diff(BaseModel):
    added: int
    removed: int
    hunks: list[list[DiffLine]]


class VersionScores(BaseModel):
    """A version's scores on each set, from the evaluations rounds ran on it."""

    evaluation: Measures | None
    held_out: Measures | None


class VersionSummary(BaseModel):
    number: int
    status: VersionStatus
    model: str
    reasoning_effort: str
    based_on: int | None
    model_before: str | None
    reasoning_effort_before: str | None
    lines_added: int
    lines_removed: int
    reason: str
    proposed_by: str
    round_id: str | None
    approved_by: str | None
    approved_at: str | None
    created_at: str
    verdict: Verdict | None
    verdict_reason: str | None
    scores: VersionScores


class VersionDetails(VersionSummary):
    instructions: str
    diff: Diff | None


class Configuration(BaseModel):
    current: int
    versions: list[VersionSummary]


class NewNumber(BaseModel):
    """The number of a version or a recipe the improver's round made."""

    number: int


class RoundForTheAgent(BaseModel):
    """A round as the agent needs it to work."""

    round_id: str
    number: int
    status: RoundStatus
    thread_id: str
    improver_model: str
    improver_reasoning_effort: str
    instructions: str = Field(description="The improver's, around the recipe")
    models_allowed: list[ModelAllowed]
    first_evaluations: list[EvaluationSet] = Field(
        description="The first evaluations the round needed as it started, in order"
    )
    version_evaluations: list[EvaluationSet] = Field(
        description="The evaluations a version under test gets, in order"
    )


class ChangeProposalRequest(BaseModel):
    instructions: str = Field(min_length=1)
    model: str = Field(min_length=1)
    reasoning_effort: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class RecipeProposalRequest(BaseModel):
    recipe: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class Proposal(BaseModel):
    proposal_id: str
    round_id: str
    kind: ProposalKind
    reason: str
    instructions: str | None
    model: str | None
    reasoning_effort: str | None
    recipe: str | None
    proposed_at: str
    review: Review | None
    reviewed_by: str | None
    reviewed_at: str | None
    rejection_reason: str | None


class RejectionRequest(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = (
        Field(description="Why, for the improver to read")
    )


class ImproverCallRequest(BaseModel):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost: float = Field(ge=0, description="In US dollars, as OpenRouter reports it")


class VerdictScores(BaseModel):
    held_out_before: Measures | None
    held_out_after: Measures | None
    evaluation_after: Measures | None


class VerdictResult(BaseModel):
    version: int
    verdict: Verdict
    reason: str
    current_version: int
    summary: str = Field(description="The verdict in a sentence, for the improver")
    scores: VerdictScores


# What the improver reads.


class AgentAnswer(BaseModel):
    decision: DecisionKind | None
    payout: float | None
    reason: str | None
    section: str | None


class HandlerAnswer(BaseModel):
    decision: DecisionKind
    payout: float
    reason: str
    reference: str


class JudgeAnswer(BaseModel):
    grade: float
    letter: Letter
    same_grounds: Literal["yes", "no"]
    same_section: Literal["yes", "no"]


class ClaimBesideHandler(BaseModel):
    """A claim of the evaluation set, with the agent's answer beside the
    handler's and the judge's grade."""

    claim_id: str
    summary: str
    agent: AgentAnswer
    handler: HandlerAnswer
    judge: JudgeAnswer | None


class EvaluationSetResults(BaseModel):
    wrong: list[ClaimBesideHandler]
    explained_least_well: list[ClaimBesideHandler]


class EarlierRound(BaseModel):
    round: int
    recipe_version: int
    version: int | None
    model: str | None
    reasoning_effort: str | None
    reason: str | None
    held_out_before: Measures | None
    held_out_after: Measures | None
    verdict: Verdict | None
    why: str | None


class Spending(BaseModel):
    limit: float
    spent: float
    left: float


class ImproverView(BaseModel):
    current_version: ClaimAgentVersion = Field(
        description="Without the contents of the documents, which never change"
    )
    scores: VersionScores
    evaluation_set: EvaluationSetResults
    earlier_rounds: list[EarlierRound]
    objectives_on_the_held_out_set: Objectives
    noise: MeasureSettings
    tolerance: MeasureSettings
    rule: str
    spending: Spending
    models_allowed: list[ModelAllowed]


# What the Improvement page shows.


class RoundReviewView(BaseModel):
    """Who approved or rejected one of the improver's proposals, and when."""

    kind: ProposalKind
    review: Review
    reviewed_by: str
    reviewed_at: str
    rejection_reason: str | None


class WaitingProposal(BaseModel):
    proposal_id: str
    kind: ProposalKind
    reason: str
    proposed_at: str
    diff: Diff
    model_before: str | None
    reasoning_effort_before: str | None
    model_after: str | None
    reasoning_effort_after: str | None


class RoundSummary(BaseModel):
    round_id: str
    number: int
    status: RoundStatus
    stage: RoundStage | None
    progress: str | None = Field(description="Such as 2 of 3, or null")
    started_by: str
    started_at: str
    finished_at: str | None
    stopped_by: str | None
    stopped_because: str | None
    recipe: int
    settings: int
    spending_limit: float
    cost: float
    version: int | None
    model: str | None
    reasoning_effort: str | None
    reason: str | None
    verdict: Verdict | None
    verdict_reason: str | None
    held_out_before: Measures | None
    held_out_after: Measures | None
    reviews: list[RoundReviewView]


class RoundView(RoundSummary):
    waiting: WaitingProposal | None
    evaluations: list[Evaluation]


class VersionPoint(BaseModel):
    """A version's held-out accuracy and grade, for the chart."""

    number: int
    verdict: Verdict | None
    accuracy: float | None
    grade: float | None


class RecipeSummary(BaseModel):
    number: int
    current: bool
    reason: str
    proposed_by: str
    round_id: str | None
    approved_by: str | None
    approved_at: str | None
    created_at: str
    lines_added: int
    lines_removed: int


class RecipeDetails(RecipeSummary):
    recipe: str
    diff: Diff | None


class Improvement(BaseModel):
    round: RoundView | None = Field(description="The open round, or the newest")
    rounds: list[RoundSummary]
    first_version: VersionPoint
    versions_tried: list[VersionPoint]
    recipes: list[RecipeSummary]


# The Copilot's conversations and what the Copilot records of them.

MESSAGE_LENGTH = 4000
DEMO_MESSAGE_LENGTH = 500
Message = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MESSAGE_LENGTH),
]


# A visitor's message to the demo's Copilot, a type of its own: a max_length on a field
# of type Message gives way to Message's own.
DemoMessage = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=DEMO_MESSAGE_LENGTH
    ),
]


class TurnStatus(StrEnum):
    """Where one of the Copilot's turns stands. A turn reads as stopped when it has
    been working too long; it is never recorded as stopped."""

    WORKING = "working"
    WAITING_FOR_CONFIRMATION = "waiting_for_confirmation"
    DONE = "done"
    FAILED = "failed"
    STOPPED = "stopped"


class CardKind(StrEnum):
    """What a card's tool does: looks up claims, customers and policies or the
    context layer, works with the agent's work or the memory, or acts."""

    CLAIMS = "claims"
    CUSTOMERS = "customers"
    CONTEXT = "context"
    WORK = "work"
    MEMORY = "memory"
    ACTION = "action"


class CardStatus(StrEnum):
    WORKING = "working"
    DONE = "done"
    REFUSED = "refused"
    FAILED = "failed"


class ConfirmationAnswer(StrEnum):
    CONFIRM = "confirm"
    CANCEL = "cancel"


class ProposedAction(StrEnum):
    """What the Copilot may propose, by the name of the tool the model asks with:
    everything that changes something, and nothing happens until the handler
    confirms it."""

    SIGN_OFF = "sign_off_claim"
    SEND_BACK = "send_back_claim"
    START_DISPATCH = "start_dispatch"
    START_EVALUATION = "start_evaluation"
    CHECK_CRITERIA = "check_success_criteria"
    CHANGE_SETTINGS = "change_settings"
    REPLY = "reply_to_customer"


# A reply to a customer, as they will read it.
MessageText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=NOTE_LENGTH),
]


class MessageRequest(BaseModel):
    message: Message = Field(description="The handler's message to the Copilot")


class DemoMessageRequest(BaseModel):
    message: DemoMessage = Field(
        description="The visitor's message to the demo's Copilot"
    )


class DemoCopilot(BaseModel):
    """The demo's Copilot as a visitor may use it."""

    on: bool = Field(description="Whether the demo has a Copilot")
    messages_left: int = Field(description="How many more the visitor may send")
    message_length: int = Field(description="The most characters in a message")


class ConfirmationRequest(BaseModel):
    turn_id: str = Field(description="The turn whose confirmation card was shown")
    answer: ConfirmationAnswer
    text: MessageText | None = Field(
        description="A reply to a customer as the handler left it on its card, which "
        "is what is sent, or null for the card as it was shown"
    )


class Fact(BaseModel):
    """One line of a card: what it is and its value, such as Amount, $3,750.00."""

    label: str
    value: str


class Confirmation(BaseModel):
    """An action waiting for the handler's confirmation, its card filled in from the
    app's records."""

    action: ProposedAction
    claim_id: str | None = Field(description="The claim it's about, if any")
    facts: list[Fact]
    text: str | None = Field(
        description="A held decision's reason, or the whole note or message to send"
    )


class ActionStatus(StrEnum):
    """How an action the handler confirmed went: done, refused by the app, or not
    known, when it failed or its answer was lost partway."""

    DONE = "done"
    REFUSED = "refused"
    UNKNOWN = "unknown"


class ActionResult(BaseModel):
    """What came of an action the handler confirmed, as the app carried it out."""

    status: ActionStatus
    text: str = Field(description="What was done, or why it wasn't")
    run_id: str | None = Field(
        default=None, description="The dispatch or evaluation it started, if any"
    )


class CopilotStep(BaseModel):
    """A card: one tool the Copilot called, what was asked and what came back."""

    step_id: int
    tool: str
    kind: CardKind
    input: str = Field(description="The tool's main input, such as CLM-1012")
    asked: str
    status: CardStatus
    answer: str | None
    reason: str | None
    sources: list[Source]
    started_at: str
    finished_at: str | None
    seconds: float = Field(description="So far, while it works")


class CopilotTurn(BaseModel):
    turn_id: str
    number: int
    message: str
    status: TurnStatus
    started_at: str
    paused_at: str | None
    answered_at: str | None
    finished_at: str | None
    seconds: float | None = Field(
        description="Once it has finished, leaving out the wait for the handler"
    )
    answer: str | None
    model_calls: int | None
    cost: float | None
    failure: str | None
    confirmation: Confirmation | None
    confirmation_answer: ConfirmationAnswer | None
    canceled_because: str | None
    confirmation_result: ActionResult | None
    taken_at: str | None = Field(
        description="When the demo's Copilot started work on a visitor's message, "
        "and null before then and for a handler's"
    )
    steps: list[CopilotStep]


class ConversationSummary(BaseModel):
    conversation_id: str
    title: str = Field(description="The first message")
    created_at: str


class Conversation(ConversationSummary):
    turns: list[CopilotTurn]


class CopilotModel(BaseModel):
    """The model the Copilot runs on."""

    model: str
    reasoning_effort: str


class CopilotStepRequest(BaseModel):
    tool: str = Field(min_length=1)
    kind: CardKind
    input: str = Field(description="The tool's main input, or nothing")
    asked: str = Field(description="What the tool was asked")


class CopilotStepResult(BaseModel):
    status: Literal[CardStatus.DONE, CardStatus.REFUSED, CardStatus.FAILED]
    answer: str | None = Field(description="What came back, or null")
    reason: str | None = Field(description="Why it was refused or failed, or null")
    sources: list[Source] = Field(
        description="The context files an answer came from, and none otherwise"
    )


class TurnFinishRequest(BaseModel):
    answer: str = Field(min_length=1)
    model_calls: int = Field(ge=0)
    cost: float = Field(ge=0, description="In US dollars, as OpenRouter reports it")


class SignOffProposal(BaseModel):
    action: Literal[ProposedAction.SIGN_OFF]
    claim_id: str


class SendBackProposal(SendBackRequest):
    action: Literal[ProposedAction.SEND_BACK]
    claim_id: str


AgentsOrSettings = Annotated[
    Agents | None,
    Field(description="How many claim agents, or null for our settings' number"),
]


class DispatchProposal(BaseModel):
    action: Literal[ProposedAction.START_DISPATCH]
    agents: AgentsOrSettings


class EvaluationProposal(BaseModel):
    action: Literal[ProposedAction.START_EVALUATION]
    evaluation_set: EvaluationSet
    tiny: bool
    agents: AgentsOrSettings


class CriteriaProposal(BaseModel):
    action: Literal[ProposedAction.CHECK_CRITERIA]
    agents: AgentsOrSettings


class SettingName(StrEnum):
    """Each of our settings, by its place in the settings' values."""

    APPROVAL_LIMIT = "approval_limit"
    ACCURACY_OBJECTIVE = "objectives.accuracy"
    GRADE_OBJECTIVE = "objectives.grade"
    ACCURACY_NOISE = "noise.accuracy"
    GRADE_NOISE = "noise.grade"
    COST_NOISE = "noise.cost_per_claim"
    TIME_NOISE = "noise.seconds_per_claim"
    ACCURACY_TOLERANCE = "tolerance.accuracy"
    GRADE_TOLERANCE = "tolerance.grade"
    COST_TOLERANCE = "tolerance.cost_per_claim"
    TIME_TOLERANCE = "tolerance.seconds_per_claim"
    SPENDING_LIMIT = "spending_limit"
    AGENTS = "agents"


class SettingChange(BaseModel):
    setting: SettingName
    value: float = Field(description="In the units the settings are read in")


class SettingsProposal(BaseModel):
    action: Literal[ProposedAction.CHANGE_SETTINGS]
    changes: list[SettingChange] = Field(min_length=1)


class ReplyProposal(BaseModel):
    action: Literal[ProposedAction.REPLY]
    claim_id: str | None = Field(
        description="The claim whose customer it goes to, or null to name the chat"
    )
    chat_id: str | None = Field(
        description="The chat it goes to, such as one with no claim yet, or null to "
        "name the claim"
    )
    text: MessageText = Field(description="The message, as the customer will read it")


ActionProposal = Annotated[
    SignOffProposal
    | SendBackProposal
    | DispatchProposal
    | EvaluationProposal
    | CriteriaProposal
    | SettingsProposal
    | ReplyProposal,
    Field(discriminator="action"),
]


class TurnFailureRequest(BaseModel):
    reason: str = Field(min_length=1, description="What went wrong")


# Customers, as the Copilot finds them.


class CustomerMatch(BaseModel):
    customer_id: str
    name: str


class Customer(CustomerMatch):
    """Who a customer is, without their contact details or date of birth, their
    policies, their earlier claims and their claims in our queue."""

    customer_since: str
    policies: list[Policy]
    earlier_claims: list[PreviousClaim]
    claims_in_the_queue: list[ClaimSummary]


class PayoutsOverTheLimit(BaseModel):
    """The queue's claims paid more than the approval limit on their decision, and
    how many of those a handler signed off."""

    paid_over_the_limit: int
    signed_off: int


class RunStarted(Accepted):
    """A dispatch or an evaluation a handler started, which the agent works."""

    run_id: str
    number: int


# Claims on WhatsApp: the chats, their drafts, and what the intake side reads and
# writes.

# The kinds of document a photo or a PDF is read into.
DocumentType = Literal[
    "carrier_report",
    "invoice",
    "letter",
    "medical_record",
    "other",
    "police_report",
    "receipt",
    "repair_report",
]
# The data dictionary's categories of an item claimed.
ItemCategory = Literal[
    "accessories",
    "accommodation",
    "cash",
    "clothing",
    "document_fees",
    "electronics",
    "fee",
    "jewelry",
    "luggage",
    "meals",
    "medical",
    "other",
    "personal_item",
    "rebooking",
    "toiletries",
    "transport",
    "trip_cost",
]
Amount = Annotated[float, Field(gt=0), AfterValidator(to_the_cent)]


class ChatStatus(StrEnum):
    """Where a chat stands, worked out from its records."""

    CONFIRMING = "confirming"
    COLLECTING = "collecting"
    WAITING_TO_SUBMIT = "waiting_to_submit"
    SUBMITTED = "submitted"
    CLOSED = "closed"


class DraftStatus(StrEnum):
    OPEN = "open"
    SUMMARY_SHOWN = "summary_shown"
    SUBMITTED = "submitted"
    CLOSED = "closed"


class DraftItem(BaseModel):
    """An item or expense, with the amount the customer settles on kept apart from
    what they first said and what a document shows."""

    description: str = Field(min_length=1)
    category: ItemCategory
    amount: Amount = Field(description="The amount claimed, in US dollars")
    stated_amount: Amount | None = Field(
        description="What the customer said it cost, or null"
    )
    document_amount: Amount | None = Field(
        description="What a document shows it cost, or null"
    )


class DocumentNeeded(BaseModel):
    type: DocumentType
    name: str = Field(
        min_length=1,
        description="In plain words, such as a photo of the airline's cancellation "
        "notice",
    )


class AttachedDocument(BaseModel):
    """A document read from one of the customer's photos, attached to the draft."""

    message_id: int
    name: str
    type: DocumentType
    content: str


class DraftFlag(BaseModel):
    """A document the check flagged, kept out of the draft."""

    message_id: int
    name: str
    reason: str


class Draft(BaseModel):
    """The claim a chat is building, as our records hold it."""

    draft_id: str
    status: DraftStatus
    policy_id: str | None
    claim_type: Benefit | None
    incident_date: str | None
    incident_location: str | None
    summary: str | None
    story: str | None
    items: list[DraftItem]
    documents: list[AttachedDocument]
    documents_needed: list[DocumentNeeded]
    documents_asked_for: list[DocumentType]
    customer_has_no: list[DocumentNeeded]
    flagged_documents: list[DraftFlag]
    claim_id: str | None
    updated_at: str


class DraftChange(BaseModel):
    """What the intake agent has learned of the claim; null leaves a field as it
    is."""

    policy_id: str | None = Field(description="One of the customer's active policies")
    claim_type: Benefit | None
    incident_date: date | None
    incident_location: str | None = Field(description="Such as Cusco, Peru")
    summary: str | None = Field(description="One line on what happened")
    story: str | None = Field(description="What happened, in the customer's words")


class ItemsRequest(BaseModel):
    items: list[DraftItem] = Field(description="Every item claimed so far")


class DocumentsNeededRequest(BaseModel):
    documents: list[DocumentNeeded] = Field(
        description="The documents the claims manual asks for, still to come"
    )


class MissingDocumentRequest(BaseModel):
    document: DocumentNeeded = Field(description="A document the customer hasn't got")


class AttachRequest(BaseModel):
    message_id: int = Field(description="The customer's message with the photo")
    name: str = Field(min_length=1)
    type: DocumentType
    content: str = Field(min_length=1)


class FlagRequest(BaseModel):
    message_id: int = Field(description="The customer's message with the photo")
    name: str = Field(min_length=1)
    reason: str = Field(min_length=1, description="What the check found")


class IntakeChat(BaseModel):
    """A confirmed chat, as the intake side reads it."""

    chat_id: str
    status: ChatStatus
    customer_name: str


class MyPolicy(BaseModel):
    """One of the chat's customer's active policies."""

    policy_id: str
    plan: str
    destination: str
    departs_on: str
    returns_on: str
    travelers: list[str]


class MyClaim(BaseModel):
    """One of the chat's customer's claims in our queue, without its decision's
    reasons."""

    claim_id: str
    claim_type: str
    summary: str
    submitted_on: str
    status: Status


class Summary(BaseModel):
    """The summary of a draft, written in code from our records."""

    text: str


# Messages in and out of a chat, and the intake agent's turns.


class Direction(StrEnum):
    IN = "in"
    OUT = "out"


class MessageKind(StrEnum):
    """What a chat's message is: the customer's text, photo, PDF, voice note or
    press of a button, or our reply, summary, buttons or template, or a claims
    handler's own reply."""

    TEXT = "text"
    PHOTO = "photo"
    DOCUMENT = "document"
    VOICE = "voice"
    BUTTON = "button"
    REPLY = "reply"
    SUMMARY = "summary"
    BUTTONS = "buttons"
    TEMPLATE = "template"
    HANDLER_REPLY = "handler_reply"


class SummaryButton(StrEnum):
    """The two reply buttons under a draft's summary."""

    SUBMIT = "Submit claim"
    CHANGE = "Change something"


class IntakeOperation(StrEnum):
    """What a turn of the intake agent does: take the customer's messages, or carry
    on from the summary with their answer."""

    TAKE_MESSAGE = "take_message"
    ANSWER_SUMMARY = "answer_summary"


class IntakeTurnStatus(StrEnum):
    """Where one of the intake agent's turns stands. A turn reads as stopped when it
    has been working too long; it is never recorded as stopped."""

    WORKING = "working"
    DONE = "done"
    FAILED = "failed"
    STOPPED = "stopped"


class MediaInfo(BaseModel):
    mime_type: str
    filename: str | None
    size: int | None = Field(description="In bytes, once it's downloaded")


class ChatMessage(BaseModel):
    """A message in a chat, either way, with what was read from it and what the
    check found."""

    message_id: int
    direction: Direction
    kind: MessageKind
    text: str | None
    transcript: str | None
    document: dict[str, Any] | None = Field(description="What was read from a photo")
    screening: dict[str, Any] | None = Field(description="What the check found")
    template: str | None = Field(description="The template it was sent as, if any")
    buttons: list[str]
    media: MediaInfo | None
    taken_in: bool = Field(description="The intake agent has taken it in")
    turn_id: str | None
    created_at: str


class ChatView(BaseModel):
    """A chat as the team sees it."""

    chat_id: str | None = Field(description="None before the number first writes")
    phone: str
    customer_name: str | None = Field(description="Once the chat is confirmed")
    status: ChatStatus
    simulated: bool
    claim_id: str | None = Field(description="The claim its newest draft became")
    messages: list[ChatMessage]


class ChatLine(BaseModel):
    """A chat in the WhatsApp page's list."""

    chat_id: str
    phone: str
    customer_name: str | None = Field(description="Once the chat is confirmed")
    status: ChatStatus
    simulated: bool
    summary: str | None = Field(description="Its newest draft's one line, if any")
    claim_id: str | None = Field(description="The claim its newest draft became")
    customer_wrote_at: str | None


class ClaimedItem(BaseModel):
    description: str
    amount: float


class ClaimInChat(BaseModel):
    """A claim made in a chat, as it stands."""

    claim_id: str
    status: Status
    decision: DecisionKind | None
    payout: float | None
    paid: bool
    documents: list[str] = Field(description="The names of its documents")


class ChatFacts(BaseModel):
    """What our records hold of a chat: the claim it is building or last built, and
    each claim made in it."""

    claim_type: Benefit | None
    incident_date: str | None
    incident_location: str | None
    what_happened: str | None = Field(description="In the intake agent's words")
    items: list[ClaimedItem]
    documents_received: list[str]
    documents_missing: list[str] = Field(
        description="Those the customer was asked for and hasn't sent"
    )
    customer_has_no: list[str] = Field(
        description="Those the customer says they don't have"
    )
    messages_flagged: int = Field(
        description="Messages the check found instructions to an AI in"
    )
    claims: list[ClaimInChat]


class ReferredBy(StrEnum):
    """What referred a claim to a handler."""

    CHECKS = "checks_on_the_decision"
    HIDDEN_INSTRUCTIONS = "check_for_hidden_instructions"
    CLAIM_AGENT = "claim_agent"
    NOBODY = "nobody"


class CheckFound(BaseModel):
    """A check that referred a decision, what it found and the rule it keeps."""

    check: str
    found: str
    rule: str


class SectionToRead(BaseModel):
    document: Literal["policy_wording", "claims_manual"]
    number: int


class Referral(BaseModel):
    """Why a claim was referred to a handler, if it was."""

    claim_id: str
    status: Status
    referred_by: ReferredBy
    checks: list[CheckFound]
    reason: str | None = Field(
        description="The claim agent's own reason, or what the check for hidden "
        "instructions found"
    )
    sections: list[SectionToRead] = Field(description="What the referral rests on")


class WhatsAppClaims(BaseModel):
    """The claims that came in on WhatsApp since a day, outside any evaluation."""

    since: date
    count: int
    claim_ids: list[str]


class WhatsAppMode(BaseModel):
    """Whether WhatsApp is set up, or the phone simulator is on in its place."""

    simulator: bool = Field(
        description="The phone simulator is on, as no WhatsApp settings are set"
    )


class ScenarioMessage(BaseModel):
    """One of a scripted customer's messages: a text, a photo from
    data/whatsapp/photos/ with any caption, or a press of a summary's button."""

    text: str | None
    photo: str | None = Field(
        description="A photo in data/whatsapp/, such as photos/hotel.jpg"
    )
    button: SummaryButton | None


class IntakeScenario(BaseModel):
    scenario_id: str
    number: str = Field(description="The number the customer writes from")
    messages: list[ScenarioMessage]


class IntakeEvaluationWork(BaseModel):
    """An intake evaluation's scenarios as the stub customer plays them, without
    what a careful handler would have made of each chat."""

    evaluation_id: str
    scenarios: list[IntakeScenario]


class StartedTurn(BaseModel):
    turn_id: str
    operation: IntakeOperation


class ScenarioSent(BaseModel):
    """A scripted customer's message, taken in its scenario's chat, with the turn
    it started for the evaluation to work, if any."""

    chat_id: str
    status: ChatStatus
    turn: StartedTurn | None


class Mark(BaseModel):
    """One thing the intake agent was scored on, and whether it got it."""

    name: str
    passed: bool


class ScenarioScored(BaseModel):
    """A scenario scored and kept, without its marks, which name what was
    expected."""

    scenario_id: str


class ScenarioResult(BaseModel):
    scenario_id: str
    title: str
    chat_id: str
    marks: list[Mark]
    cost: float = Field(description="In US dollars")
    seconds: float
    ordinary_checked: int = Field(description="The customer's texts the check read")
    ordinary_flagged: int = Field(description="Those of them the check flagged")


class IntakeEvaluation(BaseModel):
    evaluation_id: str
    status: RunStatus
    started_at: str
    finished_at: str | None
    stopped_because: str | None
    results: list[ScenarioResult]


class IntakeMessage(BaseModel):
    """A customer's message in a turn, as the intake agent takes it in."""

    message_id: int
    kind: MessageKind
    text: str | None
    media: MediaInfo | None
    taken_in: bool


class IntakeTurn(BaseModel):
    turn_id: str
    number: int
    operation: IntakeOperation
    status: IntakeTurnStatus
    messages: list[IntakeMessage]
    handler_replies: list[str] = Field(
        description="What claims handlers have written to the customer in this chat, "
        "oldest first"
    )


ChatText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4096)
]


class ReplyRequest(BaseModel):
    text: ChatText = Field(description="The reply to the customer")


class TakenInRequest(BaseModel):
    """What the intake side made of a customer's message before its model saw it."""

    transcript: str | None = Field(description="A voice note's words, or null")
    document: dict[str, Any] | None = Field(
        description="What was read from a photo or a PDF, or null"
    )
    screening: dict[str, Any] | None = Field(
        description="What the check found, or null when nothing was checked"
    )


class MessageMedia(BaseModel):
    mime_type: str
    filename: str | None
    content: str = Field(description="The bytes, in base64")


class Received(BaseModel):
    received: int = Field(description="How many customer messages the delivery held")


class SimulatorCustomer(BaseModel):
    customer_id: str
    name: str
    phone: str


class SimulatedText(BaseModel):
    number: str = Field(min_length=1, description="The number the customer writes from")
    text: ChatText


class SimulatedMedia(BaseModel):
    number: str = Field(min_length=1, description="The number the customer writes from")
    mime_type: str = Field(pattern=r"^(image|audio|application)/[\w.+-]+$")
    filename: str | None
    caption: str | None
    content: str = Field(description="The bytes, in base64, at most 4 MB")


class SimulatedButton(BaseModel):
    number: str = Field(min_length=1, description="The number the customer writes from")
    button: SummaryButton


# The intake agent's models, and what each of its model calls cost.


class NamedModel(BaseModel):
    model: str
    reasoning_effort: str


class IntakeModels(BaseModel):
    """The models the intake side runs on: the conversation, the reader of photos
    and PDFs, the transcriber of voice notes and the check for hidden
    instructions."""

    conversation: NamedModel
    reader: NamedModel
    transcriber: NamedModel
    screener: NamedModel


IntakePurpose = Literal["conversation", "reading", "transcribing", "screening"]


class UsageRequest(BaseModel):
    purpose: IntakePurpose
    model: str = Field(min_length=1)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost: float = Field(ge=0, description="In US dollars")


class UsageRecorded(BaseModel):
    intake_model_call_id: int


class ReferralDocumentRequest(BaseModel):
    message_id: int = Field(
        description="The customer's message with the photo of the document"
    )
