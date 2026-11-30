"""Repair installations that applied the initial timing schema before response_kind existed.

Revision ID: e82d74c8a913
Revises: d16a819c7d42
"""

import sqlalchemy as sa

from alembic import op

revision = "e82d74c8a913"
down_revision = "d16a819c7d42"
branch_labels = None
depends_on = None


def upgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("telemetry_events")}
    if "response_kind" not in columns:
        op.add_column(
            "telemetry_events",
            sa.Column("response_kind", sa.String(32), nullable=False, server_default="normal_question"),
        )


def downgrade():
    # d16a819c7d42 already declares this column. Retain its data on repair rollback.
    pass
