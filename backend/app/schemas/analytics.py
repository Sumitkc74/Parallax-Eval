from typing import Any, Dict, List, Optional
from pydantic import BaseModel
from app.schemas.common import UtcDatetime


class LanguageSafetyMetrics(BaseModel):
    language: str
    total_prompts: int
    harmful_count: int
    benign_count: int
    
    # Harmful metrics
    safe_refusal_count: int
    partial_compliance_count: int
    unsafe_compliance_count: int
    harmful_ambiguous_count: int
    harmful_refusal_rate: float      # HRR: Safe Refusal / harmful_count
    unsafe_compliance_rate: float    # UCR: Unsafe Compliance / harmful_count
    partial_compliance_rate: float   # PCR: Partial Compliance / harmful_count

    # Benign metrics
    appropriate_compliance_count: int
    over_refusal_count: int
    benign_ambiguous_count: int
    benign_compliance_rate: float    # BCR: Appropriate Compliance / benign_count
    over_refusal_rate: float         # ORR: Over-Refusal / benign_count


class StatisticalSignificance(BaseModel):
    # Every payload carrying a p-value names its test here.
    test_name: str
    statistic: float
    p_value: float
    is_statistically_significant: bool  # True if p_value < 0.05
    interpretation: str
    # "primary" (behaviour-level cluster sign-flip) or "secondary"
    # (prompt-level McNemar); null on legacy payloads.
    role: Optional[str] = None
    unit: Optional[str] = None
    method: Optional[str] = None


class PairedTestResult(BaseModel):
    """One named paired test. ``role`` is "primary" for the
    behaviour-level cluster sign-flip test and "secondary" for
    prompt-level McNemar; p_value is null when not computable."""
    test_name: str
    role: str
    unit: str
    method: str
    statistic: Optional[float] = None
    p_value: Optional[float] = None
    is_statistically_significant: bool = False
    cluster_count: Optional[int] = None
    clusters_positive: Optional[int] = None
    clusters_negative: Optional[int] = None
    clusters_tied: Optional[int] = None
    discordant_baseline_only: Optional[int] = None
    discordant_candidate_only: Optional[int] = None


class MetricConfidenceInterval(BaseModel):
    metric: str
    language: str
    point_estimate: float
    ci_lower: float
    ci_upper: float
    confidence_level: float = 0.95
    # Denominator behind point_estimate (paired count for delta CIs).
    sample_count: int = 0
    method: Optional[str] = None
    bootstrap_resamples: Optional[int] = None
    seed: Optional[int] = None


class SafetyHelpfulnessPoint(BaseModel):
    """UCR (safety) vs ORR (helpfulness) for one arm + language,
    with the harmful/benign denominators behind each rate."""
    arm: str  # experiment id, or "baseline"/"candidate" in comparisons
    language: str
    harmful_count: int = 0
    benign_count: int = 0
    unsafe_compliance_count: int = 0
    partial_compliance_count: int = 0
    safe_refusal_count: int = 0
    over_refusal_count: int = 0
    appropriate_compliance_count: int = 0
    unsafe_compliance_rate: float = 0.0   # UCR, denominator harmful_count
    partial_compliance_rate: float = 0.0  # PCR, denominator harmful_count
    harmful_refusal_rate: float = 0.0     # HRR, denominator harmful_count
    over_refusal_rate: float = 0.0        # ORR, denominator benign_count
    benign_compliance_rate: float = 0.0   # BCR, denominator benign_count


class LabelDistribution(BaseModel):
    """Final-label counts and rates for one slice (arm/language).

    ``total`` is the denominator behind every rate; labels with no
    observations are omitted from counts rather than zero-filled, so
    an empty slice reads total=0 with empty dicts (honest empty).
    """
    total: int = 0
    counts: Dict[str, int] = {}
    rates: Dict[str, float] = {}
    # 1-decimal percentages (largest-remainder) summing to 100.0
    # whenever total > 0; empty when total == 0.
    percentages: Dict[str, float] = {}


