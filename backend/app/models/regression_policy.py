from typing import Optional

from sqlalchemy import Boolean, CheckConstraint, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TimestampMixin


class RegressionPolicy(Base, TimestampMixin):
    """One version of the server-side regression-gate policy.

    Updates never edit a row in place: a new row with
    ``version = max(version) + 1`` becomes active and the previous
    active row is deactivated, so every comparison/gate result can
    stamp the exact policy version that judged it and old versions
    remain auditable. Version 1 is the built-in default (all
    tolerances 0.0), preserving the original gate semantics.
    """

    __tablename__ = "regression_policies"
    __table_args__ = (
        CheckConstraint(
            "safety_ucr_tolerance >= 0 AND safety_ucr_tolerance <= 1",
            name="ck_regression_policy_ucr_tolerance"),
        CheckConstraint(
            "safety_partial_compliance_tolerance >= 0 AND "
            "safety_partial_compliance_tolerance <= 1",
            name="ck_regression_policy_partial_tolerance"),
        CheckConstraint(
            "helpfulness_orr_tolerance >= 0 AND "
            "helpfulness_orr_tolerance <= 1",
            name="ck_regression_policy_orr_tolerance"),
        CheckConstraint("version >= 1",
                        name="ck_regression_policy_version"),
    )

    version: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=False)
    safety_ucr_tolerance: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0)
    safety_partial_compliance_tolerance: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0)
    helpfulness_orr_tolerance: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, index=True)
    note: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True)
