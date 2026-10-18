"""Students on free models: with MODEL_NAME set, that model takes the place of every
model in the product, with no reasoning effort, except for reading photos and
transcribing voice notes, which most free models can't do: those take the free
model in FREE_MEDIA_MODEL, or a free model that reads images and audio. This is the
one place that reads these settings."""

import os

from backend.models import NO_REASONING_EFFORT, ModelAllowed

FREE_MEDIA_MODEL = "FREE_MEDIA_MODEL"
# A free model on OpenRouter that takes images and audio. [ASSUMPTION] The live
# check in phase 6 confirms it reads photos and OGG voice notes, or swaps in
# nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free.
DEFAULT_FREE_MEDIA_MODEL = "thinkingmachines/inkling:free"


def free_model() -> str | None:
    """Return the model in MODEL_NAME, for students on free models, or none."""
    return os.getenv("MODEL_NAME") or None


def model_or_free(model: str, reasoning_effort: str) -> tuple[str, str]:
    """Return the model and reasoning effort given, or the free model with no
    reasoning effort when there is one."""
    free = free_model()
    return (free, NO_REASONING_EFFORT) if free else (model, reasoning_effort)


def media_model_or_free(model: str, reasoning_effort: str) -> tuple[str, str]:
    """Return the model and reasoning effort given for photos or voice notes, or,
    when there is a free model, the free media model with no reasoning effort."""
    if not free_model():
        return model, reasoning_effort
    media = os.getenv(FREE_MEDIA_MODEL) or DEFAULT_FREE_MEDIA_MODEL
    return media, NO_REASONING_EFFORT


def models_or_free(models: list[ModelAllowed]) -> list[ModelAllowed]:
    """Return the models listed, or the free model alone, at no reasoning effort
    and a price of 0, when there is one."""
    free = free_model()
    if not free:
        return models
    return [
        ModelAllowed(
            model=free,
            reasoning_efforts=[NO_REASONING_EFFORT],
            input_price=0,
            output_price=0,
        )
    ]
