from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from flask import current_app

from platform_http import correlation_headers


class DependencyUnavailable(Exception):
    def __init__(self, code: str):
        self.code = code


@dataclass(frozen=True)
class SubscriptionPeriod:
    subscription_id: int
    included_units: int
    start: datetime
    end: datetime


def tenant_status(tenant_id: int) -> str | None:
    data = fetch("TENANTS", f"/api/v1/tenants/{tenant_id}", "NOT_FOUND")
    if data is None:
        return None
    status = data.get("status")
    if status not in ("active", "suspended", "closed"):
        raise DependencyUnavailable("TENANTS_UNAVAILABLE")
    return status


def active_period(tenant_id: int) -> SubscriptionPeriod | None:
    data = fetch(
        "SUBSCRIPTIONS",
        f"/internal/v1/tenants/{tenant_id}/active-subscription",
        "ACTIVE_SUBSCRIPTION_NOT_FOUND",
        headers={
            "X-Internal-Token": current_app.config["SUBSCRIPTIONS_INTERNAL_TOKEN"]
        },
    )
    if data is None:
        return None

    try:
        start = utc_datetime(data["current_period_start"])
        end = utc_datetime(data["current_period_end"])
        subscription_id = data["id"]
        units = data["included_api_calls_snapshot"]
        if (
            data["tenant_id"] != tenant_id
            or data["status"] not in ("active", "trialing")
            or start >= end
            or type(subscription_id) is not int
            or not 1 <= subscription_id <= 2**63 - 1
            or type(units) is not int
            or not 0 <= units <= 2**63 - 1
        ):
            raise ValueError("Invalid subscription period")
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise DependencyUnavailable("SUBSCRIPTIONS_UNAVAILABLE") from error
    return SubscriptionPeriod(subscription_id, units, start, end)


def fetch(service: str, path: str, not_found: str, *, headers=None) -> dict | None:
    code = f"{service}_UNAVAILABLE"
    base_url = current_app.config[f"{service}_SERVICE_URL"].rstrip("/")
    if not base_url:
        raise DependencyUnavailable(code)
    try:
        response = httpx.get(
            base_url + path,
            headers=(headers or {}) | correlation_headers(),
            timeout=current_app.config["REQUEST_TIMEOUT_SECONDS"],
        )
        data = response.json()
    except (httpx.RequestError, ValueError) as error:
        raise DependencyUnavailable(code) from error

    if isinstance(data, dict):
        if response.status_code == 200:
            return data
        problem = data.get("error")
        if (
            response.status_code == 404
            and isinstance(problem, dict)
            and problem.get("code") == not_found
        ):
            return None
    raise DependencyUnavailable(code)


def utc_datetime(value: str) -> datetime:
    if not isinstance(value, str):
        raise TypeError("Expected an ISO timestamp")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("An offset is required")
    return parsed.astimezone(UTC)
