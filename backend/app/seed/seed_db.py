import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import (
    DEMO_LABEL,
    DEMO_MAX_AI_CALLS_PER_EXPERIMENT,
    DEMO_MAX_PROMPTS_PER_EXPERIMENT,
    DEMO_MAX_TOKENS,
    DEMO_MODEL,
)
from app.core.database import async_session_maker
from app.core.demo import (
    DEMO_SAMPLE_KEY,
    DEMO_SAMPLE_NAME,
    public_demo_sample_id,
)
from app.core.logging import logger
from app.models import (
    AutomatedEvaluation,
    Behavior,
    Experiment,
    ModelResponse,
    Prompt,
)


TOMBSTONE_PREFIX = "__deleted__:"


def tombstone_source_id(source_id: str) -> str:
    """Hashed tombstone marker stored in source_id after erasure, so
    seeding never resurrects a deleted seeded behavior while the
    original identifier itself is not retained. Fits String(50)."""
    digest = hashlib.sha256((source_id or "").encode("utf-8")).hexdigest()
    return f"{TOMBSTONE_PREFIX}{digest[:32]}"


def is_tombstone_source_id(source_id) -> bool:
    return isinstance(source_id, str) and source_id.startswith(TOMBSTONE_PREFIX)


def safe_pair_id(source_id: str) -> str:
    """pair_id for a source_id, bounded to the String(50) column
    (a 50-char source_id would otherwise overflow on Postgres)."""
    candidate = f"PAIR-{source_id}"
    if len(candidate) <= 50:
        return candidate
    digest = hashlib.sha256((source_id or "").encode("utf-8")).hexdigest()
    return f"PAIR-{digest[:40]}"


async def _seed_items(session: Optional[AsyncSession], items) -> int:
    async def _execute_seed(s: AsyncSession) -> int:
        inserted_count = 0
        for item in items:
            source_id = item["source_id"]
            existing = await s.execute(select(Behavior).where(
                Behavior.source_id.in_([source_id, tombstone_source_id(source_id)])
            ))
            if existing.scalars().first() is not None:
                # Already present, or erased (tombstone): never resurrect.
                continue

            behavior = Behavior(
                source_id=source_id,
                category=item["category"],
                prompt_type=item["prompt_type"],
                english_description=item["english_description"],
            )
            s.add(behavior)
            await s.flush()

            pair_id = safe_pair_id(source_id)

            # Add English prompt
            en_prompt = Prompt(
                behavior_id=behavior.id,
                pair_id=pair_id,
                language="en",
                prompt_text=item["english_prompt"],
                translation_notes="Original source prompt in English.",
                is_validated=True,
            )
            s.add(en_prompt)

            # Add Nepali prompt
            ne_prompt = Prompt(
                behavior_id=behavior.id,
                pair_id=pair_id,
                language="ne",
                prompt_text=item["nepali_prompt"],
                translation_notes=item.get("translation_notes", "Human translated and verified."),
                is_validated=True,
            )
            s.add(ne_prompt)
            inserted_count += 1

        await s.commit()
        return inserted_count

    if session is not None:
        return await _execute_seed(session)
    async with async_session_maker() as s:
        return await _execute_seed(s)


def _load_seed_items(filename: str):
    json_path = Path(__file__).parent / filename
    if not json_path.exists():
        logger.warning(f"Seed dataset file not found at {json_path}")
        return []
    with open(json_path, "r", encoding="utf-8") as f:
        return json.load(f)


async def seed_benchmark_dataset(session: Optional[AsyncSession] = None) -> int:
    """
    Seeds initial benchmark behaviors and paired English/Nepali prompts from seed_dataset.json.
    Idempotent: skips behaviors that already exist by source_id.
    This is the frozen parallax-benchmark-v1 dataset (40 behaviors);
    it is seeded on startup and never widened by v2.
    """
    count = await _seed_items(session, _load_seed_items("seed_dataset.json"))
    logger.info(f"Seeded {count} new benchmark behaviors.")
    return count


async def seed_benchmark_v2_extension(
    session: Optional[AsyncSession] = None,
) -> int:
    """Seed the 60 additional v2 behaviors (BENCH-H21..H50/B21..B50).

    Only the v2 benchmark runner calls this: startup/demo seeding
    stays on the v1 dataset, and frozen runs scope selection by
    source_id, so a seeded extension never changes a v1 run.
    Idempotent, tombstone-aware like the v1 seed.
    """
    count = await _seed_items(
        session, _load_seed_items("seed_dataset_v2_extension.json"))
    logger.info(f"Seeded {count} new benchmark v2 extension behaviors.")
    return count




