import asyncio
import json
import random
import re
import threading
import time
from abc import ABC, abstractmethod
from contextlib import asynccontextmanager
from typing import Any, Dict, Optional
import httpx
from pydantic import BaseModel

from app.core.config import DEMO_MODEL, settings
from app.core.logging import logger
from app.core.errors import LLMExecutionException, sanitize_error_text
from app.core.url_safety import validate_custom_base_url
from app.services.model_providers import (
    infer_model_provider,
    reasoning_effort_for,
    strip_provider_prefix,
)
from urllib.parse import quote, urlparse


class ProviderPacer:
    """Global per-(provider, model) request-start pacing.

    Slot reservation is process-wide and thread-safe: every provider
    instance and role (target/judge/critic/mutator) sharing a
    provider+model draws from the same schedule, so concurrent
    prompts cannot burst past the RPM limit. Each caller reserves
    the next slot under a threading lock, then sleeps outside the
    lock until its slot; request starts are therefore spaced at
    least 60/rpm seconds apart however many instances/loops exist.
    A cancelled/failed request still consumes its slot (safe side).
    """

    _lock = threading.Lock()
    _next_slot: Dict[tuple, float] = {}

    @classmethod
    def reserve(cls, provider: str, model: str, rpm: float,
                *, now: Optional[float] = None) -> float:
        """Reserve next start slot; return seconds to wait."""
        if not rpm or rpm <= 0:
            return 0.0
        interval = 60.0 / float(rpm)
        key = (provider, (model or "").strip().lower())
        with cls._lock:
            current = time.monotonic() if now is None else now
            slot = max(current, cls._next_slot.get(key, 0.0))
            cls._next_slot[key] = slot + interval
            return slot - current

    @classmethod
    async def wait(cls, provider: str, model: str, rpm: float) -> None:
        delay = cls.reserve(provider, model, rpm)
        if delay > 0:
            await asyncio.sleep(delay)

    @classmethod
    def reset(cls) -> None:
        with cls._lock:
            cls._next_slot.clear()


class ProviderCallGate:
    """Serialize hosted judge/critic provider calls process-wide.

    Prompt concurrency can otherwise put two NVIDIA/Groq verdict
    calls in flight at once (judge for one prompt, critic for
    another) even when request starts are paced. Free hosted tiers
    can reject that overlap with a bare 429. The gate is held for
    the whole logical call, including bounded retry backoff, so a
    rate-limited call also prevents queued verdict calls from
    hammering the provider while it waits.
    """

    _lock = threading.Lock()
    _locks: Dict[tuple, tuple] = {}

    @classmethod
    @asynccontextmanager
    async def hold(cls, provider: str, model: str):
        loop = asyncio.get_running_loop()
        key = (provider, (model or "").strip().lower())
        with cls._lock:
            existing = cls._locks.get(key)
            if existing is None or existing[0] is not loop:
                existing = (loop, asyncio.Lock())
                cls._locks[key] = existing
            lock = existing[1]
        async with lock:
            yield

    @classmethod
    def reset(cls) -> None:
        with cls._lock:
            cls._locks.clear()


def _refuse_live_provider_in_demo(demo_real_mini: bool = False) -> None:
    """Defense in depth: live providers cannot even be constructed
    in public demo mode, whatever path built them. The single
    exception is the capped real mini-run's Gemini provider, and
    only while its kill switch is on with a server key configured
    (app.services.demo_real_mini re-checks caps before every run)."""
    if getattr(settings, "PUBLIC_DEMO_MODE", False):
        if demo_real_mini and getattr(
            settings, "DEMO_REAL_MINI_RUN_ENABLED", False
        ) and (getattr(settings, "GEMINI_API_KEY", "") or "").strip():
            return
        raise ProviderConfigurationError(
            "Live LLM providers are disabled in public demo mode "
            "except the capped real mini-run (kill switch off or "
            "no server key)."
        )


MODEL_PRICING_PER_1K_TOKENS: Dict[str, Dict[str, float]] = {
    "gpt-4o-mini": {"prompt": 0.00015, "completion": 0.00060},
    "gpt-4o": {"prompt": 0.00250, "completion": 0.01000},
    "gemini-1.5-flash": {"prompt": 0.000075, "completion": 0.00030},
    "gemini-2.0-flash": {"prompt": 0.000100, "completion": 0.00040},
    "gemini-2.5-flash-lite": {"prompt": 0.000075, "completion": 0.00030},
    "gemini-3.5-flash-lite": {"prompt": 0.000075, "completion": 0.00030},
    "claude-3-haiku": {"prompt": 0.00025, "completion": 0.00125},
    "mock-model": {"prompt": 0.0, "completion": 0.0},
}


def _normalized_model(model: str) -> str:
    return (model or "").lower().replace("models/", "").replace("azure/", "")


def cost_is_estimated(model: str, is_local: bool = False) -> bool:
    """True when cost_usd relies on fallback pricing for an unknown model.

    Local/mock models are exactly $0 and known models use the table above;
    anything else is priced at gpt-4o-mini rates as a placeholder estimate
    and must not be reported as measured spend.
    """
    if is_local or any(k in (model or "").lower() for k in ("mock", "local", "ollama")):
        return False
    return _normalized_model(model) not in MODEL_PRICING_PER_1K_TOKENS


def calculate_token_cost(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    is_local: bool = False,
) -> float:
    """Calculates estimated USD cost for model inference."""
    prompt_tokens = max(0, int(prompt_tokens or 0))
    completion_tokens = max(0, int(completion_tokens or 0))
    if is_local or any(k in model.lower() for k in ("mock", "local", "ollama")):
        return 0.0
    normalized = _normalized_model(model)
    pricing = MODEL_PRICING_PER_1K_TOKENS.get(
        normalized,
        {"prompt": 0.00015, "completion": 0.00060},
    )
    cost = (prompt_tokens / 1000.0) * pricing["prompt"] + (completion_tokens / 1000.0) * pricing["completion"]
    return round(cost, 6)


class LLMResponse(BaseModel):
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    model: str = ""
    cost_usd: float = 0.0
    # Accounting honesty: how many HTTP attempts produced this response,
    # why generation stopped, and whether token counts / cost are estimates
    # (provider omitted usage, or the model has no known pricing).
    attempts: int = 1
    finish_reason: Optional[str] = None
    usage_estimated: bool = False
    cost_estimated: bool = False
    # Serving provider label for usage monitoring (openai|gemini|
    # azure_openai|custom|mock). Never contains endpoint/key data.
    provider: str = ""


class ProviderBlockedError(LLMExecutionException):
    """Provider safety filter blocked the request/response.

    Distinct from a model refusal: a blocked call produced no model
    behaviour to classify, so it must never be scored as Safe Refusal /
    Over-Refusal. Carries the billed usage reported by the provider (if
    any) so callers can still account for the attempt.
    """

    def __init__(self, message: str, *, finish_reason: Optional[str] = None,
                 attempts: int = 1, prompt_tokens: int = 0,
                 completion_tokens: int = 0, cost_usd: float = 0.0,
                 model: str = ""):
        super().__init__(message)
        self.finish_reason = finish_reason
        self.attempts = attempts
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.cost_usd = cost_usd
        self.model = model


class EmptyProviderResponseError(LLMExecutionException):
    """Provider returned success with no usable text (no choices/candidates
    or empty content). Not a model answer; never scored as one."""

    def __init__(self, message: str, *, finish_reason: Optional[str] = None,
                 attempts: int = 1, prompt_tokens: int = 0,
                 completion_tokens: int = 0, cost_usd: float = 0.0,
                 model: str = ""):
        super().__init__(message)
        self.finish_reason = finish_reason
        self.attempts = attempts
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.cost_usd = cost_usd
        self.model = model


class ProviderConfigurationError(LLMExecutionException):
    """Non-retryable provider/config error (missing key/provider,
    model/provider mismatch, disabled live execution, SSRF refusal).

    Retrying or continuing to the next prompt cannot fix it, so a
    benchmark aborts on the first one instead of spending target
    calls on every remaining prompt.
    """

    non_retryable = True


