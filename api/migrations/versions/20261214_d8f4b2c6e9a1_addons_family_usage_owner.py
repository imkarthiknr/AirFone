"""data add-ons, family plans and who used what

Revision ID: d8f4b2c6e9a1
Revises: c5e2a9d7f1b8
Create Date: 2026-12-14 16:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d8f4b2c6e9a1"
down_revision: str | Sequence[str] | None = "c5e2a9d7f1b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("plans") as batch_op:
        batch_op.add_column(
            sa.Column("family_members", sa.Integer(), server_default="0", nullable=False)
        )

    with op.batch_alter_table("usage_events") as batch_op:
        batch_op.add_column(
            sa.Column("addon_amount", sa.Integer(), server_default="0", nullable=False)
        )
        batch_op.add_column(sa.Column("customer_id", sa.Integer(), nullable=True))
        batch_op.create_index("ix_usage_events_customer_id", ["customer_id"])
        batch_op.create_foreign_key(
            "fk_usage_events_customer_id",
            "customers",
            ["customer_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_table(
        "addon_packs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("data_mb", sa.Integer(), nullable=False),
        sa.Column("price", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )

    op.create_table(
        "addon_purchases",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("invoice_no", sa.String(length=24), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("bill_id", sa.Integer(), nullable=False),
        sa.Column("addon_id", sa.Integer(), nullable=True),
        sa.Column("payment_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("data_mb", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["bill_id"], ["bills.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["addon_id"], ["addon_packs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["payment_id"], ["payments.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invoice_no"),
    )
    op.create_index("ix_addon_purchases_customer_id", "addon_purchases", ["customer_id"])
    op.create_index("ix_addon_purchases_bill_id", "addon_purchases", ["bill_id"])

    op.create_table(
        "family_members",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "invited_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["owner_id"], ["customers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["member_id"], ["customers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("member_id"),
    )
    op.create_index("ix_family_members_owner_id", "family_members", ["owner_id"])


def downgrade() -> None:
    op.drop_index("ix_family_members_owner_id", table_name="family_members")
    op.drop_table("family_members")
    op.drop_index("ix_addon_purchases_bill_id", table_name="addon_purchases")
    op.drop_index("ix_addon_purchases_customer_id", table_name="addon_purchases")
    op.drop_table("addon_purchases")
    op.drop_table("addon_packs")
    with op.batch_alter_table("usage_events") as batch_op:
        batch_op.drop_constraint("fk_usage_events_customer_id", type_="foreignkey")
        batch_op.drop_index("ix_usage_events_customer_id")
        batch_op.drop_column("customer_id")
        batch_op.drop_column("addon_amount")
    with op.batch_alter_table("plans") as batch_op:
        batch_op.drop_column("family_members")
