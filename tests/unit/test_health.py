import pytest

import subscriptions
import tenants
import usage


@pytest.mark.parametrize("service", [tenants, subscriptions, usage])
def test_health(service):
    app = service.create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://"})
    response = app.test_client().get("/health")
    assert response.status_code == 200
    assert response.json == {"status": "ok"}
