from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.database import SessionLocal
from app.models import Subscription, WeeklyDigest
from app.services.curation_pipeline import STALE_GENERATING_AFTER, CurationPipeline, _as_aware

logger = logging.getLogger(__name__)

# Minimum wait before regenerating a failed weekly digest inside the delivery window.
FAILED_DIGEST_RETRY_AFTER = timedelta(minutes=30)


def _should_regenerate(digest: WeeklyDigest, now: datetime) -> bool:
    age = now - _as_aware(digest.created_at)
    if digest.status == "failed":
        return age >= FAILED_DIGEST_RETRY_AFTER
    if digest.status == "generating":
        return age >= STALE_GENERATING_AFTER
    return False


@dataclass(frozen=True)
class WeeklyWindow:
    week_key: str
    scheduled_local: datetime
    prepare_start_local: datetime
    window_end_local: datetime


def compute_week_schedule(subscription: Subscription, now_utc: datetime) -> WeeklyWindow:
    """
    Compute the target weekly delivery datetime and preparation window in the user's local timezone.
    day_of_week follows Python weekday convention: 0 = Monday .. 6 = Sunday.
    """
    tz = ZoneInfo(subscription.timezone)
    now_local = now_utc.astimezone(tz)
    iso_year, iso_week, _ = now_local.isocalendar()
    week_key = f"{iso_year}-W{iso_week:02d}"

    # Start of ISO week (Monday 00:00 in user's timezone)
    monday_date = now_local.date() - timedelta(days=now_local.weekday())
    target_date = monday_date + timedelta(days=subscription.day_of_week)

    hour_str, minute_str = subscription.preferred_time.split(":")
    scheduled_local = datetime(
        year=target_date.year,
        month=target_date.month,
        day=target_date.day,
        hour=int(hour_str),
        minute=int(minute_str),
        tzinfo=tz,
    )
    prepare_start_local = scheduled_local - timedelta(minutes=subscription.lead_minutes)
    window_end_local = scheduled_local + timedelta(hours=6)

    return WeeklyWindow(
        week_key=week_key,
        scheduled_local=scheduled_local,
        prepare_start_local=prepare_start_local,
        window_end_local=window_end_local,
    )


async def process_due_subscriptions(
    db: Session,
    *,
    settings: Settings,
    pipeline: Optional[CurationPipeline] = None,
    now_utc: Optional[datetime] = None,
) -> dict[str, int]:
    """
    Two-phase timezone-aware weekly job:
      - Phase 1 (Preparation): within [scheduled - lead_minutes, scheduled + 6h], generate digest once per week_key.
      - Phase 2 (Delivery): at/after scheduled_local, send pending email for ready digests.
    """
    now = now_utc or datetime.now(timezone.utc)
    active_pipeline = pipeline or CurationPipeline(settings=settings)
    stats = {"prepared": 0, "emails_sent": 0, "errors": 0}

    subscriptions = db.scalars(
        select(Subscription).where(
            Subscription.is_active.is_(True),
            Subscription.is_confirmed.is_(True),
        )
    ).all()

    for sub in subscriptions:
        try:
            window = compute_week_schedule(sub, now)
            now_local = now.astimezone(ZoneInfo(sub.timezone))

            # Skip if outside this week's active preparation/delivery window
            if now_local < window.prepare_start_local or now_local > window.window_end_local:
                continue

            digest = db.scalar(
                select(WeeklyDigest)
                .options(selectinload(WeeklyDigest.articles))
                .where(
                    WeeklyDigest.subscription_id == sub.id,
                    WeeklyDigest.week_key == window.week_key,
                )
            )

            # Failed or abandoned (crash mid-run) digests would otherwise block the whole week.
            if digest is not None and _should_regenerate(digest, now):
                logger.info(
                    "Regenerating %s digest for subscription=%s week=%s",
                    digest.status,
                    sub.id,
                    window.week_key,
                )
                db.delete(digest)
                db.commit()
                digest = None

            # Phase 1: Prepare digest ahead of preferred_time
            if digest is None:
                logger.info(
                    "Preparing weekly digest for subscription=%s week=%s",
                    sub.id,
                    window.week_key,
                )
                digest, _, _ = await active_pipeline.run_for_subscription(
                    db,
                    sub,
                    week_key=window.week_key,
                    is_manual=False,
                    send_email_now=False,
                )
                stats["prepared"] += 1

            # Phase 2: Send email at or after preferred_time
            should_retry = (
                digest.email_status == "failed"
                and digest.email_attempts < settings.max_email_retries
            )
            if (
                now_local >= window.scheduled_local
                and digest.status == "ready"
                and (digest.email_status == "pending" or should_retry)
            ):
                sent, _ = await active_pipeline.dispatch_digest_email(db, sub, digest)
                if sent:
                    stats["emails_sent"] += 1
        except Exception as exc:
            # A failed flush leaves the session unusable; without rollback every
            # remaining subscription in this tick would fail too.
            db.rollback()
            stats["errors"] += 1
            logger.exception("Scheduler error processing subscription=%s: %s", sub.id, exc)

    return stats


def purge_unconfirmed_subscriptions(db: Session, *, settings: Settings, now_utc: Optional[datetime] = None) -> int:
    """Delete double opt-in requests nobody confirmed within the TTL."""
    now = now_utc or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=settings.unconfirmed_subscription_ttl_days)
    stale = db.scalars(
        select(Subscription).where(
            Subscription.is_confirmed.is_(False),
            Subscription.created_at < cutoff,
        )
    ).all()
    for sub in stale:
        db.delete(sub)
    if stale:
        db.commit()
        logger.info("Purged %d unconfirmed subscription(s) older than %s.", len(stale), cutoff.date())
    return len(stale)


class WeeklySchedulerManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.scheduler = AsyncIOScheduler(timezone="UTC")

    async def _tick(self) -> None:
        db = SessionLocal()
        try:
            try:
                purge_unconfirmed_subscriptions(db, settings=self.settings)
            except Exception:
                db.rollback()
                logger.exception("Failed to purge unconfirmed subscriptions.")
            stats = await process_due_subscriptions(db, settings=self.settings)
            if any(stats.values()):
                logger.info("Scheduler tick completed: %s", stats)
        finally:
            db.close()

    def start(self) -> None:
        if not self.settings.scheduler_enabled:
            logger.info("Scheduler disabled via SCHEDULER_ENABLED=false.")
            return
        if self.scheduler.running:
            return
        self.scheduler.add_job(
            self._tick,
            trigger="interval",
            seconds=self.settings.scheduler_poll_seconds,
            id="weekly_curation_tick",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        self.scheduler.start()
        logger.info(
            "WeeklySchedulerManager started (poll interval=%ss).",
            self.settings.scheduler_poll_seconds,
        )

    def stop(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
            logger.info("WeeklySchedulerManager stopped.")
