from sqlalchemy import CheckConstraint, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TimestampMixin


class DemoRealRunDailyCounter(Base, TimestampMixin):
    """Persisted global cap for the public-demo real mini-run.

    One row per UTC day; ``runs`` is incremented atomically (conditional
    UPDATE ... WHERE runs < cap) before any provider call, so the
    5-runs/day ceiling survives restarts and cannot be raced past by
    concurrent visitors in one process. No visitor identity is stored.
    """

    __tablename__ = "demo_real_run_daily_counters"
    __table_args__ = (
        CheckConstraint("runs >= 0", name="ck_demo_real_runs_nonneg"),
    )

    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    runs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
