"""Add nullable device_id column to transactions for per-teller/ATM auditing.

Revision ID: 0002_add_device_id
Revises: 0001_initial_schema
Create Date: 2026-12-19 08:25:00+00:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_add_device_id"
down_revision: Union[str, Sequence[str], None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("transactions", sa.Column("device_id", sa.String(length=32), nullable=True))
    op.create_index("ix_transactions_device_id", "transactions", ["device_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_transactions_device_id", table_name="transactions")
    op.drop_column("transactions", "device_id")
