"""The one place this tool talks to Claude (Anthropic Python SDK, Messages API).

Every call goes through `ClaudeModel.create`, which adds the model id, server-side refusal
fallback and a client timeout, and turns SDK errors into `ModelError` with a short, key-free
message. Tests and demo mode swap in any object with the same `create` method.
"""

from typing import Any, Protocol

import anthropic
from anthropic.types.beta import BetaMessage

FALLBACK_BETA = "server-side-fallback-2026-07-01"
MODEL_TIMEOUT_S = 120.0


class ModelError(RuntimeError):
    """A model call that could not be completed. The message never holds a key."""


class ModelClient(Protocol):
    def create(self, **params: Any) -> BetaMessage: ...


class ClaudeModel:
    """Claude via the official SDK. Credentials come from the environment (ANTHROPIC_API_KEY)."""

    def __init__(self, model: str, *, client: anthropic.Anthropic | None = None) -> None:
        self.model = model
        self._client = client or anthropic.Anthropic(timeout=MODEL_TIMEOUT_S, max_retries=2)

    def create(self, **params: Any) -> BetaMessage:
        try:
            message: BetaMessage = self._client.beta.messages.create(
                model=self.model,
                betas=[FALLBACK_BETA],
                fallbacks="default",
                **params,
            )
            return message
        except anthropic.AuthenticationError as exc:
            raise ModelError("Anthropic refused the API key") from exc
        except anthropic.PermissionDeniedError as exc:
            raise ModelError("the API key may not use this model or feature") from exc
        except anthropic.NotFoundError as exc:
            raise ModelError(f"model {self.model!r} was not found") from exc
        except anthropic.RateLimitError as exc:
            raise ModelError("rate limited by the Anthropic API; try again shortly") from exc
        except anthropic.BadRequestError as exc:
            raise ModelError(f"the Anthropic API refused the request: {exc.message[:200]}") from exc
        except anthropic.APIStatusError as exc:
            raise ModelError(f"the Anthropic API answered HTTP {exc.status_code}") from exc
        except anthropic.APIConnectionError as exc:
            raise ModelError("could not reach the Anthropic API") from exc


def text_of(message: BetaMessage) -> str:
    """The message's visible text blocks joined."""
    return "".join(block.text for block in message.content if block.type == "text")
