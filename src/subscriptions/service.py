from datetime import UTC, datetime

from sqlalchemy import update

from . import db
from .models import USABLE_STATUSES, Plan, Subscription


def create_subscription(plan: Plan, **details) -> Subscription:
    subscription = Subscription(
        **details,
        plan_code=plan.code,
        included_api_calls_snapshot=plan.included_api_calls,
    )
    db.session.add(subscription)
    db.session.commit()
    return subscription


def find_active_subscription(tenant_id: int, now: datetime) -> Subscription | None:
    return db.session.scalar(
        db.select(Subscription).where(
            Subscription.tenant_id == tenant_id,
            Subscription.status.in_(USABLE_STATUSES),
            Subscription.current_period_start <= now,
            Subscription.current_period_end > now,
        )
    )


def cancel_subscription(subscription_id: int) -> Subscription | None:
    subscription = db.session.get(Subscription, subscription_id)
    if subscription is None:
        return None

    db.session.execute(
        update(Subscription)
        .where(
            Subscription.id == subscription_id,
            Subscription.status.not_in(("cancelled", "expired")),
            Subscription.current_period_end > datetime.now(UTC),
        )
        .values(status="cancelled")
        .execution_options(synchronize_session=False)
    )
    db.session.commit()
    return subscription


def subscription_data(subscription: Subscription) -> dict:
    end = subscription.current_period_end
    if end.tzinfo is None:
        end = end.replace(tzinfo=UTC)
    status = subscription.status
    if status != "cancelled" and end <= datetime.now(UTC):
        status = "expired"

    return {
        "id": subscription.id,
        "tenant_id": subscription.tenant_id,
        "plan_code": subscription.plan_code,
        "included_api_calls_snapshot": subscription.included_api_calls_snapshot,
        "status": status,
        "current_period_start": utc_string(subscription.current_period_start),
        "current_period_end": utc_string(subscription.current_period_end),
    }


def utc_string(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
