"""The one place this tool talks to Claude (Anthropic Python SDK, Messages API).

Every call goes through `ClaudeModel.create`, which adds the model id, server-side refusal
fallback and a client timeout, and turns SDK errors into `ModelError` with a short, key-free
message. Tests and demo mode swap in any object with the same `create` method.
"""

from typing import Any, Protocol

import anthropic
from anthropic.types.beta import BetaMessage

FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = frozenset(
    {
        "claude-sonnet-5-5",
        "claude-opus-5-5",
        "claude-opus-5",
        "claude-fable-5-2",
        "claude-fable-5-1",
    }
)
MODEL_TIMEOUT_S = 120.0


def supports_fallback(model: str) -> bool:
    """Models that take the server-side refusal fallback (`fallbacks: "default"`)."""
    return model in FALLBACK_MODELS


class ModelError(RuntimeError):
    """A model call that could not be completed. The message never holds a key."""


class ModelClient(Protocol):
    def create(self, **params: Any) -> BetaMessage: ...


class ClaudeModel:
    """Claude via the official SDK. Credentials come from the environment (ANTHROPIC_API_KEY).
    `request_timeout` (seconds) bounds one call; with it the SDK does not retry, so the call
    cannot outlive the run's time budget."""

    def __init__(
        self,
        model: str,
        *,
        client: anthropic.Anthropic | None = None,
        fallback: bool | None = None,
    ) -> None:
        self.model = model
        self.fallback = supports_fallback(model) if fallback is None else fallback
        self._client = client or anthropic.Anthropic(timeout=MODEL_TIMEOUT_S, max_retries=2)

    def create(self, **params: Any) -> BetaMessage:
        timeout = params.pop("request_timeout", None)
        client = (
            self._client
            if timeout is None
            else self._client.with_options(timeout=float(timeout), max_retries=0)
        )
        extra: dict[str, Any] = (
            {"betas": [FALLBACK_BETA], "fallbacks": "default"} if self.fallback else {}
        )
        try:
            message = client.beta.messages.create(model=self.model, **extra, **params)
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
        except anthropic.APITimeoutError as exc:
            raise ModelError("the Anthropic API did not answer in time") from exc
        except anthropic.APIConnectionError as exc:
            raise ModelError("could not reach the Anthropic API") from exc
        except anthropic.APIError as exc:  # e.g. APIResponseValidationError
            raise ModelError(
                "the Anthropic API returned a response that could not be read"
            ) from exc
        if not isinstance(message, BetaMessage):
            raise ModelError("the Anthropic API returned a response that could not be read")
        return message


def text_of(message: BetaMessage) -> str:
    """The message's visible text blocks joined."""
    return "".join(block.text for block in message.content if block.type == "text")
