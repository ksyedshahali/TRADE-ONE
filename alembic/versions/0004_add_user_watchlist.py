"""Add per-user watchlist, strategy selection, and market columns to Users.

Revision ID: 0004_user_watchlist
Revises: 0003_user_kite_creds
Create Date: 2026-12-12
"""
from alembic import op
import sqlalchemy as sa

revision = "0004_user_watchlist"
down_revision = "0003_user_kite_creds"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("Users") as batch_op:
        batch_op.add_column(sa.Column("AutoTradeWatchlist", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("AutoTradeStrategyID", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("AutoTradeMarket", sa.String(length=20), nullable=True, server_default="NSE")
        )
        batch_op.add_column(sa.Column("LastWatchlistScanAt", sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column("LastWatchlistScanJson", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("Users") as batch_op:
        batch_op.drop_column("LastWatchlistScanJson")
        batch_op.drop_column("LastWatchlistScanAt")
        batch_op.drop_column("AutoTradeMarket")
        batch_op.drop_column("AutoTradeStrategyID")
        batch_op.drop_column("AutoTradeWatchlist")
