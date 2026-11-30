from flask import Blueprint, request
from sqlalchemy.exc import IntegrityError

from . import db
from .models import STATUSES, Tenant

api = Blueprint("api", __name__)


@api.get("/health")
def health():
    return {"status": "ok"}


@api.get("/api/v1/tenants")
def list_tenants():
    tenants = db.session.scalars(db.select(Tenant).order_by(Tenant.id))
    return {"items": [tenant.to_dict() for tenant in tenants]}


@api.post("/api/v1/tenants")
def create_tenant():
    payload = request.get_json()
    if not isinstance(payload, dict):
        return invalid_input("Expected a JSON object.")

    slug = payload.get("tenant_slug")
    name = payload.get("display_name")
    status = payload.get("status", "active")
    if not isinstance(slug, str) or not 1 <= len(slug.strip()) <= 100:
        return invalid_input("tenant_slug must contain 1 to 100 characters.")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 200:
        return invalid_input("display_name must contain 1 to 200 characters.")
    if not isinstance(status, str) or status not in STATUSES:
        return invalid_input("status must be active, suspended or closed.")

    tenant = Tenant(tenant_slug=slug.strip(), display_name=name.strip(), status=status)
    db.session.add(tenant)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        if db.session.scalar(
            db.select(Tenant.id).filter_by(tenant_slug=tenant.tenant_slug)
        ):
            return {
                "error": {
                    "code": "TENANT_SLUG_CONFLICT",
                    "message": "Slug already exists.",
                }
            }, 409
        raise

    return tenant.to_dict(), 201


@api.get("/api/v1/tenants/<int:tenant_id>")
def get_tenant(tenant_id):
    return db.get_or_404(Tenant, tenant_id).to_dict()


@api.patch("/api/v1/tenants/<int:tenant_id>/status")
def update_status(tenant_id):
    tenant = db.get_or_404(Tenant, tenant_id)
    payload = request.get_json()
    status = payload.get("status") if isinstance(payload, dict) else None
    if not isinstance(status, str) or status not in STATUSES:
        return invalid_input("status must be active, suspended or closed.")

    tenant.status = status
    db.session.commit()
    return tenant.to_dict()


def invalid_input(message):
    return {"error": {"code": "INVALID_INPUT", "message": message}}, 400
