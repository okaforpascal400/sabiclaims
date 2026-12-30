"""The actions the model can ask for, each a schema and none a tool that runs: the
graph sends what was asked to the app as a proposal, the handler confirms it on a
card, and the app carries it out. The Copilot has no way to do any of them itself."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from agent.app_terms import EvaluationSet

# The one action whose answer is written in code, once its evaluation has ended.
CHECK_CRITERIA = "check_success_criteria"
CLAIM_IN_FULL = "The claim's id, such as CLM-1003"
Words = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Agents = Annotated[
    int | None,
    Field(
        description="How many claim agents work at once, or null for the number in "
        "our settings"
    ),
]
# Each of our settings, by its place in what get_settings gives.
Setting = Literal[
    "approval_limit",
    "objectives.accuracy",
    "objectives.grade",
    "noise.accuracy",
    "noise.grade",
    "noise.cost_per_claim",
    "noise.seconds_per_claim",
    "tolerance.accuracy",
    "tolerance.grade",
    "tolerance.cost_per_claim",
    "tolerance.seconds_per_claim",
    "spending_limit",
    "agents",
]


class SignOffClaim(BaseModel):
    """Propose signing off a payout held for sign-off, which pays it."""

    model_config = ConfigDict(title="sign_off_claim")

    claim_id: str = Field(description=CLAIM_IN_FULL)


class SendBackClaim(BaseModel):
    """Propose sending a decision held for sign-off back to the claim agent."""

    model_config = ConfigDict(title="send_back_claim")

    claim_id: str = Field(description=CLAIM_IN_FULL)
    note: Words = Field(
        description="What the agent should look at again, up to 1,000 characters"
    )


class StartDispatch(BaseModel):
    """Propose a dispatch of the queue, which works every claim waiting."""

    model_config = ConfigDict(title="start_dispatch")

    agents: Agents


class StartEvaluation(BaseModel):
    """Propose an evaluation of one of our labeled sets, whole or its tiny claims."""

    model_config = ConfigDict(title="start_evaluation")

    evaluation_set: EvaluationSet = Field(
        description="The evaluation set, or the held-out set our criteria use"
    )
    tiny: bool = Field(
        description="Only the set's five tiny claims, rather than all of it"
    )
    agents: Agents


class CheckSuccessCriteria(BaseModel):
    """Propose a check of our three success criteria, which runs an evaluation."""

    model_config = ConfigDict(title=CHECK_CRITERIA)

    agents: Agents = None


class SettingChange(BaseModel):
    """One setting and its new value."""

    setting: Setting
    value: float = Field(
        description="In the units get_settings uses: dollars, shares from 0 to 1, "
        "grades from 0 to 3"
    )


class ChangeSettings(BaseModel):
    """Propose a change to our settings, naming only the settings that change."""

    model_config = ConfigDict(title="change_settings")

    changes: list[SettingChange] = Field(min_length=1)


class ReplyToCustomer(BaseModel):
    """Propose a WhatsApp message to a customer, in a claim's chat or another."""

    model_config = ConfigDict(title="reply_to_customer")

    claim_id: str | None = Field(
        description="The id of the claim it's about, or null for a chat with no claim"
    )
    chat_id: str | None = Field(
        description="The chat's id, for a chat with no claim yet, or null with a claim"
    )
    text: Words = Field(
        description="The message as the customer will read it, up to 1,000 characters, "
        "with no amount of money, payment or approval our records don't hold"
    )


SCHEMAS: list[type[BaseModel]] = [
    SignOffClaim,
    SendBackClaim,
    StartDispatch,
    StartEvaluation,
    CheckSuccessCriteria,
    ChangeSettings,
    ReplyToCustomer,
]
# Each action's schema by the name the model asks with, which the app knows it by.
ACTIONS = {str(schema.model_config.get("title")): schema for schema in SCHEMAS}


def proposal_of(name: str, inputs: dict[str, Any]) -> dict[str, Any]:
    """What the app is asked to propose, or raise pydantic's error for inputs the
    action doesn't take."""
    return {"action": name, **ACTIONS[name].model_validate(inputs).model_dump()}