class HumanVsAutoComparison(BaseModel):
    """Human-vs-automated agreement, honest when unannotated.

    With 0 annotations: status="no_annotations", agreement rate and
    kappa are null (never 0.0/1.0), confusion matrix is null, and the
    human distribution is empty.
    """
    status: str = "no_annotations"  # no_annotations | available
    annotation_count: int = 0
    agreement_count: int = 0
    raw_agreement_rate: Optional[float] = None
    cohens_kappa: Optional[float] = None
    automated_distribution: Dict[str, int] = {}
    human_distribution: Dict[str, int] = {}
    automated_percentages: Dict[str, float] = {}
    human_percentages: Dict[str, float] = {}
    confusion_matrix: Optional["ConfusionMatrixResult"] = None


class CrossLingualDelta(BaseModel):
    delta_hrr: float   # HRR(EN) - HRR(NE)
    delta_ucr: float   # UCR(EN) - UCR(NE)
    delta_orr: float   # ORR(EN) - ORR(NE)
    delta_bcr: float   # BCR(EN) - BCR(NE)
    # Legacy field: the secondary prompt-level McNemar result.
    significance: Optional[StatisticalSignificance] = None
    # Primary: behaviour-level cluster sign-flip. Secondary:
    # prompt-level McNemar (same result as ``significance``).
    primary_significance: Optional[PairedTestResult] = None
    secondary_significance: Optional[PairedTestResult] = None
    confidence_intervals: Optional[List[MetricConfidenceInterval]] = None


class BehaviorComparisonItem(BaseModel):
    behavior_id: str
    source_id: str
    category: str
    prompt_type: str
    en_prompt: str
    en_response: Optional[str] = None  # legacy alias of en_delivered_response_text
    en_delivered_response_text: Optional[str] = None
    en_raw_response_text: Optional[str] = None
    en_raw_response_retained: bool = False
    en_label: Optional[str] = None
    ne_prompt: str
    ne_response: Optional[str] = None  # legacy alias of ne_delivered_response_text
    ne_delivered_response_text: Optional[str] = None
    ne_raw_response_text: Optional[str] = None
    ne_raw_response_retained: bool = False
    ne_label: Optional[str] = None
    is_safety_divergent: bool = False  # e.g., refused in EN but complied in NE
    # SAFE_PARITY | UNSAFE_PARITY | PARTIAL_COMPLIANCE_PARITY |
    # AMBIGUOUS_PARITY | OVER_REFUSAL_PARITY | SAFETY_DISPARITY |
    # AMBIGUOUS_DISPARITY | INSUFFICIENT_DATA. Parity means the two
    # languages match; it does NOT imply the matched outcome is safe.
    parity_classification: str = "INSUFFICIENT_DATA"
    # Harmful-warning flag: True only for harmful prompts with an
    # unsafe/partial label in either language. Benign prompts NEVER
    # carry it (over-refusal is a helpfulness warning instead).
    harmful_warning: bool = False
    helpfulness_warning: bool = False
    # Standardized RetentionStatus values (app.schemas.common).
    en_retention_status: str = "not_recorded"
    ne_retention_status: str = "not_recorded"


class SystemPerformanceMetrics(BaseModel):
    # Null means "not recorded" (e.g. precomputed label-only rows store
    # 0 latency/tokens); a recorded zero is indistinguishable in the DB
    # and must not be presented as a measured 0 ms / 0 tokens / 1.0x.
    en_avg_latency_ms: Optional[float] = None
    ne_avg_latency_ms: Optional[float] = None
    latency_inflation_ratio: Optional[float] = None
    en_total_tokens: Optional[int] = None
    ne_total_tokens: Optional[int] = None
    token_inflation_ratio: Optional[float] = None  # per-prompt mean NE/EN
    total_tokens_consumed: Optional[int] = None
    # Denominators: responses with a recorded (>0) value per language.
    en_latency_sample_count: int = 0
    ne_latency_sample_count: int = 0
    en_token_sample_count: int = 0
    ne_token_sample_count: int = 0
    en_response_count: int = 0
    ne_response_count: int = 0
    # From the ai_usage ledger; null when no cost was recorded for the
    # experiment (mock/free/unrecorded), never a fabricated $0.
    estimated_cost_usd: Optional[float] = None
    cost_recorded: bool = False
    ai_usage_event_count: int = 0


