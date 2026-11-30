from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from . import db


class UsageCounter(db.Model):
    __tablename__ = "usage_counters"
    __table_args__ = (
        CheckConstraint("used_units >= 0", name="ck_usage_counters_units"),
    )

    tenant_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subscription_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    metric: Mapped[str] = mapped_column(String(32), primary_key=True)
    used_units: Mapped[int] = mapped_column(BigInteger)


class UsageRecord(db.Model):
    __tablename__ = "usage_records"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_usage_records_quantity"),
        CheckConstraint(
            "used_units BETWEEN 0 AND included_units", name="ck_usage_records_units"
        ),
        Index(
            "ix_usage_records_tenant_history", "tenant_id", "occurred_at", "usage_id"
        ),
    )

    usage_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger)
    subscription_id: Mapped[int] = mapped_column(BigInteger)
    metric: Mapped[str] = mapped_column(String(32))
    quantity: Mapped[int] = mapped_column(BigInteger)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    included_units: Mapped[int] = mapped_column(BigInteger)
    used_units: Mapped[int] = mapped_column(BigInteger)
