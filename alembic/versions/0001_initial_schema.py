"""Initial normalized Trade One schema with UserID foreign keys and numeric ledger columns.

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-20
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "Users",
        sa.Column("UserID", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("FirstName", sa.String(50), nullable=True),
        sa.Column("LastName", sa.String(50), nullable=True),
        sa.Column("DOB", sa.String(20), nullable=True),
        sa.Column("Email", sa.String(100), nullable=True),
        sa.Column("Username", sa.String(50), nullable=False),
        sa.Column("PasswordHash", sa.String(255), nullable=False),
        sa.Column("Role", sa.String(20), nullable=False, server_default="user"),
        sa.Column("KiteAccessTokenEncrypted", sa.String(512), nullable=True),
        sa.Column("CreatedAt", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_users_username", "Users", ["Username"], unique=True)
    op.create_index("ix_users_email", "Users", ["Email"], unique=True)

    op.create_table(
        "UserStrategies",
        sa.Column("StrategyID", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("UserID", sa.Integer(), sa.ForeignKey("Users.UserID", ondelete="CASCADE"), nullable=False),
        sa.Column("Ticker", sa.String(50), nullable=False),
        sa.Column("StrategyName", sa.String(50), nullable=False),
        sa.Column("CreatedAt", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_user_strategies_user_ticker", "UserStrategies", ["UserID", "Ticker"])

    op.create_table(
        "TradeLogs",
        sa.Column("TradeID", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("UserID", sa.Integer(), sa.ForeignKey("Users.UserID", ondelete="CASCADE"), nullable=False),
        sa.Column("BrokerOrderID", sa.String(100), nullable=True),
        sa.Column("Ticker", sa.String(50), nullable=False),
        sa.Column("EntryDate", sa.String(20), nullable=True),
        sa.Column("EntryPrice", sa.Float(), nullable=True),
        sa.Column("ExitDate", sa.String(20), nullable=True),
        sa.Column("ExitPrice", sa.Float(), nullable=True),
        sa.Column("PnL", sa.Float(), nullable=True),
        sa.Column("BarsHeld", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("OrderStatus", sa.String(50), nullable=True),
        sa.Column("Status", sa.String(50), nullable=True),
        sa.Column("CreatedAt", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_trade_logs_user_created", "TradeLogs", ["UserID", "CreatedAt"])
    op.create_index("ix_trade_logs_broker_order", "TradeLogs", ["BrokerOrderID"])


def downgrade() -> None:
    op.drop_table("TradeLogs")
    op.drop_table("UserStrategies")
    op.drop_table("Users")
