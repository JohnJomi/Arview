"""Review reports

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'review_reports',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('assignment_id', sa.Integer(), nullable=False),
        sa.Column('recommendation', sa.String(), nullable=False),
        sa.Column('comments_to_author', sa.Text(), nullable=False),
        sa.Column('comments_to_editor', sa.Text(), nullable=False),
        sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "recommendation in ('accept', 'minor_revision', 'major_revision', 'reject')",
            name='review_reports_recommendation'),
        sa.ForeignKeyConstraint(['assignment_id'], ['assignments.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('assignment_id'),
    )
    # From now on workload counts accepted, unfinished reviews: +1 on accept, -1 on completion.
    # Reviews accepted before this revision were never added, so add them now; otherwise
    # completing one would take the count below its starting value.
    op.execute(ACCEPTED_DELTA.format(sign='+'))


ACCEPTED_DELTA = """
    UPDATE reviewers SET workload = workload {sign} a.n
    FROM (SELECT reviewer_id, count(*) AS n FROM assignments WHERE status = 'accepted'
          GROUP BY reviewer_id) AS a
    WHERE reviewers.id = a.reviewer_id
"""


def downgrade() -> None:
    op.execute(ACCEPTED_DELTA.format(sign='-'))
    op.drop_table('review_reports')
