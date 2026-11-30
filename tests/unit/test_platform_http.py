import json
from uuid import UUID

import pytest
from flask import Flask, request

from platform_http import (
    CORRELATION_HEADER,
    configure_http,
    correlation_headers,
    mark_dependency_failure,
)


@pytest.fixture
def app():
    instance = Flask("test-service")
    configure_http(instance)

    @instance.post("/test/<int:item>")
    def sample(item):
        request.get_json()
        mark_dependency_failure("tenants", "TENANTS_UNAVAILABLE")
        return correlation_headers(), 503

    return instance


def test_response_and_log_share_id_and_omit_raw_data(app, caplog):
    response = app.test_client().post(
        "/test/1?private=secret-query",
        headers={CORRELATION_HEADER: "Demo-1", "X-Internal-Token": "secret-token"},
        json={"private": "secret-body"},
    )
    assert response.headers[CORRELATION_HEADER] == "Demo-1"
    assert response.json == {CORRELATION_HEADER: "Demo-1"}
    fields = json.loads(caplog.records[-1].getMessage())
    assert fields == {
        "service": "test-service",
        "correlation_id": "Demo-1",
        "method": "POST",
        "route": "/test/<int:item>",
        "duration_ms": fields["duration_ms"],
        "status": 503,
        "dependency": "tenants",
        "error_code": "TENANTS_UNAVAILABLE",
    }
    assert fields["duration_ms"] >= 0
    assert "secret" not in caplog.text


@pytest.mark.parametrize("provided", ["", "invalid id", "a" * 65])
def test_missing_or_invalid_id_is_replaced_even_for_404(app, provided):
    response = app.test_client().get("/unknown", headers={CORRELATION_HEADER: provided})
    assert response.status_code == 404
    assert UUID(response.headers[CORRELATION_HEADER]).version == 4
