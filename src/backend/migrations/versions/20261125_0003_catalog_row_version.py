"""row_version cho movies, cinemas, auditoriums

Task 2.1/2.2: admin sửa phim, rạp, phòng và sơ đồ ghế bằng PATCH/PUT có khoá lạc quan
(SPEC mục 3.1). Bản ghi đã có nhận row_version = 1.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-25 10:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0003'
down_revision: Union[str, None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ('movies', 'cinemas', 'auditoriums')


def upgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table) as batch_op:
            batch_op.add_column(
                sa.Column('row_version', sa.Integer(), nullable=False, server_default=sa.text('1'))
            )


def downgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table) as batch_op:
            batch_op.drop_column('row_version')