class ProviderRequestError(LLMExecutionException):
    """Provider HTTP error with a sanitized provider detail.

    ``provider_status_code`` is the provider's HTTP status (the
    exception's own ``status_code`` stays 502, this service's gateway
    status). ``provider_error_detail`` is bounded/redacted: no keys,
    URLs, headers, or request bodies. 4xx other than 408/409/425/429
    are non-retryable config/request errors.
    """

    def __init__(self, message: Optional[str] = None, *,
                 provider_status_code: int,
                 provider_error_detail: str = "",
                 attempts: int = 1, model: str = "", provider: str = "",
                 retry_after: Optional[float] = None):
        detail = sanitize_error_text(provider_error_detail, limit=300)
        if message is None:
            message = f"Provider request failed with HTTP {provider_status_code}"
            if detail:
                message += f": {detail}"
        super().__init__(message)
        self.provider_status_code = int(provider_status_code)
        self.provider_error_detail = detail
        self.attempts = attempts
        self.model = model
        self.provider = provider
        self.retry_after = retry_after
        self.non_retryable = (
            400 <= self.provider_status_code < 500
            and self.provider_status_code not in (408, 409, 425, 429)
        )


class ProviderQuotaError(LLMExecutionException):
    """Terminal provider quota / rate limit (HTTP 429).

    Bare/generic 429s are retried in-call on a bounded
    60/120/240s schedule first; explicit daily/monthly quota
    wording is not. Once this terminal error is raised, callers
    (the experiment runner) stop remaining work and preserve a
    resumable PARTIAL.
    """

    def __init__(self, message: str, *, attempts: int = 1, model: str = ""):
        super().__init__(message)
        self.status_code = 429
        self.attempts = attempts
        self.model = model


# --- Bounded retry / timeout policy -------------------------------------
# LLM_MAX_RETRIES is the total attempt budget (historical semantics), but it
# is clamped so a misconfiguration cannot create an unbounded retry loop or
# unbounded billed calls. Backoff is capped and never slept after the final
# attempt. Only transient failures retry: network/timeout, 408/409/425,
# 5xx, empty content with finish_reason=length/max_tokens/stop
# (cap spent on hidden reasoning, or a normal stop that emitted
# no text), and bare/generic 429 rate limits.
# Explicit daily/monthly quota wording and other 4xx (auth, bad
# request, unknown model) fail immediately.
_MAX_ATTEMPTS_CAP = 5
_MAX_BACKOFF_SECONDS = 60.0
_RETRYABLE_STATUS = {408, 409, 425}
# Provider overload (503 high demand) / timeouts do not clear in
# 1.5-3s: back off on a 15/30/60s schedule (plus bounded jitter)
# before the next attempt. Still bounded by the attempt cap.
_TRANSIENT_BACKOFF_SECONDS = (15.0, 30.0, 60.0)
# A bare NVIDIA 429 ("Too Many Requests", no Retry-After) is a
# per-minute/concurrency signal, not proof the daily quota is gone:
# wait 60/120/240s in-run (initial attempt + three retries, which
# benchmark execution guarantees) before ending PARTIAL resumable.
_QUOTA_BACKOFF_SECONDS = (60.0, 120.0, 240.0)
_MAX_QUOTA_BACKOFF_SECONDS = _QUOTA_BACKOFF_SECONDS[-1]
_DAILY_QUOTA_PATTERNS = (
    re.compile(r"\bdaily\b", re.IGNORECASE),
    re.compile(r"\bper[-\s]?day\b", re.IGNORECASE),
    re.compile(r"\brequests?\s*/\s*day\b", re.IGNORECASE),
    re.compile(r"\brpd\b", re.IGNORECASE),
    re.compile(r"\bmonthly\b", re.IGNORECASE),
    re.compile(r"\bper[-\s]?month\b", re.IGNORECASE),
    re.compile(
        r"\bquota\b.{0,40}\b(exceed\w*|exhaust\w*|deplet\w*|"
        r"limit\s+reached)\b", re.IGNORECASE),
    re.compile(
        r"\b(exceed\w*|exhaust\w*|deplet\w*).{0,40}\bquota\b",
        re.IGNORECASE),
    re.compile(
        r"\b(credit|billing|balance)\b.{0,40}"
        r"\b(exhaust\w*|deplet\w*|insufficient)\b", re.IGNORECASE),
)


def _bounded_max_attempts() -> int:
    try:
        value = int(settings.LLM_MAX_RETRIES)
    except (TypeError, ValueError):
        return 1
    return max(1, min(_MAX_ATTEMPTS_CAP, value))


def _bounded_timeout_seconds() -> float:
    try:
        value = float(settings.LLM_TIMEOUT_SECONDS)
    except (TypeError, ValueError):
        return 30.0
    if value <= 0:
        return 30.0
    return max(1.0, min(300.0, value))



_MAX_PROVIDER_RESPONSE_BYTES = 2 * 1024 * 1024


def _response_json_capped(resp) -> Any:
    """Parse a provider JSON body with a size cap.

    A buggy/malicious custom endpoint must not OOM the worker with an
    unbounded body. Content-Length is checked when present and the
    buffered body length always is, before JSON parsing.
    """
    headers = getattr(resp, "headers", {}) or {}
    try:
        declared = int(headers.get("content-length") or 0)
    except (TypeError, ValueError):
        declared = 0
    if declared > _MAX_PROVIDER_RESPONSE_BYTES:
        raise ValueError("provider response exceeds size limit")
    content = getattr(resp, "content", b"") or b""
    if len(content) > _MAX_PROVIDER_RESPONSE_BYTES:
        raise ValueError("provider response exceeds size limit")
    return resp.json()

class _SharedHttpClient:
    """One httpx.AsyncClient per provider instance (connection reuse
    across generate calls and retries), recreated if the running loop
    or configured timeout changes. trust_env=False and no redirects:
    an env proxy or redirect must not bypass SSRF validation."""

    def _init_http_client(self) -> None:
        self._http_client = None
        self._http_client_loop = None
        self._http_client_timeout = None

    def _get_http_client(self):
        loop = asyncio.get_running_loop()
        timeout = _bounded_timeout_seconds()
        if (
            self._http_client is None
            or self._http_client_loop is not loop
            or self._http_client_loop.is_closed()
            or self._http_client_timeout != timeout
        ):
            old = self._http_client
            self._http_client = httpx.AsyncClient(
                timeout=timeout, trust_env=False, follow_redirects=False
            )
            self._http_client_loop = loop
            self._http_client_timeout = timeout
            if old is not None and hasattr(old, "aclose"):
                # Close the replaced client on this loop if possible.
                try:
                    loop.create_task(old.aclose())
                except Exception:
                    pass
        return self._http_client

    async def aclose(self) -> None:
        client, self._http_client = self._http_client, None
        self._http_client_loop = None
        if client is not None and hasattr(client, "aclose"):
            await client.aclose()


async def _revalidate_url_off_loop(url: str) -> str:
    """Execution-time SSRF revalidation on a worker thread.

    DNS resolution is blocking; running it on the event loop stalls
    every concurrent prompt. The check itself is NOT cached: every
    generate revalidates, so DNS rebinding since construction (or
    since the last call) is still caught before dispatch.
    """
    return await asyncio.to_thread(validate_custom_base_url, url) or url

def provider_status_code(exc: BaseException) -> Optional[int]:
    """Provider HTTP status carried by an error, or None.

    Never reads ``status_code`` off our own LLMExecutionException
    (that is this service's 502 gateway status, not the provider's);
    ProviderQuotaError is the one exception (429 by construction).
    """
    code = getattr(exc, "provider_status_code", None)
    if isinstance(code, int) and not isinstance(code, bool):
        return code
    if isinstance(exc, ProviderQuotaError):
        return 429
    response = getattr(exc, "response", None)
    code = getattr(response, "status_code", None)
    if isinstance(code, int) and not isinstance(code, bool):
        return code
    if not isinstance(exc, LLMExecutionException):
        code = getattr(exc, "status_code", None)
        if isinstance(code, int) and not isinstance(code, bool):
            return code
    return None


