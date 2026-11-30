"""Persist bounded session timing metadata.

Revision ID: d16a819c7d42
Revises: c27e6f8b193a
"""

import sqlalchemy as sa

from alembic import op

revision = "d16a819c7d42"
down_revision = "c27e6f8b193a"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "telemetry_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "interview_id",
            sa.String(36),
            sa.ForeignKey("interviews.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_id", sa.String(100), nullable=False),
        sa.Column("stage", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("clock_source", sa.String(16), nullable=False),
        sa.Column("response_kind", sa.String(32), nullable=False),
        sa.Column("page_session_id", sa.String(100)),
        sa.Column("client_monotonic_ms", sa.Float()),
        sa.Column("duration_ms", sa.Float()),
        sa.Column("attempt_id", sa.String(100)),
        sa.Column("question_turn_id", sa.String(100)),
        sa.Column("response_turn_id", sa.String(100)),
        sa.Column("generation_id", sa.String(100)),
        sa.Column("playback_id", sa.String(100)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("interview_id", "event_id"),
    )
    op.create_index("ix_telemetry_events_interview_id", "telemetry_events", ["interview_id"])


def downgrade():
    op.drop_table("telemetry_events")
