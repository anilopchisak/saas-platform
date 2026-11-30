import pytest

from tenants import create_app, db

TENANTS = "/api/v1/tenants"
CONFIG = {"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://"}
PAYLOAD = {"tenant_slug": "company-test-001", "display_name": "Учебная компания"}


@pytest.fixture
def client():
    app = create_app(CONFIG)
    with app.app_context():
        db.create_all()
    return app.test_client()


@pytest.fixture
def tenant(client):
    return client.post(TENANTS, json=PAYLOAD).json


def test_create_tenant(client):
    response = client.post(TENANTS, json=PAYLOAD)
    assert response.status_code == 201
    assert response.json == PAYLOAD | {"id": 1, "status": "active"}


def test_list_tenants(client, tenant):
    assert client.get(TENANTS).json == {"items": [tenant]}


def test_get_tenant(client, tenant):
    assert client.get(f"{TENANTS}/{tenant['id']}").json == tenant


def test_missing_tenant(client):
    assert client.get(f"{TENANTS}/999").status_code == 404


def test_duplicate_slug_keeps_one_tenant(client, tenant):
    response = client.post(TENANTS, json=PAYLOAD)
    assert response.status_code == 409
    assert response.json["error"]["code"] == "TENANT_SLUG_CONFLICT"
    assert client.get(TENANTS).json == {"items": [tenant]}


def test_suspend_reactivate_and_close(client, tenant):
    url = f"{TENANTS}/{tenant['id']}"
    for status in ("suspended", "active", "closed"):
        response = client.patch(f"{url}/status", json={"status": status})
        assert response.status_code == 200
        assert client.get(url).json["status"] == status


def test_unknown_status_leaves_tenant_active(client, tenant):
    url = f"{TENANTS}/{tenant['id']}"
    response = client.patch(f"{url}/status", json={"status": "unknown"})
    assert response.status_code == 400
    assert client.get(url).json["status"] == "active"


@pytest.mark.parametrize(
    "payload", [[], {"tenant_slug": " "}, PAYLOAD | {"status": []}]
)
def test_invalid_creation(client, payload):
    assert client.post(TENANTS, json=payload).status_code == 400
