from datetime import datetime, timedelta, timezone

from app.models import ArticleSummary, SentArticle, Subscription, WeeklyDigest


def test_health_endpoint(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["app"] == "SciDigest"
    assert "gemini_google_search_enabled" not in body


def test_subscription_crud_and_validation(client):
    # Invalid timezone should fail with 422
    bad_resp = client.post(
        "/api/subscriptions",
        json={
            "email": "user@example.org",
            "topic": "CRISPR diagnostics",
            "timezone": "Mars/Olympus_Mons",
        },
    )
    assert bad_resp.status_code == 422

    # Valid creation
    create_resp = client.post(
        "/api/subscriptions",
        json={
            "email": "Scientist@Example.ORG",
            "topic": "CRISPR point-of-care diagnostics",
            "keywords": ["Cas12a", "Cas13", "cas12a"],
            "preferred_domains": ["nature.com", "science.org"],
            "sources": ["openalex", "europepmc", "pubmed", "semantic_scholar", "scielo"],
            "day_of_week": 2,
            "preferred_time": "09:30",
            "timezone": "America/Sao_Paulo",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["email"] == "scientist@example.org"
    assert created["keywords"] == ["Cas12a", "Cas13"]
    assert created["digest_url"].endswith(f"/digest/{created['access_token']}")
    assert created["manage_url"].endswith(f"/manage/{created['manage_token']}")

    manage_token = created["manage_token"]

    # Fetch via manage token
    get_resp = client.get(f"/api/subscriptions/manage/{manage_token}")
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == created["id"]

    # Update schedule and pause
    patch_resp = client.patch(
        f"/api/subscriptions/manage/{manage_token}",
        json={"preferred_time": "07:15", "is_active": False},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["preferred_time"] == "07:15"
    assert patch_resp.json()["is_active"] is False

    # Delete subscription
    del_resp = client.delete(f"/api/subscriptions/manage/{manage_token}")
    assert del_resp.status_code == 204
    assert client.get(f"/api/subscriptions/manage/{manage_token}").status_code == 404


def test_digest_page_filters_and_token_isolation(client, db_session):
    sub = Subscription(
        email="private@university.edu",
        topic="eDNA metabarcoding",
        keywords=["eDNA", "fish"],
    )
    db_session.add(sub)
    db_session.commit()
    db_session.refresh(sub)

    now = datetime.now(timezone.utc)
    digest = WeeklyDigest(
        subscription_id=sub.id,
        week_key="2026-W50",
        period_start=now - timedelta(days=14),
        period_end=now,
        status="ready",
        executive_overview="Semana forte em metabarcoding de peixes.",
        article_count=2,
        email_status="sent",
    )
    db_session.add(digest)
    db_session.commit()
    db_session.refresh(digest)

    db_session.add_all(
        [
            ArticleSummary(
                digest_id=digest.id,
                article_hash="hash_a",
                title="eDNA metabarcoding in Amazon rivers",
                authors=["R. Oliveira"],
                journal="Molecular Ecology",
                published_date="2026-12-08",
                doi="10.1111/mec.17001",
                canonical_url="https://doi.org/10.1111/mec.17001",
                source_platform="openalex",
                verification_status="verified_doi",
                bibliographic_reference="Oliveira, R. (2026). eDNA metabarcoding in Amazon rivers.",
                executive_summary="Detectou 140 espécies de peixes via água ambiental.",
                problem_statement="Monitoramento biodiversidade.",
                methodology="PCR 12S + Illumina.",
                key_findings=["Alta sensibilidade para espécies crípticas."],
                limitations_and_impact="Cobertura taxonômica de referência.",
                relevance_to_topic="Diretamente alinhado.",
                relevance_score=9.5,
                grounding_urls=[],
            ),
            ArticleSummary(
                digest_id=digest.id,
                article_hash="hash_b",
                title="Fast k-mer classifier for environmental DNA",
                authors=["M. Santos"],
                journal="arXiv (Preprint)",
                published_date="2026-12-09",
                doi=None,
                canonical_url="https://arxiv.org/abs/2612.04444",
                source_platform="arxiv",
                verification_status="verified_preprint",
                bibliographic_reference="Santos, M. (2026). Fast k-mer classifier for environmental DNA.",
                executive_summary="Classificação 10x mais rápida em notebooks comuns.",
                problem_statement="Latência de classificação.",
                methodology="Índice minimizer em Rust.",
                key_findings=["Speedup de 10x mantendo F1 > 0.96."],
                limitations_and_impact="Preprint aguardando revisão.",
                relevance_to_topic="Ferramenta útil para análise.",
                relevance_score=8.7,
                grounding_urls=[],
            ),
            SentArticle(
                subscription_id=sub.id,
                digest_id=digest.id,
                article_hash="hash_a",
                doi="10.1111/mec.17001",
                canonical_url="https://doi.org/10.1111/mec.17001",
                title="eDNA metabarcoding in Amazon rivers",
            ),
        ]
    )
    db_session.commit()

    # Public digest endpoint must NOT expose private email or manage_token
    resp = client.get(f"/api/digests/{sub.access_token}")
    assert resp.status_code == 200
    data = resp.json()
    assert "email" not in data["subscription"]
    assert "manage_token" not in data["subscription"]
    assert data["total_sent_articles"] == 1
    assert len(data["selected_digest"]["articles"]) == 2

    # Filter by source=arxiv
    arxiv_resp = client.get(f"/api/digests/{sub.access_token}?source=arxiv")
    assert arxiv_resp.status_code == 200
    assert len(arxiv_resp.json()["selected_digest"]["articles"]) == 1
    assert arxiv_resp.json()["selected_digest"]["articles"][0]["source_platform"] == "arxiv"

    # Filter by search query
    q_resp = client.get(f"/api/digests/{sub.access_token}?q=Amazon")
    assert q_resp.status_code == 200
    assert len(q_resp.json()["selected_digest"]["articles"]) == 1
    assert q_resp.json()["selected_digest"]["articles"][0]["doi"] == "10.1111/mec.17001"
