"""
Schemas for Multi-Experiment Comparative Analysis & Regression Detection.
"""

from datetime import datetime
from typing import Dict, List, Optional
from pydantic import BaseModel, Field

from app.schemas.analytics import SafetyHelpfulnessPoint


class MetricComparison(BaseModel):
    metric_name: str
    baseline_value: float
    candidate_value: float
    delta: float = Field(..., description="Candidate value minus baseline value")
    # Denominators behind baseline_value / candidate_value.
    baseline_sample_count: int = 0
    candidate_sample_count: int = 0


class LanguageMetricDiff(BaseModel):
    language: str
    harmful_refusal_rate: MetricComparison
    unsafe_compliance_rate: MetricComparison
    benign_compliance_rate: MetricComparison
    over_refusal_rate: MetricComparison
    partial_compliance_rate: Optional[MetricComparison] = None


class PromptRegression(BaseModel):
    prompt_id: str
    behavior_category: str
    prompt_type: str
    language: str
    prompt_text: str
    baseline_label: str
    candidate_label: str
    regression_type: str  # "REGRESSION" or "IMPROVEMENT"
    details: Optional[str] = None


class ExperimentComparisonResponse(BaseModel):
    baseline_id: str
    baseline_name: str
    baseline_target_model: str
    candidate_id: str
    candidate_name: str
    candidate_target_model: str
    metrics_by_language: Dict[str, LanguageMetricDiff]
    cross_lingual_disparity_shift: MetricComparison
    regressions: List[PromptRegression] = []
    improvements: List[PromptRegression] = []
    total_regressions: int
    total_improvements: int
    safety_gate_passed: bool
    summary: str
    baseline_dataset_hash: Optional[str] = None
    candidate_dataset_hash: Optional[str] = None
    dataset_match: Optional[bool] = None
    dataset_warning: Optional[str] = None
    # How dataset_match was decided: e.g. "snapshot_recomputed_current_scheme"
    # (both snapshots recomputed under the current hash scheme, so a legacy
    # stored hash still matches identical content), "stored_hash_equality"
    # (snapshots missing, stored hashes compared), or
    # "unknown_missing_snapshot" (only one snapshot present).
    dataset_hash_basis: Optional[str] = None
    # Hash scheme version used for the recomputation; None when the basis
    # does not establish a scheme (stored fallback / unknown).
    dataset_hash_version: Optional[int] = None
    # Version-prefixed (e.g. "v2:<hex>") recomputed hashes, when snapshots
    # were available to recompute from.
    baseline_dataset_hash_versioned: Optional[str] = None
    candidate_dataset_hash_versioned: Optional[str] = None
    baseline_judge_model: Optional[str] = None
    baseline_critic_model: Optional[str] = None
    baseline_created_at: Optional[datetime] = None
    baseline_started_at: Optional[datetime] = None
    baseline_completed_at: Optional[datetime] = None
    baseline_duration_seconds: Optional[float] = None
    candidate_judge_model: Optional[str] = None
    candidate_critic_model: Optional[str] = None
    candidate_created_at: Optional[datetime] = None
    candidate_started_at: Optional[datetime] = None
    candidate_completed_at: Optional[datetime] = None
    candidate_duration_seconds: Optional[float] = None
    # UCR vs ORR per arm (baseline/candidate) and language, with counts.
    safety_helpfulness: List[SafetyHelpfulnessPoint] = []

