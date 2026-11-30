from uuid import UUID

from flask import Blueprint, request

from platform_http import mark_dependency_failure

from . import db
from .clients import DependencyUnavailable, utc_datetime
from .models import UsageRecord
from .service import UsageError, UsageEvent, accept_event, record_data, summary

api = Blueprint("api", __name__)
MAX_BIGINT = 2**63 - 1


@api.errorhandler(UsageError)
def usage_error(error):
    return {"error": error.payload}, error.status


@api.errorhandler(DependencyUnavailable)
def dependency_unavailable(error):
    mark_dependency_failure(error.code.removesuffix("_UNAVAILABLE").lower(), error.code)
    return {
        "error": {"code": error.code, "message": "A required service is unavailable."}
    }, 503


@api.get("/health")
def health():
    return {"status": "ok"}


@api.post("/api/v1/usage-records")
def post_usage():
    data = request.get_json()
    if not isinstance(data, dict):
        raise invalid("Expected a JSON object.")

    usage_id = parse_uuid(data.get("usage_id"))
    tenant_id = data.get("tenant_id")
    metric = data.get("metric")
    quantity = data.get("quantity")
    if not positive_integer(tenant_id) or not positive_integer(quantity):
        raise invalid("tenant_id and quantity must be positive integers.")
    if not isinstance(metric, str) or not 1 <= len(metric) <= 32:
        raise invalid("Invalid metric.")
    try:
        occurred_at = utc_datetime(data.get("occurred_at"))
    except (TypeError, ValueError, OverflowError) as error:
        raise invalid(
            "occurred_at must be an ISO timestamp with a timezone."
        ) from error

    return accept_event(UsageEvent(usage_id, tenant_id, metric, quantity, occurred_at))


@api.get("/api/v1/usage-records/<usage_id>")
def get_usage(usage_id):
    tenant_id = query_integer("tenant_id", 1, MAX_BIGINT)
    usage_id = parse_uuid(usage_id)
    record = db.session.scalar(
        db.select(UsageRecord).filter_by(usage_id=usage_id, tenant_id=tenant_id)
    )
    if record is None:
        raise UsageError("USAGE_RECORD_NOT_FOUND", "Usage record was not found.", 404)
    return record_data(record)


@api.get("/api/v1/tenants/<int:tenant_id>/usage-summary")
def get_summary(tenant_id):
    validate_tenant(tenant_id)
    return summary(tenant_id)


@api.get("/api/v1/tenants/<int:tenant_id>/usage-records")
def get_history(tenant_id):
    validate_tenant(tenant_id)
    limit = query_integer("limit", 1, 100, default="50")
    offset = query_integer("offset", 0, MAX_BIGINT, default="0")
    records = db.session.scalars(
        db.select(UsageRecord)
        .filter_by(tenant_id=tenant_id)
        .order_by(UsageRecord.occurred_at.desc(), UsageRecord.usage_id.desc())
        .limit(limit)
        .offset(offset)
    )
    return {"items": [record_data(record) for record in records]}


def query_integer(name, minimum, maximum, default=None):
    value = request.args.get(name, default)
    try:
        parsed = int(value)
    except (ValueError, TypeError) as error:
        raise invalid(f"{name} must be an integer.") from error
    if not minimum <= parsed <= maximum:
        raise invalid(f"{name} must be between {minimum} and {maximum}.")
    return parsed


def parse_uuid(value):
    if not isinstance(value, str):
        raise invalid("usage_id must be a UUID.")
    try:
        return str(UUID(value))
    except ValueError as error:
        raise invalid("usage_id must be a UUID.") from error


def validate_tenant(tenant_id):
    if not positive_integer(tenant_id):
        raise invalid("tenant_id must be a positive integer.")


def positive_integer(value):
    return type(value) is int and 1 <= value <= MAX_BIGINT


def invalid(message):
    return UsageError("INVALID_INPUT", message, 400)