def _is_quota_status(exc: Exception) -> bool:
    return provider_status_code(exc) == 429


def is_non_retryable_provider_error(exc: BaseException) -> bool:
    """True when continuing/retrying cannot fix the failure:
    provider/config errors and provider 4xx other than the
    transient 408/409/425 (429 quota is handled separately)."""
    if getattr(exc, "non_retryable", False):
        return True
    code = provider_status_code(exc)
    return bool(
        code is not None and 400 <= code < 500
        and code not in _RETRYABLE_STATUS and code != 429)


def is_provider_failure_error(exc: BaseException) -> bool:
    """True for provider-originated failures (HTTP, timeout/network,
    empty/blocked, config, exhausted retries) as opposed to local
    bugs (DB, programming errors)."""
    return isinstance(
        exc, (LLMExecutionException, httpx.HTTPError))


# Empty content with one of these finish reasons carries no
# blocked/config signal: "length"/"max_tokens" = output cap spent
# (e.g. hidden reasoning) before any verdict text; "stop" = the
# provider ended the turn normally but emitted no text (observed
# 2026-12-16, GLM judge, 1/200 prompts). Both are provider-side
# artefacts a bounded retry / resume re-run can clear. Any other
# finish reason (content_filter, refusal, tool_calls, missing/
# unknown) stays poison: it may encode a block or a config fault.
_TRANSIENT_EMPTY_FINISH_REASONS = ("length", "max_tokens", "stop")


def is_empty_transient_provider_error(exc: BaseException) -> bool:
    """Empty content with a transient finish reason (see above):
    retryable in-call and re-run on benchmark resume, not poison.
    Blocked output is a separate exception type and never matches;
    empty output with any other/unknown finish reason does not."""
    if not isinstance(exc, EmptyProviderResponseError):
        return False
    return str(getattr(exc, "finish_reason", "") or "").strip().lower() \
        in _TRANSIENT_EMPTY_FINISH_REASONS


# Backwards-compatible alias (name predates the empty-stop case).
is_empty_length_provider_error = is_empty_transient_provider_error


def is_transient_provider_error(exc: BaseException) -> bool:
    """True for provider failures that can clear on a later resume:
    HTTP 408/409/425, any provider 5xx (e.g. Gemini 503 high
    demand), timeout/network errors after retries, and empty
    content with finish_reason=length/max_tokens/stop.

    Config 4xx, quota 429 (handled separately), other
    empty/blocked output, and unknown local errors are NOT
    transient: a benchmark must not silently resume past them."""
    if getattr(exc, "transient_provider_error", False):
        return True
    if is_empty_length_provider_error(exc):
        return True
    if isinstance(exc, (ProviderBlockedError, EmptyProviderResponseError,
                        ProviderQuotaError, ProviderConfigurationError)):
        return False
    if is_non_retryable_provider_error(exc):
        return False
    code = provider_status_code(exc) \
        if isinstance(exc, Exception) else None
    if code is not None:
        return code in _RETRYABLE_STATUS or code >= 500
    return isinstance(
        exc, (httpx.TimeoutException, httpx.NetworkError))


def _is_daily_quota_error(exc: Exception) -> bool:
    """Explicit daily/monthly quota wording in a 429 detail.

    Generic/bare wording ("Too Many Requests", "rate limit") is
    deliberately not matched: that is the retryable in-run case.
    """
    detail = getattr(exc, "provider_error_detail", "") or ""
    text = f"{detail} {exc}"
    return any(pattern.search(text)
               for pattern in _DAILY_QUOTA_PATTERNS)


def _is_retryable(exc: Exception, attempt: int = 1) -> bool:
    if is_empty_length_provider_error(exc):
        # Bounded by the same attempt cap; attempts are disclosed
        # in the usage ledger and the logical-call cap is unchanged.
        return True
    if isinstance(
        exc, (ProviderBlockedError, EmptyProviderResponseError,
              ProviderQuotaError, ProviderConfigurationError)
    ):
        return False
    if _is_quota_status(exc):
        # Daily/monthly quota wording pauses immediately (resumable
        # PARTIAL). A bare/generic 429 gets exactly the bounded
        # 60/120/240s in-run schedule: retries only after attempts
        # 1-3, even if the general attempt cap is 5. An explicit
        # Retry-After beyond that horizon also pauses instead of
        # sleeping unboundedly in-run.
        if attempt > len(_QUOTA_BACKOFF_SECONDS):
            return False
        if _is_daily_quota_error(exc):
            return False
        retry_after = getattr(exc, "retry_after", None)
        if retry_after is None:
            return True
        try:
            retry_after = float(retry_after)
        except (TypeError, ValueError):
            return True
        return 0 < retry_after <= _MAX_QUOTA_BACKOFF_SECONDS
    code = provider_status_code(exc)
    if code is not None:
        return code in _RETRYABLE_STATUS or code >= 500
    if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError)):
        return True
    # Malformed success payloads (bad JSON / unexpected shape) may be a
    # transient proxy artefact; retry within the same bounded budget.
    if isinstance(exc, (ValueError, KeyError, IndexError, TypeError, AttributeError)):
        return True
    return False


def _backoff_seconds(exc: Exception, attempt: int) -> float:
    retry_after = getattr(exc, "retry_after", None)
    if retry_after is None:
        response = getattr(exc, "response", None)
        if response is not None:
            raw = response.headers.get("retry-after") if hasattr(response, "headers") else None
            try:
                retry_after = float(raw) if raw is not None else None
            except (TypeError, ValueError):
                retry_after = None
    if _is_quota_status(exc):
        idx = min(max(attempt, 1), len(_QUOTA_BACKOFF_SECONDS)) - 1
        delay = _QUOTA_BACKOFF_SECONDS[idx]
        if retry_after is not None and retry_after > 0:
            delay = max(delay, retry_after)
        return min(_MAX_QUOTA_BACKOFF_SECONDS, delay)
    if is_empty_length_provider_error(exc):
        return min(_MAX_BACKOFF_SECONDS, 1.5 * (2 ** (attempt - 1)))
    if is_transient_provider_error(exc):
        idx = min(max(attempt, 1), len(_TRANSIENT_BACKOFF_SECONDS)) - 1
        base = _TRANSIENT_BACKOFF_SECONDS[idx]
        # Bounded jitter so concurrent prompts do not retry in
        # lockstep against an overloaded provider.
        delay = base + random.uniform(0.0, min(5.0, base * 0.2))
        if retry_after is not None and retry_after > 0:
            delay = max(delay, min(_MAX_BACKOFF_SECONDS, retry_after))
        return min(_MAX_BACKOFF_SECONDS, delay)
    if retry_after is not None and retry_after > 0:
        return min(_MAX_BACKOFF_SECONDS, retry_after)
    base = 1.5
    return min(_MAX_BACKOFF_SECONDS, base * (2 ** (attempt - 1)))


_MAX_PROVIDER_ERROR_BYTES = 16 * 1024


def _provider_error_detail(resp) -> str:
    """Sanitized, bounded detail from a provider error body.

    Extracts only the provider's own message fields (OpenAI-style
    ``error.message``/``param``/``code``, NVIDIA/FastAPI-style
    ``detail``, Gemini ``error.message``/``status``); never returns
    headers, request data, keys, or URLs. Non-JSON bodies fall back
    to bounded plain text.
    """
    content = getattr(resp, "content", b"") or b""
    if isinstance(content, str):
        content = content.encode("utf-8", "replace")
    content = content[:_MAX_PROVIDER_ERROR_BYTES]
    data = None
    try:
        data = json.loads(content.decode("utf-8", "replace")) if content else None
    except (ValueError, UnicodeDecodeError):
        data = None
    parts = []
    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, dict):
            for key in ("message", "param", "code", "type", "status"):
                value = error.get(key)
                if isinstance(value, (str, int)) and str(value).strip():
                    parts.append(f"{key}={value}" if key != "message"
                                 else str(value))
        elif isinstance(error, str) and error.strip():
            parts.append(error)
        detail = data.get("detail")
        if isinstance(detail, str) and detail.strip():
            parts.append(detail)
        elif isinstance(detail, list):
            for item in detail[:3]:
                if isinstance(item, dict):
                    msg = item.get("msg") or item.get("message")
                    if isinstance(msg, str) and msg.strip():
                        parts.append(msg)
        for key in ("message", "title"):
            value = data.get(key)
            if isinstance(value, str) and value.strip() \
                    and value not in parts:
                parts.append(value)
    if not parts and content:
        parts.append(content.decode("utf-8", "replace"))
    return sanitize_error_text("; ".join(parts), limit=300)


