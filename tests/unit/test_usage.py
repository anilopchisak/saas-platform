from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest

from usage import create_app
from usage.clients import DependencyUnavailable, active_period, tenant_status

EVENTS = "/api/v1/usage-records"


@pytest.fixture
def app():
    return create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "TENANTS_SERVICE_URL": "http://tenants",
            "SUBSCRIPTIONS_SERVICE_URL": "http://subscriptions",
            "SUBSCRIPTIONS_INTERNAL_TOKEN": "test-token",
        }
    )


@pytest.fixture
def event():
    return {
        "usage_id": str(uuid4()),
        "tenant_id": 1,
        "metric": "api_calls",
        "quantity": 1,
        "occurred_at": datetime.now(UTC).isoformat(),
    }


@pytest.mark.parametrize(
    "patch",
    [
        {"usage_id": "bad"},
        {"quantity": True},
        {"quantity": 0},
        {"tenant_id": -1},
        {"occurred_at": "2026-11-01T00:00:00"},
    ],
)
def test_invalid_event(app, event, patch):
    response = app.test_client().post(EVENTS, json=event | patch)
    assert response.status_code == 400
    assert response.json["error"]["code"] == "INVALID_INPUT"


def test_post_passes_normalized_event_to_service(app, event, monkeypatch):
    def accept(value):
        assert value.usage_id == event["usage_id"]
        assert value.occurred_at.tzinfo == UTC
        return {"status": "accepted"}, 201

    monkeypatch.setattr("usage.routes.accept_event", accept)
    assert app.test_client().post(EVENTS, json=event).status_code == 201


@pytest.mark.parametrize("service", ["TENANTS", "SUBSCRIPTIONS"])
def test_dependency_failure_becomes_503(app, event, monkeypatch, service):
    def unavailable(_):
        raise DependencyUnavailable(f"{service}_UNAVAILABLE")

    monkeypatch.setattr("usage.routes.accept_event", unavailable)
    response = app.test_client().post(EVENTS, json=event)
    assert response.status_code == 503
    assert response.json["error"]["code"] == f"{service}_UNAVAILABLE"


def test_history_rejects_excessive_limit_and_record_requires_tenant(app):
    client = app.test_client()
    assert client.get("/api/v1/tenants/1/usage-records?limit=101").status_code == 400
    assert client.get(f"{EVENTS}/{uuid4()}").status_code == 400


def test_lookup_passes_token_timeout_and_contract(app, monkeypatch):
    now = datetime.now(UTC)

    def response(url, *, headers, timeout):
        assert url == "http://subscriptions/internal/v1/tenants/1/active-subscription"
        assert headers == {"X-Internal-Token": "test-token"}
        assert timeout > 0
        return httpx.Response(
            200,
            json={
                "tenant_id": 1,
                "id": 2,
                "status": "trialing",
                "included_api_calls_snapshot": 1000,
                "current_period_start": now.isoformat(),
                "current_period_end": (now + timedelta(days=1)).isoformat(),
            },
        )

    monkeypatch.setattr(httpx, "get", response)
    with app.app_context():
        period = active_period(1)
    assert (period.subscription_id, period.included_units, period.start) == (
        2,
        1000,
        now,
    )


@pytest.mark.parametrize(
    ("status", "payload", "expected"),
    [
        (404, {"error": {"code": "NOT_FOUND"}}, None),
        (200, {"status": "suspended"}, "suspended"),
    ],
)
def test_tenant_response(app, monkeypatch, status, payload, expected):
    monkeypatch.setattr(
        httpx, "get", lambda *args, **kwargs: httpx.Response(status, json=payload)
    )
    with app.app_context():
        assert tenant_status(1) == expected


def test_http_timeout_becomes_dependency_failure(app, monkeypatch):
    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(httpx, "get", timeout)
    with (
        app.app_context(),
        pytest.raises(DependencyUnavailable, match="TENANTS_UNAVAILABLE"),
    ):
        tenant_status(1)
