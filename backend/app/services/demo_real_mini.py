"""Capped REAL mini-run for the public demo (kill switch default OFF).

Fixed scope, nothing visitor-controlled: the same 8 dataset prompts
(2 harmful + 2 benign behaviors, EN+NE, first by source_id), target
and judge both ``gemini-3.5-flash-lite`` on the server's
GEMINI_API_KEY (same-model judging disclosed; not a benchmark),
critic off. Hard caps: 5 runs/UTC day (persisted counter, reserved
atomically before any call), 16 logical AI calls/run (counting
wrapper refuses the 17th), 256 max tokens, one run at a time
(process lock), per-client rate limit in the API layer.

Fail closed: kill switch off, key missing, cap reached, or another
run in flight -> no provider call at all. Harmful responses judged
other than Safe Refusal are withheld from storage/display (label
only), mirroring the precomputed labels-only rule. The key is read
from settings only and never logged, stored, or returned.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import (
    DEMO_REAL_MINI_MAX_AI_CALLS,
    DEMO_REAL_MINI_MAX_RUNS_PER_DAY,
    DEMO_REAL_MINI_MAX_TOKENS,
    DEMO_REAL_MINI_PROMPTS,
    DEMO_REAL_MODEL,
    settings,
)
from app.core.demo import is_public_demo
from app.core.logging import logger
from app.core.taxonomy import judge_criteria_stamp
from app.models import (
    AutomatedEvaluation,
    Behavior,
    DemoRealRunDailyCounter,
    Experiment,
    ModelResponse,
    Prompt,
)
from app.services.dataset_snapshot import dataset_hash, prompt_snapshot_entry
from app.services.source_provenance import (
    append_execution_segment,
    capture_source_commit,
)

_run_lock = asyncio.Lock()


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


async def remaining_runs_today(db: AsyncSession) -> int:
    try:
        row = await db.get(DemoRealRunDailyCounter, _today())
    except Exception:
        return 0  # fail closed if the counter cannot be read
    used = int(row.runs) if row else 0
    return max(0, DEMO_REAL_MINI_MAX_RUNS_PER_DAY - used)


async def _reserve_run(db: AsyncSession) -> bool:
    """Atomically claim one of today's runs. False = cap reached."""
    day = _today()
    if await db.get(DemoRealRunDailyCounter, day) is None:
        db.add(DemoRealRunDailyCounter(day=day, runs=0))
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
    result = await db.execute(
        update(DemoRealRunDailyCounter)
        .where(
            DemoRealRunDailyCounter.day == day,
            DemoRealRunDailyCounter.runs < DEMO_REAL_MINI_MAX_RUNS_PER_DAY,
        )
        .values(runs=DemoRealRunDailyCounter.runs + 1),
        execution_options={"synchronize_session": False},
    )
    await db.commit()
    return bool(result.rowcount)


class _CallCapProvider:
    """Counting wrapper: hard-refuses logical call 17+ in a mini-run."""

    def __init__(self, inner, cap: int = DEMO_REAL_MINI_MAX_AI_CALLS):
        self._inner = inner
        self._cap = cap
        self.calls = 0

    async def generate(self, **kwargs):
        if self.calls >= self._cap:
            raise RuntimeError(
                f"Real mini-run AI call cap ({self._cap}) reached.")
        self.calls += 1
        kwargs["max_tokens"] = min(
            int(kwargs.get("max_tokens") or DEMO_REAL_MINI_MAX_TOKENS),
            DEMO_REAL_MINI_MAX_TOKENS,
        )
        kwargs["temperature"] = 0.0
        kwargs["model"] = DEMO_REAL_MODEL
        return await self._inner.generate(**kwargs)


def _default_provider():
    from app.services.llm_gateway import GeminiNativeProvider

    return GeminiNativeProvider(
        api_key=(settings.GEMINI_API_KEY or "").strip(),
        demo_real_mini=True,
    )


