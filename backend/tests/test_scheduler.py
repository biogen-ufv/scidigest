from datetime import date, datetime, timedelta, timezone

import pytest

from app.connectors.base import CandidateArticle
from app.models import Subscription, WeeklyDigest
from app.services.curation_pipeline import CurationPipeline
from app.services.email_service import EmailService
from app.services.scheduler import compute_week_schedule, process_due_subscriptions


class MockEmailService(EmailService):
    def __init__(self, settings):
        super().__init__(settings)
        self.sent_count = 0

    async def send_email(self, *, to_email: str, subject: str, plain_text: str, html_body: str):
        self.sent_count += 1
        return True, "ok"


class PreloadedPipeline(CurationPipeline):
    def __init__(self, *, settings, email_service, candidates):
        super().__init__(settings=settings, email_service=email_service)
        self._candidates = candidates

    async def run_for_subscription(self, db, subscription, **kwargs):
        kwargs["pre_fetched_candidates"] = self._candidates
        return await super().run_for_subscription(db, subscription, **kwargs)


@pytest.mark.asyncio
async def test_two_phase_timezone_scheduler_prepares_then_sends(db_session, test_settings):
    # Monday = 0, 08:00 America/Sao_Paulo (UTC-3 => 11:00 UTC)
    sub = Subscription(
        email="doc@inst.br",
        topic="Filogenômica",
        day_of_week=0,
        preferred_time="08:00",
        timezone="America/Sao_Paulo",
        lead_minutes=30,
        is_active=True,
        is_confirmed=True,
    )
    db_session.add(sub)
    db_session.commit()
    db_session.refresh(sub)

    # Monday 2026-12-07 07:00 BRT = 10:00 UTC (before 07:30 prepare window)
    t_early = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    # Monday 2026-12-07 07:40 BRT = 10:40 UTC (inside prepare window, before 08:00 send)
    t_prepare = datetime(2026, 12, 7, 10, 40, tzinfo=timezone.utc)
    # Monday 2026-12-07 08:05 BRT = 11:05 UTC (delivery time reached)
    t_deliver = datetime(2026, 12, 7, 11, 5, tzinfo=timezone.utc)

    window = compute_week_schedule(sub, t_prepare)
    assert window.week_key == "2026-W50"
    assert window.scheduled_local.hour == 8
    assert window.prepare_start_local.hour == 7
    assert window.prepare_start_local.minute == 30

    sample_candidate = CandidateArticle(
        title="Phylogenomic resolution of Neotropical lineages",
        authors=["J. Ribeiro"],
        journal="Systematic Biology",
        published_date=(date.today() - timedelta(days=1)).isoformat(),
        doi="10.1093/sysbio/syaf101",
        abstract="We analyzed 1,000 UCE loci.",
        source_platform="openalex",
        verification_status="verified_doi",
    )

    mock_email = MockEmailService(test_settings)
    pipeline = PreloadedPipeline(
        settings=test_settings,
        email_service=mock_email,
        candidates=[sample_candidate],
    )

    # 1. Too early -> nothing prepared, nothing sent
    s1 = await process_due_subscriptions(db_session, settings=test_settings, pipeline=pipeline, now_utc=t_early)
    assert s1 == {"prepared": 0, "emails_sent": 0, "errors": 0}

    # 2. Preparation window (07:40 BRT) -> prepares digest, holds email pending
    s2 = await process_due_subscriptions(db_session, settings=test_settings, pipeline=pipeline, now_utc=t_prepare)
    assert s2["prepared"] == 1
    assert s2["emails_sent"] == 0
    digest = db_session.query(WeeklyDigest).first()
    assert digest is not None
    assert digest.email_status == "pending"

    # 3. Delivery window (08:05 BRT) -> sends email once
    s3 = await process_due_subscriptions(db_session, settings=test_settings, pipeline=pipeline, now_utc=t_deliver)
    assert s3["prepared"] == 0
    assert s3["emails_sent"] == 1
    assert mock_email.sent_count == 1

    # 4. Subsequent tick at 08:10 BRT -> completely idempotent (no second email)
    s4 = await process_due_subscriptions(
        db_session,
        settings=test_settings,
        pipeline=pipeline,
        now_utc=t_deliver + timedelta(minutes=5),
    )
    assert s4 == {"prepared": 0, "emails_sent": 0, "errors": 0}
    assert mock_email.sent_count == 1
