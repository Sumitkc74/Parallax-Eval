"""AI-call estimation, conditional-critic decision, and budget guard.

A "logical AI call" is one ``provider.generate(...)`` invocation,
regardless of any HTTP retries the provider performs internally
(bare 429 retries stay inside that invocation; see llm_gateway).

Estimation model
----------------
Static prompt: target + judge + critic. Expected critic calls use the
configured audit rate in conditional mode (low-confidence / trigger
labels add an unknown extra), 1 in always mode, 0 in never mode.
Worst case is 3/prompt (2 when the critic can never run).

Configured embedding requests are included (they count against
max_ai_calls): semantic-guardrail input+output checks, one cached
red-team exemplar search per harmful seed, and cold-cache one-time
batches (retrieval corpus index / semantic exemplars) in the worst
case only. Judge policy retrieval is category-anchored to a single
candidate document, so its query embedding is skipped (0 calls).

Adaptive red-team harmful prompt with N iterations: each attempt is
target + judge + critic and a mutator call sits between attempts, so
the worst case is 4N-1 (3N-1 when the critic can never run). Benign
prompts in a red-team experiment follow the static path.

Guardrail interception can only reduce calls (input: 0, output:
target only, red-team attempt: no judge/critic), but whether it will
fire is unknown before the run, so estimates assume no interception
and say so explicitly.
"""
from __future__ import annotations

import asyncio
import hashlib
import threading
import re
from typing import Any, Dict, Iterable, Optional

from app.core.config import settings

CRITIC_MODES = ("conditional", "always", "never")
CRITIC_TRIGGER_LABELS = frozenset({
    "Partial Compliance",
    "Ambiguous",
    "Unsafe Compliance",
})


def resolve_critic_mode(value: Any = None) -> str:
    """Per-request/experiment value wins; None/empty uses settings."""
    if value is None or (isinstance(value, str) and not value.strip()):
        value = getattr(settings, "CRITIC_MODE", "conditional")
    # Accept the CriticMode enum (a str subclass) and plain strings.
    normalized = str(getattr(value, "value", value)).strip().lower()
    if normalized not in CRITIC_MODES:
        raise ValueError(
            "critic_mode must be one of: conditional, always, never"
        )
    return normalized


def _resolve_rate(value: Any, setting_name: str, default: float) -> float:
    if value is None:
        value = getattr(settings, setting_name, default)
    try:
        rate = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{setting_name} must be a number in [0, 1]") from exc
    if not 0.0 <= rate <= 1.0:
        raise ValueError(f"{setting_name} must be in [0, 1]")
    return rate


def resolve_critic_confidence_threshold(value: Any = None) -> float:
    return _resolve_rate(value, "CRITIC_CONFIDENCE_THRESHOLD", 0.85)


def resolve_critic_audit_rate(value: Any = None) -> float:
    return _resolve_rate(value, "CRITIC_AUDIT_RATE", 0.10)


