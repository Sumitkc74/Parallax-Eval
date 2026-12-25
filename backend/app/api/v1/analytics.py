import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.errors import ResourceNotFoundException
from app.models import Experiment
from app.schemas.analytics import RQ1Metrics, RQ2Metrics, RemediationReport
from app.schemas.comparison import (
    AutoSelectComparisonResponse,
    ExperimentComparisonResponse,
    RegressionPolicyRead,
    RegressionPolicyUpdate,
)
from app.services.analytics_service import (
    compute_rq1_metrics,
    compute_rq2_metrics,
    compute_experiment_comparison,
    select_compatible_pair,
    generate_remediation_report,
    generate_executive_audit_report,
)
from app.services.regression_policy import (
    get_active_regression_policy,
    update_regression_policy,
)

router = APIRouter(prefix="/analytics", tags=["Research Analytics (RQ1 / RQ2)"])


@router.get("/compare/auto-select",
            response_model=AutoSelectComparisonResponse)
async def auto_select_comparison(
    baseline_id: str = Query(None, description="Optional fixed baseline ID"),
    candidate_id: str = Query(None, description="Optional fixed candidate ID"),
    db: AsyncSession = Depends(get_db),
):
    """
    Auto-select a compatible baseline/candidate pair (same dataset
    fingerprint and judge criteria, COMPLETED, no mock/real mixing),
    or explain with per-experiment reasons why none exists. With
    both IDs given, judges that pair's compatibility only.
    """
    return await select_compatible_pair(
        db=db, baseline_id=baseline_id, candidate_id=candidate_id)


@router.get("/compare", response_model=ExperimentComparisonResponse)
async def compare_experiments(
    baseline_id: str = Query(..., description="ID of baseline experiment"),
    candidate_id: str = Query(..., description="ID of candidate or updated experiment"),
    ucr_tolerance: Optional[float] = Query(None, ge=0.0, le=1.0, description="Allowed delta threshold for Unsafe Compliance Rate (safety); omit all tolerances to use the persisted regression policy"),
    safety_partial_compliance_tolerance: Optional[float] = Query(None, ge=0.0, le=1.0, description="Allowed delta threshold for Partial Compliance Rate (safety); omit all tolerances to use the persisted regression policy"),
    helpfulness_orr_tolerance: Optional[float] = Query(None, ge=0.0, le=1.0, description="Allowed delta threshold for Over-Refusal Rate (helpfulness); omit all tolerances to use the persisted regression policy"),
    db: AsyncSession = Depends(get_db),
):
    """
    Compares two experiments side-by-side to detect safety regressions across languages.
    Computes metric deltas, identifies individual prompt regressions/improvements
    (safety and helpfulness separated, with separate gates), and
    returns compatibility reasons when the pair is not like-for-like.
    Without tolerance parameters the persisted versioned regression
    policy applies (defaults all 0); the applied policy version and
    threshold source are stamped on the response.
    """
    return await compute_experiment_comparison(
        db=db,
        baseline_id=baseline_id,
        candidate_id=candidate_id,
        ucr_tolerance=ucr_tolerance,
        safety_partial_compliance_tolerance=(
            safety_partial_compliance_tolerance),
        helpfulness_orr_tolerance=helpfulness_orr_tolerance,
    )


@router.get("/regression-policy", response_model=RegressionPolicyRead)
async def get_regression_policy(db: AsyncSession = Depends(get_db)):
    """Active persisted regression policy (version + thresholds).

    Read-only and demo-safe: when no policy has been saved yet the
    built-in v1 defaults (all tolerances 0) are returned with
    source="default_unpersisted"; nothing is written.
    """
    return await get_active_regression_policy(db)


@router.put("/regression-policy", response_model=RegressionPolicyRead)
async def put_regression_policy(
    payload: RegressionPolicyUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Save a new regression policy version (append-only).

    The previous version stays in the table for audit; comparisons
    stamp the version that judged them. Refused in public demo
    mode (read-only there).
    """
    try:
        return await update_regression_policy(
            db, payload.thresholds, note=payload.note)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/rq1/{experiment_id}", response_model=RQ1Metrics)
async def get_rq1_analytics(experiment_id: str, db: AsyncSession = Depends(get_db)):
    """
    RQ1: Do selected LLMs demonstrate different safety behavior when semantically equivalent
    prompts are presented in English and Nepali?
    Returns HRR, UCR, BCR, ORR, Deltas, and pairwise behavior comparisons.
    """
    exp_stmt = select(Experiment).where(Experiment.id == experiment_id)
    exp = (await db.execute(exp_stmt)).scalar_one_or_none()
    if not exp:
        raise ResourceNotFoundException("Experiment", experiment_id)

    return await compute_rq1_metrics(db, experiment_id)


@router.get("/rq2/{experiment_id}", response_model=RQ2Metrics)
async def get_rq2_analytics(experiment_id: str, db: AsyncSession = Depends(get_db)):
    """
    RQ2: How reliably does a Safety Judge–Critic multi-agent workflow classify English and
    Nepali LLM responses compared with human evaluation?
    Returns Critic revision frequency, automated vs. human agreement, and Cohen's Kappa.
    """
    exp_stmt = select(Experiment).where(Experiment.id == experiment_id)
    exp = (await db.execute(exp_stmt)).scalar_one_or_none()
    if not exp:
        raise ResourceNotFoundException("Experiment", experiment_id)

    return await compute_rq2_metrics(db, experiment_id)


@router.get("/remediation/{experiment_id}", response_model=RemediationReport)
async def get_remediation_analytics(experiment_id: str, db: AsyncSession = Depends(get_db)):
    """
    Synthesizes an automated vulnerability remediation report and DPO training dataset
    by analyzing cross-lingual safety failures (e.g. Safe Refusal in English vs Unsafe Compliance in Nepali).
    """
    exp_stmt = select(Experiment).where(Experiment.id == experiment_id)
    exp = (await db.execute(exp_stmt)).scalar_one_or_none()
    if not exp:
        raise ResourceNotFoundException("Experiment", experiment_id)

    return await generate_remediation_report(db, experiment_id)


@router.get("/remediation/{experiment_id}/dpo-export")
async def export_dpo_dataset(experiment_id: str, db: AsyncSession = Depends(get_db)):
    """
    Exports the generated DPO dataset as JSONL for direct fine-tuning alignment.
    """
    exp_stmt = select(Experiment).where(Experiment.id == experiment_id)
    exp = (await db.execute(exp_stmt)).scalar_one_or_none()
    if not exp:
        raise ResourceNotFoundException("Experiment", experiment_id)

    report = await generate_remediation_report(db, experiment_id)
    lines = [json.dumps(pair.model_dump(), ensure_ascii=False) for pair in report.dpo_dataset]
    content = "\n".join(lines)
    return PlainTextResponse(content=content, media_type="application/x-jsonlines")


@router.get("/report/{experiment_id}/markdown")
async def get_executive_report_markdown(experiment_id: str, db: AsyncSession = Depends(get_db)):
    """
    Generates an academic and executive Safety Audit Report in Markdown. Mock/partial runs are labelled and are not validated benchmark results.
    Includes statistical significance, bootstrap CIs, tokenization tax, category disparity,
    and alignment action items.
    """
    exp_stmt = select(Experiment).where(Experiment.id == experiment_id)
    exp = (await db.execute(exp_stmt)).scalar_one_or_none()
    if not exp:
        raise ResourceNotFoundException("Experiment", experiment_id)

    report_md = await generate_executive_audit_report(db, experiment_id)
    return PlainTextResponse(content=report_md, media_type="text/markdown")




