"""Baseline schema (tables previously created by Base.metadata.create_all).

Idempotent: databases created before Alembic was introduced already have these
tables, so each table is only created when missing.

Revision ID: 0001_baseline
Revises:
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _has_table("subscriptions"):
        op.create_table(
            "subscriptions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("email", sa.String(255), nullable=False),
            sa.Column("topic", sa.String(300), nullable=False),
            sa.Column("keywords", sa.JSON(), nullable=False),
            sa.Column("preferred_domains", sa.JSON(), nullable=False),
            sa.Column("sources", sa.JSON(), nullable=False),
            sa.Column("language", sa.String(16), nullable=False),
            sa.Column("day_of_week", sa.Integer(), nullable=False),
            sa.Column("preferred_time", sa.String(5), nullable=False),
            sa.Column("timezone", sa.String(64), nullable=False),
            sa.Column("lead_minutes", sa.Integer(), nullable=False),
            sa.Column("max_articles", sa.Integer(), nullable=False),
            sa.Column("lookback_days", sa.Integer(), nullable=False),
            sa.Column("access_token", sa.String(64), nullable=False),
            sa.Column("manage_token", sa.String(64), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_subscriptions_id", "subscriptions", ["id"])
        op.create_index("ix_subscriptions_email", "subscriptions", ["email"])
        op.create_index("ix_subscriptions_access_token", "subscriptions", ["access_token"], unique=True)
        op.create_index("ix_subscriptions_manage_token", "subscriptions", ["manage_token"], unique=True)

    if not _has_table("weekly_digests"):
        op.create_table(
            "weekly_digests",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "subscription_id",
                sa.Integer(),
                sa.ForeignKey("subscriptions.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("week_key", sa.String(48), nullable=False),
            sa.Column("is_manual", sa.Boolean(), nullable=False),
            sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
            sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
            sa.Column("status", sa.String(24), nullable=False),
            sa.Column("executive_overview", sa.Text(), nullable=False),
            sa.Column("article_count", sa.Integer(), nullable=False),
            sa.Column("email_status", sa.String(24), nullable=False),
            sa.Column("email_attempts", sa.Integer(), nullable=False),
            sa.Column("email_sent_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("email_error", sa.Text(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("subscription_id", "week_key", name="uq_subscription_week_key"),
        )
        op.create_index("ix_weekly_digests_id", "weekly_digests", ["id"])
        op.create_index("ix_weekly_digests_subscription_id", "weekly_digests", ["subscription_id"])
        op.create_index("ix_weekly_digests_week_key", "weekly_digests", ["week_key"])

    if not _has_table("article_summaries"):
        op.create_table(
            "article_summaries",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "digest_id",
                sa.Integer(),
                sa.ForeignKey("weekly_digests.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("article_hash", sa.String(64), nullable=False),
            sa.Column("title", sa.String(600), nullable=False),
            sa.Column("authors", sa.JSON(), nullable=False),
            sa.Column("journal", sa.String(300), nullable=True),
            sa.Column("published_date", sa.String(32), nullable=True),
            sa.Column("doi", sa.String(200), nullable=True),
            sa.Column("canonical_url", sa.String(1000), nullable=False),
            sa.Column("source_platform", sa.String(64), nullable=False),
            sa.Column("verification_status", sa.String(32), nullable=False),
            sa.Column("bibliographic_reference", sa.Text(), nullable=False),
            sa.Column("executive_summary", sa.Text(), nullable=False),
            sa.Column("problem_statement", sa.Text(), nullable=False),
            sa.Column("methodology", sa.Text(), nullable=False),
            sa.Column("key_findings", sa.JSON(), nullable=False),
            sa.Column("limitations_and_impact", sa.Text(), nullable=False),
            sa.Column("relevance_to_topic", sa.Text(), nullable=False),
            sa.Column("relevance_score", sa.Float(), nullable=False),
            sa.Column("grounding_urls", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_article_summaries_id", "article_summaries", ["id"])
        op.create_index("ix_article_summaries_digest_id", "article_summaries", ["digest_id"])
        op.create_index("ix_article_summaries_article_hash", "article_summaries", ["article_hash"])

    if not _has_table("sent_articles"):
        op.create_table(
            "sent_articles",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "subscription_id",
                sa.Integer(),
                sa.ForeignKey("subscriptions.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "digest_id",
                sa.Integer(),
                sa.ForeignKey("weekly_digests.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("article_hash", sa.String(64), nullable=False),
            sa.Column("doi", sa.String(200), nullable=True),
            sa.Column("canonical_url", sa.String(1000), nullable=False),
            sa.Column("title", sa.String(600), nullable=False),
            sa.Column("first_sent_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("subscription_id", "article_hash", name="uq_sent_subscription_article_hash"),
        )
        op.create_index("ix_sent_articles_id", "sent_articles", ["id"])
        op.create_index("ix_sent_articles_sub_hash", "sent_articles", ["subscription_id", "article_hash"])


def downgrade() -> None:
    for table in ("sent_articles", "article_summaries", "weekly_digests", "subscriptions"):
        op.drop_table(table)