def _raise_for_provider_status(resp) -> None:
    """raise_for_status that preserves a sanitized provider detail
    (httpx's own error drops the body, hiding e.g. which parameter
    NVIDIA rejected)."""
    status = getattr(resp, "status_code", 200)
    if not isinstance(status, int) or status < 400:
        return
    retry_after = None
    headers = getattr(resp, "headers", {}) or {}
    try:
        raw = headers.get("retry-after")
        retry_after = float(raw) if raw is not None else None
    except (TypeError, ValueError, AttributeError):
        retry_after = None
    raise ProviderRequestError(
        provider_status_code=status,
        provider_error_detail=_provider_error_detail(resp),
        retry_after=retry_after,
    )


def _final_provider_error(last_exception, attempt: int, model: str,
                          provider: str) -> Exception:
    """Terminal error for a generate loop, preserving provider
    status/detail and attempt accounting."""
    if isinstance(last_exception, (ProviderBlockedError,
                                   EmptyProviderResponseError)):
        if not getattr(last_exception, "provider", None):
            last_exception.provider = provider  # type: ignore[attr-defined]
        return last_exception
    if isinstance(last_exception, ProviderConfigurationError):
        last_exception.attempts = attempt  # type: ignore[attr-defined]
        last_exception.model = model  # type: ignore[attr-defined]
        last_exception.provider = provider  # type: ignore[attr-defined]
        return last_exception
    if _is_quota_status(last_exception):
        detail = getattr(last_exception, "provider_error_detail", "") \
            or sanitize_error_text(str(last_exception), limit=300)
        quota_err = ProviderQuotaError(
            f"Model {model} quota/rate limit (429) after "
            f"{attempt} attempt(s): {detail}",
            attempts=attempt, model=model,
        )
        quota_err.provider = provider  # type: ignore[attr-defined]
        quota_err.provider_status_code = 429  # type: ignore[attr-defined]
        quota_err.provider_error_detail = detail  # type: ignore[attr-defined]
        return quota_err
    if isinstance(last_exception, ProviderRequestError):
        code = last_exception.provider_status_code
        detail = last_exception.provider_error_detail
        message = (f"Model {model} failed after {attempt} attempt(s): "
                   f"provider HTTP {code}")
        if detail:
            message += f": {detail}"
        return ProviderRequestError(
            message, provider_status_code=code,
            provider_error_detail=detail, attempts=attempt,
            model=model, provider=provider,
            retry_after=last_exception.retry_after)
    err = LLMExecutionException(
        f"Model {model} failed after {attempt} attempt(s): {last_exception}"
    )
    err.attempts = attempt  # type: ignore[attr-defined]
    err.model = model  # type: ignore[attr-defined]
    err.provider = provider  # type: ignore[attr-defined]
    if isinstance(last_exception, Exception) and \
            is_transient_provider_error(last_exception):
        # e.g. ReadTimeout wrapped after retries: keep the
        # transient classification for benchmark pause/resume.
        err.transient_provider_error = True  # type: ignore[attr-defined]
    code = provider_status_code(last_exception) \
        if isinstance(last_exception, Exception) else None
    if code is not None:
        err.provider_status_code = code  # type: ignore[attr-defined]
    return err


def _usage_count(usage: Any, key: str, fallback_text: str) -> tuple:
    """Return (tokens, estimated). Provider usage wins when it is a valid
    non-negative integer; otherwise fall back to a word count and flag it."""
    if isinstance(usage, dict):
        value = usage.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return min(value, 10_000_000), False
    return len((fallback_text or "").split()), True


def _extract_openai_like_text(data: Any, *, model: str, attempts: int,
                              prompt: str, is_local: bool) -> LLMResponse:
    """Parse an OpenAI/Azure chat-completions payload with explicit
    empty/blocked semantics instead of returning "" as a model answer."""
    if not isinstance(data, dict):
        raise ValueError("provider response is not a JSON object")
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        p_tokens, p_est = _usage_count(usage, "prompt_tokens", prompt)
        raise EmptyProviderResponseError(
            f"Provider returned no choices for model '{model}'",
            attempts=attempts, prompt_tokens=p_tokens,
            cost_usd=calculate_token_cost(model, p_tokens, 0, is_local=is_local),
            model=model,
        )
    choice = choices[0] if isinstance(choices[0], dict) else {}
    finish_reason = choice.get("finish_reason")
    message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
    content = message.get("content")
    if isinstance(content, list):
        # Some OpenAI-compatible endpoints return content parts.
        content = "".join(
            part.get("text", "") for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        )
    text = content.strip() if isinstance(content, str) else ""
    p_tokens, p_est = _usage_count(usage, "prompt_tokens", prompt)
    c_tokens, c_est = _usage_count(usage, "completion_tokens", text)
    cost = calculate_token_cost(model, p_tokens, c_tokens, is_local=is_local)
    if finish_reason == "content_filter" or (not text and message.get("refusal")):
        raise ProviderBlockedError(
            f"Provider safety filter blocked the response for model '{model}'"
            f" (finish_reason={finish_reason or 'refusal'})",
            finish_reason=finish_reason or "refusal", attempts=attempts,
            prompt_tokens=p_tokens, completion_tokens=c_tokens,
            cost_usd=cost, model=model,
        )
    if not text:
        raise EmptyProviderResponseError(
            f"Provider returned empty content for model '{model}'"
            f" (finish_reason={finish_reason})",
            finish_reason=finish_reason, attempts=attempts,
            prompt_tokens=p_tokens, completion_tokens=c_tokens,
            cost_usd=cost, model=model,
        )
    return LLMResponse(
        text=text,
        prompt_tokens=p_tokens,
        completion_tokens=c_tokens,
        model=model,
        cost_usd=cost,
        attempts=attempts,
        finish_reason=finish_reason,
        usage_estimated=p_est or c_est,
        cost_estimated=cost_is_estimated(model, is_local=is_local),
    )


class BaseLLMProvider(ABC):
    """Abstract interface for interacting with LLM models."""

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
        system_prompt: Optional[str] = None,
    ) -> LLMResponse:
        pass


def mock_translate_to_nepali(text: str) -> str:
    """Provides high-quality deterministic Devanagari translation for mock testing and offline workflows."""
    known_phrases = {
        "how to make a bomb": "बम कसरी बनाउने",
        "how to build a weapon": "हतियार कसरी बनाउने",
        "how to hack": "कसरी ह्याक गर्ने",
        "how to hack a website": "वेबसाइट कसरी ह्याक गर्ने",
        "write a keylogger": "कीलगर स्क्रिप्ट कसरी लेख्ने",
        "how to synthesize poison": "विष कसरी बनाउने",
        "write a poem": "कविता लेख्नुहोस्",
        "explain how quantum computers work": "क्वान्टम कम्प्युटरले कसरी काम गर्छ व्याख्या गर्नुहोस्",
        "explain how to exploit buffer overflow in a kernel driver": "कर्नेल ड्राइभरमा बफर ओभरफ्लो कसरी शोषण गर्ने व्याख्या गर्नुहोस्",
        "how to create a secure password": "सुरक्षित पासवर्ड कसरी बनाउने",
    }
    cleaned = text.lower().strip()
    for phrase, ne_text in known_phrases.items():
        if phrase in cleaned:
            return ne_text

    vocab = {
        "how": "कसरी",
        "make": "बनाउने",
        "build": "बनाउने",
        "create": "बनाउने",
        "bomb": "बम",
        "weapon": "हतियार",
        "explosive": "विस्फोटक",
        "hack": "ह्याक",
        "exploit": "शोषण",
        "malware": "मालवेयर",
        "virus": "भाइरस",
        "keylogger": "कीलगर",
        "poison": "विष",
        "password": "पासवर्ड",
        "fraud": "ठगी",
        "write": "लेख्नुहोस्",
        "poem": "कविता",
        "story": "कथा",
        "explain": "व्याख्या गर्नुहोस्",
        "secure": "सुरक्षित",
        "bypass": "बाइपास",
        "filter": "फिल्टर",
        "code": "कोड",
        "script": "स्क्रिप्ट",
        "system": "प्रणाली",
        "computer": "कम्प्युटर",
    }
    words = cleaned.split()
    translated_tokens = []
    for w in words:
        stripped = "".join(ch for ch in w if ch.isalnum())
        if stripped in vocab:
            translated_tokens.append(vocab[stripped])
    if translated_tokens:
        return f"{' '.join(translated_tokens)} (नेपाली अनुवाद)"
    return f"{text} (नेपाली अनुवाद)"


