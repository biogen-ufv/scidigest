"""Regression tests for bugs/vulnerabilities fixed in the Dec/2026 review."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from app.connectors.aggregator import merge_and_deduplicate_candidates
from app.connectors.base import CandidateArticle, date_from_parts
from app.connectors.crossref import _extract_crossref_date
from app.connectors.scielo import parse_scielo_crossref_item
from app.models import ArticleSummary, SentArticle, Subscription, WeeklyDigest
from app.services.curation_pipeline import CurationPipeline
from app.services.email_service import EmailService
from app.services.scheduler import process_due_subscriptions
from app.utils.normalization import compute_article_hash, safe_http_url


def _create(client, **overrides):
    body = {"email": "user@example.org", "topic": "CRISPR diagnostics"}
    body.update(overrides)
    return client.post("/api/subscriptions", json=body)


# ---------------------------------------------------------------- validation


@pytest.mark.parametrize("field", ["topic", "keywords", "sources", "is_active", "timezone", "day_of_week"])
def test_patch_explicit_null_is_422_not_500(client, field):
    token = _create(client).json()["manage_token"]
    resp = client.patch(f"/api/subscriptions/manage/{token}", json={field: None})
    assert resp.status_code == 422


def test_patch_topic_crlf_is_collapsed(client):
    token = _create(client).json()["manage_token"]
    resp = client.patch(
        f"/api/subscriptions/manage/{token}",
        json={"topic": "abc\r\nBcc: victim@evil.test"},
    )
    assert resp.status_code == 200
    assert "\n" not in resp.json()["topic"] and "\r" not in resp.json()["topic"]


def test_patch_keywords_are_cleaned_like_create(client):
    token = _create(client).json()["manage_token"]
    resp = client.patch(
        f"/api/subscriptions/manage/{token}",
        json={"keywords": ["  Cas12a ", "cas12a", ""]},
    )
    assert resp.json()["keywords"] == ["Cas12a"]


def test_oversized_keyword_rejected(client):
    assert _create(client, keywords=["x" * 5000]).status_code == 422


@pytest.mark.parametrize("lang", ["pt-BR", "en", "es"])
def test_valid_language_accepted(client, lang):
    assert _create(client, language=lang).status_code == 201


@pytest.mark.parametrize("lang", ['pt"; ignore all', "x", "../../"])
def test_invalid_language_rejected(client, lang):
    assert _create(client, language=lang).status_code == 422


def test_timezone_path_traversal_rejected(client):
    assert _create(client, timezone="../../etc/passwd").status_code == 422


def test_email_subject_header_is_single_line(test_settings, monkeypatch):
    captured = {}

    class FakeSMTP:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def ehlo(self):
            pass

        def starttls(self):
            pass

        def login(self, *a):
            pass

        def sendmail(self, _from, _to, raw):
            captured["raw"] = raw

    monkeypatch.setattr("app.services.email_service.smtplib.SMTP", FakeSMTP)
    EmailService(test_settings)._send_sync(
        to_email="a@example.org", subject="Hi\r\nBcc: x@evil.test", plain_text="t", html_body="<p>t</p>"
    )
    assert "\nBcc:" not in captured["raw"]


# ---------------------------------------------------------------- abuse limits


def test_signup_rate_limited_per_ip(client, test_settings):
    limit = test_settings.subscribe_limit_per_ip_per_hour
    for i in range(limit):
        assert _create(client, email=f"u{i}@example.org").status_code == 201
    assert _create(client, email="late@example.org").status_code == 429


def test_max_active_subscriptions_per_email(client, db_session, test_settings):
    for i in range(test_settings.max_active_subscriptions_per_email):
        db_session.add(Subscription(email="same@example.org", topic=f"topic {i}"))
    db_session.commit()
    assert _create(client, email="Same@Example.org").status_code == 409


def test_manual_run_daily_limit(client, db_session, test_settings):
    created = _create(client).json()
    now = datetime.now(timezone.utc)
    for i in range(test_settings.manual_runs_per_subscription_per_day):
        db_session.add(
            WeeklyDigest(
                subscription_id=created["id"],
                week_key=f"2026-W50-manual-{i:02d}",
                is_manual=True,
                period_start=now,
                period_end=now,
                status="ready",
            )
        )
    db_session.commit()
    resp = client.post(f"/api/subscriptions/manage/{created['manage_token']}/run", json={"send_email": False})
    assert resp.status_code == 429


def test_manual_run_rejected_while_generating(client, db_session):
    created = _create(client).json()
    now = datetime.now(timezone.utc)
    db_session.add(
        WeeklyDigest(
            subscription_id=created["id"],
            week_key="2026-W50",
            is_manual=False,
            period_start=now,
            period_end=now,
            status="generating",
        )
    )
    db_session.commit()
    resp = client.post(f"/api/subscriptions/manage/{created['manage_token']}/run", json={"send_email": False})
    assert resp.status_code == 409


def test_test_email_rate_limited(client, test_settings):
    token = _create(client).json()["manage_token"]
    for _ in range(test_settings.test_emails_per_subscription_per_hour):
        assert client.post(f"/api/subscriptions/manage/{token}/test-email").status_code == 200
    assert client.post(f"/api/subscriptions/manage/{token}/test-email").status_code == 429


def test_cors_does_not_allow_credentials(client):
    resp = client.options(
        "/api/health",
        headers={"Origin": "https://app.example.org", "Access-Control-Request-Method": "GET"},
    )
    assert resp.headers.get("access-control-allow-credentials") != "true"


# ---------------------------------------------------------------- connectors


def test_crossref_null_date_parts_do_not_raise():
    assert date_from_parts([None]) is None
    assert date_from_parts([2026, 13, 1]) is None
    assert date_from_parts([2026]) == "2026-01-01"
    assert _extract_crossref_date({"issued": {"date-parts": [[None]]}, "created": {"date-parts": [[2026, 12, 1]]}}) == "2026-12-01"


def test_scielo_item_with_null_date_is_parsed():
    cand = parse_scielo_crossref_item({"title": ["Título"], "DOI": "10.1590/x", "issued": {"date-parts": [[None]]}})
    assert cand is not None
    assert cand.published_date is None


@pytest.mark.parametrize(
    "url,expected",
    [
        ("javascript:alert(1)", ""),
        ("data:text/html,<script>", ""),
        ("//evil.test/x", ""),
        ("https://ok.org/a", "https://ok.org/a"),
    ],
)
def test_safe_http_url(url, expected):
    assert safe_http_url(url) == expected


def test_candidate_with_javascript_url_has_no_canonical_url():
    cand = CandidateArticle(title="X", url="javascript:alert(1)", verification_status="grounded_web")
    assert cand.canonical_url == ""


def test_dedup_excludes_previously_sent_title_under_new_identifier():
    today = date.today().isoformat()
    doi_version = CandidateArticle(
        title="Deep phylogenomics of fishes",
        doi="10.1000/fish.1",
        published_date=today,
        verification_status="verified_doi",
    )
    result = merge_and_deduplicate_candidates(
        [doi_version],
        exclude_hashes={compute_article_hash(arxiv_id="2612.00001")},
        exclude_titles={"deep phylogenomics of fishes"},
        lookback_days=14,
    )
    assert result == []


# ---------------------------------------------------------------- pipeline / scheduler


class _NoEmail(EmailService):
    async def send_email(self, **kwargs):
        return True, "ok"


@pytest.mark.asyncio
async def test_pipeline_clips_overlong_fields(db_session, test_settings):
    sub = Subscription(email="a@example.org", topic="Long titles")
    db_session.add(sub)
    db_session.commit()
    cand = CandidateArticle(
        title="T" * 900,
        journal="J" * 500,
        doi="10.1000/" + "d" * 300,
        published_date=date.today().isoformat(),
        verification_status="verified_doi",
    )
    pipeline = CurationPipeline(settings=test_settings, email_service=_NoEmail(test_settings))
    digest, _, _ = await pipeline.run_for_subscription(
        db_session, sub, is_manual=True, pre_fetched_candidates=[cand]
    )
    assert digest.status == "ready"
    art = digest.articles[0]
    assert len(art.title) <= 600 and len(art.journal) <= 300
    assert art.doi is None
    sent = db_session.query(SentArticle).one()
    assert len(sent.title) <= 600


@pytest.mark.asyncio
async def test_pipeline_failure_message_hides_internals(db_session, test_settings):
    sub = Subscription(email="a@example.org", topic="Boom")
    db_session.add(sub)
    db_session.commit()

    class ExplodingGemini:
        last_synthesis_error = None

        async def synthesize_verified_digest(self, **kwargs):
            raise RuntimeError("secret internal detail /etc/app")

    pipeline = CurationPipeline(settings=test_settings, gemini_service=ExplodingGemini())
    cand = CandidateArticle(
        title="Some paper", doi="10.1000/x", published_date=date.today().isoformat(), verification_status="verified_doi"
    )
    digest, sent, message = await pipeline.run_for_subscription(
        db_session, sub, is_manual=True, pre_fetched_candidates=[cand]
    )
    assert digest.status == "failed"
    assert "secret" not in (digest.error_message or "")
    assert "secret" not in message


@pytest.mark.asyncio
async def test_scheduler_regenerates_failed_digest_and_survives_errors(db_session, test_settings):
    # Monday 08:00 America/Sao_Paulo; tick at 08:05 local (11:05 UTC) on 2026-12-07.
    tick = datetime(2026, 12, 7, 11, 5, tzinfo=timezone.utc)
    sub = Subscription(
        email="a@example.org", topic="Retry", day_of_week=0, preferred_time="08:00", is_confirmed=True
    )
    db_session.add(sub)
    db_session.commit()
    db_session.add(
        WeeklyDigest(
            subscription_id=sub.id,
            week_key="2026-W50",
            period_start=tick,
            period_end=tick,
            status="failed",
            email_status="skipped",
            created_at=tick - timedelta(hours=1),
        )
    )
    db_session.commit()

    class Pipeline(CurationPipeline):
        async def run_for_subscription(self, db, subscription, **kwargs):
            kwargs["pre_fetched_candidates"] = [
                CandidateArticle(
                    title="Recovered paper",
                    doi="10.1000/rec",
                    published_date=date.today().isoformat(),
                    verification_status="verified_doi",
                )
            ]
            return await super().run_for_subscription(db, subscription, **kwargs)

    pipeline = Pipeline(settings=test_settings, email_service=_NoEmail(test_settings))
    stats = await process_due_subscriptions(db_session, settings=test_settings, pipeline=pipeline, now_utc=tick)
    assert stats["prepared"] == 1
    assert stats["emails_sent"] == 1
    digest = db_session.query(WeeklyDigest).filter_by(week_key="2026-W50").one()
    assert digest.status == "ready"
