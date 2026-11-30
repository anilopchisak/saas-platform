import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import httpx
import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("SAAS_RUN_INTEGRATION") != "1",
    reason="requires running Compose with PostgreSQL",
)
TENANTS = os.getenv("TEST_TENANTS_URL", "http://127.0.0.1:8001")
SUBSCRIPTIONS = os.getenv("TEST_SUBSCRIPTIONS_URL", "http://127.0.0.1:8002")
USAGE = os.getenv("TEST_USAGE_URL", "http://127.0.0.1:8003")
EVENTS = "/api/v1/usage-records"


def request(method, service, path, code, **kwargs):
    result = httpx.request(method, service + path, timeout=10, **kwargs)
    assert result.status_code == code, result.text
    return result.json()


def create_tenant():
    return request(
        "POST",
        TENANTS,
        "/api/v1/tenants",
        201,
        json={
            "tenant_slug": f"usage-{uuid4().hex}",
            "display_name": "Учебная компания",
        },
    )["id"]


def subscribe(*, headers=None):
    tenant = create_tenant()
    now = datetime.now(UTC)
    code = f"USAGE-{uuid4().hex}"
    request(
        "POST",
        SUBSCRIPTIONS,
        "/api/v1/plans",
        201,
        json={
            "code": code,
            "name": "Учебный тариф",
            "included_api_calls": 1000,
            "currency": "RUB",
            "price_minor": 0,
        },
    )
    subscription = request(
        "POST",
        SUBSCRIPTIONS,
        "/api/v1/subscriptions",
        201,
        headers=headers,
        json={
            "tenant_id": tenant,
            "plan_code": code,
            "current_period_start": (now - timedelta(days=1)).isoformat(),
            "current_period_end": (now + timedelta(days=1)).isoformat(),
        },
    )
    return tenant, subscription["id"]


def event(tenant, quantity=600):
    return {
        "usage_id": str(uuid4()),
        "tenant_id": tenant,
        "metric": "api_calls",
        "quantity": quantity,
        "occurred_at": datetime.now(UTC).isoformat(),
    }


def post(data, status):
    return request("POST", USAGE, EVENTS, status, json=data)


def summary(tenant):
    return request("GET", USAGE, f"/api/v1/tenants/{tenant}/usage-summary", 200)


def history(tenant, params=""):
    return request(
        "GET", USAGE, f"/api/v1/tenants/{tenant}/usage-records{params}", 200
    )["items"]


def test_usage_acceptance_rejection_replay_and_isolation():
    print("\n=== ACCOUNTING ===")
    tenant, subscription = subscribe()
    other, _ = subscribe()
    first = event(tenant)
    accepted = post(first, 201)
    assert accepted["used_units"] == 600
    assert accepted["remaining_units"] == 400
    print("POST 600 -> 201", accepted)

    second = post(event(tenant, 300), 201)
    assert second["used_units"] == 900
    print("POST 300 -> 201", second)
    rejected = event(tenant, 200)
    problem = post(rejected, 409)["error"]
    assert (problem["code"], problem["remaining_units"]) == ("QUOTA_EXCEEDED", 100)
    print("POST 200 -> 409", problem)
    assert post(first, 200) == accepted
    print("POST same first event -> 200; original accepted result")

    for change in ({"quantity": 601}, {"metric": "other"}, {"tenant_id": other}):
        assert post(first | change, 409)["error"]["code"] == "USAGE_ID_CONFLICT"
    print("POST same ID with changed quantity/metric/tenant -> 409 USAGE_ID_CONFLICT")
    totals = summary(tenant)
    assert (
        totals["included_units"],
        totals["used_units"],
        totals["remaining_units"],
    ) == (1000, 900, 100)
    print("GET summary -> 200", totals)
    assert len(history(tenant)) == 2
    assert len(history(tenant, "?limit=1&offset=1")) == 1
    assert history(other) == []
    assert summary(other)["remaining_units"] == 1000
    for usage_id, owner, status in (
        (first["usage_id"], tenant, 200),
        (first["usage_id"], other, 404),
        (rejected["usage_id"], tenant, 404),
    ):
        request("GET", USAGE, f"{EVENTS}/{usage_id}?tenant_id={owner}", status)
    print("Second tenant: used_units=0; first tenant's record -> 404")
    request("POST", SUBSCRIPTIONS, f"/api/v1/subscriptions/{subscription}/cancel", 200)
    assert len(history(tenant)) == 2
    assert post(first, 200) == accepted


def test_rejects_invalid_business_conditions_without_writes():
    tenant, _ = subscribe()
    no_subscription = create_tenant()
    assert (
        post(event(no_subscription), 404)["error"]["code"]
        == "ACTIVE_SUBSCRIPTION_NOT_FOUND"
    )
    assert post(event(2_147_483_647), 404)["error"]["code"] == "TENANT_NOT_FOUND"
    too_old = datetime.now(UTC) - timedelta(days=7)
    assert (
        post(event(tenant) | {"occurred_at": too_old.isoformat()}, 409)["error"]["code"]
        == "OUTSIDE_PERIOD"
    )
    assert (
        post(event(tenant) | {"metric": "unknown"}, 400)["error"]["code"]
        == "UNSUPPORTED_METRIC"
    )
    accepted = post(event(tenant, 5), 201)
    request(
        "PATCH",
        TENANTS,
        f"/api/v1/tenants/{tenant}/status",
        200,
        json={"status": "suspended"},
    )
    assert post(event(tenant), 409)["error"]["code"] == "TENANT_NOT_ACTIVE"
    assert history(tenant)[0]["usage_id"] == accepted["usage_id"]
    assert len(history(tenant)) == 1
    assert summary(tenant)["used_units"] == 5


def simultaneous(first, second):
    gate = Barrier(2)

    def send(data):
        with httpx.Client(timeout=10) as client:
            gate.wait(timeout=5)
            return client.post(USAGE + EVENTS, json=data)

    with ThreadPoolExecutor(2) as pool:
        return sorted(pool.map(send, (first, second)), key=lambda r: r.status_code)


def test_concurrent_events_do_not_exceed_quota():
    tenant, _ = subscribe()
    results = simultaneous(event(tenant), event(tenant))
    assert [item.status_code for item in results] == [201, 409]
    assert results[1].json()["error"]["code"] == "QUOTA_EXCEEDED"
    assert len(history(tenant)) == 1
    assert summary(tenant)["used_units"] == 600
    print("\n=== CONCURRENCY ===")
    print("Two different IDs, 600 units each -> HTTP 201 + 409 QUOTA_EXCEEDED")
    print("One accepted record; used_units=600; remaining_units=400")


def test_concurrent_duplicate_is_counted_once():
    tenant, _ = subscribe()
    same = event(tenant)
    results = simultaneous(same, same)
    assert [item.status_code for item in results] == [200, 201]
    assert results[0].json() == results[1].json()
    assert len(history(tenant)) == 1
    assert summary(tenant)["used_units"] == 600
    print("Two identical events -> HTTP 200 + 201; one accepted record and 600 units")
