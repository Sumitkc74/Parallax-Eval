from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Any, Dict, Optional

from pydantic import AfterValidator, PlainSerializer


def ensure_utc(value: datetime) -> datetime:
    """Aware UTC datetime: naive values are taken as UTC, aware
    values are converted to UTC.

    Every stored timestamp in this system is UTC (benchmark
    artifacts record naive UTC clock times; the seed import
    attaches UTC), but SQLite strips tzinfo on read, so rows come
    back naive. Emitting those naive ISO strings made clients
    parse them as local time (Dart ``DateTime.parse`` + ``toUtc``
    shifted them +8h in PST). Attaching UTC here, at the response
    boundary, keeps the instant intact.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _serialize_utc(value: datetime) -> str:
    # Explicit +00:00 offset (not pydantic's default "Z") so every
    # JSON consumer sees an unambiguous UTC timestamp.
    return ensure_utc(value).isoformat()


UtcDatetime = Annotated[
    datetime,
    AfterValidator(ensure_utc),
    PlainSerializer(_serialize_utc, return_type=str, when_used="json"),
]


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



def _parse_timestamp(value):
    """datetime from a datetime / ISO string, else None.

    Naive artifact timestamps are taken as UTC: the benchmark
    runner records run times from a UTC clock and exports them
    without an offset, while ``exported_at`` carries ``+00:00``.
    Unparseable values are not recorded (None), never guessed.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(
                value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return ensure_utc(parsed)


def derive_experiment_timestamps(config, created_at=None,
                                 started_at=None, completed_at=None,
                                 columns=None) -> Dict[str, Any]:
    """Split original-execution / artifact-publication / DB-import
    timestamps for an experiment payload. Null = not recorded.

    Precedence: explicit DB columns, then the config
    ``timestamp_provenance`` stamped at import, then honest
    derivation for legacy rows:

    * imported REAL precomputed rows (seeded before provenance was
      stamped): original execution and artifact publication are
      not recorded (their started/completed were never the
      original run's), and the database import time is the row's
      ``created_at`` -- that is when the row entered this DB.
    * rows executed in this database (original runs, mock sample,
      mini-runs): original execution is started/completed, and
      there was no artifact publication or database import.
    """
    cfg = config if isinstance(config, dict) else {}
    cols = columns if isinstance(columns, dict) else {}
    prov = cfg.get("timestamp_provenance")
    prov = prov if isinstance(prov, dict) else {}

    def pick(column_key, *prov_keys):
        value = _parse_timestamp(cols.get(column_key))
        if value is not None:
            return value
        for key in prov_keys:
            value = _parse_timestamp(prov.get(key))
            if value is not None:
                return value
            value = _parse_timestamp(cfg.get(key))
            if value is not None:
                return value
        return None

    original_started = pick(
        "original_execution_started_at",
        "original_execution_started_at", "original_started_at")
    original_completed = pick(
        "original_execution_completed_at",
        "original_execution_completed_at", "original_completed_at")
    artifact_exported = pick(
        "artifact_exported_at", "artifact_exported_at",
        "artifact_published_at")
    artifact_published = pick(
        "artifact_published_at", "artifact_published_at",
        "artifact_exported_at")
    imported = pick(
        "database_imported_at", "database_imported_at",
        "imported_at")
    if original_started is None and original_completed is None \
            and imported is None and artifact_exported is None:
        kind = classify_experiment_usage(cfg)
        if kind is ExperimentUsageKind.PUBLIC_DEMO_REAL_PRECOMPUTED:
            imported = _parse_timestamp(created_at)
        else:
            original_started = _parse_timestamp(started_at)
            original_completed = _parse_timestamp(completed_at)
    return {
        "original_execution_started_at": original_started,
        "original_execution_completed_at": original_completed,
        "artifact_published_at": artifact_published,
        "artifact_exported_at": artifact_exported,
        "database_imported_at": imported,
    }
