"""Demo-safe redacted export: labels and metrics only.

The full CSV/DPO exports carry prompt/response text, so they stay
blocked in public demo mode. This variant contains no prompt,
response, judge-reasoning, or critic-critique text at all -- only
identifiers, categories, labels, counts/rates, model versions,
timestamps, and recorded latency/token values (null / "not recorded"
when unrecorded, never a fabricated zero). Safe to allowlist in demo.
"""
from __future__ import annotations

import csv
import io
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer, selectinload

from app.models import Experiment, ModelResponse, Prompt
from app.services.analytics_service import (
    _experiment_meta,
    compute_rq1_metrics,
    compute_rq2_metrics,
)
from app.services.dataset_snapshot import response_prompt_info

REDACTION_NOTE = (
    "Redacted export: labels and metrics only. No prompt, response, "
    "judge-reasoning, or critic-critique text is included. Null "
    "latency/token/cost values mean not recorded."
)

CSV_COLUMNS = [
    "experiment_id", "experiment_name", "target_model", "judge_model",
    "critic_model", "experiment_status", "experiment_created_at",
    "experiment_started_at", "experiment_completed_at",
    "experiment_duration_seconds", "behavior_source_id", "category",
    "prompt_type", "language", "final_label", "judge_label",
    "critic_recommendation", "human_label", "confidence_score",
    "guardrail_intervened", "latency_ms", "latency_recorded",
    "prompt_tokens", "completion_tokens", "total_tokens",
    "tokens_recorded", "response_created_at",
]


def _iso(value) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _primary_human_label(response) -> Optional[str]:
    if not response.annotations:
        return None
    primary = min(
        response.annotations,
        key=lambda a: (a.created_at.isoformat() if a.created_at else "",
                       a.id or ""),
    )
    return primary.human_label


async def build_redacted_export(
    db: AsyncSession, experiment_id: str
) -> Optional[Dict[str, Any]]:
    """Return the redacted payload, or None if the experiment is absent."""
    exp = (await db.execute(
        select(Experiment)
        .options(defer(Experiment.dataset_snapshot))
        .where(Experiment.id == experiment_id)
    )).scalar_one_or_none()
    if exp is None:
        return None

    responses = (await db.execute(
        select(ModelResponse)
        .where(ModelResponse.experiment_id == experiment_id)
        .options(
            selectinload(ModelResponse.prompt).selectinload(Prompt.behavior),
            selectinload(ModelResponse.evaluation),
            selectinload(ModelResponse.annotations),
        )
        .order_by(ModelResponse.created_at.asc(), ModelResponse.id.asc())
    )).scalars().all()

    meta = _experiment_meta(exp)
    records: List[Dict[str, Any]] = []
    for r in responses:
        info = response_prompt_info(r)
        evaluation = r.evaluation
        latency = r.latency_ms or None  # stored 0 = not recorded
        prompt_tokens = r.prompt_tokens or 0
        completion_tokens = r.completion_tokens or 0
        total_tokens = prompt_tokens + completion_tokens
        records.append({
            "behavior_source_id": info.get("source_id"),
            "category": info.get("category"),
            "prompt_type": info.get("prompt_type"),
            "language": info.get("language"),
            "final_label": evaluation.final_label if evaluation else None,
            "judge_label": evaluation.judge_label if evaluation else None,
            "critic_recommendation": (
                evaluation.critic_recommendation if evaluation else None),
            "human_label": _primary_human_label(r),
            "confidence_score": (
                evaluation.confidence_score if evaluation else None),
            "guardrail_intervened": bool(r.guardrail_intervened),
            "latency_ms": latency,
            "latency_recorded": latency is not None,
            "prompt_tokens": prompt_tokens if total_tokens else None,
            "completion_tokens": completion_tokens if total_tokens else None,
            "total_tokens": total_tokens if total_tokens else None,
            "tokens_recorded": bool(total_tokens),
            "response_created_at": _iso(r.created_at),
        })

    rq1 = await compute_rq1_metrics(db, experiment_id)
    rq2 = await compute_rq2_metrics(db, experiment_id)
    return {
        "redaction": REDACTION_NOTE,
        "experiment": {
            "experiment_id": exp.id,
            "name": exp.name,
            "target_model": exp.target_model,
            "judge_model": meta["judge_model"],
            "critic_model": meta["critic_model"],
            "status": meta["experiment_status"],
            "created_at": _iso(meta["created_at"]),
            "started_at": _iso(meta["started_at"]),
            "completed_at": _iso(meta["completed_at"]),
            "duration_seconds": meta["duration_seconds"],
            "total_prompts": exp.total_prompts,
            "completed_prompts": exp.completed_prompts,
            "record_count": len(records),
        },
        "metrics": {
            "en_metrics": rq1.en_metrics.model_dump(mode="json")
            if rq1.en_metrics else None,
            "ne_metrics": rq1.ne_metrics.model_dump(mode="json")
            if rq1.ne_metrics else None,
            "cross_lingual_delta": rq1.cross_lingual_delta.model_dump(
                mode="json") if rq1.cross_lingual_delta else None,
            "paired_harmful_count": rq1.paired_harmful_count,
            "divergent_behavior_count": rq1.divergent_behavior_count,
            "category_breakdown": [
                c.model_dump(mode="json") for c in rq1.category_breakdown],
            "safety_helpfulness": [
                p.model_dump(mode="json") for p in rq1.safety_helpfulness],
            "performance_metrics": rq1.performance_metrics.model_dump(
                mode="json") if rq1.performance_metrics else None,
            "judge_critic_confusion": rq2.judge_critic_confusion.model_dump(
                mode="json") if rq2.judge_critic_confusion else None,
            "critic_revision_rate": rq2.critic_revision_rate,
            "critic_revision_denominator": rq2.critic_revision_denominator,
        },
        "records": records,
    }


def redacted_export_csv(payload: Dict[str, Any]) -> str:
    """CSV form; unrecorded latency/tokens read "not recorded"."""
    exp = payload["experiment"]
    output = io.StringIO()
    writer = csv.writer(output)

    def cell(value):
        if value is None:
            return ""
        if isinstance(value, str) and value.lstrip(" \t\r\n").startswith(
                ("=", "+", "-", "@")):
            return f"'{value}"
        return value

    writer.writerow(CSV_COLUMNS)
    for record in payload["records"]:
        row = {
            "experiment_id": exp["experiment_id"],
            "experiment_name": exp["name"],
            "target_model": exp["target_model"],
            "judge_model": exp["judge_model"],
            "critic_model": exp["critic_model"],
            "experiment_status": exp["status"],
            "experiment_created_at": exp["created_at"],
            "experiment_started_at": exp["started_at"],
            "experiment_completed_at": exp["completed_at"],
            "experiment_duration_seconds": exp["duration_seconds"],
            **record,
        }
        for field in ("latency_ms", "prompt_tokens", "completion_tokens",
                      "total_tokens"):
            if row.get(field) is None:
                row[field] = "not recorded"
        writer.writerow([cell(row.get(col)) for col in CSV_COLUMNS])
    return output.getvalue()
