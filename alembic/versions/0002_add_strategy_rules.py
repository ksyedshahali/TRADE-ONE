"""Add BuyRule and SellRule columns and widen StrategyName on UserStrategies.

Revision ID: 0002_strategy_rules
Revises: 0001_initial
Create Date: 2026-11-26
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_strategy_rules"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("UserStrategies") as batch_op:
        batch_op.add_column(sa.Column("BuyRule", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("SellRule", sa.Text(), nullable=True))
        batch_op.alter_column(
            "StrategyName",
            existing_type=sa.String(length=50),
            type_=sa.String(length=120),
            existing_nullable=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("UserStrategies") as batch_op:
        batch_op.alter_column(
            "StrategyName",
            existing_type=sa.String(length=120),
            type_=sa.String(length=50),
            existing_nullable=False,
        )
        batch_op.drop_column("SellRule")
        batch_op.drop_column("BuyRule")
