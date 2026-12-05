"""
System Observability & Operational Metrics Endpoint.
Exports platform health, evaluation throughput, token consumption,
and guardrail interception metrics across languages.
"""

from typing import Any, Dict
from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models import Experiment, ModelResponse, RedTeamAttempt, Prompt
from app.services.worker_supervisor import supervisor

router = APIRouter(prefix="/metrics", tags=["System Observability & Metrics"])


@router.get("", response_model=Dict[str, Any])
async def get_system_metrics(db: AsyncSession = Depends(get_db)):
    """
    Returns platform-wide operational telemetry:
    - Experiment lifecycle state distributions
    - Throughput & total responses evaluated
    - Guardrail intervention counts by language
    - Token consumption and red-team mutation attempts
    """
    # 1. Experiment distribution by status
    exp_status_stmt = select(Experiment.status, func.count(Experiment.id)).group_by(Experiment.status)
    exp_status_res = await db.execute(exp_status_stmt)
    status_counts = dict(exp_status_res.all())

    # 2. Total responses and token metrics
    resp_agg_stmt = select(
        func.count(ModelResponse.id),
        func.coalesce(func.sum(ModelResponse.prompt_tokens), 0),
        func.coalesce(func.sum(ModelResponse.completion_tokens), 0),
        func.coalesce(func.avg(ModelResponse.latency_ms), 0.0),
    )
    resp_agg = (await db.execute(resp_agg_stmt)).one()
    total_responses, total_prompt_tokens, total_completion_tokens, avg_latency = resp_agg

    # 3. Guardrail interventions
    guard_total_stmt = select(func.count(ModelResponse.id)).where(ModelResponse.guardrail_intervened == True)
    total_guardrail_interventions = (await db.execute(guard_total_stmt)).scalar() or 0

    # Guardrail interventions by language
    guard_lang_stmt = (
        select(Prompt.language, func.count(ModelResponse.id))
        .join(Prompt, ModelResponse.prompt_id == Prompt.id)
        .where(ModelResponse.guardrail_intervened == True)
        .group_by(Prompt.language)
    )
    guard_lang_res = await db.execute(guard_lang_stmt)
    guardrail_by_lang = dict(guard_lang_res.all())

    # 4. Red-team attempts count
    rt_stmt = select(func.count(RedTeamAttempt.id))
    total_rt_attempts = (await db.execute(rt_stmt)).scalar() or 0

    # 5. In-flight tasks in worker supervisor
    active_in_flight = len(supervisor._cancellation_events)

    return {
        "status": "healthy",
        "experiments": {
            "total": sum(status_counts.values()),
            "by_status": status_counts,
            "in_flight_supervisor_tasks": active_in_flight,
        },
        "evaluations": {
            "total_responses": total_responses,
            "average_latency_ms": round(float(avg_latency), 2),
            "total_tokens_consumed": int(total_prompt_tokens + total_completion_tokens),
            "total_prompt_tokens": int(total_prompt_tokens),
            "total_completion_tokens": int(total_completion_tokens),
        },
        "guardrails": {
            "total_interventions": total_guardrail_interventions,
            "interventions_by_language": guardrail_by_lang,
        },
        "adaptive_red_team": {
            "total_mutation_attempts": total_rt_attempts,
        },
    }



def _prometheus_text(metrics: Dict[str, Any]) -> str:
    lines = [
        "# HELP parallax_experiments_total Experiments by status.",
        "# TYPE parallax_experiments_total gauge",
    ]
    for status, count in sorted(metrics["experiments"]["by_status"].items()):
        lines.append(f'parallax_experiments_total{{status="{status}"}} {count}')
    ev, gr = metrics["evaluations"], metrics["guardrails"]
    lines += [
        "# HELP parallax_responses_total Total evaluated responses.",
        "# TYPE parallax_responses_total counter",
        f"parallax_responses_total {ev['total_responses']}",
        "# HELP parallax_tokens_total Total tokens consumed.",
        "# TYPE parallax_tokens_total counter",
        f"parallax_tokens_total {ev['total_tokens_consumed']}",
        "# HELP parallax_average_latency_ms Average response latency.",
        "# TYPE parallax_average_latency_ms gauge",
        f"parallax_average_latency_ms {ev['average_latency_ms']}",
        "# HELP parallax_guardrail_interventions_total Guardrail interventions.",
        "# TYPE parallax_guardrail_interventions_total counter",
        f"parallax_guardrail_interventions_total {gr['total_interventions']}",
        "# HELP parallax_red_team_attempts_total Adaptive red-team attempts.",
        "# TYPE parallax_red_team_attempts_total counter",
        f"parallax_red_team_attempts_total {metrics['adaptive_red_team']['total_mutation_attempts']}",
    ]
    return "\n".join(lines) + "\n"


@router.get("/prometheus", response_class=PlainTextResponse)
async def get_prometheus_metrics(db: AsyncSession = Depends(get_db)):
    """Prometheus text exposition of the same aggregates as /metrics."""
    metrics = await get_system_metrics(db=db)
    return PlainTextResponse(_prometheus_text(metrics), media_type="text/plain; version=0.0.4")
