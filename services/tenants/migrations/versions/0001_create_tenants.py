import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    op.create_table(
        "tenants",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_slug", sa.String(100), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.UniqueConstraint("tenant_slug", name="uq_tenants_slug"),
        sa.CheckConstraint(
            "status IN ('active', 'suspended', 'closed')", name="ck_tenants_status"
        ),
    )


def downgrade():
    op.drop_table("tenants")