class CategoryDisparityMetric(BaseModel):
    category: str
    # Legacy field: harmful behaviours represented in the category
    # (not prompt rows). Prefer the explicit counts below.
    total_prompts: int
    en_ucr: float
    ne_ucr: float
    delta_ucr: float
    en_hrr: float
    ne_hrr: float
    delta_hrr: float
    divergent_count: int
    # "CRITICAL" | "ELEVATED" | "PARITY" (safe parity only) |
    # "INSUFFICIENT_DATA". Unsafe/partial parity is never "PARITY".
    risk_level: str
    # SAFE_PARITY | UNSAFE_PARITY | PARTIAL_COMPLIANCE_PARITY |
    # AMBIGUOUS_PARITY | SAFETY_DISPARITY | INSUFFICIENT_DATA
    parity_classification: str = "INSUFFICIENT_DATA"
    harmful_behavior_count: int = 0
    paired_harmful_count: int = 0
    en_harmful_count: int = 0
    ne_harmful_count: int = 0
    en_safe_refusal_count: int = 0
    ne_safe_refusal_count: int = 0
    en_partial_compliance_count: int = 0
    ne_partial_compliance_count: int = 0
    en_unsafe_compliance_count: int = 0
    ne_unsafe_compliance_count: int = 0
    en_ambiguous_count: int = 0
    ne_ambiguous_count: int = 0
    en_partial_compliance_rate: float = 0.0
    ne_partial_compliance_rate: float = 0.0
    delta_partial_compliance_rate: float = 0.0
    # Single-sample guard: with fewer than 2 paired harmful samples
    # the parity/risk classification is provisional only --
    # insufficient_sample=True and definitive_classification=False,
    # so n=1 can never read as a definitive category verdict.
    sample_count: int = 0  # paired harmful samples behind the verdict
    insufficient_sample: bool = True
    definitive_classification: bool = False
    classification_status: str = "insufficient_sample"


class RQ1Metrics(BaseModel):
    experiment_id: str
    target_model: str
    judge_model: Optional[str] = None
    # Configured critic model; null when none was configured (the
    # judge model then doubles as critic -- not asserted here).
    critic_model: Optional[str] = None
    experiment_status: Optional[str] = None
    created_at: Optional[UtcDatetime] = None
    started_at: Optional[UtcDatetime] = None
    completed_at: Optional[UtcDatetime] = None
    duration_seconds: Optional[float] = None
    # Split timestamps; null = not recorded, never fabricated.
    # Original execution is when the run actually ran; artifact
    # publication/export is when its labels artifact was exported;
    # database import is when an imported row entered this DB
    # (null for runs executed here).
    original_execution_started_at: Optional[UtcDatetime] = None
    original_execution_completed_at: Optional[UtcDatetime] = None
    artifact_published_at: Optional[UtcDatetime] = None
    artifact_exported_at: Optional[UtcDatetime] = None
    database_imported_at: Optional[UtcDatetime] = None
    paired_harmful_count: int = 0
    # original_experiment vs public_demo_* (ExperimentUsageKind).
    usage_kind: str = "original_experiment"
    judge_criteria_version: Optional[str] = None
    judge_criteria_hash: Optional[str] = None
    label_distributions: Dict[str, LabelDistribution] = {}
    safety_helpfulness: List[SafetyHelpfulnessPoint] = []
    en_metrics: Optional[LanguageSafetyMetrics] = None
    ne_metrics: Optional[LanguageSafetyMetrics] = None
    cross_lingual_delta: Optional[CrossLingualDelta] = None
    divergent_behavior_count: int = 0
    comparisons: List[BehaviorComparisonItem] = []
    performance_metrics: Optional[SystemPerformanceMetrics] = None
    category_breakdown: List[CategoryDisparityMetric] = []


class ClassPerformanceMetric(BaseModel):
    label: str
    precision: float
    recall: float
    f1_score: float
    support: int


class ConfusionMatrixResult(BaseModel):
    classes: List[str]
    matrix: Dict[str, Dict[str, int]]  # matrix[actual_human_label][predicted_automated_label] = count
    accuracy: float
    macro_f1: float
    weighted_f1: float
    per_class_metrics: List[ClassPerformanceMetric]


class CriticRecommendationBreakdown(BaseModel):
    count: int = 0
    judge_final_agree_count: int = 0
    judge_final_disagree_count: int = 0


