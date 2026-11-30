import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ExcludeConstraint

revision = "0001"
down_revision = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.create_table(
        "plans",
        sa.Column("code", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("included_api_calls", sa.BigInteger(), nullable=False),
        sa.Column("price_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.CheckConstraint("included_api_calls >= 0", name="ck_plans_quota"),
        sa.CheckConstraint("price_minor >= 0", name="ck_plans_price"),
    )
    op.create_table(
        "subscriptions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "plan_code", sa.String(64), sa.ForeignKey("plans.code"), nullable=False
        ),
        sa.Column("included_api_calls_snapshot", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("current_period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("tenant_id > 0", name="ck_subscriptions_tenant"),
        sa.CheckConstraint(
            "included_api_calls_snapshot >= 0", name="ck_subscriptions_quota"
        ),
        sa.CheckConstraint(
            "status IN ('trialing', 'active', 'past_due', 'cancelled', 'expired')",
            name="ck_subscriptions_status",
        ),
        sa.CheckConstraint(
            "current_period_start < current_period_end", name="ck_subscriptions_period"
        ),
        ExcludeConstraint(
            ("tenant_id", "="),
            (
                sa.text("tstzrange(current_period_start, current_period_end, '[)')"),
                "&&",
            ),
            name="ex_subscriptions_tenant_period",
            using="gist",
        ),
    )


def downgrade():
    op.drop_table("subscriptions")
    op.drop_table("plans")
