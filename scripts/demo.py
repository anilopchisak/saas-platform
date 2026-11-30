"""Run the lab scenario against a local stack with synthetic data."""

import argparse
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenants-url", default="http://127.0.0.1:8001")
    parser.add_argument("--subscriptions-url", default="http://127.0.0.1:8002")
    parser.add_argument("--usage-url", default="http://127.0.0.1:8003")
    args = parser.parse_args()

    with httpx.Client(timeout=10) as client:
        run(client, args.tenants_url, args.subscriptions_url, args.usage_url)


def run(client, tenants, subscriptions, usage):
    def request(method, url, expected, **kwargs):
        response = client.request(method, url, **kwargs)
        if response.status_code != expected:
            raise RuntimeError(
                f"{method} {url}: expected {expected}, received {response.text}"
            )
        return response

    for name, base in (
        ("Tenants", tenants),
        ("Subscriptions", subscriptions),
        ("Usage", usage),
    ):
        request("GET", base + "/health", 200)
        print(f"{name} /health -> HTTP 200")

    suffix = uuid4().hex[:12]
    now = datetime.now(UTC)
    code = f"DEMO-{suffix.upper()}"
    request(
        "POST",
        subscriptions + "/api/v1/plans",
        201,
        json={
            "code": code,
            "name": "Учебный тариф",
            "included_api_calls": 1000,
            "price_minor": 0,
            "currency": "RUB",
        },
    )
    print(f"Plan {code}: quota=1000")

    def enroll(label):
        tenant = request(
            "POST",
            tenants + "/api/v1/tenants",
            201,
            json={
                "tenant_slug": f"demo-{label}-{suffix}",
                "display_name": f"Учебная организация {label}",
            },
        ).json()
        request(
            "POST",
            subscriptions + "/api/v1/subscriptions",
            201,
            json={
                "tenant_id": tenant["id"],
                "plan_code": code,
                "current_period_start": (now - timedelta(days=1)).isoformat(),
                "current_period_end": (now + timedelta(days=1)).isoformat(),
            },
        )
        return tenant["id"]

    first_tenant = enroll("A")
    second_tenant = enroll("B")
    events = usage + "/api/v1/usage-records"

    def event(quantity):
        return {
            "usage_id": str(uuid4()),
            "tenant_id": first_tenant,
            "metric": "api_calls",
            "quantity": quantity,
            "occurred_at": now.isoformat(),
        }

    first = event(600)
    headers = {"X-Correlation-ID": f"demo-{suffix}"}
    response = request("POST", events, 201, json=first, headers=headers)
    saved = response.json()
    if response.headers["X-Correlation-ID"] != headers["X-Correlation-ID"]:
        raise RuntimeError("Usage returned a different correlation ID")
    print(f"POST 600 -> HTTP 201; remaining_units={saved['remaining_units']}")
    print(f"X-Correlation-ID: {response.headers['X-Correlation-ID']}")
    response = request("POST", events, 201, json=event(300)).json()
    print(f"POST 300 -> HTTP 201; remaining_units={response['remaining_units']}")
    problem = request("POST", events, 409, json=event(200)).json()["error"]
    if problem["code"] != "QUOTA_EXCEEDED":
        raise RuntimeError(f"Unexpected error: {problem['code']}")
    print(f"POST 200 -> HTTP 409 {problem['code']}")
    replay = request("POST", events, 200, json=first).json()
    if replay != saved:
        raise RuntimeError("Replay returned a different result")
    print("Replay of first event -> HTTP 200; original result")

    for tenant, expected in ((first_tenant, (900, 100)), (second_tenant, (0, 1000))):
        totals = request(
            "GET", usage + f"/api/v1/tenants/{tenant}/usage-summary", 200
        ).json()
        used, remaining = totals["used_units"], totals["remaining_units"]
        if (used, remaining) != expected:
            raise RuntimeError(
                f"Unexpected totals for tenant {tenant}: {used}, {remaining}"
            )
        print(f"Tenant {tenant}: used_units={used}, remaining_units={remaining}")


if __name__ == "__main__":
    main()
