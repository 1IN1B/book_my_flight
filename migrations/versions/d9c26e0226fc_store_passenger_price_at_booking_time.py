"""store passenger price at booking time

Revision ID: d9c26e0226fc
Revises: 6336657d823e
Create Date: 2026-12-05 16:45:12.813284

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd9c26e0226fc'
down_revision: Union[str, Sequence[str], None] = '6336657d823e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'booking_passengers',
        sa.Column('price', sa.Numeric(precision=10, scale=2), nullable=True),
    )
    op.execute(
        "UPDATE booking_passengers SET price = 0 WHERE price IS NULL"
    )
    op.alter_column('booking_passengers', 'price', nullable=False)
    op.create_check_constraint(
        'ck_booking_passengers_price',
        'booking_passengers',
        'price >= 0',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        'ck_booking_passengers_price',
        'booking_passengers',
        type_='check',
    )
    op.drop_column('booking_passengers', 'price')
