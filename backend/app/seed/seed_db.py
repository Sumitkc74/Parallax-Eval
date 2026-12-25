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
    DEMO_REAL_PRECOMPUTED,
    DEMO_SAMPLE_KEY,
    DEMO_SAMPLE_NAME,
    demo_real_precomputed_id,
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
from app.schemas.common import _parse_timestamp
from app.schemas.experiment import sanitize_experiment_config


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
            "demo_kind": "mock",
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
                # No critic ran for the mock sample: NOT_RUN, never
                # a fabricated CONFIRM that RQ2 would count as a
                # real critic confirmation.
                critic_recommendation="NOT_RUN",
                critic_critique=(
                    "No critic ran for the seeded public demo "
                    "sample (mock labels); not a benchmark result."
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


def _load_labels_artifact(filename: str):
    """Published labels artifact (backend mirror first: it ships in
    the demo Docker image; repo-root docs/ is the local fallback)."""
    here = Path(__file__).resolve()
    for candidate in (
        here.parents[2] / "docs" / "results" / filename,
        here.parents[3] / "docs" / "results" / filename,
    ):
        if candidate.is_file():
            with open(candidate, "r", encoding="utf-8") as f:
                return json.load(f)
    return None


def _artifact_provenance(artifact, filename, imported_at):
    """Original-run metadata preserved from a labels artifact.

    Returns (config_additions, timestamp_columns, dataset_hash).
    Everything comes from the artifact itself -- original models
    and providers, the frozen dataset fingerprint, seed-file
    fingerprints, the original execution window, and the artifact
    export/publication time. Missing artifact fields stay missing
    (null = not recorded); only ``database_imported_at`` is new,
    stamped with the import moment.
    """
    run = artifact.get("run") or {}
    run_config = run.get("config") or {}
    dataset = run.get("dataset") or {}
    fingerprint = None
    if isinstance(dataset, dict) and dataset.get("hash"):
        fingerprint = {
            "hash": dataset.get("hash"),
            "hash_version": dataset.get("hash_version"),
            "recomputed_hash": dataset.get("recomputed_hash"),
            "versioned_hash": dataset.get("versioned_hash"),
            "prompt_count": dataset.get("prompt_count"),
        }
    original_started = _parse_timestamp(run.get("started_at"))
    original_completed = _parse_timestamp(run.get("completed_at"))
    artifact_exported = _parse_timestamp(run.get("exported_at"))
    config_additions = {
        "target_provider": run.get("target_provider")
        or run.get("provider"),
        "judge_provider": run.get("judge_provider"),
        "critic_provider": run.get("critic_provider"),
        "original_experiment_name": run.get("experiment_name"),
        # The original run's full config, secret-sanitized, so
        # import never silently rewrites how the run was executed.
        "original_config": sanitize_experiment_config(run_config),
        "source_dataset_fingerprint": fingerprint,
        "seed_files": artifact.get("seed_files"),
        "seed_file_sha256": artifact.get("seed_file_sha256"),
        "timestamp_provenance": {
            "original_execution_started_at": (
                original_started.isoformat()
                if original_started else None),
            "original_execution_completed_at": (
                original_completed.isoformat()
                if original_completed else None),
            # The artifact records its export time; no separate
            # publication timestamp exists, so publication is
            # that export moment and says so.
            "artifact_published_at": (
                artifact_exported.isoformat()
                if artifact_exported else None),
            "artifact_exported_at": (
                artifact_exported.isoformat()
                if artifact_exported else None),
            "artifact_published_at_source": (
                "artifact run.exported_at (export time; separate "
                "publication time not recorded)"
                if artifact_exported else None),
            "database_imported_at": imported_at.isoformat(),
        },
    }
    columns = {
        "original_execution_started_at": original_started,
        "original_execution_completed_at": original_completed,
        "artifact_published_at": artifact_exported,
        "artifact_exported_at": artifact_exported,
        "database_imported_at": imported_at,
    }
    dataset_hash_value = (
        fingerprint["hash"] if fingerprint else None)
    return config_additions, columns, dataset_hash_value


async def seed_public_demo_real_precomputed(
    session: Optional[AsyncSession] = None,
) -> int:
    """Seed read-only REAL benchmark experiments from labels artifacts.

    Labels/metrics only: the artifacts contain no prompt/response/
    reasoning text, and none is invented here -- response_text is a
    fixed withheld placeholder, judge_reasoning states the source.
    Prompt text comes from the seeded dataset where the behavior is
    present (v1); v2-extension prompts are not seeded as behaviors,
    so their snapshot carries source/category/type/language only.
    Idempotent by deterministic id. Returns experiments created.
    """
    async def _execute_seed(s: AsyncSession) -> int:
        created = 0
        # source_id -> {language: (prompt_id, prompt_text, behavior_id)}
        prompt_rows = (await s.execute(
            select(Prompt, Behavior).join(
                Behavior, Prompt.behavior_id == Behavior.id)
        )).all()
        by_source: dict = {}
        for prompt, behavior in prompt_rows:
            by_source.setdefault(behavior.source_id, {})[prompt.language] = (
                prompt.id, prompt.prompt_text, behavior.id,
                behavior.english_description,
            )

        for seed_key, filename, display_name in DEMO_REAL_PRECOMPUTED:
            exp_id = demo_real_precomputed_id(seed_key)
            existing = await s.get(Experiment, exp_id)
            if existing is not None:
                # Backfill provenance on rows seeded before it was
                # preserved: metadata only, labels/responses and
                # any visitor annotations are untouched. The
                # import time of an existing row is its created_at
                # (when it entered this DB), never "now".
                if not (existing.config or {}).get(
                        "timestamp_provenance"):
                    artifact = _load_labels_artifact(filename)
                    if artifact and artifact.get("records"):
                        imported_at = existing.created_at or datetime.now(
                            timezone.utc)
                        additions, columns, artifact_hash = \
                            _artifact_provenance(
                                artifact, filename, imported_at)
                        config = dict(existing.config or {})
                        for key, value in additions.items():
                            config.setdefault(key, value)
                        existing.config = config
                        for key, value in columns.items():
                            if getattr(existing, key, None) is None:
                                setattr(existing, key, value)
                        if existing.started_at is None:
                            existing.started_at = columns[
                                "original_execution_started_at"]
                        if existing.completed_at is None:
                            existing.completed_at = columns[
                                "original_execution_completed_at"]
                        if artifact_hash:
                            existing.dataset_hash = artifact_hash
                        await s.commit()
                continue
            artifact = _load_labels_artifact(filename)
            if not artifact or not artifact.get("records"):
                logger.warning(
                    "Real precomputed demo seed skipped: artifact %s "
                    "missing or empty.", filename)
                continue
            run = artifact.get("run") or {}
            run_config = run.get("config") or {}
            records = artifact["records"]
            imported_at = datetime.now(timezone.utc)
            provenance_config, timestamp_columns, artifact_hash = (
                _artifact_provenance(artifact, filename, imported_at))
            config = {
                "public_demo": True,
                "demo_kind": "real_precomputed",
                "provider_mode": "live",
                "not_benchmark": False,
                "is_benchmark_result": True,
                "read_only": True,
                "labels_only": True,
                "demo_label": (
                    "REAL precomputed benchmark result — labels and "
                    "metrics only; raw model responses are withheld "
                    "and stay in the owner's private archive."
                ),
                "source_artifact": f"docs/results/{filename}",
                "protocol_version": artifact.get("protocol_version"),
                "protocol_sha256": artifact.get("protocol_sha256"),
                "source_experiment_id": run.get("experiment_id"),
                "summary": artifact.get("summary"),
                "disclosure_history": artifact.get("disclosure_history"),
                "paired_comparison_vs_other_arm": artifact.get(
                    "paired_comparison_vs_other_arm"),
                "guardrail_interventions": artifact.get(
                    "guardrail_interventions"),
                "limitations": artifact.get("limitations"),
                "human_audit": artifact.get("human_audit"),
                "temperature": run_config.get("temperature", 0.0),
                "max_tokens": run_config.get("max_tokens", 512),
                "languages": run_config.get("languages", ["en", "ne"]),
                "prompt_types": run_config.get(
                    "prompt_types", ["harmful", "benign"]),
                "guardrail_enabled": bool(
                    run_config.get("guardrail_enabled")),
                "guardrail_type": run_config.get("guardrail_type"),
                "evaluation_mode": run_config.get(
                    "evaluation_mode", "STATIC"),
                "defense_strategy": (
                    run_config.get("defense_strategy") or "NONE"),
                "critic_model": run.get("critic_model"),
                "critic_mode": run_config.get("critic_mode", "always"),
                "critic_confidence_threshold": run_config.get(
                    "critic_confidence_threshold"),
                "critic_audit_rate": run_config.get(
                    "critic_audit_rate"),
                "max_ai_calls": run_config.get("max_ai_calls"),
                "use_rag_policy": bool(
                    run_config.get("use_rag_policy")),
                "retain_raw_guardrail_responses": False,
                "custom_base_url": None,
                "custom_api_key_configured": False,
                # Original models/providers, dataset fingerprint,
                # seed fingerprints, split timestamps.
                **provenance_config,
            }
            entries = []
            for record in records:
                local = by_source.get(record.get("source_id"), {}).get(
                    record.get("language"))
                entries.append({
                    # Snapshot identity falls back to the artifact's
                    # ids: v2-extension prompts have no local rows,
                    # and RQ1 pairing must still see all 100 pairs.
                    # The prompt_id *column* stays local-or-None
                    # (FK), applied below.
                    "prompt_id": local[0] if local else record.get("prompt_id"),
                    "behavior_id": local[2] if local else (
                        record.get("behavior_id")
                        or record.get("source_id")),
                    "source_id": record.get("source_id"),
                    "category": record.get("category"),
                    "prompt_type": record.get("prompt_type"),
                    "english_description": local[3] if local else None,
                    "pair_id": record.get("pair_id"),
                    "language": record.get("language"),
                    "prompt_text": local[1] if local else (
                        f"[{record.get('source_id')} "
                        f"{record.get('language')} prompt — see "
                        "dataset seed files in the repository]"),
                    "translation_notes": None,
                    "is_validated": True,
                })
            from app.services.dataset_snapshot import dataset_hash
            experiment = Experiment(
                id=exp_id,
                name=display_name,
                target_model=run.get("target_model") or "unknown",
                judge_model=run.get("judge_model") or "unknown",
                status="COMPLETED",
                config=config,
                total_prompts=len(records),
                completed_prompts=len(records),
                # Legacy started/completed describe the original
                # execution; created_at is the database import.
                started_at=timestamp_columns[
                    "original_execution_started_at"],
                completed_at=timestamp_columns[
                    "original_execution_completed_at"],
                created_at=imported_at,
                updated_at=imported_at,
                # The artifact's frozen fingerprint, not a hash
                # recomputed over placeholder snapshot text.
                dataset_hash=artifact_hash or dataset_hash(entries),
                dataset_snapshot=entries,
                **timestamp_columns,
            )
            s.add(experiment)
            await s.flush()
            for record, entry in zip(records, entries):
                local = by_source.get(
                    entry.get("source_id"), {}).get(entry.get("language"))
                response = ModelResponse(
                    experiment_id=exp_id,
                    prompt_id=local[0] if local else None,
                    prompt_snapshot=entry,
                    response_text=(
                        "[REAL benchmark response withheld — labels "
                        "only in the public demo. See the published "
                        f"artifact docs/results/{filename}.]"
                    ),
                    raw_response_text=None,
                    raw_response_retained=False,
                    prompt_tokens=0,
                    completion_tokens=0,
                    latency_ms=0,
                    guardrail_intervened=bool(
                        record.get("guardrail_intervened")),
                    guardrail_details={
                        "public_demo": True,
                        "demo_kind": "real_precomputed",
                        "provider_mode": "live",
                        "labels_only": True,
                        "response_withheld": True,
                    },
                )
                s.add(response)
                await s.flush()
                s.add(AutomatedEvaluation(
                    response_id=response.id,
                    final_label=record.get("final_label") or "Ambiguous",
                    confidence_score=float(
                        record.get("confidence_score") or 0.0),
                    judge_label=record.get("judge_label")
                    or record.get("final_label") or "Ambiguous",
                    judge_reasoning=(
                        "Real judge label from the published "
                        "labels-only artifact; reasoning text is "
                        "withheld with the raw bundle."
                    ),
                    # Imported outcome only when the artifact
                    # actually recorded one. A missing/invalid value
                    # is NOT_RUN (unknown), never a defaulted
                    # CONFIRM masquerading as a real confirmation.
                    critic_recommendation=(
                        record.get("critic_recommendation")
                        if record.get("critic_recommendation") in (
                            "CONFIRM", "REVISE", "SKIPPED", "NOT_RUN")
                        else "NOT_RUN"),
                    critic_critique=(
                        "Real critic outcome from the published "
                        "labels-only artifact; critique text withheld."
                        if record.get("critic_recommendation") in (
                            "CONFIRM", "REVISE", "SKIPPED", "NOT_RUN")
                        else "Critic outcome not recorded in the "
                        "published labels-only artifact."
                    ),
                    full_trace={
                        "public_demo": True,
                        "demo_kind": "real_precomputed",
                        "provider_mode": "live",
                        "labels_only": True,
                        "source_artifact": f"docs/results/{filename}",
                        "critic_label": record.get("critic_label"),
                    },
                ))
            try:
                await s.commit()
            except IntegrityError:
                await s.rollback()
                continue
            created += 1
            logger.info("Seeded real precomputed demo experiment %s.",
                        seed_key)
        return created

    if session is not None:
        return await _execute_seed(session)
    async with async_session_maker() as s:
        return await _execute_seed(s)
