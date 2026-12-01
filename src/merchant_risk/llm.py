"""The one place this tool talks to Claude (Anthropic Python SDK, Messages API).

Every call goes through `ClaudeModel.create`, which adds the model id, server-side refusal
fallback and a client timeout, and turns SDK errors into `ModelError` with a short, key-free
message. Tests and demo mode swap in any object with the same `create` method.
"""

import random
import time
from collections.abc import Callable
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
ADAPTIVE_MODELS = frozenset(
    {
        "claude-sonnet-5-5",
        "claude-sonnet-5",
        "claude-sonnet-4-6",
        "claude-opus-5-5",
        "claude-opus-5",
        "claude-opus-4-8",
        "claude-opus-4-7",
        "claude-opus-4-6",
        "claude-haiku-5-5",
        "claude-fable-5",
        "claude-fable-5-1",
        "claude-fable-5-2",
    }
)
MODEL_TIMEOUT_S = 120.0
MAX_RETRIES = 2
MIN_ATTEMPT_S = 5.0  # a retry is only worth sending with at least this much time left


def supports_fallback(model: str) -> bool:
    """Models that take the server-side refusal fallback (`fallbacks: "default"`)."""
    return model in FALLBACK_MODELS


def supports_adaptive(model: str) -> bool:
    """Models that take `thinking: {"type": "adaptive"}`."""
    return model in ADAPTIVE_MODELS


class ModelError(RuntimeError):
    """A model call that could not be completed. The message never holds a key."""

    def __init__(self, message: str, *, timed_out: bool = False) -> None:
        super().__init__(message)
        self.timed_out = timed_out


class ModelClient(Protocol):
    def create(self, **params: Any) -> BetaMessage: ...


def _retryable(exc: anthropic.APIError) -> bool:
    if isinstance(exc, anthropic.APIConnectionError):  # includes timeouts
        return True
    if isinstance(exc, anthropic.APIStatusError):
        return exc.status_code == 429 or exc.status_code >= 500  # 529 is "overloaded"
    return False


def _model_error(exc: anthropic.APIError, model: str) -> ModelError:
    """Most specific first; never the key, never the request body."""
    if isinstance(exc, anthropic.AuthenticationError):
        return ModelError("Anthropic refused the API key")
    if isinstance(exc, anthropic.PermissionDeniedError):
        return ModelError("the API key may not use this model or feature")
    if isinstance(exc, anthropic.NotFoundError):
        return ModelError(f"model {model!r} was not found")
    if isinstance(exc, anthropic.RateLimitError):
        return ModelError("rate limited by the Anthropic API; try again shortly")
    if isinstance(exc, anthropic.BadRequestError):
        return ModelError(f"the Anthropic API refused the request: {exc.message[:200]}")
    if isinstance(exc, anthropic.APIStatusError):
        return ModelError(f"the Anthropic API answered HTTP {exc.status_code}")
    if isinstance(exc, anthropic.APITimeoutError):
        return ModelError("the Anthropic API did not answer in time", timed_out=True)
    if isinstance(exc, anthropic.APIConnectionError):
        return ModelError("could not reach the Anthropic API")
    return ModelError("the Anthropic API returned a response that could not be read")


class ClaudeModel:
    """Claude via the official SDK. Credentials come from the environment (ANTHROPIC_API_KEY).

    `request_timeout` (seconds, default 120) is the whole budget for one call, retries
    included; each attempt gets at most 120 s of it. Retryable failures (429, 5xx including
    529 overloaded, connection errors and timeouts) are retried up to twice with backoff and
    jitter, but only while enough of the budget is left; anything else fails at once."""

    def __init__(
        self,
        model: str,
        *,
        client: anthropic.Anthropic | None = None,
        fallback: bool | None = None,
        thinking: bool | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.model = model
        self.fallback = supports_fallback(model) if fallback is None else fallback
        self.thinking = supports_adaptive(model) if thinking is None else thinking
        self._client = client or anthropic.Anthropic(timeout=MODEL_TIMEOUT_S, max_retries=0)
        self._sleep, self._monotonic = sleep, monotonic

    def _once(self, timeout: float, params: dict[str, Any]) -> BetaMessage:
        client = self._client.with_options(timeout=timeout, max_retries=0)
        extra: dict[str, Any] = (
            {"betas": [FALLBACK_BETA], "fallbacks": "default"} if self.fallback else {}
        )
        message = client.beta.messages.create(model=self.model, **extra, **params)
        if not isinstance(message, BetaMessage):
            raise ModelError("the Anthropic API returned a response that could not be read")
        return message

    def create(self, **params: Any) -> BetaMessage:
        budget = float(params.pop("request_timeout", MODEL_TIMEOUT_S))
        if not self.thinking:
            params.pop("thinking", None)
        deadline = self._monotonic() + budget
        for attempt in range(MAX_RETRIES + 1):
            left = deadline - self._monotonic()
            if left <= 0:
                raise ModelError("the Anthropic API did not answer in time", timed_out=True)
            try:
                return self._once(min(MODEL_TIMEOUT_S, left), params)
            except anthropic.APIError as exc:
                wait = min(2.0**attempt, 8.0) + random.uniform(0.0, 0.5)
                room = deadline - self._monotonic() - wait
                if attempt < MAX_RETRIES and _retryable(exc) and room >= MIN_ATTEMPT_S:
                    self._sleep(wait)
                    continue
                raise _model_error(exc, self.model) from exc
        raise ModelError("the Anthropic API did not answer")  # unreachable


def text_of(message: BetaMessage) -> str:
    """The message's visible text blocks joined."""
    return "".join(block.text for block in message.content if block.type == "text")
