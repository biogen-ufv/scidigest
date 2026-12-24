"""Tests for the double opt-in, async manual runs, migrations and connector hardening."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool

from app.config import Settings, get_settings
from app.connectors.arxiv import parse_arxiv_atom
from app.connectors.base import CandidateArticle
from app.connectors.pubmed import parse_pubmed_xml
from app.connectors.semantic_scholar import fetch_semantic_scholar_articles
from app.database import Base, init_db
from app.main import app
from app.models import Subscription, WeeklyDigest
from app.services.curation_pipeline import CurationPipeline, next_manual_week_key
from app.services.scheduler import process_due_subscriptions, purge_unconfirmed_subscriptions
from app.utils.normalization import normalize_url


@pytest.fixture()
def smtp_settings() -> Settings:
    return Settings(
        app_base_url="https://app.example.org",
        database_url="sqlite://",
        gemini_api_key="",
        smtp_enabled=True,
        smtp_username="sender@example.org",
        smtp_password="app-password",
        scheduler_enabled=False,
    )


@pytest.fixture()
def outbox(monkeypatch):
    sent: list[dict] = []

    async def fake_send_email(self, *, to_email, subject, plain_text, html_body):
        sent.append({"to": to_email, "subject": subject, "text": plain_text})
        return True, "ok"

    monkeypatch.setattr("app.services.email_service.EmailService.send_email", fake_send_email)
    return sent


@pytest.fixture()
def smtp_client(client, smtp_settings):
    app.dependency_overrides[get_settings] = lambda: smtp_settings
    return client


@pytest.fixture()
def fake_discovery(monkeypatch):
    async def fake_collect(**kwargs):
        return [
            CandidateArticle(
                title="Environmental DNA survey of Amazon fishes",
                doi="10.1000/edna.1",
                published_date=date.today().isoformat(),
                abstract="We sampled 40 rivers.",
                verification_status="verified_doi",
            )
        ]

    monkeypatch.setattr("app.services.curation_pipeline.collect_academic_candidates", fake_collect)


def _signup(client, email="owner@example.org"):
    return client.post("/api/subscriptions", json={"email": email, "topic": "eDNA metabarcoding"})


# ------------------------------------------------------------------ double opt-in


def test_signup_with_smtp_withholds_tokens_and_emails_owner(smtp_client, outbox, db_session):
    resp = _signup(smtp_client)
    assert resp.status_code == 201
    body = resp.json()
    assert body["confirmation_required"] is True
    assert body["is_confirmed"] is False
    assert body["manage_token"] == "" and body["access_token"] == ""
    assert body["manage_url"] == "" and body["digest_url"] == ""

    assert len(outbox) == 1
    sub = db_session.query(Subscription).one()
    assert outbox[0]["to"] == "owner@example.org"
    assert "Confirm your subscription" in outbox[0]["subject"]
    assert f"/manage/{sub.manage_token}" in outbox[0]["text"]


def test_unconfirmed_cannot_run_or_test_email_until_confirmed(smtp_client, outbox, db_session):
    _signup(smtp_client)
    token = db_session.query(Subscription).one().manage_token

    assert smtp_client.get(f"/api/subscriptions/manage/{token}").json()["is_confirmed"] is False
    assert smtp_client.post(f"/api/subscriptions/manage/{token}/run", json={"send_email": False}).status_code == 403
    assert smtp_client.post(f"/api/subscriptions/manage/{token}/test-email").status_code == 403

    confirmed = smtp_client.post(f"/api/subscriptions/manage/{token}/confirm")
    assert confirmed.status_code == 200
    assert confirmed.json()["is_confirmed"] is True
    assert smtp_client.post(f"/api/subscriptions/manage/{token}/test-email").status_code == 200


def test_confirmation_emails_throttled_per_address(smtp_client, outbox, smtp_settings):
    for _ in range(smtp_settings.welcome_emails_per_address_per_day + 2):
        _signup(smtp_client, email="victim@example.org")
    assert len(outbox) == smtp_settings.welcome_emails_per_address_per_day


def test_without_smtp_subscriptions_are_auto_confirmed(client):
    body = _signup(client).json()
    assert body["is_confirmed"] is True
    assert body["confirmation_required"] is False
    assert body["manage_token"]


@pytest.mark.asyncio
async def test_scheduler_ignores_unconfirmed_and_purges_stale(db_session, test_settings):
    now = datetime(2026, 12, 7, 11, 5, tzinfo=timezone.utc)
    pending = Subscription(email="p@example.org", topic="Pending", is_confirmed=False, created_at=now - timedelta(days=1))
    stale = Subscription(email="s@example.org", topic="Stale", is_confirmed=False, created_at=now - timedelta(days=30))
    db_session.add_all([pending, stale])
    db_session.commit()

    stats = await process_due_subscriptions(db_session, settings=test_settings, now_utc=now)
    assert stats == {"prepared": 0, "emails_sent": 0, "errors": 0}

    assert purge_unconfirmed_subscriptions(db_session, settings=test_settings, now_utc=now) == 1
    assert [s.topic for s in db_session.query(Subscription).all()] == ["Pending"]


# ------------------------------------------------------------------ async manual run


def test_manual_run_is_async_and_pollable(client, fake_discovery):
    token = _signup(client).json()["manage_token"]
    resp = client.post(f"/api/subscriptions/manage/{token}/run", json={"send_email": False})
    assert resp.status_code == 202
    started = resp.json()["digest"]
    assert started["status"] == "generating"
    assert started["week_key"].count("-manual-") == 1

    # TestClient runs background tasks before returning, so the digest is complete now.
    polled = client.get(f"/api/subscriptions/manage/{token}/digests/{started['id']}")
    assert polled.status_code == 200
    assert polled.json()["status"] == "ready"
    assert polled.json()["article_count"] == 1


def test_digest_poll_is_scoped_to_subscription(client, fake_discovery):
    owner = _signup(client, email="a@example.org").json()["manage_token"]
    other = _signup(client, email="b@example.org").json()["manage_token"]
    digest_id = client.post(f"/api/subscriptions/manage/{owner}/run", json={"send_email": False}).json()["digest"]["id"]
    assert client.get(f"/api/subscriptions/manage/{other}/digests/{digest_id}").status_code == 404


@pytest.mark.asyncio
async def test_manual_run_never_takes_the_weekly_slot(db_session, test_settings):
    sub = Subscription(email="a@example.org", topic="Slots", is_confirmed=True)
    db_session.add(sub)
    db_session.commit()
    assert next_manual_week_key(db_session, sub.id, "2026-W50") == "2026-W50-manual-01"

    pipeline = CurationPipeline(settings=test_settings)
    manual, _ = pipeline.reserve_digest(db_session, sub, week_key="2026-W50", is_manual=True)
    weekly, existed = pipeline.reserve_digest(db_session, sub, week_key="2026-W50", is_manual=False)
    assert manual.week_key == "2026-W50-manual-01"
    assert weekly.week_key == "2026-W50" and existed is False


def test_health_does_not_expose_model_name(client):
    assert "gemini_model" not in client.get("/api/health").json()


# ------------------------------------------------------------------ migrations


def _memory_engine():
    return create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)


def test_migrations_create_fresh_schema_matching_models():
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    engine = _memory_engine()
    init_db(engine)
    init_db(engine)  # idempotent
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    # Only index/constraint naming differences would be acceptable; columns/tables must match.
    structural = [d for d in diff if d[0] in ("add_table", "remove_table", "add_column", "remove_column")]
    assert structural == []


def test_migrations_upgrade_legacy_database_and_keep_existing_subscribers_confirmed():
    engine = _memory_engine()
    # Legacy schema = current models minus the double opt-in columns, no alembic_version table.
    with engine.begin() as conn:
        Base.metadata.create_all(conn)
        conn.execute(text("ALTER TABLE subscriptions DROP COLUMN is_confirmed"))
        conn.execute(text("ALTER TABLE subscriptions DROP COLUMN confirmed_at"))
        conn.execute(
            text(
                "INSERT INTO subscriptions (email, topic, keywords, preferred_domains, sources, language, "
                "day_of_week, preferred_time, timezone, lead_minutes, max_articles, lookback_days, "
                "access_token, manage_token, is_active, created_at, updated_at) VALUES "
                "('old@example.org', 'Legacy', '[]', '[]', '[]', 'pt-BR', 0, '08:00', 'UTC', 30, 6, 14, "
                "'a', 'm', 1, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
            )
        )

    init_db(engine)

    cols = {c["name"] for c in inspect(engine).get_columns("subscriptions")}
    assert {"is_confirmed", "confirmed_at"} <= cols
    with engine.begin() as conn:
        row = conn.execute(text("SELECT is_confirmed, confirmed_at FROM subscriptions")).one()
        assert row[0] in (1, True) and row[1] is not None
        conn.execute(
            text(
                "INSERT INTO subscriptions (email, topic, keywords, preferred_domains, sources, language, "
                "day_of_week, preferred_time, timezone, lead_minutes, max_articles, lookback_days, "
                "access_token, manage_token, is_active, created_at, updated_at) VALUES "
                "('new@example.org', 'New', '[]', '[]', '[]', 'pt-BR', 0, '08:00', 'UTC', 30, 6, 14, "
                "'b', 'n', 1, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
            )
        )
        new_row = conn.execute(text("SELECT is_confirmed FROM subscriptions WHERE email='new@example.org'")).one()
        assert new_row[0] in (0, False)


# ------------------------------------------------------------------ connectors


BILLION_LAUGHS = """<?xml version="1.0"?>
<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">]>
<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID><Article>
<ArticleTitle>&lol2;</ArticleTitle></Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"""


def test_xml_parsers_reject_entity_declarations():
    assert parse_pubmed_xml(BILLION_LAUGHS) == []
    assert parse_arxiv_atom(BILLION_LAUGHS.replace("PubmedArticleSet", "feed")) == []


def test_normalize_url_keeps_meaningful_params():
    url = normalize_url("https://x.org/a?reference_id=7&sourceid=9&utm_medium=mail&ref=tw")
    assert "reference_id=7" in url and "sourceid=9" in url
    assert "utm_medium" not in url and "ref=tw" not in url


@pytest.mark.asyncio
async def test_semantic_scholar_falls_back_when_first_query_fails(test_settings):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.params["query"])
        if len(calls) == 1:
            return httpx.Response(500)
        return httpx.Response(
            200,
            json={"data": [{"title": "Fallback hit", "externalIds": {"DOI": "10.1000/fb"}, "publicationDate": "2026-12-01"}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        results = await fetch_semantic_scholar_articles(
            topic="phylogenomics",
            keywords=["UCE"],
            lookback_days=14,
            limit=5,
            settings=test_settings,
            client=client,
        )
    assert len(calls) == 2
    assert [r.title for r in results] == ["Fallback hit"]
