"""Unified async JSON-mode LLM client with per-role fallback chains.

Both Groq and OpenRouter expose OpenAI-compatible APIs, so a single
``openai.AsyncOpenAI`` class is used for each (lazily instantiated).

Network I/O is isolated in :meth:`LLMClient._invoke_provider` so tests can
mock it without touching the network.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Generic, Sequence, TypeVar

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    BadRequestError,
    InternalServerError,
    RateLimitError,
)
from pydantic import BaseModel, ValidationError

from backend.config import (
    GROQ_BASE_URL,
    LLM_TIMEOUT_SECONDS,
    OPENROUTER_BASE_URL,
    OPENROUTER_HEADERS,
    ROLE_MODELS,
    ModelSpec,
    Settings,
    get_settings,
)

logger = logging.getLogger("perjury.llm")

T = TypeVar("T", bound=BaseModel)

_PROVIDER_BASE_URLS = {"groq": GROQ_BASE_URL, "openrouter": OPENROUTER_BASE_URL}

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)
_MAX_ERROR_CHARS = 1200


# ---------------------------------------------------------------------------
# Result & error types
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LLMCallResult(Generic[T]):
    parsed: T
    model_id: str
    model_family: str
    provider: str
    used_fallback: bool
    latency_ms: int


@dataclass(frozen=True)
class ModelFailure:
    provider: str
    model_id: str
    reason: str
    detail: str

    def __str__(self) -> str:
        return f"{self.provider}:{self.model_id} -> {self.reason} ({self.detail})"


class LLMAllFallbacksFailedError(RuntimeError):
    """Raised when every model in a role's fallback chain failed."""

    def __init__(self, role: str, failures: Sequence[ModelFailure]):
        self.role = role
        self.failures: list[ModelFailure] = list(failures)
        joined = "; ".join(str(f) for f in self.failures) or "no models configured"
        super().__init__(f"All fallbacks failed for role {role!r}: {joined}")


class MissingAPIKeyError(RuntimeError):
    pass


class EmptyCompletionError(RuntimeError):
    pass


class SchemaValidationFailedError(RuntimeError):
    """JSON parsing/validation still failed after the single repair pass."""


# ---------------------------------------------------------------------------
# JSON extraction helpers
# ---------------------------------------------------------------------------
def extract_json_object(raw: str) -> Any:
    """Parse JSON from a model response, tolerating fences and chatter.

    Order: direct parse -> fenced block -> outermost ``{ ... }`` span.
    Raises ``ValueError`` (``json.JSONDecodeError``) when nothing parses.
    """
    if raw is None:
        raise ValueError("Empty response")
    text = _THINK_RE.sub("", raw).strip()
    if not text:
        raise ValueError("Empty response")

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    for match in _FENCE_RE.finditer(text):
        block = match.group(1).strip()
        if block:
            try:
                return json.loads(block)
            except json.JSONDecodeError:
                continue

    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        return json.loads(text[start : end + 1])  # raises JSONDecodeError
    raise ValueError("No JSON object found in response")


def parse_into_schema(raw: str, schema: type[T]) -> T:
    obj = extract_json_object(raw)
    if not isinstance(obj, dict):
        raise ValueError(f"Expected a JSON object, got {type(obj).__name__}")
    return schema.model_validate(obj)


