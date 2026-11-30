from datetime import UTC, datetime, timedelta

import pytest

from subscriptions import create_app, db
from subscriptions.clients import TenantsUnavailable
from subscriptions.models import Plan

PLANS = "/api/v1/plans"
SUBSCRIPTIONS = "/api/v1/subscriptions"
INTERNAL = "/internal/v1/tenants/1/active-subscription"
TOKEN = {"X-Internal-Token": "test-token"}


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(
        "subscriptions.routes.tenant_exists", lambda tenant_id: tenant_id == 1
    )
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "SUBSCRIPTIONS_INTERNAL_TOKEN": TOKEN["X-Internal-Token"],
        }
    )
    with app.app_context():
        db.create_all()
    return app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def plan(client):
    data = {
        "code": "TEAM-TEST",
        "name": "Учебный тариф",
        "included_api_calls": 1000,
        "price_minor": 199000,
        "currency": "RUB",
    }
    response = client.post(PLANS, json=data)
    assert response.status_code == 201
    assert response.json == data
    return data


@pytest.fixture
def payload(plan):
    now = datetime.now(UTC)
    return {
        "tenant_id": 1,
        "plan_code": plan["code"],
        "status": "active",
        "current_period_start": (now - timedelta(days=1)).isoformat(),
        "current_period_end": (now + timedelta(days=1)).isoformat(),
    }


def test_plan_round_trip_and_duplicate(client, plan):
    assert client.get(f"{PLANS}/{plan['code']}").json == plan
    assert client.post(PLANS, json=plan).status_code == 409
    assert client.get(f"{PLANS}/UNKNOWN").status_code == 404


def test_plan_rejects_invalid_numeric_fields(client, plan):
    assert (
        client.post(PLANS, json=plan | {"included_api_calls": True}).status_code == 400
    )
    assert client.post(PLANS, json=plan | {"price_minor": -1}).status_code == 400


def test_snapshot_stays_after_plan_changes(app, client, payload):
    response = client.post(SUBSCRIPTIONS, json=payload)
    assert response.status_code == 201
    saved = response.json
    assert saved["included_api_calls_snapshot"] == 1000
    assert saved["current_period_start"].endswith("Z")

    with app.app_context():
        db.session.get(Plan, payload["plan_code"]).included_api_calls = 2000
        db.session.commit()

    assert (
        client.get(f"{PLANS}/{payload['plan_code']}").json["included_api_calls"] == 2000
    )
    assert client.get(f"{SUBSCRIPTIONS}/{saved['id']}").json == saved
    assert client.get(INTERNAL, headers=TOKEN).json == saved


def test_cancel_is_idempotent_and_removes_active_subscription(client, payload):
    saved = client.post(SUBSCRIPTIONS, json=payload).json
    url = f"{SUBSCRIPTIONS}/{saved['id']}/cancel"
    response = client.post(url)
    assert response.status_code == 200
    assert response.json["status"] == "cancelled"
    assert client.post(url).json == response.json
    assert client.get(INTERNAL, headers=TOKEN).status_code == 404


def test_internal_route_requires_token(client, payload):
    assert client.post(SUBSCRIPTIONS, json=payload).status_code == 201
    assert client.get(INTERNAL).status_code == 401
    assert (
        client.get(INTERNAL, headers={"X-Internal-Token": "wrong"}).status_code == 401
    )
    assert client.get(INTERNAL, headers=TOKEN).status_code == 200


@pytest.mark.parametrize(
    ("start_offset", "end_offset", "status", "expected"),
    [
        (-1, 1, "trialing", 200),
        (-1, 1, "past_due", 404),
        (-1, 1, "expired", 404),
        (-1, 1, "cancelled", 404),
        (1, 2, "active", 404),
        (-2, -1, "active", 404),
    ],
)
def test_internal_lookup_filters_period_and_status(
    client, payload, start_offset, end_offset, status, expected
):
    now = datetime.now(UTC)
    response = client.post(
        SUBSCRIPTIONS,
        json=payload
        | {
            "status": status,
            "current_period_start": (now + timedelta(days=start_offset)).isoformat(),
            "current_period_end": (now + timedelta(days=end_offset)).isoformat(),
        },
    )
    assert response.status_code == 201
    if end_offset < 0:
        assert response.json["status"] == "expired"
    assert client.get(INTERNAL, headers=TOKEN).status_code == expected


def test_invalid_period_and_unknown_links(client, payload):
    assert (
        client.post(
            SUBSCRIPTIONS,
            json=payload | {"current_period_end": payload["current_period_start"]},
        ).status_code
        == 400
    )
    assert (
        client.post(
            SUBSCRIPTIONS, json=payload | {"current_period_end": "2027-01-01T01:00:00"}
        ).status_code
        == 400
    )
    assert (
        client.post(SUBSCRIPTIONS, json=payload | {"status": "unknown"}).status_code
        == 400
    )
    assert (
        client.post(SUBSCRIPTIONS, json=payload | {"tenant_id": 999}).json["error"][
            "code"
        ]
        == "TENANT_NOT_FOUND"
    )
    assert (
        client.post(SUBSCRIPTIONS, json=payload | {"plan_code": "UNKNOWN"}).json[
            "error"
        ]["code"]
        == "PLAN_NOT_FOUND"
    )
    assert client.post(f"{SUBSCRIPTIONS}/999/cancel").status_code == 404


def test_tenants_service_unavailable(client, payload, monkeypatch):
    def unavailable(_):
        raise TenantsUnavailable

    monkeypatch.setattr("subscriptions.routes.tenant_exists", unavailable)
    response = client.post(SUBSCRIPTIONS, json=payload)
    assert response.status_code == 503
    assert client.get(INTERNAL, headers=TOKEN).status_code == 404
