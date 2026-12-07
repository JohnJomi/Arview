"""Correction labels: editor decisions beside model suggestions, for retraining

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'correction_labels',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('submission_id', sa.String(), nullable=False),
        sa.Column('file_id', sa.Integer(), nullable=False),
        sa.Column('field', sa.String(), nullable=False),
        sa.Column('ai_value', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('human_value', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('model_version', sa.String(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['file_id'], ['manuscript_files.id']),
        sa.ForeignKeyConstraint(['submission_id'], ['submissions.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_correction_labels_submission_id'), 'correction_labels', ['submission_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_correction_labels_submission_id'), table_name='correction_labels')
    op.drop_table('correction_labels')
