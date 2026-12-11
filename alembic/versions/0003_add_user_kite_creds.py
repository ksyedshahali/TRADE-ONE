"""Add per-user encrypted Kite API credentials and auto-trade settings to Users.

Revision ID: 0003_user_kite_creds
Revises: 0002_strategy_rules
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa

revision = "0003_user_kite_creds"
down_revision = "0002_strategy_rules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("Users") as batch_op:
        batch_op.add_column(sa.Column("KiteApiKeyEncrypted", sa.String(length=512), nullable=True))
        batch_op.add_column(sa.Column("KiteApiSecretEncrypted", sa.String(length=512), nullable=True))
        batch_op.add_column(
            sa.Column("AutoTradeEnabled", sa.Boolean(), nullable=True, server_default=sa.false())
        )
        batch_op.add_column(
            sa.Column("AutoTradeMode", sa.String(length=20), nullable=True, server_default="PAPER")
        )


def downgrade() -> None:
    with op.batch_alter_table("Users") as batch_op:
        batch_op.drop_column("AutoTradeMode")
        batch_op.drop_column("AutoTradeEnabled")
        batch_op.drop_column("KiteApiSecretEncrypted")
        batch_op.drop_column("KiteApiKeyEncrypted")