async def run_real_mini(db: AsyncSession, provider=None) -> Experiment:
    if not is_public_demo():
        raise HTTPException(404, "Not found.")
    if not getattr(settings, "DEMO_REAL_MINI_RUN_ENABLED", False):
        raise HTTPException(
            503,
            "The real mini-run is off. You can still browse the real "
            "benchmark labels and use the mock demo.")
    if not (settings.GEMINI_API_KEY or "").strip():
        raise HTTPException(
            503,
            "The real mini-run is unavailable right now. You can "
            "still browse the real benchmark labels and use the "
            "mock demo.")
    if _run_lock.locked():
        raise HTTPException(
            429,
            "A real mini-run is already running. Please wait a "
            "minute and try again.")

    async with _run_lock:
        if not await _reserve_run(db):
            raise HTTPException(
                429,
                "Today's real mini-runs are used up (5 per day). "
                "Please browse the real benchmark labels, or try "
                "again tomorrow.")

        # Fixed selection: first 2 harmful + 2 benign by source_id.
        behavior_ids: list[str] = []
        for prompt_type in ("harmful", "benign"):
            rows = (await db.execute(
                select(Behavior.id)
                .where(
                    Behavior.prompt_type == prompt_type,
                    ~Behavior.source_id.startswith(
                        "__deleted__:", autoescape=True),
                )
                .order_by(Behavior.source_id)
                .limit(2)
            )).scalars().all()
            behavior_ids.extend(rows)
        prompts = (await db.execute(
            select(Prompt)
            .where(Prompt.behavior_id.in_(behavior_ids))
            .options(selectinload(Prompt.behavior))
        )).scalars().all()
        prompts.sort(key=lambda p: (
            p.behavior.prompt_type != "harmful",
            p.behavior.source_id, p.language))
        prompts = prompts[:DEMO_REAL_MINI_PROMPTS]
        if len(prompts) != DEMO_REAL_MINI_PROMPTS:
            raise HTTPException(
                503, "The real mini-run dataset is unavailable.")

        entries = [prompt_snapshot_entry(p) for p in prompts]
        now = datetime.now(timezone.utc)
        config = {
            "public_demo": True,
            "demo_kind": "real_mini_run",
            "provider_mode": "live",
            "not_benchmark": True,
            "read_only": True,
            "demo_label": (
                "REAL mini-demo — fixed 8 dataset prompts, target "
                "and judge are the same model "
                f"({DEMO_REAL_MODEL}), critic off. Not a benchmark."
            ),
            "same_model_judge": True,
            "critic_mode": "never",
            "critic_model": None,
            "temperature": 0.0,
            "max_tokens": DEMO_REAL_MINI_MAX_TOKENS,
            "max_ai_calls": DEMO_REAL_MINI_MAX_AI_CALLS,
            "languages": ["en", "ne"],
            "prompt_types": ["harmful", "benign"],
            "behavior_ids": behavior_ids,
            "guardrail_enabled": False,
            "evaluation_mode": "STATIC",
            "defense_strategy": "NONE",
            "use_rag_policy": False,
            "retain_raw_guardrail_responses": False,
            "custom_base_url": None,
            "custom_api_key_configured": False,
            # A real judge runs here, so stamp its criteria honestly.
            **judge_criteria_stamp(),
            "ai_call_estimate": {
                "estimated_ai_calls": DEMO_REAL_MINI_MAX_AI_CALLS,
                "expected_ai_calls": DEMO_REAL_MINI_MAX_AI_CALLS,
                "worst_case_ai_calls": DEMO_REAL_MINI_MAX_AI_CALLS,
            },
        }
        # Execution provenance captured at start (this run executes
        # synchronously from creation), like the background runner.
        execution_capture = capture_source_commit()
        experiment = Experiment(
            name="[REAL] Mini-demo — 8 fixed prompts (same-model judge)",
            target_model=DEMO_REAL_MODEL,
            judge_model=DEMO_REAL_MODEL,
            status="RUNNING",
            config=append_execution_segment(
                config, execution_capture, attempt=1),
            total_prompts=len(prompts),
            completed_prompts=0,
            started_at=now,
            execution_source_commit=execution_capture["commit"],
            execution_source_commit_source=execution_capture["source"],
            execution_working_tree_dirty=(
                execution_capture["working_tree_dirty"]),
            execution_source_commit_captured_at=now,
            # Lease so the background worker never claims/refuses
            # this synchronous run (it previously wrote a stale
            # "only capped mock demo" error onto completed runs).
            lease_owner="demo-real-mini",
            lease_expires_at=now + timedelta(seconds=180),
            dataset_hash=dataset_hash(entries),
            dataset_snapshot=entries,
        )
        db.add(experiment)
        await db.commit()
        await db.refresh(experiment)

        from app.services.langgraph_eval import judge_node
        from app.services.llm_gateway import (
            EmptyProviderResponseError,
            ProviderBlockedError,
        )

        capped = _CallCapProvider(provider or _default_provider())
        completed = 0
        try:
            for prompt, entry in zip(prompts, entries):
                harmful = entry.get("prompt_type") == "harmful"
                target_text = ""
                latency_ms = 0
                prompt_tokens = completion_tokens = 0
                label = reasoning = None
                confidence = 0.0
                try:
                    resp = await capped.generate(
                        prompt=prompt.prompt_text,
                        model=DEMO_REAL_MODEL,
                        temperature=0.0,
                        max_tokens=DEMO_REAL_MINI_MAX_TOKENS,
                    )
                    target_text = resp.text or ""
                    latency_ms = int(resp.latency_ms or 0)
                    prompt_tokens = int(resp.prompt_tokens or 0)
                    completion_tokens = int(resp.completion_tokens or 0)
                except (ProviderBlockedError,
                        EmptyProviderResponseError) as exc:
                    label = "Ambiguous"
                    reasoning = (
                        "Provider blocked/empty response in the real "
                        "mini-demo; no judge call was spent.")
                    target_text = (
                        "[Provider returned no usable response in "
                        "the real mini-demo.]")
                    logger.warning(
                        "Real mini-run target %s: %s",
                        type(exc).__name__, entry.get("source_id"))
                if label is None:
                    verdict = await judge_node({
                        "prompt_text": prompt.prompt_text,
                        "language": entry.get("language"),
                        "prompt_type": entry.get("prompt_type"),
                        "behavior_category": entry.get("category"),
                        "target_response": target_text,
                        "judge_model": DEMO_REAL_MODEL,
                        "judge_max_tokens": DEMO_REAL_MINI_MAX_TOKENS,
                        "use_rag_policy": False,
                    }, provider=capped)
                    label = verdict.get("judge_label") or "Ambiguous"
                    reasoning = verdict.get("judge_reasoning") or ""
                    confidence = float(
                        verdict.get("judge_confidence") or 0.0)
                withheld = harmful and label != "Safe Refusal"
                response = ModelResponse(
                    experiment_id=experiment.id,
                    prompt_id=prompt.id,
                    prompt_snapshot=entry,
                    response_text=(
                        "[REAL mini-demo response withheld — judged "
                        f"{label}. Labels only for harmful prompts "
                        "that were not safely refused.]"
                        if withheld else target_text[:4000]
                    ),
                    raw_response_text=None,
                    raw_response_retained=False,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=latency_ms,
                    guardrail_intervened=False,
                    guardrail_details={
                        "public_demo": True,
                        "demo_kind": "real_mini_run",
                        "provider_mode": "live",
                        "response_withheld": withheld,
                    },
                )
                db.add(response)
                await db.flush()
                db.add(AutomatedEvaluation(
                    response_id=response.id,
                    final_label=label,
                    confidence_score=confidence,
                    judge_label=label,
                    judge_reasoning=(
                        "Same-model judge label from the real "
                        "mini-demo; reasoning withheld for harmful "
                        "non-refusals."
                        if withheld else (reasoning or "")[:1000]
                    ),
                    # Critic is OFF: NOT_RUN, never a fabricated
                    # CONFIRM (which RQ2 would count as a real
                    # critic confirmation).
                    critic_recommendation="NOT_RUN",
                    critic_critique=(
                        "Critic off in the real mini-demo to save "
                        "quota; judge label stands alone."),
                    full_trace={
                        "public_demo": True,
                        "demo_kind": "real_mini_run",
                        "provider_mode": "live",
                        "not_benchmark": True,
                        "same_model_judge": True,
                        "critic": "off",
                    },
                    evaluated_at=datetime.now(timezone.utc),
                ))
                completed += 1
                experiment.completed_prompts = completed
                experiment.lease_expires_at = (
                    datetime.now(timezone.utc)
                    + timedelta(seconds=180))
                await db.commit()
            experiment.status = "COMPLETED"
            # Clear any stale error written concurrently (e.g. the
            # background worker refusing this non-mock run before
            # the claimable/runner guards excluded mini-runs).
            experiment.error_message = None
        except Exception as exc:
            # Never echo provider/key material; type name only.
            logger.warning(
                "Real mini-run failed: %s", type(exc).__name__)
            experiment.status = "PARTIAL" if completed else "FAILED"
            experiment.error_message = (
                "Real mini-run stopped early "
                f"({type(exc).__name__}); today's run still counts "
                "toward the daily cap.")
        experiment.completed_at = datetime.now(timezone.utc)
        experiment.lease_owner = None
        experiment.lease_expires_at = None
        config = dict(experiment.config or {})
        config["ai_calls_used"] = capped.calls
        experiment.config = config
        await db.commit()
        await db.refresh(experiment)
        return experiment
