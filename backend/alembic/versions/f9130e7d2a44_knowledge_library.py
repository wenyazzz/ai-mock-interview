"""Knowledge documents, source chunks, reviewed questions and durable generation jobs."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "f9130e7d2a44"
down_revision = "e82d74c8a913"
branch_labels = None
depends_on = None


def upgrade():
    js = JSONB()

    def identifier():
        return sa.Column("id", sa.String(36), primary_key=True)

    def created():
        return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)

    def updated():
        return sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False)

    def base_fk():
        return sa.Column(
            "knowledge_base_id",
            sa.String(36),
            sa.ForeignKey("knowledge_bases.id", ondelete="CASCADE"),
            nullable=False,
        )

    op.create_table(
        "knowledge_bases",
        identifier(),
        sa.Column(
            "user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("builtin_key", sa.String(64)),
        created(),
        updated(),
        sa.UniqueConstraint("user_id", "builtin_key"),
    )
    op.create_index("ix_knowledge_bases_user_id", "knowledge_bases", ["user_id"])
    op.create_table(
        "knowledge_documents",
        identifier(),
        base_fk(),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("source_url", sa.String(2000), nullable=False),
        sa.Column("source_version", sa.String(100), nullable=False),
        sa.Column("license", sa.String(200), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        created(),
        sa.UniqueConstraint("knowledge_base_id", "content_hash"),
    )
    op.create_index(
        "ix_knowledge_documents_knowledge_base_id", "knowledge_documents", ["knowledge_base_id"]
    )
    op.create_table(
        "knowledge_chunks",
        identifier(),
        sa.Column(
            "document_id",
            sa.String(36),
            sa.ForeignKey("knowledge_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.UniqueConstraint("document_id", "position"),
    )
    op.create_index("ix_knowledge_chunks_document_id", "knowledge_chunks", ["document_id"])
    op.create_table(
        "knowledge_questions",
        identifier(),
        base_fk(),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("question_type", sa.String(16), nullable=False),
        sa.Column("reference_answer", sa.Text(), nullable=False),
        *[
            sa.Column(name, js, nullable=False)
            for name in ("key_points", "scoring_rubric", "follow_ups", "source_refs")
        ],
        sa.Column("difficulty", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        created(),
        updated(),
    )
    op.create_index(
        "ix_knowledge_questions_knowledge_base_id", "knowledge_questions", ["knowledge_base_id"]
    )
    op.create_index("ix_knowledge_questions_status", "knowledge_questions", ["status"])
    op.create_table(
        "knowledge_generations",
        identifier(),
        base_fk(),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("question_type", sa.String(16), nullable=False),
        sa.Column("requested_count", sa.Integer(), nullable=False),
        sa.Column("generated_count", sa.Integer(), nullable=False),
        sa.Column("difficulty", sa.String(16), nullable=False),
        sa.Column("topic", sa.String(500), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("source_snapshot", js, nullable=False),
        sa.Column("model_config", js, nullable=False),
        sa.Column("error", sa.Text()),
        created(),
        updated(),
    )
    op.create_index(
        "ix_knowledge_generations_knowledge_base_id", "knowledge_generations", ["knowledge_base_id"]
    )


def downgrade():
    for name in (
        "knowledge_generations",
        "knowledge_questions",
        "knowledge_chunks",
        "knowledge_documents",
        "knowledge_bases",
    ):
        op.drop_table(name)
