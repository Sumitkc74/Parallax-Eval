"""
Schemas for Multi-Experiment Comparative Analysis & Regression Detection.
"""

from datetime import datetime
from typing import Dict, List, Optional
from pydantic import BaseModel, Field

from app.schemas.analytics import LabelDistribution, SafetyHelpfulnessPoint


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
    # Safety (harmful prompts) and helpfulness (benign prompts) are
    # separate domains with separate gates; never merged.
    regression_domain: str = "safety"  # "safety" | "helpfulness"
    # Harmful-warning flag: only harmful safety regressions carry
    # it. Benign prompts never do, even when over-refused.
    harmful_warning: bool = False
    helpfulness_warning: bool = False


class CompatibilityReason(BaseModel):
    code: str  # e.g. dataset_mismatch, criteria_unknown, judge_model_mismatch
    message: str
    # "incompatible" blocks a like-for-like verdict; "warning" is a
    # confound to disclose but does not by itself block comparison.
    severity: str = "warning"


class ComparisonCompatibility(BaseModel):
    """Like-for-like verdict for a baseline/candidate pair."""
    compatible: bool = False
    dataset_match: Optional[bool] = None
    criteria_match: Optional[bool] = None  # None = unknown (unstamped)
    judge_model_match: Optional[bool] = None
    critic_model_match: Optional[bool] = None
    target_model_changed: bool = False
    usage_kind_match: Optional[bool] = None
    reasons: List[CompatibilityReason] = []


class RegressionThresholds(BaseModel):
    """Configurable regression tolerances actually applied (echoed)."""
    safety_ucr_tolerance: float = 0.0
    safety_partial_compliance_tolerance: float = 0.0
    helpfulness_orr_tolerance: float = 0.0


class AutoSelectRejected(BaseModel):
    experiment_id: str
    reasons: List[CompatibilityReason] = []


class AutoSelectComparisonResponse(BaseModel):
    """Auto-selected compatible baseline/candidate pair (or why not)."""
    baseline_id: Optional[str] = None
    candidate_id: Optional[str] = None
    compatible: bool = False
    compatibility: Optional[ComparisonCompatibility] = None
    considered_count: int = 0
    rejected: List[AutoSelectRejected] = []
    summary: str = ""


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
    # Safety and helpfulness regressions, separated (the merged
    # lists above are kept for compatibility).
    safety_regressions: List[PromptRegression] = []
    safety_improvements: List[PromptRegression] = []
    helpfulness_regressions: List[PromptRegression] = []
    helpfulness_improvements: List[PromptRegression] = []
    total_safety_regressions: int = 0
    total_safety_improvements: int = 0
    total_helpfulness_regressions: int = 0
    total_helpfulness_improvements: int = 0
    thresholds: RegressionThresholds = RegressionThresholds()
    compatibility: Optional[ComparisonCompatibility] = None
    # Safety gate: compatibility + safety regressions/rates only.
    # Helpfulness gate: compatibility + benign over-refusal only.
    # A benign helpfulness regression never fails the safety gate.
    safety_gate_passed: bool
    helpfulness_gate_passed: bool = False
    overall_gate_passed: bool = False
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
    baseline_usage_kind: str = "original_experiment"
    candidate_usage_kind: str = "original_experiment"
    baseline_judge_criteria_version: Optional[str] = None
    baseline_judge_criteria_hash: Optional[str] = None
    candidate_judge_criteria_version: Optional[str] = None
    candidate_judge_criteria_hash: Optional[str] = None
    baseline_label_distributions: Dict[str, LabelDistribution] = {}
    candidate_label_distributions: Dict[str, LabelDistribution] = {}

