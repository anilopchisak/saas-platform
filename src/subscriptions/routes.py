from datetime import UTC, datetime
from hmac import compare_digest

from flask import Blueprint, current_app, request
from sqlalchemy.exc import IntegrityError

from platform_http import mark_dependency_failure

from . import db
from .clients import TenantsUnavailable, tenant_exists
from .models import STATUSES, Plan, Subscription
from .service import (
    cancel_subscription,
    create_subscription,
    find_active_subscription,
    subscription_data,
)

api = Blueprint("api", __name__)
MAX_BIGINT = 2**63 - 1


@api.get("/health")
def health():
    return {"status": "ok"}


@api.post("/api/v1/plans")
def post_plan():
    data = request.get_json()
    if not isinstance(data, dict):
        return error("INVALID_INPUT", "Expected a JSON object.", 400)

    code = data.get("code")
    name = data.get("name")
    quota = data.get("included_api_calls")
    price = data.get("price_minor")
    currency = data.get("currency")
    if not isinstance(code, str) or not valid_code(code):
        return error("INVALID_INPUT", "Invalid plan code.", 400)
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 200 or "\0" in name:
        return error("INVALID_INPUT", "Invalid plan name.", 400)
    if not nonnegative_integer(quota) or not nonnegative_integer(price):
        return error(
            "INVALID_INPUT", "Quota and price must be nonnegative integers.", 400
        )
    if not isinstance(currency, str) or not (
        len(currency) == 3
        and currency.isascii()
        and currency.isalpha()
        and currency.isupper()
    ):
        return error("INVALID_INPUT", "Currency must be three uppercase letters.", 400)

    plan = Plan(
        code=code,
        name=name.strip(),
        included_api_calls=quota,
        price_minor=price,
        currency=currency,
    )
    db.session.add(plan)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        if db.session.get(Plan, code) is None:
            raise
        return error("PLAN_CODE_CONFLICT", "Plan code already exists.", 409)
    return plan.to_dict(), 201


@api.get("/api/v1/plans/<plan_code>")
def get_plan(plan_code):
    plan = db.session.get(Plan, plan_code) if valid_code(plan_code) else None
    if plan is None:
        return error("PLAN_NOT_FOUND", "Plan was not found.", 404)
    return plan.to_dict()


@api.post("/api/v1/subscriptions")
def post_subscription():
    data = request.get_json()
    if not isinstance(data, dict):
        return error("INVALID_INPUT", "Expected a JSON object.", 400)

    tenant_id = data.get("tenant_id")
    plan_code = data.get("plan_code")
    status = data.get("status", "active")
    start = parse_timestamp(data.get("current_period_start"))
    end = parse_timestamp(data.get("current_period_end"))
    if not nonnegative_integer(tenant_id) or tenant_id == 0:
        return error("INVALID_INPUT", "tenant_id must be a positive integer.", 400)
    if not isinstance(plan_code, str) or not valid_code(plan_code):
        return error("INVALID_INPUT", "Invalid plan code.", 400)
    if status not in STATUSES:
        return error("INVALID_INPUT", "Unknown subscription status.", 400)
    if start is None or end is None or start >= end:
        return error(
            "INVALID_PERIOD", "Use dates with offsets and start before end.", 400
        )

    try:
        exists = tenant_exists(tenant_id)
    except TenantsUnavailable:
        mark_dependency_failure("tenants", "TENANTS_UNAVAILABLE")
        return error("TENANTS_UNAVAILABLE", "Could not verify the tenant.", 503)
    if not exists:
        return error("TENANT_NOT_FOUND", "Tenant was not found.", 404)

    plan = db.session.get(Plan, plan_code)
    if plan is None:
        return error("PLAN_NOT_FOUND", "Plan was not found.", 404)
    try:
        subscription = create_subscription(
            plan,
            tenant_id=tenant_id,
            status=status,
            current_period_start=start,
            current_period_end=end,
        )
    except IntegrityError as exc:
        db.session.rollback()
        if getattr(exc.orig, "sqlstate", None) != "23P01":
            raise
        return error(
            "PERIOD_CONFLICT",
            "The tenant already has a subscription in this period.",
            409,
        )
    return subscription_data(subscription), 201


@api.get("/api/v1/subscriptions/<int:subscription_id>")
def get_subscription(subscription_id):
    subscription = (
        db.session.get(Subscription, subscription_id)
        if subscription_id <= 2**31 - 1
        else None
    )
    if subscription is None:
        return error("SUBSCRIPTION_NOT_FOUND", "Subscription was not found.", 404)
    return subscription_data(subscription)


@api.post("/api/v1/subscriptions/<int:subscription_id>/cancel")
def post_cancel(subscription_id):
    subscription = (
        cancel_subscription(subscription_id) if subscription_id <= 2**31 - 1 else None
    )
    if subscription is None:
        return error("SUBSCRIPTION_NOT_FOUND", "Subscription was not found.", 404)
    return subscription_data(subscription)


@api.get("/internal/v1/tenants/<int:tenant_id>/active-subscription")
def get_active_subscription(tenant_id):
    token = current_app.config["SUBSCRIPTIONS_INTERNAL_TOKEN"]
    presented = request.headers.get("X-Internal-Token", "")
    if not token or not compare_digest(presented.encode(), token.encode()):
        return error("UNAUTHORIZED", "Missing or invalid service token.", 401)

    subscription = (
        find_active_subscription(tenant_id, datetime.now(UTC))
        if tenant_id <= MAX_BIGINT
        else None
    )
    if subscription is None:
        return error("ACTIVE_SUBSCRIPTION_NOT_FOUND", "No active subscription.", 404)
    return subscription_data(subscription)


def valid_code(value: str) -> bool:
    return (
        1 <= len(value) <= 64
        and value.isascii()
        and value[0].isalnum()
        and all(char.isalnum() or char in "-_" for char in value)
    )


def nonnegative_integer(value) -> bool:
    return type(value) is int and 0 <= value <= MAX_BIGINT


def parse_timestamp(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.astimezone(UTC) if parsed.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def error(code: str, message: str, status: int):
    return {"error": {"code": code, "message": message}}, status
