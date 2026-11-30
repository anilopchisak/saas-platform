from sqlalchemy import CheckConstraint, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from . import db

STATUSES = frozenset({"active", "suspended", "closed"})


class Tenant(db.Model):
    __tablename__ = "tenants"
    __table_args__ = (
        UniqueConstraint("tenant_slug", name="uq_tenants_slug"),
        CheckConstraint(
            "status IN ('active', 'suspended', 'closed')", name="ck_tenants_status"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_slug: Mapped[str] = mapped_column(String(100))
    display_name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="active")

    def to_dict(self):
        return {
            "id": self.id,
            "tenant_slug": self.tenant_slug,
            "display_name": self.display_name,
            "status": self.status,
        }
