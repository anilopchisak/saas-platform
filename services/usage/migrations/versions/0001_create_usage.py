import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    op.create_table(
        "usage_counters",
        sa.Column("tenant_id", sa.BigInteger(), primary_key=True),
        sa.Column("subscription_id", sa.BigInteger(), primary_key=True),
        sa.Column("period_start", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("metric", sa.String(32), primary_key=True),
        sa.Column("used_units", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("used_units >= 0", name="ck_usage_counters_units"),
    )
    op.create_table(
        "usage_records",
        sa.Column("usage_id", sa.Uuid(as_uuid=False), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("subscription_id", sa.BigInteger(), nullable=False),
        sa.Column("metric", sa.String(32), nullable=False),
        sa.Column("quantity", sa.BigInteger(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("included_units", sa.BigInteger(), nullable=False),
        sa.Column("used_units", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_usage_records_quantity"),
        sa.CheckConstraint(
            "used_units BETWEEN 0 AND included_units", name="ck_usage_records_units"
        ),
    )
    op.create_index(
        "ix_usage_records_tenant_history",
        "usage_records",
        ["tenant_id", "occurred_at", "usage_id"],
    )


def downgrade():
    op.drop_table("usage_records")
    op.drop_table("usage_counters")
