from datetime import date, timedelta

import pytest

from app.connectors.base import CandidateArticle
from app.models import SentArticle, Subscription
from app.schemas import DigestSynthesisSchema, SynthesizedArticleSchema
from app.services.curation_pipeline import CurationPipeline
from app.services.email_service import EmailService, build_digest_email_content


class StubGeminiCurator:
    async def synthesize_verified_digest(self, *, candidates, **_kwargs):
        items = [
            SynthesizedArticleSchema(
                candidate_id=c.candidate_id,
                bibliographic_reference=f"{', '.join(c.authors)} (2026). {c.title}. {c.journal}. https://doi.org/{c.doi}",
                executive_summary=f"Resumo estruturado para {c.title}.",
                problem_statement="Lacuna em montagem de genomas mitocondriais.",
                methodology="Sequenciamento de leituras longas Oxford Nanopore.",
                key_findings=["Redução de 40% em erros de homopolímeros.", "Montagem circular completa."],
                limitations_and_impact="Requer cobertura mínima de 30x.",
                relevance_to_topic="Alta aderência ao tópico configurado.",
                relevance_score=9.4,
            )
            for c in candidates
        ]
        # Intentionally inject a hallucinated candidate_id to verify the pipeline drops it
        items.append(
            SynthesizedArticleSchema(
                candidate_id="C99_HALLUCINATED",
                bibliographic_reference="Fake Author (2026). Invented Study.",
                executive_summary="Should never be persisted.",
                problem_statement="Fake",
                methodology="Fake",
                key_findings=["Fake"],
                limitations_and_impact="Fake",
                relevance_to_topic="Fake",
                relevance_score=10.0,
            )
        )
        return DigestSynthesisSchema(
            executive_overview="Panorama semanal dos avanços verificados.",
            selected_articles=items,
        )


class StubEmailService(EmailService):
    def __init__(self, settings):
        super().__init__(settings)
        self.sent_payloads = []

    async def send_email(self, *, to_email: str, subject: str, plain_text: str, html_body: str):
        self.sent_payloads.append(
            {"to": to_email, "subject": subject, "text": plain_text, "html": html_body}
        )
        return True, "Enviado (stub)."


@pytest.mark.asyncio
async def test_pipeline_deduplicates_across_weeks_and_blocks_hallucinations(db_session, test_settings):
    sub = Subscription(
        email="researcher@lab.org",
        topic="Mitogenômica com Nanopore",
        keywords=["mitogenome", "nanopore"],
        sources=["openalex", "pubmed"],
        timezone="America/Sao_Paulo",
    )
    db_session.add(sub)
    db_session.commit()
    db_session.refresh(sub)

    today_str = (date.today() - timedelta(days=2)).isoformat()
    candidates = [
        CandidateArticle(
            title="Complete Mitogenomes via Nanopore R10.4.1",
            authors=["Ana Costa", "Pedro Lima"],
            journal="Genome Biology",
            published_date=today_str,
            doi="10.1186/s13059-026-01001-1",
            abstract="High accuracy mitochondrial genome assembly.",
            source_platform="openalex",
            verification_status="verified_doi",
        ),
        CandidateArticle(
            title="Unverified Blog Rumor",
            url="https://randomblog.example/post",
            published_date=today_str,
            source_platform="openalex",
            verification_status="unverified",
        ),
    ]

    email_stub = StubEmailService(test_settings)
    pipeline = CurationPipeline(
        settings=test_settings,
        gemini_service=StubGeminiCurator(),
        email_service=email_stub,
    )

    # Week 1 run
    digest1, sent1, _ = await pipeline.run_for_subscription(
        db_session,
        sub,
        week_key="2026-W50",
        is_manual=False,
        send_email_now=True,
        pre_fetched_candidates=candidates,
    )
    assert digest1.status == "ready"
    assert digest1.article_count == 1  # unverified + hallucinated C99 were both excluded
    assert digest1.articles[0].doi == "10.1186/s13059-026-01001-1"
    assert sent1 is True
    assert len(email_stub.sent_payloads) == 1
    assert f"/digest/{sub.access_token}?week=2026-W50" in email_stub.sent_payloads[0]["html"]

    # Idempotent re-run of the exact same scheduled week_key must not regenerate or duplicate
    digest1_again, sent_again, _ = await pipeline.run_for_subscription(
        db_session,
        sub,
        week_key="2026-W50",
        is_manual=False,
        send_email_now=True,
        pre_fetched_candidates=candidates,
    )
    assert digest1_again.id == digest1.id
    assert sent_again is False

    # Week 2 run with the SAME article must deduplicate via sent_articles -> empty digest
    digest2, sent2, _ = await pipeline.run_for_subscription(
        db_session,
        sub,
        week_key="2026-W51",
        is_manual=False,
        send_email_now=True,
        pre_fetched_candidates=candidates,
    )
    assert digest2.status == "empty"
    assert digest2.article_count == 0
    assert sent2 is False

    # Verify sent_articles has exactly 1 unique row
    assert db_session.query(SentArticle).count() == 1

    # Verify email rendering helper directly
    subject, plain, html_body = build_digest_email_content(
        subscription=sub,
        digest=digest1,
        settings=test_settings,
    )
    assert "Mitogenômica com Nanopore" in subject
    assert "10.1186/s13059-026-01001-1" in plain
    assert "Abrir Página Completa de Resumos" in html_body