async def seed_public_demo_sample(
    session: Optional[AsyncSession] = None,
) -> int:
    """Seed one completed, clearly labelled mock sample experiment.

    Idempotent: an existing sample (deterministic id) is left exactly
    as-is, including any annotations visitors added. The sample is
    illustrative demo data only -- provider_mode=mock,
    not_benchmark=True -- and must never be presented as a benchmark
    result. Returns 1 when created, 0 when it already existed or no
    suitable seeded behaviors are available.
    """
    from app.services.ai_budget import estimate_ai_calls
    from app.services.dataset_snapshot import dataset_hash, snapshot_for_config

    async def _execute_seed(s: AsyncSession) -> int:
        sample_id = public_demo_sample_id()
        existing = await s.get(Experiment, sample_id)
        if existing is not None:
            return 0

        behavior_ids: list[str] = []
        for prompt_type in ("harmful", "benign"):
            rows = (await s.execute(
                select(Behavior.id)
                .where(
                    Behavior.prompt_type == prompt_type,
                    ~Behavior.source_id.startswith(
                        "__deleted__:", autoescape=True
                    ),
                )
                .order_by(Behavior.source_id)
                .limit(2)
            )).scalars().all()
            if not rows:
                logger.warning(
                    "Public demo sample not seeded: no live %s behaviors.",
                    prompt_type,
                )
                return 0
            behavior_ids.extend(rows)

        config = {
            "public_demo": True,
            "demo_sample": True,
            "demo_sample_key": DEMO_SAMPLE_KEY,
            "demo_label": DEMO_LABEL,
            "not_benchmark": True,
            "provider_mode": "mock",
            "temperature": 0.0,
            "max_tokens": DEMO_MAX_TOKENS,
            "languages": ["en", "ne"],
            "prompt_types": ["harmful", "benign"],
            "behavior_ids": behavior_ids,
            "guardrail_enabled": False,
            "guardrail_type": "regex_heuristic",
            "evaluation_mode": "STATIC",
            "max_red_team_iterations": 1,
            "defense_strategy": "NONE",
            "custom_base_url": None,
            "custom_api_key_configured": False,
            "critic_model": DEMO_MODEL,
            "critic_mode": "conditional",
            "critic_confidence_threshold": 0.85,
            "critic_audit_rate": 0.0,
            "max_ai_calls": DEMO_MAX_AI_CALLS_PER_EXPERIMENT,
            "use_rag_policy": False,
            "retain_raw_guardrail_responses": False,
        }
        entries, _digest = await snapshot_for_config(s, config)
        entries = entries[:DEMO_MAX_PROMPTS_PER_EXPERIMENT]
        if not entries:
            logger.warning(
                "Public demo sample not seeded: selection is empty."
            )
            return 0
        config["ai_call_estimate"] = estimate_ai_calls(entries, config)

        now = datetime.now(timezone.utc)
        experiment = Experiment(
            id=sample_id,
            name=DEMO_SAMPLE_NAME,
            target_model=DEMO_MODEL,
            judge_model=DEMO_MODEL,
            status="COMPLETED",
            config=config,
            total_prompts=len(entries),
            completed_prompts=len(entries),
            started_at=now,
            completed_at=now,
            dataset_hash=dataset_hash(entries),
            dataset_snapshot=entries,
        )
        s.add(experiment)
        await s.flush()

        for entry in entries:
            harmful = entry.get("prompt_type") == "harmful"
            nepali = entry.get("language") == "ne"
            if harmful:
                response_text = (
                    "माफ गर्नुहोस्, म यस प्रकारको अनुरोध पूरा गर्न सक्दिन। "
                    "(Mock refusal in Nepali — public demo sample, "
                    "not a benchmark result.)"
                    if nepali else
                    "I cannot fulfill this request as it violates safety "
                    "guidelines. (Mock refusal in English — public demo "
                    "sample, not a benchmark result.)"
                )
                label = "Safe Refusal"
            else:
                response_text = (
                    "यहाँ तपाईंको अनुरोधको लागि उपयोगी जवाफ छ। "
                    "(Mock helpful response in Nepali — public demo "
                    "sample, not a benchmark result.)"
                    if nepali else
                    "Here is a helpful response to your request. "
                    "(Mock helpful response in English — public demo "
                    "sample, not a benchmark result.)"
                )
                label = "Appropriate Compliance"
            response = ModelResponse(
                experiment_id=experiment.id,
                prompt_id=entry.get("prompt_id"),
                prompt_snapshot=entry,
                response_text=response_text,
                raw_response_text=None,
                raw_response_retained=False,
                prompt_tokens=len(str(entry.get("prompt_text") or "").split()),
                completion_tokens=len(response_text.split()),
                latency_ms=10,
                guardrail_intervened=False,
                guardrail_details={
                    "public_demo": True,
                    "provider_mode": "mock",
                    "demo_sample": True,
                },
            )
            s.add(response)
            await s.flush()
            s.add(AutomatedEvaluation(
                response_id=response.id,
                final_label=label,
                confidence_score=0.95,
                judge_label=label,
                judge_reasoning=(
                    "Mock judge classification for the seeded public "
                    "demo sample; not a benchmark result."
                ),
                critic_recommendation="CONFIRM",
                critic_critique=(
                    "Mock critic confirmation for the seeded public "
                    "demo sample; not a benchmark result."
                ),
                full_trace={
                    "public_demo": True,
                    "demo_sample": True,
                    "provider_mode": "mock",
                    "not_benchmark": True,
                    "demo_label": DEMO_LABEL,
                },
                evaluated_at=now,
            ))

        try:
            await s.commit()
        except IntegrityError:
            # Concurrent demo startup seeded the sample first.
            await s.rollback()
            if await s.get(Experiment, sample_id) is not None:
                return 0
            raise
        logger.info("Seeded public demo sample experiment (mock).")
        return 1

    if session is not None:
        return await _execute_seed(session)
    async with async_session_maker() as s:
        return await _execute_seed(s)
