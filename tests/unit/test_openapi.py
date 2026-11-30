import re

import pytest

from subscriptions import create_app as create_subscriptions
from tenants import create_app as create_tenants
from usage import create_app as create_usage

OPERATIONS = {"get", "post", "patch"}


@pytest.mark.parametrize(
    "create_app", [create_tenants, create_subscriptions, create_usage]
)
def test_swagger_documents_every_api_route(create_app):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://"})
    with app.test_client() as client:
        response = client.get("/openapi.json", buffered=True)
        assert response.status_code == 200
        spec = response.json
        assert spec["openapi"] == "3.0.3"
        assert spec["servers"] == [{"url": "/"}]

        actual = {
            (re.sub(r"<(?:[^:>]+:)?([^>]+)>", r"{\1}", route.rule), method.lower())
            for route in app.url_map.iter_rules()
            if route.endpoint.startswith("api.")
            for method in route.methods
            if method.lower() in OPERATIONS
        }
        documented = {
            (path, method)
            for path, operations in spec["paths"].items()
            for method in operations
            if method in OPERATIONS
        }
        assert documented == actual

        ui = client.get("/docs/", buffered=True)
        assert ui.status_code == 200
        assert b"/openapi.json" in ui.data
        script = re.search(rb'src="([^"]+swagger-ui-bundle\.js)"', ui.data)
        assert script is not None
        assert client.get(script[1].decode(), buffered=True).status_code == 200


def test_openapi_marks_internal_subscription_route_as_token_protected():
    app = create_subscriptions(
        {"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://"}
    )
    with app.test_client() as client:
        spec = client.get("/openapi.json", buffered=True).json
        scheme = spec["components"]["securitySchemes"]["InternalToken"]
        assert (scheme["type"], scheme["in"], scheme["name"]) == (
            "apiKey",
            "header",
            "X-Internal-Token",
        )
        path = "/internal/v1/tenants/{tenant_id}/active-subscription"
        assert spec["paths"][path]["get"]["security"] == [{"InternalToken": []}]
        assert client.get(path.format(tenant_id=1)).status_code == 401
