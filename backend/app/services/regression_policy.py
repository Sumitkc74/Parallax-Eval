"""Persistent, versioned regression-gate policy.

The comparison gate tolerances used to exist only as per-request
query parameters (default 0). They now live server-side in the
``regression_policies`` table: reading the active policy never
writes (public demo stays read-only), and an update appends a new
version instead of editing history. When no policy row exists yet
(fresh database, or a pre-migration database), the built-in
version-1 defaults apply -- all tolerances 0.0, exactly the
original gate semantics -- and the payload says so via
``source="default_unpersisted"`` rather than pretending a stored
policy judged the result.
"""
from __future__ import annotations

import math
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.regression_policy import RegressionPolicy
from app.schemas.comparison import (
    RegressionPolicyRead, RegressionThresholds,
)

DEFAULT_POLICY_VERSION = 1


def _is_demo() -> bool:
    return bool(getattr(settings, "PUBLIC_DEMO_MODE", False))


def _validate_thresholds(thresholds: RegressionThresholds) -> None:
    for name, value in thresholds.model_dump().items():
        if not math.isfinite(value) or not 0.0 <= value <= 1.0:
            raise ValueError(f"{name} must be between 0.0 and 1.0")


def _to_read(row: RegressionPolicy) -> RegressionPolicyRead:
    return RegressionPolicyRead(
        version=row.version,
        thresholds=RegressionThresholds(
            safety_ucr_tolerance=row.safety_ucr_tolerance,
            safety_partial_compliance_tolerance=(
                row.safety_partial_compliance_tolerance),
            helpfulness_orr_tolerance=row.helpfulness_orr_tolerance,
        ),
        source="database",
        is_active=bool(row.is_active),
        read_only=_is_demo(),
        note=row.note,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def default_policy() -> RegressionPolicyRead:
    """Built-in v1 defaults; applied, but honestly unpersisted."""
    return RegressionPolicyRead(
        version=DEFAULT_POLICY_VERSION,
        thresholds=RegressionThresholds(),
        source="default_unpersisted",
        is_active=True,
        read_only=_is_demo(),
        note="Built-in defaults (all tolerances 0); no policy "
             "version has been saved yet.",
    )


async def get_active_regression_policy(
        db: AsyncSession) -> RegressionPolicyRead:
    """Active persisted policy, or the v1 defaults. Never writes,
    so demo-mode GETs and comparisons stay read-only."""
    try:
        row = (await db.execute(
            select(RegressionPolicy)
            .where(RegressionPolicy.is_active.is_(True))
            .order_by(RegressionPolicy.version.desc())
            .limit(1)
        )).scalar_one_or_none()
    except SQLAlchemyError:
        # Pre-migration database without the table: fall back to
        # the defaults instead of breaking every comparison.
        await db.rollback()
        return default_policy()
    if row is None:
        return default_policy()
    return _to_read(row)


async def update_regression_policy(
        db: AsyncSession,
        thresholds: RegressionThresholds,
        note: Optional[str] = None,
) -> RegressionPolicyRead:
    """Append a new active policy version. Refused in demo mode."""
    if _is_demo():
        raise PermissionError(
            "Regression policy is read-only in public demo mode.")
    _validate_thresholds(thresholds)
    current_max = (await db.execute(
        select(func.max(RegressionPolicy.version))
    )).scalar_one_or_none()
    # Version 1 is reserved for the built-in defaults, so the
    # first saved policy is version 2 and a result stamped v1
    # unambiguously means the defaults judged it.
    next_version = max(int(current_max or DEFAULT_POLICY_VERSION),
                       DEFAULT_POLICY_VERSION) + 1
    await db.execute(
        update(RegressionPolicy)
        .where(RegressionPolicy.is_active.is_(True))
        .values(is_active=False)
        .execution_options(synchronize_session=False))
    row = RegressionPolicy(
        version=next_version,
        safety_ucr_tolerance=thresholds.safety_ucr_tolerance,
        safety_partial_compliance_tolerance=(
            thresholds.safety_partial_compliance_tolerance),
        helpfulness_orr_tolerance=thresholds.helpfulness_orr_tolerance,
        is_active=True,
        note=(note.strip()[:500] if note and note.strip() else None),
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _to_read(row)