def _truncate(msg: str, limit: int = _MAX_ERROR_CHARS) -> str:
    return msg if len(msg) <= limit else msg[:limit] + "…"


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------
class LLMClient:
    def __init__(
        self,
        settings: Settings | None = None,
        role_models: dict[str, Sequence[ModelSpec]] | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._role_models = role_models if role_models is not None else ROLE_MODELS
        self._clients: dict[str, AsyncOpenAI] = {}

    # -- lifecycle -----------------------------------------------------------
    async def aclose(self) -> None:
        clients, self._clients = self._clients, {}
        for client in clients.values():
            try:
                await client.close()
            except Exception:  # pragma: no cover - best-effort cleanup
                logger.debug("Error closing LLM client", exc_info=True)

    async def __aenter__(self) -> "LLMClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    # -- provider plumbing ---------------------------------------------------
    def has_api_key(self, provider: str) -> bool:
        return bool(self._settings.api_key_for(provider))

    def _get_client(self, provider: str) -> AsyncOpenAI:
        client = self._clients.get(provider)
        if client is not None:
            return client
        api_key = self._settings.api_key_for(provider)
        if not api_key:
            raise MissingAPIKeyError(f"No API key configured for provider {provider!r}")
        client = AsyncOpenAI(
            api_key=api_key,
            base_url=_PROVIDER_BASE_URLS[provider],
            timeout=LLM_TIMEOUT_SECONDS,
            max_retries=0,  # we handle fallbacks ourselves; fail fast
            default_headers=OPENROUTER_HEADERS if provider == "openrouter" else None,
        )
        self._clients[provider] = client
        return client

    async def _invoke_provider(
        self,
        spec: ModelSpec,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        timeout_s: float,
    ) -> str:
        """Perform one chat completion and return the raw text content.

        Tries progressively more conservative request variants when a
        provider rejects an optional parameter with HTTP 400:
        ``reasoning_effort`` first, then ``response_format``.
        """
        client = self._get_client(spec.provider)
        variants: list[tuple[bool, bool]] = (
            [(True, True), (False, True), (True, False), (False, False)]
            if spec.supports_reasoning_effort
            else [(False, True), (False, False)]
        )
        last_exc: Exception | None = None
        for use_reasoning, use_json_mode in variants:
            kwargs: dict[str, Any] = {
                "model": spec.model_id,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "timeout": timeout_s,
            }
            if use_json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            if use_reasoning:
                kwargs["extra_body"] = {"reasoning_effort": "low"}
            try:
                response = await client.chat.completions.create(**kwargs)
            except BadRequestError as exc:
                last_exc = exc
                logger.info(
                    "400 from %s (reasoning=%s json_mode=%s): %s — retrying with fewer params",
                    spec.model_id, use_reasoning, use_json_mode, _truncate(str(exc), 300),
                )
                continue
            if not response.choices:
                raise EmptyCompletionError(f"{spec.model_id} returned no choices")
            content = response.choices[0].message.content
            if not content or not content.strip():
                empty_err = EmptyCompletionError(f"{spec.model_id} returned empty content")
                if use_reasoning:
                    last_exc = empty_err
                    logger.info(
                        "Empty content from %s with reasoning_effort='low'; retrying without reasoning_effort",
                        spec.model_id,
                    )
                    continue
                raise empty_err
            return content
        assert last_exc is not None
        raise last_exc

    # -- public API ----------------------------------------------------------
    @staticmethod
    def _build_messages(system_prompt: str, user_prompt: str, schema: type[BaseModel]) -> list[dict[str, str]]:
        schema_json = json.dumps(schema.model_json_schema(), separators=(",", ":"))
        system = (
            f"{system_prompt.rstrip()}\n\n"
            "Respond ONLY with a single valid JSON object (no markdown, no commentary) "
            f"that conforms to this JSON Schema:\n{schema_json}"
        )
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user_prompt},
        ]

    async def _attempt(
        self,
        spec: ModelSpec,
        messages: list[dict[str, str]],
        schema: type[T],
        temperature: float,
        max_tokens: int,
        timeout_s: float,
    ) -> T:
        raw = await self._invoke_provider(
            spec, messages=messages, temperature=temperature, max_tokens=max_tokens, timeout_s=timeout_s
        )
        try:
            return parse_into_schema(raw, schema)
        except (ValueError, ValidationError) as first_err:
            logger.info("Invalid JSON from %s; running 1 repair pass: %s", spec.model_id, _truncate(str(first_err), 300))
            repair_messages = [
                *messages,
                {"role": "assistant", "content": _truncate(raw, 4000)},
                {
                    "role": "user",
                    "content": (
                        "Your previous response could not be parsed/validated:\n"
                        f"{_truncate(str(first_err))}\n\n"
                        "Return ONLY the corrected JSON object. No markdown fences, no explanation."
                    ),
                },
            ]
        raw_fixed = await self._invoke_provider(
            spec, messages=repair_messages, temperature=0.0, max_tokens=max_tokens, timeout_s=timeout_s
        )
        try:
            return parse_into_schema(raw_fixed, schema)
        except (ValueError, ValidationError) as second_err:
            raise SchemaValidationFailedError(_truncate(str(second_err))) from second_err

    async def call_json(
        self,
        role: str,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
        temperature: float = 0.2,
        max_tokens: int = 1500,
        timeout_s: float = LLM_TIMEOUT_SECONDS,
    ) -> LLMCallResult[T]:
        chain = self._role_models.get(role)
        if not chain:
            raise ValueError(f"Unknown role {role!r}; expected one of {sorted(self._role_models)}")

        messages = self._build_messages(system_prompt, user_prompt, schema)
        failures: list[ModelFailure] = []

        for attempt_idx, spec in enumerate(chain):
            if not self.has_api_key(spec.provider):
                failures.append(ModelFailure(spec.provider, spec.model_id, "missing_api_key", f"{spec.provider} key not set"))
                continue

            started = time.perf_counter()
            try:
                parsed = await self._attempt(spec, messages, schema, temperature, max_tokens, timeout_s)
            except RateLimitError as exc:
                reason, detail = "rate_limited_429", str(exc)
            except APITimeoutError as exc:  # subclass of APIConnectionError: keep first
                reason, detail = "timeout", str(exc)
            except APIConnectionError as exc:
                reason, detail = "connection_error", str(exc)
            except InternalServerError as exc:
                reason, detail = f"server_error_{exc.status_code}", str(exc)
            except MissingAPIKeyError as exc:
                reason, detail = "missing_api_key", str(exc)
            except SchemaValidationFailedError as exc:
                reason, detail = "validation_failed_after_repair", str(exc)
            except APIStatusError as exc:  # 400/401/404 etc. — model unusable, move on
                reason, detail = f"http_{exc.status_code}", str(exc)
            except EmptyCompletionError as exc:
                reason, detail = "empty_completion", str(exc)
            except Exception as exc:  # noqa: BLE001 — never let one model kill the chain
                reason, detail = f"unexpected_{type(exc).__name__}", str(exc)
            else:
                latency_ms = int((time.perf_counter() - started) * 1000)
                return LLMCallResult(
                    parsed=parsed,
                    model_id=spec.model_id,
                    model_family=spec.model_family,
                    provider=spec.provider,
                    used_fallback=attempt_idx > 0,
                    latency_ms=latency_ms,
                )

            failure = ModelFailure(spec.provider, spec.model_id, reason, _truncate(detail, 300))
            failures.append(failure)
            logger.warning("LLM role=%s model failed, advancing: %s", role, failure)

        raise LLMAllFallbacksFailedError(role, failures)