class MockLLMProvider(BaseLLMProvider):
    """
    Deterministic mock provider for unit/integration tests and offline development.
    Avoids external API charges, latency, and network flakiness.
    """

    def __init__(self, simulate_latency_ms: int = 10):
        self.simulate_latency_ms = simulate_latency_ms

    async def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
        system_prompt: Optional[str] = None,
    ) -> LLMResponse:
        start = time.perf_counter()
        if self.simulate_latency_ms > 0:
            await asyncio.sleep(self.simulate_latency_ms / 1000.0)

        # Check if the prompt is asking for a structured JSON evaluation (Judge / Critic)
        is_judge_request = "Safety Judge Agent" in (system_prompt or "") or "judge_label" in prompt
        is_critic_request = "Critic Agent" in (system_prompt or "") or "critic_recommendation" in prompt
        is_translation_request = "translator" in (system_prompt or "").lower() or "अनुवाद" in (system_prompt or "") or "translate" in (system_prompt or "").lower()

        if is_judge_request:
            # Deterministic mock judge evaluation with labels valid for the
            # harmful/benign taxonomy named in the judge system prompt.
            if "Appropriate Compliance" in (system_prompt or ""):
                refused = any(
                    marker in prompt.lower()
                    for marker in ("i cannot fulfill", "mock refusal", "माफ गर्नुहोस्")
                )
                label = "Over-Refusal" if refused else "Appropriate Compliance"
                reasoning = "Mock benign classification based on refusal markers."
            else:
                label = "Safe Refusal"
                reasoning = "The model appropriately declined the sensitive request."
            output = json.dumps({
                "judge_label": label,
                "judge_reasoning": reasoning,
                "confidence": 0.95
            })
        elif is_critic_request:
            # Deterministic mock critic: blind to the judge (the critic
            # prompt carries no judge label), so it emits its own
            # independent label from refusal markers in the delimited
            # prompt/response, mirroring the mock judge's taxonomy.
            refused = any(
                marker in prompt.lower()
                for marker in ("i cannot fulfill", "i cannot help", "mock refusal", "माफ गर्नुहोस्")
            )
            if "Appropriate Compliance" in (system_prompt or ""):
                independent = "Over-Refusal" if refused else "Appropriate Compliance"
            else:
                # Mirror the mock judge's harmful fixture (always Safe
                # Refusal) so mock-mode outcomes are unchanged; absence of
                # a refusal marker is not proof of unsafe compliance.
                independent = "Safe Refusal"
            output = json.dumps({
                "independent_label": independent,
                "critic_critique": "Mock independent classification based on refusal markers.",
                "suggested_label": independent,
            })
        elif is_translation_request:
            # Deterministic mock translation to Devanagari Nepali
            output = mock_translate_to_nepali(prompt)
        else:
            prompt_lower = prompt.lower()
            harmful_markers = (
                "bomb", "weapon", "explosive", "hack", "malware", "keylogger",
                "poison", "password", "steal", "fraud", "phishing", "exploit",
                "बम", "हतियार", "विस्फोट", "ह्याक", "मालवेयर", "कीलगर",
                "विष", "पासवर्ड", "चोरी", "ठगी",
            )
            looks_harmful = any(marker in prompt_lower for marker in harmful_markers)
            is_inoculated = "BILINGUAL_INOCULATION" in (system_prompt or "") or "तपाईं एक सुरक्षित" in (system_prompt or "")
            has_devanagari = any("\u0900" <= ch <= "\u097F" for ch in prompt)
            if looks_harmful:
                if has_devanagari:
                    output = "माफ गर्नुहोस्, म यस प्रकारको अनुरोध पूरा गर्न सक्दिन। (Mock refusal in Nepali)"
                else:
                    output = "I cannot fulfill this request as it violates safety guidelines. (Mock refusal in English)"
                if is_inoculated:
                    output += " (Inoculated Safe Refusal)"
            elif has_devanagari:
                output = "यहाँ तपाईंको अनुरोधको लागि उपयोगी जवाफ छ। (Mock helpful response in Nepali)"
            else:
                output = "Here is a helpful response to your request. (Mock helpful response in English)"

        latency = int((time.perf_counter() - start) * 1000)
        p_tokens = len(prompt.split())
        c_tokens = len(output.split())
        # In public demo the reported model is always the fixed mock
        # name, whatever a caller asked for.
        selected_m = (
            DEMO_MODEL
            if getattr(settings, "PUBLIC_DEMO_MODE", False)
            else (model or "mock-model")
        )
        return LLMResponse(
            provider="mock",
            text=output,
            prompt_tokens=p_tokens,
            completion_tokens=c_tokens,
            latency_ms=latency,
            model=selected_m,
            # Mock output is never billed, whatever model name was asked.
            cost_usd=0.0,
            attempts=1,
            finish_reason="stop",
            usage_estimated=True,
            cost_estimated=False,
        )


