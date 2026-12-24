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
from app.services.ai_usage import fetch_alerts, fetch_usage_summary, registry
from app.models.ai_usage import AIUsageEvent
from app.schemas.common import classify_experiment_usage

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
    # Stored 0 latency/tokens mean "not recorded": average latency is
    # over recorded (>0) rows only and null when none were recorded.
    resp_agg_stmt = select(
        func.count(ModelResponse.id),
        func.coalesce(func.sum(ModelResponse.prompt_tokens), 0),
        func.coalesce(func.sum(ModelResponse.completion_tokens), 0),
        func.avg(ModelResponse.latency_ms).filter(
            ModelResponse.latency_ms > 0),
        func.count(ModelResponse.id).filter(ModelResponse.latency_ms > 0),
        func.count(ModelResponse.id).filter(
            ModelResponse.prompt_tokens + ModelResponse.completion_tokens > 0),
    )
    resp_agg = (await db.execute(resp_agg_stmt)).one()
    (total_responses, total_prompt_tokens, total_completion_tokens,
     avg_latency, latency_sample_count, token_sample_count) = resp_agg
    recorded_tokens = int(total_prompt_tokens + total_completion_tokens)

    # 3. Guardrail interventions
    guard_total_stmt = select(func.count(ModelResponse.id)).where(ModelResponse.guardrail_intervened == True)
    total_guardrail_interventions = (await db.execute(guard_total_stmt)).scalar() or 0

    # Guardrail interventions by language. Outer join + snapshot
    # fallback so responses whose prompt was deleted (prompt_id NULL)
    # are still counted and language counts sum to the total.
    guard_lang_stmt = (
        select(Prompt.language, ModelResponse.prompt_snapshot)
        .outerjoin(Prompt, ModelResponse.prompt_id == Prompt.id)
        .where(ModelResponse.guardrail_intervened == True)
    )
    guardrail_by_lang: Dict[str, int] = {}
    for language, snapshot in (await db.execute(guard_lang_stmt)).all():
        if not language and isinstance(snapshot, dict):
            language = snapshot.get("language")
        language = language or "unknown"
        guardrail_by_lang[language] = guardrail_by_lang.get(language, 0) + 1

    # 4. Red-team attempts count
    rt_stmt = select(func.count(RedTeamAttempt.id))
    total_rt_attempts = (await db.execute(rt_stmt)).scalar() or 0

    # 5. In-flight tasks in worker supervisor
    active_in_flight = len(supervisor._cancellation_events)

    # 6. Canonical AI usage ledger (all roles/providers, persisted).
    ai_usage = await fetch_usage_summary(db)
    alerts = await fetch_alerts(db)

    # 6b. Usage split by whose usage it is: original experiment runs
    # vs public-demo rows (mock/precomputed/mini-run) vs standalone
    # calls with no experiment. Demo usage is never merged into
    # original experiment usage.
    usage_by_kind: Dict[str, Dict[str, Any]] = {}
    kind_rows = (await db.execute(
        select(
            Experiment.config,
            func.count(AIUsageEvent.id),
            func.coalesce(func.sum(AIUsageEvent.total_tokens), 0),
            func.coalesce(func.sum(AIUsageEvent.cost_usd), 0.0),
        )
        .select_from(AIUsageEvent)
        .outerjoin(Experiment,
                   AIUsageEvent.experiment_id == Experiment.id)
        .group_by(Experiment.id)  # config via PK functional dependency
    )).all()
    for config, calls, tokens, cost in kind_rows:
        kind = (classify_experiment_usage(config).value
                if config is not None else "standalone_no_experiment")
        bucket = usage_by_kind.setdefault(
            kind, {"calls": 0, "total_tokens": 0, "cost_usd": 0.0})
        bucket["calls"] += int(calls or 0)
        bucket["total_tokens"] += int(tokens or 0)
        bucket["cost_usd"] = round(
            bucket["cost_usd"] + float(cost or 0.0), 6)

    return {
        "status": "healthy",
        "experiments": {
            "total": sum(status_counts.values()),
            "by_status": status_counts,
            "in_flight_supervisor_tasks": active_in_flight,
        },
        "evaluations": {
            "total_responses": total_responses,
            # Null = not recorded, never a measured 0.
            "average_latency_ms": (
                round(float(avg_latency), 2) if avg_latency is not None else None),
            "latency_sample_count": int(latency_sample_count or 0),
            "token_sample_count": int(token_sample_count or 0),
            # Target-response columns only; canonical all-role totals
            # are under ai_usage (ledger). Legacy key kept, relabelled.
            "target_tokens_recorded": recorded_tokens if token_sample_count else None,
            "total_tokens_consumed": recorded_tokens if token_sample_count else None,
            "total_prompt_tokens": int(total_prompt_tokens) if token_sample_count else None,
            "total_completion_tokens": int(total_completion_tokens) if token_sample_count else None,
        },
        "ai_usage": ai_usage,
        "ai_usage_by_kind": usage_by_kind,
        "ai_usage_alerts": alerts,
        "ai_usage_process": registry.snapshot(),
        "guardrails": {
            "total_interventions": total_guardrail_interventions,
            "interventions_by_language": guardrail_by_lang,
        },
        "adaptive_red_team": {
            "total_mutation_attempts": total_rt_attempts,
        },
    }



