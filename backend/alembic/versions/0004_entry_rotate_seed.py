"""entry.rotate_seed：「逐笔轮转」时这一笔从谁轮起

老账留空，照旧按序号算（core/rotate）。

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-23
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0004"
down_revision: Union[str, Sequence[str], None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("entry", sa.Column("rotate_seed", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("entry", "rotate_seed")