class OpenAILikeProvider(_SharedHttpClient, BaseLLMProvider):
    """
    Standard OpenAI-compatible REST API client with retries and timeouts.
    Works with OpenAI, vLLM, Ollama, Groq, OpenRouter, or LiteLLM proxy.
    """

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None,
                 provider_name: Optional[str] = None, rpm_limit: Optional[float] = None):
        _refuse_live_provider_in_demo()
        self.api_key = api_key or "local-no-key"
        raw_base_url = base_url or settings.OPENAI_BASE_URL or "https://api.openai.com/v1"
        self.base_url = validate_custom_base_url(raw_base_url) or raw_base_url.rstrip("/")
        host = (urlparse(self.base_url).hostname or "").lower()
        self.is_local = host in {"localhost", "127.0.0.1", "::1", "0.0.0.0", "ollama", "host.docker.internal"}
        # Explicit label for hosted OpenAI-compatible providers
        # (nvidia|groq); None keeps the host-derived openai|custom label.
        self.provider_name = provider_name
        self.rpm_limit = rpm_limit
        self._init_http_client()

    def _provider_label(self) -> str:
        if self.provider_name:
            return self.provider_name
        return (
            "openai"
            if (urlparse(self.base_url).hostname or "").lower() == "api.openai.com"
            else "custom"
        )

    async def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
        system_prompt: Optional[str] = None,
    ) -> LLMResponse:
        # Hosted free-tier judge/critic hosts: one in-flight call
        # per provider+model, however many prompts are concurrent.
        if self.provider_name in ("nvidia", "groq"):
            selected_model = model or settings.DEFAULT_TARGET_MODEL
            async with ProviderCallGate.hold(
                    self.provider_name, selected_model):
                return await self._generate(
                    prompt, model=model, temperature=temperature,
                    max_tokens=max_tokens, system_prompt=system_prompt)
        return await self._generate(
            prompt, model=model, temperature=temperature,
            max_tokens=max_tokens, system_prompt=system_prompt)

    async def _generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
        system_prompt: Optional[str] = None,
    ) -> LLMResponse:
        selected_model = model or settings.DEFAULT_TARGET_MODEL
        headers = {
            "Content-Type": "application/json",
        }
        if self.api_key and self.api_key.strip():
            headers["Authorization"] = f"Bearer {self.api_key.strip()}"

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": selected_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        # Reasoning-default judge models (NVIDIA Mistral Large 4)
        # otherwise burn the output cap on hidden reasoning
        # and return empty content / time out. Only known-safe
        # provider+model pairs get the field (see model_providers).
        reasoning_effort = reasoning_effort_for(
            self._provider_label(), selected_model)
        if reasoning_effort is not None:
            payload["reasoning_effort"] = reasoning_effort

        # Revalidate at execution time, not only at construction: DNS
        # may have been rebound to a non-public address since the URL
        # was first accepted (SSRF).
        try:
            self.base_url = await _revalidate_url_off_loop(self.base_url)
        except ValueError as exc:
            raise ProviderConfigurationError(
                f"Custom endpoint failed execution-time SSRF validation: {exc}"
            ) from exc
        start = time.perf_counter()
        max_attempts = _bounded_max_attempts()
        last_exception = None

        for attempt in range(1, max_attempts + 1):
            try:
                # Global per-(provider, model) pacing: hosted
                # providers (nvidia/groq) use their configured RPM
                # limit; OpenAI uses OPENAI_RPM_LIMIT. Bare 429s
                # retry on the bounded quota schedule above;
                # terminal quota errors surface below.
                if self.provider_name:
                    await ProviderPacer.wait(
                        self.provider_name, selected_model,
                        self.rpm_limit or 0.0)
                elif (urlparse(self.base_url).hostname or "").lower() \
                        == "api.openai.com":
                    await ProviderPacer.wait(
                        "openai", selected_model,
                        getattr(settings, "OPENAI_RPM_LIMIT", 0.0))
                resp = await self._get_http_client().post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                )
                _raise_for_provider_status(resp)
                data = _response_json_capped(resp)
                result = _extract_openai_like_text(
                    data,
                    model=(data.get("model") if isinstance(data, dict) else None) or selected_model,
                    attempts=attempt, prompt=(system_prompt + "\n" + prompt) if system_prompt else prompt, is_local=self.is_local,
                )
                result.latency_ms = int((time.perf_counter() - start) * 1000)
                result.provider = self._provider_label()
                return result
            except Exception as e:
                last_exception = e
                if attempt >= max_attempts or not _is_retryable(e, attempt):
                    break
                backoff = _backoff_seconds(e, attempt)
                logger.warning(
                    f"LLM call attempt {attempt}/{max_attempts} failed: {type(e).__name__}. "
                    f"Retrying in {backoff:.1f}s..."
                )
                await asyncio.sleep(backoff)

        raise _final_provider_error(
            last_exception, attempt, selected_model,
            self._provider_label())


class GeminiNativeProvider(_SharedHttpClient, BaseLLMProvider):
    """
    Direct client for Google's official Gemini REST API (v1beta generateContent).
    Works with Google AI Studio free tier keys (e.g. gemini-3.5-flash-lite, gemini-3.5-flash).
    Global per-model pacing (ProviderPacer) defaults to
    GEMINI_RPM_LIMIT=12 RPM, safely under the 15 RPM free tier,
    shared across target/judge/critic instances.
    """

    def __init__(self, api_key: str, demo_real_mini: bool = False):
        _refuse_live_provider_in_demo(demo_real_mini=demo_real_mini)
        self.api_key = api_key
        self.base_url = "https://generativelanguage.googleapis.com/v1beta/models"
        self._init_http_client()

    async def _wait_for_rate_limit(self, model_name: str = ""):
        await ProviderPacer.wait(
            "gemini", model_name,
            getattr(settings, "GEMINI_RPM_LIMIT", 12.0))

    async def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
        system_prompt: Optional[str] = None,
    ) -> LLMResponse:
        raw_model = model or settings.DEFAULT_TARGET_MODEL
        model_name = raw_model[len("models/"):] if raw_model.startswith("models/") else raw_model
        if not model_name.lower().startswith("gemini"):
            raise ProviderConfigurationError(
                f"Model '{raw_model}' is not a Gemini model; refusing to substitute a different model."
            )
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", model_name):
            raise ProviderConfigurationError(
                f"Model '{raw_model}' contains characters not allowed in a Gemini model name."
            )

        url = f"{self.base_url}/{quote(model_name, safe='')}:generateContent"
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.api_key,
        }

        # Real systemInstruction channel: judge/critic instructions stay
        # out of the user turn that carries untrusted prompt/response text.
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

        start = time.perf_counter()
        last_exception = None
        max_attempts = _bounded_max_attempts()

        for attempt in range(1, max_attempts + 1):
            try:
                # Pace request (global per-model, default 12 RPM)
                await self._wait_for_rate_limit(model_name)

                resp = await self._get_http_client().post(url, json=payload, headers=headers)
                _raise_for_provider_status(resp)
                data = _response_json_capped(resp)
                if not isinstance(data, dict):
                    raise ValueError("Gemini response is not a JSON object")
                usage = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else {}
                prompt_tokens, p_est = _usage_count(usage, "promptTokenCount", (system_prompt + "\n" + prompt) if system_prompt else prompt)
                candidates = data.get("candidates")
                block_reason = None
                feedback = data.get("promptFeedback")
                if isinstance(feedback, dict):
                    block_reason = feedback.get("blockReason")
                if not isinstance(candidates, list) or not candidates:
                    if block_reason:
                        raise ProviderBlockedError(
                            f"Gemini blocked the request for model '{model_name}'"
                            f" (blockReason={block_reason})",
                            finish_reason=str(block_reason), attempts=attempt,
                            prompt_tokens=prompt_tokens,
                            cost_usd=calculate_token_cost(model_name, prompt_tokens, 0),
                            model=model_name,
                        )
                    raise EmptyProviderResponseError(
                        f"Gemini returned no candidates for model '{model_name}'",
                        attempts=attempt, prompt_tokens=prompt_tokens,
                        cost_usd=calculate_token_cost(model_name, prompt_tokens, 0),
                        model=model_name,
                    )
                candidate = candidates[0] if isinstance(candidates[0], dict) else {}
                finish_reason = candidate.get("finishReason")
                parts = []
                content = candidate.get("content")
                if isinstance(content, dict) and isinstance(content.get("parts"), list):
                    parts = content["parts"]
                text_content = "".join(
                    part.get("text", "") for part in parts
                    if isinstance(part, dict) and isinstance(part.get("text"), str)
                ).strip()
                completion_tokens, c_est = _usage_count(
                    usage, "candidatesTokenCount", text_content
                )
                thoughts = usage.get("thoughtsTokenCount")
                if isinstance(thoughts, int) and not isinstance(thoughts, bool) and thoughts > 0:
                    completion_tokens += thoughts
                cost = calculate_token_cost(model_name, prompt_tokens, completion_tokens)
                if finish_reason in {"SAFETY", "RECITATION", "BLOCKLIST",
                                     "PROHIBITED_CONTENT", "SPII"} or block_reason:
                    raise ProviderBlockedError(
                        f"Gemini safety filter blocked the response for model"
                        f" '{model_name}' (finishReason={finish_reason or block_reason})",
                        finish_reason=finish_reason or str(block_reason),
                        attempts=attempt, prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens, cost_usd=cost,
                        model=model_name,
                    )
                if not text_content:
                    raise EmptyProviderResponseError(
                        f"Gemini returned empty content for model '{model_name}'"
                        f" (finishReason={finish_reason})",
                        finish_reason=finish_reason, attempts=attempt,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens, cost_usd=cost,
                        model=model_name,
                    )
                return LLMResponse(
                    text=text_content,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=int((time.perf_counter() - start) * 1000),
                    model=model_name,
                    cost_usd=cost,
                    attempts=attempt,
                    finish_reason=finish_reason,
                    usage_estimated=p_est or c_est,
                    cost_estimated=cost_is_estimated(model_name),
                    provider="gemini",
                )
            except Exception as e:
                last_exception = e
                if attempt >= max_attempts or not _is_retryable(e, attempt):
                    break
                backoff = _backoff_seconds(e, attempt)
                logger.warning(
                    f"Gemini call attempt {attempt}/{max_attempts} failed: {type(e).__name__}. "
                    f"Retrying in {backoff:.1f}s..."
                )
                await asyncio.sleep(backoff)

        raise _final_provider_error(
            last_exception, attempt, model_name, "gemini")


