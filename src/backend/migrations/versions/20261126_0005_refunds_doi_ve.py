"""refunds, tickets.exchanged_from_id, reservations.exchange_ticket_id

Task 5.3: tickets.paid_amount (tiền khách thực trả cho vé), ghi từng khoản hoàn tiền (doanh thu = đã thu - đã hoàn, PRD F8.1) và đổi vé (PRD F6.4).

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-26 23:36:21.739686
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0005'
down_revision: Union[str, None] = '0004'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('refunds',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('reservation_id', sa.Integer(), nullable=False),
    sa.Column('ticket_id', sa.Integer(), nullable=True),
    sa.Column('payment_id', sa.Integer(), nullable=True),
    sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('reason', sa.String(length=40), nullable=False),
    sa.Column('created_by_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], name=op.f('fk_refunds_created_by_id_users')),
    sa.ForeignKeyConstraint(['payment_id'], ['payments.id'], name=op.f('fk_refunds_payment_id_payments')),
    sa.ForeignKeyConstraint(['reservation_id'], ['reservations.id'], name=op.f('fk_refunds_reservation_id_reservations')),
    sa.ForeignKeyConstraint(['ticket_id'], ['tickets.id'], name=op.f('fk_refunds_ticket_id_tickets')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_refunds'))
    )
    with op.batch_alter_table('refunds', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_refunds_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_refunds_reservation_id'), ['reservation_id'], unique=False)

    with op.batch_alter_table('reservations', schema=None) as batch_op:
        batch_op.add_column(sa.Column('exchange_ticket_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_reservations_exchange_ticket_id_tickets', 'tickets', ['exchange_ticket_id'], ['id'])

    with op.batch_alter_table('tickets', schema=None) as batch_op:
        batch_op.add_column(sa.Column('paid_amount', sa.Numeric(precision=12, scale=2), nullable=False, server_default=sa.text('0')))
        batch_op.add_column(sa.Column('exchanged_from_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key(batch_op.f('fk_tickets_exchanged_from_id_tickets'), 'tickets', ['exchanged_from_id'], ['id'])



def downgrade() -> None:
    with op.batch_alter_table('tickets', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_tickets_exchanged_from_id_tickets'), type_='foreignkey')
        batch_op.drop_column('exchanged_from_id')
        batch_op.drop_column('paid_amount')

    with op.batch_alter_table('reservations', schema=None) as batch_op:
        batch_op.drop_constraint('fk_reservations_exchange_ticket_id_tickets', type_='foreignkey')
        batch_op.drop_column('exchange_ticket_id')

    # Không xoá index riêng: MySQL chặn xoá index mà khoá ngoại đang dùng; index mất theo bảng.
    op.drop_table('refunds')
