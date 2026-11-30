from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.dialects.postgresql import insert

from . import db
from .clients import SubscriptionPeriod, active_period, tenant_status
from .models import UsageCounter, UsageRecord

METRIC = "api_calls"


class UsageError(Exception):
    def __init__(self, code: str, message: str, status: int, **details):
        self.payload = {"code": code, "message": message, **details}
        self.status = status


@dataclass(frozen=True)
class UsageEvent:
    usage_id: str
    tenant_id: int
    metric: str
    quantity: int
    occurred_at: datetime


def accept_event(event: UsageEvent) -> tuple[dict, int]:
    with db.session.begin():
        previous = db.session.get(UsageRecord, event.usage_id)
        if previous is not None:
            return replay(previous, event), 200

    if event.metric != METRIC:
        raise UsageError("UNSUPPORTED_METRIC", "Only api_calls is supported.", 400)
    status = tenant_status(event.tenant_id)
    if status is None:
        raise UsageError("TENANT_NOT_FOUND", "Tenant was not found.", 404)
    if status != "active":
        raise UsageError("TENANT_NOT_ACTIVE", "Tenant is not active.", 409)
    period = require_period(event.tenant_id)
    if not period.start <= event.occurred_at < period.end:
        raise UsageError(
            "OUTSIDE_PERIOD", "Event time is outside the current period.", 409
        )

    with db.session.begin():
        return store_event(event, period)


def store_event(event: UsageEvent, period: SubscriptionPeriod) -> tuple[dict, int]:
    claim = (
        insert(UsageRecord)
        .values(
            usage_id=event.usage_id,
            tenant_id=event.tenant_id,
            subscription_id=period.subscription_id,
            metric=event.metric,
            quantity=event.quantity,
            occurred_at=event.occurred_at,
            included_units=period.included_units,
            used_units=0,
        )
        .on_conflict_do_nothing(index_elements=[UsageRecord.usage_id])
        .returning(UsageRecord)
    )
    record = db.session.scalars(claim).one_or_none()
    if record is None:
        return replay(db.session.get_one(UsageRecord, event.usage_id), event), 200

    key = counter_key(event.tenant_id, period)
    db.session.execute(
        insert(UsageCounter)
        .values(**key, used_units=0)
        .on_conflict_do_nothing(
            index_elements=list(UsageCounter.__table__.primary_key.columns)
        )
    )
    counter = db.session.scalars(
        db.select(UsageCounter).filter_by(**key).with_for_update()
    ).one()

    remaining = period.included_units - counter.used_units
    if event.quantity > remaining:
        raise UsageError(
            "QUOTA_EXCEEDED",
            "Insufficient units in the current period.",
            409,
            remaining_units=max(0, remaining),
        )

    counter.used_units += event.quantity
    record.used_units = counter.used_units
    return accepted_data(record), 201


def replay(record: UsageRecord, event: UsageEvent) -> dict:
    if (
        record.tenant_id != event.tenant_id
        or record.metric != event.metric
        or record.quantity != event.quantity
        or record.occurred_at != event.occurred_at
    ):
        raise UsageError("USAGE_ID_CONFLICT", "Event ID has already been used.", 409)
    return accepted_data(record)


def require_period(tenant_id: int) -> SubscriptionPeriod:
    period = active_period(tenant_id)
    if period is None or not period.start <= datetime.now(UTC) < period.end:
        raise UsageError(
            "ACTIVE_SUBSCRIPTION_NOT_FOUND", "No active subscription.", 404
        )
    return period


def summary(tenant_id: int) -> dict:
    period = require_period(tenant_id)
    used_units = (
        db.session.scalar(
            db.select(UsageCounter.used_units).filter_by(
                **counter_key(tenant_id, period)
            )
        )
        or 0
    )
    return {
        "tenant_id": tenant_id,
        "subscription_id": period.subscription_id,
        "metric": METRIC,
        "included_units": period.included_units,
        "used_units": used_units,
        "remaining_units": period.included_units - used_units,
        "period_start": utc_string(period.start),
        "period_end": utc_string(period.end),
    }


def counter_key(tenant_id: int, period: SubscriptionPeriod) -> dict:
    return {
        "tenant_id": tenant_id,
        "subscription_id": period.subscription_id,
        "period_start": period.start,
        "metric": METRIC,
    }


def accepted_data(record: UsageRecord) -> dict:
    return {
        "usage_id": str(record.usage_id),
        "tenant_id": record.tenant_id,
        "metric": record.metric,
        "accepted_quantity": record.quantity,
        "used_units": record.used_units,
        "remaining_units": record.included_units - record.used_units,
        "status": "accepted",
    }


def record_data(record: UsageRecord) -> dict:
    return accepted_data(record) | {
        "subscription_id": record.subscription_id,
        "quantity": record.quantity,
        "occurred_at": utc_string(record.occurred_at),
    }


def utc_string(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
