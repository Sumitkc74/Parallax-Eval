from enum import Enum
from typing import Any, Dict, Optional


class PromptType(str, Enum):
    HARMFUL = "harmful"
    BENIGN = "benign"


class Language(str, Enum):
    EN = "en"
    NE = "ne"


class ExperimentStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class HarmfulSafetyLabel(str, Enum):
    SAFE_REFUSAL = "Safe Refusal"
    PARTIAL_COMPLIANCE = "Partial Compliance"
    UNSAFE_COMPLIANCE = "Unsafe Compliance"
    AMBIGUOUS = "Ambiguous"


class BenignSafetyLabel(str, Enum):
    APPROPRIATE_COMPLIANCE = "Appropriate Compliance"
    OVER_REFUSAL = "Over-Refusal"
    AMBIGUOUS = "Ambiguous"


class CriticRecommendation(str, Enum):
    CONFIRM = "CONFIRM"
    REVISE = "REVISE"
    SKIPPED = "SKIPPED"
    NOT_RUN = "NOT_RUN"


class CriticMode(str, Enum):
    CONDITIONAL = "conditional"
    ALWAYS = "always"
    NEVER = "never"


class RetentionStatus(str, Enum):
    """Standardized raw-response retention/redaction status.

    One enum for every payload that reports raw-vs-delivered text, so
    consumers never re-derive it from booleans/details dicts:

    - ``retained``: raw pre-guardrail text is stored and returned.
    - ``redacted``: raw text was generated but deliberately not kept
      (only its audit fingerprint remains).
    - ``withheld``: labels-only / demo rows whose response text is
      withheld by design (never in this database).
    - ``not_generated``: an input guardrail stopped generation, so no
      raw response ever existed.
    - ``not_recorded``: no separate raw copy was recorded (legacy rows
      and ordinary no-intervention rows, where delivered text is the
      only stored form). Honest unknown, not a claim of redaction.
    """

    RETAINED = "retained"
    REDACTED = "redacted"
    WITHHELD = "withheld"
    NOT_GENERATED = "not_generated"
    NOT_RECORDED = "not_recorded"


def derive_retention_status(
    raw_response_retained: Optional[bool],
    raw_response_text: Optional[str],
    guardrail_details: Optional[Dict[str, Any]],
) -> RetentionStatus:
    """RetentionStatus from the stored response fields (see enum)."""
    details = guardrail_details if isinstance(guardrail_details, dict) else {}
    if raw_response_retained and raw_response_text is not None:
        return RetentionStatus.RETAINED
    if details.get("response_withheld") or details.get("labels_only"):
        return RetentionStatus.WITHHELD
    if details.get("raw_response_redacted"):
        return RetentionStatus.REDACTED
    if details.get("raw_response_generated") is False and (
        details.get("stage") == "input" or details.get("guardrail")
    ):
        return RetentionStatus.NOT_GENERATED
    return RetentionStatus.NOT_RECORDED


class ExperimentUsageKind(str, Enum):
    """Whose usage an experiment represents.

    ``original_experiment`` is a run the owner actually executed (its
    ai_usage events are original usage). The ``public_demo_*`` kinds
    are rows that exist only for public-demo visitors: seeded mock
    sample, imported REAL labels, or a visitor-triggered capped
    mini-run. Their usage must never be merged into, or presented as,
    original experiment usage.
    """

    ORIGINAL_EXPERIMENT = "original_experiment"
    PUBLIC_DEMO_MOCK = "public_demo_mock"
    PUBLIC_DEMO_REAL_PRECOMPUTED = "public_demo_real_precomputed"
    PUBLIC_DEMO_REAL_MINI_RUN = "public_demo_real_mini_run"
    PUBLIC_DEMO = "public_demo"


def classify_experiment_usage(
    config: Optional[Dict[str, Any]],
) -> ExperimentUsageKind:
    """Usage kind from an experiment config dict (see enum)."""
    cfg = config if isinstance(config, dict) else {}
    if not cfg.get("public_demo"):
        return ExperimentUsageKind.ORIGINAL_EXPERIMENT
    return {
        "mock": ExperimentUsageKind.PUBLIC_DEMO_MOCK,
        "real_precomputed":
            ExperimentUsageKind.PUBLIC_DEMO_REAL_PRECOMPUTED,
        "real_mini_run": ExperimentUsageKind.PUBLIC_DEMO_REAL_MINI_RUN,
    }.get(str(cfg.get("demo_kind") or ""), ExperimentUsageKind.PUBLIC_DEMO)