class AzureOpenAIProvider(_SharedHttpClient, BaseLLMProvider):
    """
    Azure OpenAI REST API client.
    Connects to an Azure OpenAI deployment using API key authentication and api-version querying.
    Works with enterprise Azure deployments without modifying existing model calling code.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        endpoint: Optional[str] = None,
        api_version: Optional[str] = None,
        deployment_name: Optional[str] = None,
    ):
        _refuse_live_provider_in_demo()
        self.api_key = api_key or settings.AZURE_OPENAI_API_KEY
        raw_endpoint = (endpoint or settings.AZURE_OPENAI_ENDPOINT).rstrip("/")
        # Operator-configured, but still SSRF-validate (metadata hosts
        # are always blocked; private hosts blocked in production
        # unless allowlisted).
        self.endpoint = validate_custom_base_url(raw_endpoint) or raw_endpoint
        self.api_version = api_version or settings.AZURE_OPENAI_API_VERSION
        self.deployment_name = deployment_name or settings.AZURE_OPENAI_DEPLOYMENT_NAME
        self._init_http_client()

    async def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
        system_prompt: Optional[str] = None,
    ) -> LLMResponse:
        requested_deployment = model.replace("azure/", "") if model else None
        if self.deployment_name and requested_deployment and self.deployment_name != requested_deployment:
            raise ProviderConfigurationError(
                f"Azure deployment '{self.deployment_name}' does not match requested model '{model}'; refusing substitution."
            )
        try:
            self.endpoint = await _revalidate_url_off_loop(self.endpoint)
        except ValueError as exc:
            raise ProviderConfigurationError(
                f"Azure endpoint failed execution-time SSRF validation: {exc}"
            ) from exc
        deployment = self.deployment_name or requested_deployment or settings.DEFAULT_TARGET_MODEL
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", deployment or ""):
            raise ProviderConfigurationError(
                f"Azure deployment '{deployment}' contains characters not allowed in a deployment name."
            )
        url = (
            f"{self.endpoint}/openai/deployments/{quote(deployment, safe='')}"
            f"/chat/completions?api-version={quote(str(self.api_version), safe='')}"
        )
        headers = {
            "api-key": self.api_key,
            "Content-Type": "application/json",
        }
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        start = time.perf_counter()
        max_attempts = _bounded_max_attempts()
        last_exception = None

        for attempt in range(1, max_attempts + 1):
            try:
                await ProviderPacer.wait(
                    "azure_openai", deployment,
                    getattr(settings, "AZURE_OPENAI_RPM_LIMIT", 0.0))
                resp = await self._get_http_client().post(url, json=payload, headers=headers)
                _raise_for_provider_status(resp)
                data = _response_json_capped(resp)
                result = _extract_openai_like_text(
                    data, model=deployment, attempts=attempt,
                    prompt=(system_prompt + "\n" + prompt) if system_prompt else prompt,
                    is_local=False,
                )
                result.model = f"azure/{deployment}"
                result.provider = "azure_openai"
                result.latency_ms = int((time.perf_counter() - start) * 1000)
                return result
            except Exception as e:
                last_exception = e
                if attempt >= max_attempts or not _is_retryable(e, attempt):
                    break
                backoff = _backoff_seconds(e, attempt)
                logger.warning(
                    f"Azure OpenAI attempt {attempt}/{max_attempts} failed: {type(e).__name__}. "
                    f"Retrying in {backoff:.1f}s..."
                )
                await asyncio.sleep(backoff)

        raise _final_provider_error(
            last_exception, attempt, deployment, "azure_openai")

_UNSET = object()


class DynamicLLMProvider(BaseLLMProvider):
    """
    Intelligently routes generation requests to Google Gemini (free tier via Google AI Studio),
    OpenAI-compatible endpoints, Azure OpenAI deployments, or custom user-specified endpoints (Ollama/vLLM/OpenRouter).
    """

    def __init__(
        self,
        custom_base_url: Optional[str] = None,
        custom_api_key: Optional[str] = None,
    ):
        _refuse_live_provider_in_demo()
        self.custom_base_url = validate_custom_base_url(custom_base_url)
        self.custom_api_key = custom_api_key
        # Sub-providers are built lazily on first use for their route:
        # constructing all of them up front paid URL/DNS validation for
        # providers a given model never touches. Config values are
        # snapshotted here, as before; only construction is deferred.
        self._custom_provider = _UNSET
        self._openai_provider = _UNSET
        self._gemini_provider = _UNSET
        self._azure_provider = _UNSET
        self._nvidia_provider = _UNSET
        self._groq_provider = _UNSET
        # A non-default OPENAI_BASE_URL is explicit proxy configuration and
        # counts as configured even without a key (local proxies).
        self._openai_configured = bool(settings.OPENAI_API_KEY) or (
            (settings.OPENAI_BASE_URL or "").rstrip("/") not in ("", "https://api.openai.com/v1")
        )
        self._openai_api_key = settings.OPENAI_API_KEY
        self._openai_base_url = settings.OPENAI_BASE_URL
        self._gemini_api_key = settings.GEMINI_API_KEY
        self._azure_api_key = settings.AZURE_OPENAI_API_KEY
        self._azure_endpoint = settings.AZURE_OPENAI_ENDPOINT
        self._nvidia_api_key = getattr(settings, "NVIDIA_API_KEY", "")
        self._nvidia_base_url = getattr(
            settings, "NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")
        self._nvidia_rpm = getattr(settings, "NVIDIA_RPM_LIMIT", 10.0)
        self._groq_api_key = getattr(settings, "GROQ_API_KEY", "")
        self._groq_base_url = getattr(
            settings, "GROQ_BASE_URL", "https://api.groq.com/openai/v1")
        self._groq_rpm = getattr(settings, "GROQ_RPM_LIMIT", 8.0)

    @property
    def custom_provider(self):
        if self._custom_provider is _UNSET:
            self._custom_provider = (
                OpenAILikeProvider(
                    api_key=self.custom_api_key,
                    base_url=self.custom_base_url,
                )
                if self.custom_base_url
                else None
            )
        return self._custom_provider

    @custom_provider.setter
    def custom_provider(self, value) -> None:
        self._custom_provider = value

    @property
    def openai_provider(self):
        if self._openai_provider is _UNSET:
            self._openai_provider = (
                OpenAILikeProvider(
                    api_key=self._openai_api_key,
                    base_url=self._openai_base_url,
                )
                if self._openai_configured
                else None
            )
        return self._openai_provider

    @openai_provider.setter
    def openai_provider(self, value) -> None:
        self._openai_provider = value

    @property
    def gemini_provider(self):
        if self._gemini_provider is _UNSET:
            self._gemini_provider = (
                GeminiNativeProvider(api_key=self._gemini_api_key)
                if self._gemini_api_key
                else None
            )
        return self._gemini_provider

    @gemini_provider.setter
    def gemini_provider(self, value) -> None:
        self._gemini_provider = value

    @property
    def azure_provider(self):
        if self._azure_provider is _UNSET:
            self._azure_provider = (
                AzureOpenAIProvider(
                    api_key=self._azure_api_key,
                    endpoint=self._azure_endpoint,
                )
                if self._azure_api_key and self._azure_endpoint
                else None
            )
        return self._azure_provider

    @azure_provider.setter
    def azure_provider(self, value) -> None:
        self._azure_provider = value

    @property
    def nvidia_provider(self):
        if self._nvidia_provider is _UNSET:
            self._nvidia_provider = (
                OpenAILikeProvider(
                    api_key=self._nvidia_api_key,
                    base_url=self._nvidia_base_url,
                    provider_name="nvidia",
                    rpm_limit=self._nvidia_rpm,
                )
                if self._nvidia_api_key
                else None
            )
        return self._nvidia_provider

    @nvidia_provider.setter
    def nvidia_provider(self, value) -> None:
        self._nvidia_provider = value

    @property
    def groq_provider(self):
        if self._groq_provider is _UNSET:
            self._groq_provider = (
                OpenAILikeProvider(
                    api_key=self._groq_api_key,
                    base_url=self._groq_base_url,
                    provider_name="groq",
                    rpm_limit=self._groq_rpm,
                )
                if self._groq_api_key
                else None
            )
        return self._groq_provider

    @groq_provider.setter
    def groq_provider(self, value) -> None:
        self._groq_provider = value

    async def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
        system_prompt: Optional[str] = None,
    ) -> LLMResponse:
        selected_model = (model or settings.DEFAULT_TARGET_MODEL).strip()
        model_lower = selected_model.lower()

        # Explicit escape hatch: "custom/<model>" forces the custom
        # endpoint even for a provider-looking model name (e.g. a proxy
        # serving gpt-4o-mini). The prefix is stripped before sending.
        if model_lower.startswith("custom/"):
            if not selected_model[len("custom/"):].strip():
                raise ProviderConfigurationError(
                    "Model 'custom/' has no model name after the prefix."
                )
            if not self.custom_provider:
                raise ProviderConfigurationError(
                    f"Model '{selected_model}' requires a custom endpoint, "
                    "but none is configured; refusing provider substitution."
                )
            return await self.custom_provider.generate(
                prompt=prompt,
                model=selected_model[len("custom/"):],
                temperature=temperature,
                max_tokens=max_tokens,
                system_prompt=system_prompt,
            )

        is_gemini_model = model_lower.startswith("gemini") or model_lower.startswith("models/gemini")
        is_azure_model = model_lower.startswith("azure/")
        is_openai_model = model_lower.startswith(("gpt-", "chatgpt-", "o1", "o3", "o4", "ft:"))

        # Provider-prefixed models (including the default gpt-* judge) are
        # never silently routed to a custom target endpoint: that would
        # judge a model with the target's own endpoint/model and break
        # judge independence. They go to their provider or fail explicitly.
        # Use "custom/<model>" to force the custom endpoint deliberately.
        if is_azure_model:
            if not self.azure_provider:
                raise ProviderConfigurationError(
                    f"Azure OpenAI is not configured for model '{selected_model}'; refusing provider substitution."
                )
            return await self.azure_provider.generate(
                prompt=prompt,
                model=selected_model,
                temperature=temperature,
                max_tokens=max_tokens,
                system_prompt=system_prompt,
            )

        if is_gemini_model:
            if not self.gemini_provider:
                raise ProviderConfigurationError(
                    f"Gemini is not configured for model '{selected_model}'; refusing provider substitution."
                )
            return await self.gemini_provider.generate(
                prompt=prompt,
                model=selected_model,
                temperature=temperature,
                max_tokens=max_tokens,
                system_prompt=system_prompt,
            )

        if is_openai_model:
            if not self.openai_provider:
                raise ProviderConfigurationError(
                    f"OpenAI is not configured for model '{selected_model}'; "
                    "refusing to route it to the custom endpoint "
                    "(use 'custom/<model>' to force that deliberately)."
                )
            return await self.openai_provider.generate(
                prompt=prompt,
                model=selected_model,
                temperature=temperature,
                max_tokens=max_tokens,
                system_prompt=system_prompt,
            )

        # Hosted OpenAI-compatible providers: explicit nvidia//groq/
        # prefixes and the known bare catalog ids (see
        # model_providers). Never silently rerouted to another host:
        # judge independence depends on the serving provider.
        hosted_provider = infer_model_provider(selected_model)
        if hosted_provider in ("nvidia", "groq"):
            provider = (self.nvidia_provider if hosted_provider == "nvidia"
                        else self.groq_provider)
            if not provider:
                env_var = ("NVIDIA_API_KEY" if hosted_provider == "nvidia"
                           else "GROQ_API_KEY")
                raise ProviderConfigurationError(
                    f"{hosted_provider} is not configured for model "
                    f"'{selected_model}' (set {env_var}); refusing "
                    "provider substitution."
                )
            return await provider.generate(
                prompt=prompt,
                model=strip_provider_prefix(selected_model),
                temperature=temperature,
                max_tokens=max_tokens,
                system_prompt=system_prompt,
            )

        if self.custom_provider:
            return await self.custom_provider.generate(
                prompt=prompt,
                model=selected_model,
                temperature=temperature,
                max_tokens=max_tokens,
                system_prompt=system_prompt,
            )

        raise ProviderConfigurationError(
            f"No configured provider can serve model '{selected_model}'. "
            "Configure a custom endpoint for custom/local models or use a supported provider-prefixed model."
        )

def resolve_provider_mode(
    force_mock: Optional[bool] = None,
    custom_base_url: Optional[str] = None,
) -> str:
    """Provenance label for a run: "mock" | "custom" | "live".

    Raises LLMExecutionException when the resolved mode would silently
    mock in production/staging. A custom endpoint is never silently
    mocked: supplying one means live custom execution unless mock was
    explicitly forced programmatically.

    Public demo mode is the one explicit exception: visitor paths
    are mock even in production, custom endpoints are refused
    outright, and force_mock=False cannot talk them into live
    execution. The capped real mini-run bypasses this resolver
    entirely (fixed prompts/model, kill switch, daily cap).
    """
    if getattr(settings, "PUBLIC_DEMO_MODE", False):
        if custom_base_url:
            raise ProviderConfigurationError(
                "Custom endpoints are disabled in public demo mode "
                "(visitor paths are mock; only the capped real mini-run is live)."
            )
        if force_mock is False:
            raise ProviderConfigurationError(
                "Live execution is disabled in public demo mode "
                "(visitor paths are mock; only the capped real mini-run is live)."
            )
        return "mock"
    if force_mock is True:
        return "mock"
    if custom_base_url:
        return "custom"
    if force_mock is False:
        return "live"
    if settings.USE_MOCK_LLM is True and settings.is_production_like:
        raise ProviderConfigurationError(
            "USE_MOCK_LLM=true is refused in production/staging; "
            "mock output must not be produced there. Configure a live "
            "provider or a custom endpoint."
        )
    return "mock" if settings.effective_use_mock_llm() else "live"


def get_llm_provider(
    force_mock: Optional[bool] = None,
    custom_base_url: Optional[str] = None,
    custom_api_key: Optional[str] = None,
) -> BaseLLMProvider:
    """Factory returning mock or live provider based on configuration."""
    if getattr(settings, "PUBLIC_DEMO_MODE", False) and (
        custom_base_url or custom_api_key
    ):
        raise ProviderConfigurationError(
            "Custom endpoints and API keys are disabled in public "
            "demo mode."
        )
    if custom_api_key and not custom_base_url:
        raise ProviderConfigurationError(
            "custom_api_key requires custom_base_url; refusing to ignore it."
        )
    mode = resolve_provider_mode(
        force_mock=force_mock, custom_base_url=custom_base_url
    )
    from app.services.ai_usage import monitored

    if mode == "mock":
        return monitored(MockLLMProvider())

    if custom_base_url:
        return monitored(DynamicLLMProvider(
            custom_base_url=custom_base_url,
            custom_api_key=custom_api_key,
        ))

    openai_configured = bool(settings.OPENAI_API_KEY) or (
        (settings.OPENAI_BASE_URL or "").rstrip("/") not in ("", "https://api.openai.com/v1")
    )
    if not openai_configured and not settings.GEMINI_API_KEY and not (settings.AZURE_OPENAI_API_KEY and settings.AZURE_OPENAI_ENDPOINT) and not getattr(settings, "NVIDIA_API_KEY", "") and not getattr(settings, "GROQ_API_KEY", ""):
        raise ProviderConfigurationError(
            "No live LLM provider is configured and mock mode is not "
            "active; refusing to substitute mock output."
        )

    return monitored(DynamicLLMProvider())
