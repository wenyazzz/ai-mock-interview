"""Append-only answer revisions, report snapshots and task submissions.

Revision ID: c27e6f8b193a
Revises: b401fafb3503
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "c27e6f8b193a"
down_revision = "b401fafb3503"
branch_labels = None
depends_on = None


def upgrade():
    json_type = postgresql.JSONB()
    op.create_table(
        "answer_revisions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "turn_id",
            sa.String(36),
            sa.ForeignKey("interview_turns.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("base_revision", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("turn_id", "revision"),
    )
    op.create_index("ix_answer_revisions_turn_id", "answer_revisions", ["turn_id"])
    op.create_table(
        "task_submissions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "interview_id",
            sa.String(36),
            sa.ForeignKey("interviews.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("topic_id", sa.String(100), nullable=False),
        sa.Column("client_submission_id", sa.String(100), nullable=False),
        sa.Column(
            "candidate_turn_id",
            sa.String(36),
            sa.ForeignKey("interview_turns.id", ondelete="SET NULL"),
        ),
        sa.Column("material_revision", sa.String(100), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("verification_plan", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("interview_id", "client_submission_id"),
        sa.UniqueConstraint("interview_id", "topic_id", "revision"),
    )
    op.create_index("ix_task_submissions_interview_id", "task_submissions", ["interview_id"])
    op.create_table(
        "report_snapshots",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "report_id",
            sa.String(36),
            sa.ForeignKey("reports.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("payload", json_type, nullable=False),
        sa.Column("evidence_versions", json_type, nullable=False),
        sa.Column("config_snapshot", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("report_id", "revision"),
    )
    op.create_index("ix_report_snapshots_report_id", "report_snapshots", ["report_id"])


def downgrade():
    op.drop_table("report_snapshots")
    op.drop_table("task_submissions")
    op.drop_table("answer_revisions")
