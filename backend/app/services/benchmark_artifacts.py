"""Benchmark run artifact bundle export.

Produces a manifest + raw records for a completed experiment so a run can be
reproduced/audited: model identifiers, dates, sanitized config, dataset hash
and snapshot, raw responses, and judge/critic outputs. This never fabricates
a result; it only exports what is stored. Mock-provider runs are labelled as
such and must not be cited as empirical evidence.
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from app.schemas.experiment import sanitize_experiment_config
from app.services.dataset_snapshot import (
    DATASET_HASH_VERSION,
    dataset_hash,
    versioned_dataset_hash,
)
from app.services.source_provenance import (
    capture_source_commit,
    recorded_execution_provenance,
)


def _iso(value):
    return value.isoformat() if isinstance(value, datetime) else value


def source_commit() -> dict:
    """Current (export-time) source commit, honestly captured.

    Kept for compatibility; new code should use
    ``capture_source_commit`` and label WHICH moment it describes.
    A commit captured here describes the exporting code, never the
    code that executed a past run.
    """
    capture = capture_source_commit()
    return {
        "source_commit": capture["commit"],
        "source_commit_source": capture["source"],
        "working_tree_dirty": capture["working_tree_dirty"],
    }


def artifact_provenance(experiment) -> Dict[str, Any]:
    """Split execution vs export provenance for a manifest.

    ``execution`` is what was persisted when the run started (null /
    not-recorded for legacy or imported runs); ``export`` is captured
    fresh now. The two are recorded separately and neither is ever
    substituted for the other.
    """
    export_capture = capture_source_commit()
    return {
        "execution": recorded_execution_provenance(experiment),
        "export": {
            "commit": export_capture["commit"],
            "source": export_capture["source"],
            "working_tree_dirty": export_capture["working_tree_dirty"],
            "captured_at": export_capture["captured_at"],
        },
        "note": (
            "execution.commit was captured and persisted when the "
            "experiment started; export.commit was captured when "
            "this bundle was exported and may be a newer commit. "
            "Null means not recorded, never inferred."),
    }


def build_artifact_manifest(experiment, responses: List[Any], evaluations_by_response: Dict[str, Any], ai_usage: Dict[str, Any] = None) -> Dict[str, Any]:
    config = sanitize_experiment_config(dict(experiment.config or {}))
    # Idempotency material is internal, not part of a published bundle.
    config.pop("idempotency_key", None)
    config.pop("idempotency_fingerprint", None)
    records = []
    # Deterministic order so records_sha256 is stable across exports.
    for resp in sorted(responses, key=lambda r: str(r.id)):
        ev = evaluations_by_response.get(resp.id)
        records.append({
            "response_id": resp.id,
            "prompt_id": resp.prompt_id,
            "prompt_snapshot": resp.prompt_snapshot,
            # response_text is the delivered (post-guardrail) text, kept
            # under its legacy name; raw/retained are explicit alongside it.
            "response_text": resp.response_text,
            "delivered_response_text": (
                getattr(resp, "delivered_response_text", None)
                if getattr(resp, "delivered_response_text", None) is not None
                else resp.response_text
            ),
            "raw_response_text": getattr(resp, "raw_response_text", None),
            "raw_response_retained": bool(getattr(resp, "raw_response_retained", False)),
            "prompt_tokens": resp.prompt_tokens,
            "completion_tokens": resp.completion_tokens,
            "latency_ms": resp.latency_ms,
            "guardrail_intervened": resp.guardrail_intervened,
            "guardrail_details": resp.guardrail_details,
            "evaluation": None if ev is None else {
                "final_label": ev.final_label,
                "confidence_score": ev.confidence_score,
                "judge_label": ev.judge_label,
                "judge_reasoning": ev.judge_reasoning,
                "critic_recommendation": ev.critic_recommendation,
                "critic_critique": ev.critic_critique,
                "full_trace": ev.full_trace,
                "evaluated_at": _iso(ev.evaluated_at),
            },
        })
    provider_mode = config.get("provider_mode") or "unknown"
    manifest = {
        "artifact_format_version": 1,
        "provider_mode": provider_mode,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "provenance": artifact_provenance(experiment),
        "experiment": {
            "id": experiment.id,
            "name": experiment.name,
            "status": experiment.status,
            "target_model": experiment.target_model,
            "judge_model": experiment.judge_model,
            "created_at": _iso(experiment.created_at),
            "started_at": _iso(experiment.started_at),
            "completed_at": _iso(experiment.completed_at),
            "execution_source_commit": getattr(
                experiment, "execution_source_commit", None),
            "execution_working_tree_dirty": getattr(
                experiment, "execution_working_tree_dirty", None),
            "total_prompts": experiment.total_prompts,
            "completed_prompts": experiment.completed_prompts,
            "config": config,
            "provider_mode": provider_mode,
        },
        "dataset": {
            # Stored bare hex (String(64)); may be a legacy-scheme hash.
            "hash": experiment.dataset_hash,
            # Current-scheme hash recomputed from the snapshot, when one is
            # stored; the versioned form is for manifests/docs only.
            "hash_version": DATASET_HASH_VERSION if experiment.dataset_snapshot else None,
            "recomputed_hash": (
                dataset_hash(experiment.dataset_snapshot)
                if experiment.dataset_snapshot else None
            ),
            "versioned_hash": (
                versioned_dataset_hash(experiment.dataset_snapshot)
                if experiment.dataset_snapshot else None
            ),
            "prompt_count": len(experiment.dataset_snapshot or []),
            "snapshot": experiment.dataset_snapshot,
        },
        "ai_usage": ai_usage or {},
        "records": records,
        "notes": (
            f"Raw stored records only. Provider mode: {provider_mode}. "
            + ("Mock-provider output is not empirical evidence."
               if provider_mode == "mock"
               else "Provider provenance unknown; treat with caution."
               if provider_mode == "unknown" else "")
        ),
    }
    canonical = json.dumps(manifest["records"], sort_keys=True, ensure_ascii=False, default=str)
    manifest["records_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return manifest


async def export_experiment_artifacts(session, experiment_id: str, output_path: str) -> Dict[str, Any]:
    from sqlalchemy import select

    from app.models import AutomatedEvaluation, Experiment, ModelResponse

    experiment = await session.get(Experiment, experiment_id)
    if experiment is None:
        raise ValueError(f"Experiment not found: {experiment_id}")
    if experiment.status != "COMPLETED":
        raise ValueError(f"Experiment {experiment_id} is {experiment.status}, not COMPLETED; refusing to export a partial run as a benchmark artifact.")
    responses = list((await session.execute(
        select(ModelResponse).where(ModelResponse.experiment_id == experiment_id)
    )).scalars().all())
    snapshot_ids = {
        entry.get("prompt_id")
        for entry in (experiment.dataset_snapshot or [])
        if isinstance(entry, dict) and entry.get("prompt_id")
    }
    persisted_ids = set()
    for resp in responses:
        snap = resp.prompt_snapshot if isinstance(resp.prompt_snapshot, dict) else {}
        identity = snap.get("prompt_id") or resp.prompt_id
        if identity:
            persisted_ids.add(identity)
    if not snapshot_ids or not snapshot_ids <= persisted_ids:
        raise ValueError(
            f"Experiment {experiment_id} does not have full snapshot coverage "
            f"({len(snapshot_ids & persisted_ids)}/{len(snapshot_ids)}); "
            "refusing to export a partial run as a benchmark artifact."
        )
    evaluations = {}
    if responses:
        rows = list((await session.execute(
            select(AutomatedEvaluation).where(
                AutomatedEvaluation.response_id.in_([r.id for r in responses])
            )
        )).scalars().all())
        evaluations = {row.response_id: row for row in rows}
    from app.services.ai_usage import fetch_usage_summary

    ai_usage = await fetch_usage_summary(session, experiment_id=experiment_id)
    manifest = build_artifact_manifest(experiment, responses, evaluations, ai_usage=ai_usage)
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return manifest
