import json
import os
import subprocess
from time import monotonic, sleep
from uuid import uuid4

import httpx
import pytest
from test_usage_postgres import (
    EVENTS,
    SUBSCRIPTIONS,
    TENANTS,
    USAGE,
    event,
    history,
    post,
    subscribe,
    summary,
)

PROJECT = os.getenv("SAAS_COMPOSE_PROJECT")
pytestmark = pytest.mark.skipif(
    os.getenv("SAAS_RUN_INTEGRATION") != "1" or not PROJECT,
    reason="requires a dedicated Compose stack and SAAS_COMPOSE_PROJECT",
)


def compose(*args):
    return subprocess.run(
        ["docker", "compose", "-p", PROJECT, *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=90,
    ).stdout


def wait_for_service(base):
    deadline = monotonic() + 20
    with httpx.Client(timeout=1) as client:
        while monotonic() < deadline:
            try:
                if client.get(base + "/health").status_code == 200:
                    return
            except httpx.RequestError:
                pass
            sleep(0.3)
    raise AssertionError(f"Service did not return to {base}")


def service_logs(service, correlation_id):
    entries = []
    for line in compose("logs", "--no-color", "--no-log-prefix", service).splitlines():
        if correlation_id not in line:
            continue
        start = line.find("{")
        if start == -1:
            continue
        entry = json.loads(line[start:])
        if entry["correlation_id"] == correlation_id:
            entries.append(entry)
    return entries


def test_correlation_flows_through_all_usage_dependencies():
    enrollment_id = f"enroll-{uuid4().hex}"
    tenant, _ = subscribe(headers={"X-Correlation-ID": enrollment_id})
    (tenant_log,) = service_logs("tenants", enrollment_id)
    (subscription_log,) = service_logs("subscriptions", enrollment_id)
    assert (tenant_log["status"], subscription_log["status"]) == (200, 201)
    correlation_id = f"usage-{uuid4().hex}"
    response = httpx.post(
        USAGE + EVENTS,
        json=event(tenant, 10),
        headers={"X-Correlation-ID": correlation_id},
        timeout=10,
    )
    assert response.status_code == 201, response.text
    assert response.headers["X-Correlation-ID"] == correlation_id
    print("\n=== CORRELATION ===")
    for service, status in (("tenants", 200), ("subscriptions", 200), ("usage", 201)):
        (entry,) = service_logs(service, correlation_id)
        assert entry["service"] == service
        assert entry["status"] == status
        print(
            f"{service}: {entry['method']} {entry['route']} -> {status} ({correlation_id})"
        )


@pytest.mark.parametrize(
    ("dependency", "base"), [("tenants", TENANTS), ("subscriptions", SUBSCRIPTIONS)]
)
def test_unavailable_dependency_preserves_usage(dependency, base):
    tenant, _ = subscribe()
    post(event(tenant, 10), 201)
    correlation_id = f"failure-{uuid4().hex}"
    compose("stop", dependency)
    try:
        response = httpx.post(
            USAGE + EVENTS,
            json=event(tenant, 25),
            headers={"X-Correlation-ID": correlation_id},
            timeout=10,
        )
        assert response.status_code == 503, response.text
        expected_code = dependency.upper() + "_UNAVAILABLE"
        assert response.json()["error"]["code"] == expected_code
        assert response.headers["X-Correlation-ID"] == correlation_id
        assert len(history(tenant)) == 1
        (logged,) = service_logs("usage", correlation_id)
        assert (logged["dependency"], logged["error_code"], logged["status"]) == (
            dependency,
            expected_code,
            503,
        )
    finally:
        compose("start", dependency)
        wait_for_service(base)

    assert summary(tenant)["used_units"] == 10
    print(
        f"{dependency} unavailable -> HTTP 503 {expected_code}; after recovery used_units=10"
    )


def test_database_roles_only_connect_to_their_database():
    sql = """
        SELECT r.name, d.name, has_database_privilege(r.name, d.name, 'CONNECT')
        FROM (VALUES ('tenants'), ('subscriptions'), ('usage')) AS r(name)
        CROSS JOIN (VALUES ('tenants_db'), ('subscriptions_db'), ('usage_db')) AS d(name)
        ORDER BY r.name, d.name
    """
    result = compose(
        "exec",
        "-T",
        "postgres",
        "psql",
        "-U",
        "postgres",
        "-d",
        "postgres",
        "-At",
        "-c",
        sql,
    )
    permissions = [line.split("|") for line in result.splitlines()]
    assert len(permissions) == 9
    assert all(
        allowed == ("t" if db == f"{role}_db" else "f")
        for role, db, allowed in permissions
    )
    print("\n=== DATABASE ROLES ===")
    print(result, end="")


def test_limits_and_internal_endpoint_access():
    tenant, _ = subscribe()
    oversized = httpx.post(
        USAGE + EVENTS, json={"padding": " " * (16 * 1024)}, timeout=10
    )
    assert oversized.status_code == 413
    invalid_page = httpx.get(
        USAGE + f"/api/v1/tenants/{tenant}/usage-records?limit=101", timeout=10
    )
    assert invalid_page.status_code == 400
    missing_token = httpx.get(
        SUBSCRIPTIONS + f"/internal/v1/tenants/{tenant}/active-subscription", timeout=10
    )
    assert missing_token.status_code == 401
    assert history(tenant) == []
    print("\n=== LIMITS ===")
    print("Oversized request -> 413; limit=101 -> 400; missing service token -> 401")


def test_usage_survives_container_restart():
    tenant, _ = subscribe()
    saved = post(event(tenant, 30), 201)
    compose("restart", "postgres", "tenants", "subscriptions", "usage")
    for base in (TENANTS, SUBSCRIPTIONS, USAGE):
        wait_for_service(base)
    assert summary(tenant)["used_units"] == 30
    (record,) = history(tenant)
    assert record["usage_id"] == saved["usage_id"]
    print("\n=== RESTART ===")
    print(
        "PostgreSQL and all HTTP services restarted; usage record and used_units=30 preserved"
    )
