from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from . import db

STATUSES = ("trialing", "active", "past_due", "cancelled", "expired")
USABLE_STATUSES = ("trialing", "active")


class Plan(db.Model):
    __tablename__ = "plans"
    __table_args__ = (
        CheckConstraint("included_api_calls >= 0", name="ck_plans_quota"),
        CheckConstraint("price_minor >= 0", name="ck_plans_price"),
    )

    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    included_api_calls: Mapped[int] = mapped_column(BigInteger)
    price_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))

    def to_dict(self):
        return {
            "code": self.code,
            "name": self.name,
            "included_api_calls": self.included_api_calls,
            "price_minor": self.price_minor,
            "currency": self.currency,
        }


class Subscription(db.Model):
    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger)
    plan_code: Mapped[str] = mapped_column(ForeignKey("plans.code"))
    included_api_calls_snapshot: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16))
    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    current_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("tenant_id > 0", name="ck_subscriptions_tenant"),
        CheckConstraint(
            "included_api_calls_snapshot >= 0", name="ck_subscriptions_quota"
        ),
        CheckConstraint(
            "status IN ('trialing', 'active', 'past_due', 'cancelled', 'expired')",
            name="ck_subscriptions_status",
        ),
        CheckConstraint(
            "current_period_start < current_period_end", name="ck_subscriptions_period"
        ),
        ExcludeConstraint(
            (tenant_id, "="),
            (func.tstzrange(current_period_start, current_period_end, "[)"), "&&"),
            name="ex_subscriptions_tenant_period",
        ).ddl_if(dialect="postgresql"),
    )