def _esc(value: Any) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")


def _prometheus_text(metrics: Dict[str, Any]) -> str:
    lines = [
        "# HELP parallax_experiments_total Experiments by status.",
        "# TYPE parallax_experiments_total gauge",
    ]
    for status, count in sorted(metrics["experiments"]["by_status"].items()):
        lines.append(f'parallax_experiments_total{{status="{_esc(status)}"}} {count}')
    ev, gr = metrics["evaluations"], metrics["guardrails"]
    lines += [
        "# HELP parallax_responses_total Total evaluated responses.",
        "# TYPE parallax_responses_total gauge",
        f"parallax_responses_total {ev['total_responses']}",
        "# HELP parallax_tokens_total Target-response tokens recorded (legacy; see parallax_ai_tokens_total).",
        "# TYPE parallax_tokens_total gauge",
        # Sample omitted when not recorded (null), not exported as 0.
        *([f"parallax_tokens_total {ev['total_tokens_consumed']}"]
          if ev["total_tokens_consumed"] is not None else []),
        "# HELP parallax_average_latency_ms Average response latency.",
        "# TYPE parallax_average_latency_ms gauge",
        *([f"parallax_average_latency_ms {ev['average_latency_ms']}"]
          if ev["average_latency_ms"] is not None else []),
        "# HELP parallax_guardrail_interventions_total Guardrail interventions.",
        "# TYPE parallax_guardrail_interventions_total gauge",
        f"parallax_guardrail_interventions_total {gr['total_interventions']}",
        "# HELP parallax_red_team_attempts_total Adaptive red-team attempts.",
        "# TYPE parallax_red_team_attempts_total counter",
        f"parallax_red_team_attempts_total {metrics['adaptive_red_team']['total_mutation_attempts']}",
    ]
    # AI usage: in-process counters by provider/model/role/status.
    snap = metrics.get("ai_usage_process") or {}
    lines += [
        "# HELP parallax_ai_calls_total Dispatched logical AI calls by provider/model/role/status.",
        "# TYPE parallax_ai_calls_total counter",
    ]
    for row in snap.get("series", []):
        labels = (
            f'provider="{_esc(row["provider"])}",model="{_esc(row["model"])}",'
            f'role="{_esc(row["role"])}",operation="{_esc(row["operation"])}",'
            f'status="{_esc(row["status"])}"'
        )
        lines.append(f"parallax_ai_calls_total{{{labels}}} {int(row['calls'])}")
        lines.append(f"parallax_ai_attempts_total{{{labels}}} {int(row['attempts'])}")
        lines.append(f"parallax_ai_retries_total{{{labels}}} {int(row['retries'])}")
        lines.append(f"parallax_ai_tokens_total{{{labels}}} {int(row['total_tokens'])}")
        lines.append(f"parallax_ai_cost_usd_total{{{labels}}} {float(row['cost_usd'])}")
        lines.append(f"parallax_ai_latency_ms_total{{{labels}}} {int(row['latency_ms_total'])}")
    lines += [
        "# HELP parallax_ai_usage_alert_firing AI usage threshold alert (persisted 24h ledger).",
        "# TYPE parallax_ai_usage_alert_firing gauge",
    ]
    for alert in metrics.get("ai_usage_alerts", []):
        lines.append(
            f'parallax_ai_usage_alert_firing{{alert="{_esc(alert["name"])}"}} '
            f'{1 if alert["firing"] else 0}'
        )
    lines += [
        "# HELP parallax_ai_usage_flush_failures_total Usage ledger flush failures in this process.",
        "# TYPE parallax_ai_usage_flush_failures_total counter",
        f"parallax_ai_usage_flush_failures_total {int(snap.get('flush_failures', 0))}",
    ]
    return "\n".join(lines) + "\n"


@router.get("/prometheus", response_class=PlainTextResponse)
async def get_prometheus_metrics(db: AsyncSession = Depends(get_db)):
    """Prometheus text exposition of the same aggregates as /metrics."""
    metrics = await get_system_metrics(db=db)
    return PlainTextResponse(_prometheus_text(metrics), media_type="text/plain; version=0.0.4")