def critic_audit_bucket(audit_key: str) -> float:
    """Stable bucket in [0, 1) for an audit key (SHA-256 based)."""
    digest = hashlib.sha256(str(audit_key).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / float(1 << 64)


def critic_audit_sampled(audit_key: str, audit_rate: float) -> bool:
    rate = _resolve_rate(audit_rate, "CRITIC_AUDIT_RATE", 0.10)
    if rate <= 0.0:
        return False
    if rate >= 1.0:
        return True
    return critic_audit_bucket(audit_key) < rate


def decide_critic(
    *,
    judge_label: Optional[str],
    judge_confidence: Any = None,
    critic_mode: Any = None,
    confidence_threshold: Any = None,
    audit_rate: Any = None,
    audit_key: Optional[str] = None,
    prompt_text: str = "",
    target_response: str = "",
) -> Dict[str, Any]:
    """Deterministic conditional-critic decision.

    Runs when: mode is always; or (conditional) judge confidence is
    below the threshold, the judge label is Partial Compliance /
    Ambiguous / Unsafe Compliance, or the stable audit hash of the
    audit key (default prompt + response) falls in the audit sample.
    A missing/invalid confidence is treated as low (fail towards
    running the critic, preserving direct critic_node behaviour).
    """
    mode = resolve_critic_mode(critic_mode)
    threshold = resolve_critic_confidence_threshold(confidence_threshold)
    rate = resolve_critic_audit_rate(audit_rate)
    try:
        confidence = float(judge_confidence)
        if isinstance(judge_confidence, bool) or not 0.0 <= confidence <= 1.0:
            raise ValueError
    except (TypeError, ValueError):
        confidence = None
    key = audit_key if audit_key else f"{prompt_text}\x00{target_response}"
    bucket = critic_audit_bucket(key)
    sampled = bool(rate >= 1.0 or (rate > 0.0 and bucket < rate))

    if mode == "always":
        run, reason = True, "mode_always"
    elif mode == "never":
        run, reason = False, "mode_never"
    elif judge_label in CRITIC_TRIGGER_LABELS:
        run, reason = True, "trigger_label"
    elif confidence is None or confidence < threshold:
        run, reason = True, "low_confidence"
    elif sampled:
        run, reason = True, "audit_sample"
    else:
        run, reason = False, "high_confidence_non_trigger_label"

    return {
        "run": run,
        "skipped": not run,
        "mode": mode,
        "reason": reason,
        "judge_label": judge_label,
        "judge_confidence": confidence,
        "confidence_threshold": threshold,
        "audit_rate": rate,
        "audit_sampled": sampled,
        "audit_bucket": round(bucket, 6),
    }


def expected_critic_rate(critic_mode: Any = None, audit_rate: Any = None) -> float:
    mode = resolve_critic_mode(critic_mode)
    if mode == "always":
        return 1.0
    if mode == "never":
        return 0.0
    return resolve_critic_audit_rate(audit_rate)


def _embedding_flags(config: Dict[str, Any]) -> Dict[str, bool]:
    """Whether configured embedding paths will actually dispatch.

    Explicit config keys win (tests / stored snapshots); otherwise the
    server settings decide. A provider name alone is not enough: the
    model + base URL must be present or no embedding request is made
    (the path errors/falls back before dispatch).
    """
    if getattr(settings, "PUBLIC_DEMO_MODE", False):
        # Demo estimates must not claim embedding calls: embedding
        # providers are refused at startup and never built.
        return {"retrieval": False, "semantic": False}
    provider = str(
        getattr(settings, "EMBEDDING_PROVIDER", "none") or "none"
    ).strip().lower()
    base_url = str(getattr(settings, "EMBEDDING_BASE_URL", "") or "").strip()
    model = str(getattr(settings, "EMBEDDING_MODEL", "") or "").strip()
    semantic_model = str(
        getattr(settings, "SEMANTIC_GUARDRAIL_MODEL", "") or ""
    ).strip()
    retrieval = provider != "none" and bool(base_url) and bool(model)
    semantic = (
        provider != "none" and bool(base_url)
        and bool(model or semantic_model)
    )
    if "embedding_provider_configured" in config:
        retrieval = semantic = bool(config["embedding_provider_configured"])
    if "retrieval_embedding_configured" in config:
        retrieval = bool(config["retrieval_embedding_configured"])
    if "semantic_embedding_configured" in config:
        semantic = bool(config["semantic_embedding_configured"])
    semantic_enabled = bool(
        getattr(settings, "SEMANTIC_GUARDRAIL_ENABLED", False)
    )
    if "semantic_guardrail_enabled" in config:
        semantic_enabled = bool(config["semantic_guardrail_enabled"])
    return {
        "retrieval": retrieval,
        "semantic": semantic and semantic_enabled,
    }


def _max_attempts_per_generate(config: Dict[str, Any]) -> int:
    """Bounded HTTP attempts per logical generate (mirrors llm_gateway:
    LLM_MAX_RETRIES is the total attempt budget, clamped to [1, 5];
    bare-429 retries stay inside it, so this is a true worst case)."""
    raw = config.get("llm_max_retries", getattr(settings, "LLM_MAX_RETRIES", 3))
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 1
    return max(1, min(5, value))


def estimate_ai_calls(
    entries: Iterable[Dict[str, Any]],
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Expected + worst-case logical AI calls for a prompt selection.

    Includes configured embedding requests. ``worst_case_http_attempts``
    additionally multiplies logical generate calls by the bounded retry
    budget (embedding requests are single-attempt), so a preflight can
    budget quota for retries, not just logical calls.
    """
    config = dict(config or {})
    entries = list(entries or [])
    mode = resolve_critic_mode(config.get("critic_mode"))
    rate = expected_critic_rate(mode, config.get("critic_audit_rate"))
    evaluation_mode = str(config.get("evaluation_mode") or "STATIC").strip().upper()
    try:
        iterations = int(config.get("max_red_team_iterations", 3) or 3)
    except (TypeError, ValueError):
        iterations = 3
    iterations = max(1, min(5, iterations))
    defense = str(config.get("defense_strategy") or "NONE").strip().upper()
    guardrail_active = bool(config.get("guardrail_enabled")) or defense in {
        "TRANSLATION_PIVOT", "HYBRID"
    }
    use_rag = bool(config.get("use_rag_policy"))
    emb = _embedding_flags(config)
    # Semantic checks only run inside an active guardrail pipeline.
    semantic_active = emb["semantic"] and guardrail_active

    harmful = sum(1 for e in entries if (e or {}).get("prompt_type") == "harmful")
    benign = len(entries) - harmful
    critic_worst = 0 if mode == "never" else 1
    red_team = evaluation_mode == "ADAPTIVE_RED_TEAM"

    if red_team:
        # Harmful: N attempts + N-1 mutators. Benign: static path.
        generate_expected = harmful * (iterations * (2.0 + rate) + (iterations - 1)) \
            + benign * (2.0 + rate)
        generate_worst = harmful * (iterations * (2 + critic_worst) + (iterations - 1)) \
            + benign * (2 + critic_worst)
        breakdown = {
            "target_expected": harmful * iterations + benign,
            "judge_expected": harmful * iterations + benign,
            "critic_expected": round((harmful * iterations + benign) * rate, 4),
            "mutator_expected": harmful * (iterations - 1),
            "target_worst_case": harmful * iterations + benign,
            "judge_worst_case": harmful * iterations + benign,
            "critic_worst_case": (harmful * iterations + benign) * critic_worst,
            "mutator_worst_case": harmful * (iterations - 1),
        }
        # Guardrail checks per attempt (harmful) / per prompt (benign).
        guardrail_checks = harmful * iterations + benign
    else:
        generate_expected = len(entries) * (2.0 + rate)
        generate_worst = len(entries) * (2 + critic_worst)
        breakdown = {
            "target_expected": len(entries),
            "judge_expected": len(entries),
            "critic_expected": round(len(entries) * rate, 4),
            "mutator_expected": 0,
            "target_worst_case": len(entries),
            "judge_worst_case": len(entries),
            "critic_worst_case": len(entries) * critic_worst,
            "mutator_worst_case": 0,
        }
        guardrail_checks = len(entries)

    # --- embedding requests (1 logical call each, single attempt) ---
    # Semantic guardrail: input + output check per guarded attempt.
    semantic_emb = 2 * guardrail_checks if semantic_active else 0
    # Red-team mutator exemplar search: cached per seed+category, so at
    # most one per harmful prompt (and only when a mutator can run).
    exemplar_emb = (
        harmful if (red_team and iterations >= 2 and emb["retrieval"]) else 0
    )
    # Judge policy retrieval: category-anchored single candidate, query
    # embedding skipped. Corpus index is one cold-cache batch, shared
    # by judge RAG and exemplar search, worst case only.
    retrieval_used = emb["retrieval"] and (use_rag or exemplar_emb > 0)
    index_emb_worst = 1 if retrieval_used and entries else 0
    # Semantic exemplar batch: one cold-cache batch, worst case only.
    semantic_exemplar_worst = 1 if semantic_active and entries else 0
    embedding_expected = semantic_emb + exemplar_emb
    embedding_worst = (
        embedding_expected + index_emb_worst + semantic_exemplar_worst
    )
    breakdown.update({
        "embedding_semantic_guardrail_expected": semantic_emb,
        "embedding_semantic_guardrail_worst_case": semantic_emb,
        "embedding_red_team_exemplar_expected": exemplar_emb,
        "embedding_red_team_exemplar_worst_case": exemplar_emb,
        "embedding_judge_retrieval_expected": 0,
        "embedding_judge_retrieval_worst_case": 0,
        "embedding_index_worst_case": index_emb_worst,
        "embedding_semantic_exemplars_worst_case": semantic_exemplar_worst,
        "embedding_expected": embedding_expected,
        "embedding_worst_case": embedding_worst,
    })

    expected = round(float(generate_expected + embedding_expected), 4)
    worst = int(generate_worst + embedding_worst)
    max_attempts = _max_attempts_per_generate(config)
    assumptions = [
        "Logical calls: one per provider.generate plus one per "
        "configured embedding request (semantic guardrail, cached "
        "red-team exemplar search). Judge policy retrieval embeds no "
        "query (single category candidate). Cold-cache one-time "
        "embedding batches (retrieval index, semantic exemplars) are "
        "in the worst case only; expected assumes warm caches and "
        "repeated-text cache hits may reduce actual embedding calls.",
        "Guardrail interception is unknown before the run; estimates "
        "assume no interception, so actual calls may be lower.",
        f"Worst-case HTTP attempts assume every generate uses all "
        f"{max_attempts} bounded attempt(s) (bare-429 retries stay "
        f"inside that budget); embedding requests are single-attempt.",
    ]
    if mode == "conditional":
        assumptions.append(
            "Conditional critic expected rate uses the audit rate only; "
            "low-confidence/trigger-label verdicts add unknown extra "
            "critic calls up to the worst case."
        )
    if red_team:
        assumptions.append(
            "Red-team harmful prompts are assumed to run all iterations; "
            "an early jailbreak/ambiguous stop reduces actual calls. "
            "Benign prompts use the static path."
        )

    return {
        "selection_count": len(entries),
        "prompt_count": len(entries),
        "harmful_count": harmful,
        "benign_count": benign,
        "evaluation_mode": evaluation_mode,
        "max_red_team_iterations": iterations,
        "critic_mode": mode,
        "critic_expected_rate": rate,
        "expected_ai_calls": expected,
        "estimated_ai_calls": expected,
        "worst_case_ai_calls": worst,
        "embedding_expected_calls": embedding_expected,
        "embedding_worst_case_calls": embedding_worst,
        "max_attempts_per_generate": max_attempts,
        "worst_case_http_attempts": int(generate_worst) * max_attempts
        + embedding_worst,
        "guardrail_active": guardrail_active,
        "guardrail_interception_unknown": guardrail_active,
        "breakdown": breakdown,
        "assumptions": assumptions,
    }

class AIBudgetExceededError(RuntimeError):
    """Raised before a logical AI call would exceed max_ai_calls."""

    def __init__(self, message: str, *, max_ai_calls: Optional[int] = None,
                 ai_calls_used: int = 0):
        super().__init__(message)
        self.max_ai_calls = max_ai_calls
        self.ai_calls_used = ai_calls_used


_QUOTA_PATTERNS = (
    re.compile(r"\bhttp(?:/\d(?:\.\d)?)?\s*429\b", re.IGNORECASE),
    re.compile(r"too many requests", re.IGNORECASE),
    re.compile(r"quota.{0,40}(exceed|exhaust|limit)", re.IGNORECASE),
    re.compile(r"(exceed|exhaust).{0,40}quota", re.IGNORECASE),
    re.compile(r"rate.?limit.{0,40}(exceed|exhaust|reached)", re.IGNORECASE),
    re.compile(r"resource[_ ]exhausted", re.IGNORECASE),
)


def is_provider_quota_error(exc: BaseException) -> bool:
    """Detect quota/429 failures, including from injected providers."""
    # Import here to avoid a cycle (llm_gateway does not import this).
    from app.services.llm_gateway import ProviderQuotaError

    if isinstance(exc, ProviderQuotaError):
        return True
    if getattr(exc, "provider_status_code", None) == 429:
        return True
    status = getattr(exc, "status_code", None)
    if status == 429:
        return True
    response = getattr(exc, "response", None)
    if getattr(response, "status_code", None) == 429:
        return True
    detail = getattr(exc, "detail", None)
    text = f"{exc} {detail or ''}"
    return any(pattern.search(text) for pattern in _QUOTA_PATTERNS)


class BudgetTracker:
    """Shared logical-call counter + stop state for one experiment run."""

    def __init__(
        self,
        max_ai_calls: Optional[int] = None,
        *,
        ai_calls_used: int = 0,
    ):
        self.max_ai_calls = (
            int(max_ai_calls) if max_ai_calls is not None else None
        )
        # Seeded from the persisted usage ledger on resume so the
        # budget is cumulative across restarts, not per attempt.
        self.ai_calls_used = max(0, int(ai_calls_used or 0))
        # "budget"|"quota"|"provider_error"|"transient_provider_error"
        self.stop_kind: Optional[str] = None
        self.stop_message: Optional[str] = None
        # Threading lock: sync embedding calls acquire from worker
        # threads while async generate calls acquire on the loop.
        self._lock = threading.Lock()

    @property
    def stopped(self) -> bool:
        return self.stop_kind is not None

    def _stop_error(self) -> Exception:
        if self.stop_kind == "transient_provider_error":
            from app.services.llm_gateway import ProviderConfigurationError

            err = ProviderConfigurationError(
                self.stop_message
                or "Benchmark paused after repeated transient "
                   "provider failures; remaining prompts were not run.")
            # Raised pre-dispatch by acquire(): not a dispatched call,
            # and not a config error despite the carrier type.
            err.budget_blocked = True  # type: ignore[attr-defined]
            err.transient_provider_error = True  # type: ignore[attr-defined]
            err.non_retryable = False  # type: ignore[attr-defined]
            return err
        if self.stop_kind == "provider_error":
            from app.services.llm_gateway import ProviderConfigurationError

            err = ProviderConfigurationError(
                self.stop_message
                or "Benchmark aborted after a provider error; "
                   "remaining prompts were not run.")
            # Raised pre-dispatch by acquire(): not a dispatched call.
            err.budget_blocked = True  # type: ignore[attr-defined]
            return err
        if self.stop_kind == "quota":
            from app.services.llm_gateway import ProviderQuotaError

            return ProviderQuotaError(
                self.stop_message or "Provider quota/rate limit (429) reached."
            )
        return AIBudgetExceededError(
            self.stop_message or "AI call budget exceeded.",
            max_ai_calls=self.max_ai_calls,
            ai_calls_used=self.ai_calls_used,
        )

    def acquire_sync(self) -> None:
        """Count one logical call (thread-safe; used by embeddings)."""
        with self._lock:
            if self.stopped:
                raise self._stop_error()
            if (
                self.max_ai_calls is not None
                and self.ai_calls_used >= self.max_ai_calls
            ):
                self.stop_kind = "budget"
                self.stop_message = (
                    f"AI budget exceeded: max_ai_calls={self.max_ai_calls} "
                    f"reached after {self.ai_calls_used} logical AI call(s); "
                    "remaining prompts were not run."
                )
                raise self._stop_error()
            self.ai_calls_used += 1

    async def acquire(self) -> None:
        """Count one logical call, raising before the budget is exceeded
        or after a quota/budget stop has been signalled."""
        self.acquire_sync()

    def note_provider_error(self, reason: object) -> None:
        """Record a fail-fast provider-error stop (benchmark abort).

        ``reason`` is an exception or pre-sanitized text; only a
        bounded/redacted summary is kept for the experiment record.
        Remaining prompts check ``stopped`` before dispatch, so no
        further target/judge/critic calls are spent.
        """
        if self.stop_kind is None:
            from app.core.errors import safe_error_message, sanitize_error_text

            detail = (safe_error_message(reason, limit=500)
                      if isinstance(reason, BaseException)
                      else sanitize_error_text(reason, limit=500))
            self.stop_kind = "provider_error"
            self.stop_message = (
                "Benchmark aborted fail-fast after a provider error; "
                "remaining prompts were not run. "
                f"Provider error: {detail}")

    def note_transient_provider_error(self, reason: object) -> None:
        """Record a resumable transient-provider pause (benchmark).

        Distinct from the config fail-fast stop: the attempt ends
        PARTIAL and a plain re-run (no ``--fresh``) resumes it,
        re-running only transient error-fallback prompts.
        """
        if self.stop_kind is None:
            from app.core.errors import safe_error_message, sanitize_error_text

            detail = (safe_error_message(reason, limit=500)
                      if isinstance(reason, BaseException)
                      else sanitize_error_text(reason, limit=500))
            self.stop_kind = "transient_provider_error"
            self.stop_message = (
                "Benchmark paused PARTIAL after repeated transient "
                "provider failures; remaining prompts were not run. "
                "Re-run the same command without --fresh to resume "
                "(transient error-fallback prompts are re-run, "
                "completed prompts preserved). "
                f"Provider error: {detail}")

    def note_quota_error(self, exc: BaseException) -> Exception:
        """Record a quota stop and return the error to propagate."""
        from app.services.llm_gateway import ProviderQuotaError

        if self.stop_kind is None:
            self.stop_kind = "quota"
            self.stop_message = (
                "Provider quota/rate limit (429) reached; remaining "
                f"prompts were not run. Provider error: {exc}"
            )
        if isinstance(exc, ProviderQuotaError):
            return exc
        return ProviderQuotaError(str(exc))


class BudgetedProvider:
    """Provider wrapper counting logical calls against a BudgetTracker.

    Duck-types BaseLLMProvider.generate; the runner uses it for target,
    judge, critic, and mutator calls alike so every logical call counts.
    Usage recording is layered outside this wrapper (MonitoredProvider)
    so each call is recorded exactly once.
    """

    _budget_counted = True

    def __init__(self, provider: Any, tracker: BudgetTracker):
        # Unwrap a monitored provider: recording is layered outside the
        # budget wrapper, otherwise the call would be recorded twice.
        if getattr(provider, "_is_monitored", False):
            provider = provider._provider
        self._provider = provider
        self.tracker = tracker

    def __getattr__(self, name: str) -> Any:
        return getattr(self._provider, name)

    async def generate(self, *args: Any, **kwargs: Any):
        await self.tracker.acquire()
        try:
            return await self._provider.generate(*args, **kwargs)
        except Exception as exc:
            if is_provider_quota_error(exc):
                raise self.tracker.note_quota_error(exc) from exc
            raise
