from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def generate_token() -> str:
    return secrets.token_urlsafe(24)


class Subscription(Base):
    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    topic: Mapped[str] = mapped_column(String(300), nullable=False)
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    preferred_domains: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    sources: Mapped[list[str]] = mapped_column(
        JSON,
        default=lambda: ["openalex", "europepmc", "pubmed", "arxiv", "semantic_scholar", "scielo"],
        nullable=False,
    )
    language: Mapped[str] = mapped_column(String(16), default="en-US", nullable=False)

    # Scheduling in user's local timezone (0 = Monday .. 6 = Sunday)
    day_of_week: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    preferred_time: Mapped[str] = mapped_column(String(5), default="08:00", nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="America/Sao_Paulo", nullable=False)
    lead_minutes: Mapped[int] = mapped_column(Integer, default=30, nullable=False)

    max_articles: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    lookback_days: Mapped[int] = mapped_column(Integer, default=14, nullable=False)

    # Separate tokens: access_token (shareable digest page) vs manage_token (edit/unsubscribe)
    access_token: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, default=generate_token, nullable=False
    )
    manage_token: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, default=generate_token, nullable=False
    )

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Double opt-in: scheduled e-mails only go to addresses whose owner clicked the confirmation link.
    is_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    digests: Mapped[list[WeeklyDigest]] = relationship(
        "WeeklyDigest", back_populates="subscription", cascade="all, delete-orphan"
    )
    sent_articles: Mapped[list[SentArticle]] = relationship(
        "SentArticle", back_populates="subscription", cascade="all, delete-orphan"
    )


class WeeklyDigest(Base):
    __tablename__ = "weekly_digests"
    __table_args__ = (
        UniqueConstraint("subscription_id", "week_key", name="uq_subscription_week_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    subscription_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    week_key: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    is_manual: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    status: Mapped[str] = mapped_column(String(24), default="generating", nullable=False)
    executive_overview: Mapped[str] = mapped_column(Text, default="", nullable=False)
    article_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    email_status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    email_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    email_sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    email_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    subscription: Mapped[Subscription] = relationship("Subscription", back_populates="digests")
    articles: Mapped[list[ArticleSummary]] = relationship(
        "ArticleSummary",
        back_populates="digest",
        cascade="all, delete-orphan",
        order_by="ArticleSummary.relevance_score.desc()",
    )


class ArticleSummary(Base):
    __tablename__ = "article_summaries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    digest_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("weekly_digests.id", ondelete="CASCADE"), nullable=False, index=True
    )
    article_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    title: Mapped[str] = mapped_column(String(600), nullable=False)
    authors: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    journal: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    published_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    doi: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    canonical_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    source_platform: Mapped[str] = mapped_column(String(64), nullable=False)
    verification_status: Mapped[str] = mapped_column(String(32), default="verified_doi", nullable=False)

    bibliographic_reference: Mapped[str] = mapped_column(Text, nullable=False)
    executive_summary: Mapped[str] = mapped_column(Text, nullable=False)
    problem_statement: Mapped[str] = mapped_column(Text, default="", nullable=False)
    methodology: Mapped[str] = mapped_column(Text, default="", nullable=False)
    key_findings: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    limitations_and_impact: Mapped[str] = mapped_column(Text, default="", nullable=False)
    relevance_to_topic: Mapped[str] = mapped_column(Text, default="", nullable=False)
    relevance_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    grounding_urls: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    digest: Mapped[WeeklyDigest] = relationship("WeeklyDigest", back_populates="articles")


class SentArticle(Base):
    __tablename__ = "sent_articles"
    __table_args__ = (
        UniqueConstraint("subscription_id", "article_hash", name="uq_sent_subscription_article_hash"),
        Index("ix_sent_articles_sub_hash", "subscription_id", "article_hash"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    subscription_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=False
    )
    digest_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("weekly_digests.id", ondelete="SET NULL"), nullable=True
    )
    article_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    doi: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    canonical_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    title: Mapped[str] = mapped_column(String(600), nullable=False)
    first_sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    subscription: Mapped[Subscription] = relationship("Subscription", back_populates="sent_articles")