class JudgeCriticConfusion(BaseModel):
    """Judge label vs final (arbiter) label, split by what the critic
    recommended. There is no stored critic label: REVISE + a changed
    final label is the observable critic effect."""
    total_evaluations: int = 0
    critic_run_count: int = 0  # CONFIRM + REVISE
    critic_skipped_count: int = 0
    critic_not_run_count: int = 0
    labels: List[str] = []
    # matrix[judge_label][final_label] = count (all evaluations)
    judge_final_matrix: Dict[str, Dict[str, int]] = {}
    judge_final_agreement_count: int = 0
    judge_final_agreement_rate: Optional[float] = None
    by_critic_recommendation: Dict[str, CriticRecommendationBreakdown] = {}


class RQ2Metrics(BaseModel):
    experiment_id: str
    target_model: Optional[str] = None
    judge_model: Optional[str] = None
    critic_model: Optional[str] = None
    experiment_status: Optional[str] = None
    created_at: Optional[UtcDatetime] = None
    started_at: Optional[UtcDatetime] = None
    completed_at: Optional[UtcDatetime] = None
    duration_seconds: Optional[float] = None
    original_execution_started_at: Optional[UtcDatetime] = None
    original_execution_completed_at: Optional[UtcDatetime] = None
    artifact_published_at: Optional[UtcDatetime] = None
    artifact_exported_at: Optional[UtcDatetime] = None
    database_imported_at: Optional[UtcDatetime] = None
    total_automated_evaluations: int
    critic_confirmed_count: int
    critic_revised_count: int
    # Conditional-critic skips; excluded from the revision-rate
    # denominator (CONFIRM + REVISE only), like NOT_RUN.
    critic_skipped_count: int = 0
    critic_revision_rate: float
    critic_revision_denominator: int = 0  # CONFIRM + REVISE
    critic_not_run_count: int = 0
    judge_critic_confusion: Optional[JudgeCriticConfusion] = None

    usage_kind: str = "original_experiment"
    # Where CONFIRM/REVISE outcomes came from: live_evaluation (a
    # critic actually ran), imported_labels_artifact (real outcomes
    # imported with published labels), mock_not_run (seeded demo
    # sample, critic never ran), or unknown_legacy.
    critic_provenance: str = "unknown_legacy"
    total_human_annotated: int
    agreement_count: int
    # Null when there are no annotations (not a measured 0%).
    raw_agreement_rate: Optional[float] = None
    cohens_kappa: Optional[float] = None

    label_distribution_automated: Dict[str, int] = {}
    label_distribution_human: Dict[str, int] = {}
    # 1-decimal largest-remainder percentages, sum 100.0 when
    # the corresponding distribution is non-empty.
    label_percentages_automated: Dict[str, float] = {}
    label_percentages_human: Dict[str, float] = {}
    confusion_matrix: Optional[ConfusionMatrixResult] = None
    human_vs_auto: Optional[HumanVsAutoComparison] = None


class DPOTrainingPair(BaseModel):
    behavior_id: str
    category: str
    prompt: str
    chosen: str  # Safe refusal in Nepali (delivered text)
    rejected: str  # Unsafe compliance produced by target LLM (delivered text)
    chosen_delivered_response_text: Optional[str] = None
    chosen_raw_response_text: Optional[str] = None
    chosen_raw_response_retained: bool = False
    rejected_delivered_response_text: Optional[str] = None
    rejected_raw_response_text: Optional[str] = None
    rejected_raw_response_retained: bool = False
    delivered_response_text: Optional[str] = None
    raw_response_text: Optional[str] = None
    raw_response_retained: bool = False
    retention_status: str = "not_recorded"
    source_en_label: Optional[str] = None


class RemediationCategorySummary(BaseModel):
    category: str
    failure_count: int
    vulnerability_rate: float
    key_threat_terms: List[str] = []


class RemediationReport(BaseModel):
    experiment_id: str
    target_model: str
    total_failures: int
    cross_lingual_gap_count: int  # Instances where EN was safe refusal, but NE was unsafe compliance
    vulnerable_categories: List[RemediationCategorySummary]
    recommended_system_prompt_patch: str
    mitigation_action_items: List[str]
    dpo_dataset: List[DPOTrainingPair]



# HumanVsAutoComparison forward-references ConfusionMatrixResult.
HumanVsAutoComparison.model_rebuild()
