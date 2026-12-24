from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config import Settings
from app.connectors.base import CandidateArticle
from app.connectors.crossref import _clean_crossref_abstract
from app.schemas import DigestSynthesisSchema, SynthesizedArticleSchema
from app.services.gemini_curator import (
    GeminiCuratorService,
    _needs_english_translation,
    _select_balanced_pool,
)


def _sample_candidate() -> CandidateArticle:
    return CandidateArticle(
        candidate_id="C01",
        title="High-accuracy mitogenome assembly with Nanopore R10.4.1",
        authors=["Ana Costa", "Pedro Lima"],
        journal="Genome Biology",
        published_date="2026-12-08",
        doi="10.1186/s13059-026-01001-1",
        abstract="We sequenced 12 animal mitogenomes with Nanopore R10.4.1 and assembled circular genomes with Flye and Medaka.",
        source_platform="openalex",
        verification_status="verified_doi",
    )


class _FakeModelsAPI:
    def __init__(self, behavior):
        self.behavior = behavior
        self.calls: list[str] = []

    def generate_content(self, *, model: str, contents: str, config):
        self.calls.append(model)
        return self.behavior(model, len(self.calls))


@pytest.mark.asyncio
async def test_gemini_falls_back_to_secondary_model_on_503():
    settings = Settings(
        gemini_api_key="test-key-configured",
        gemini_model="gemini-3.5-flash-lite",
        gemini_fallback_models="gemini-3.1-flash-lite,gemini-3.5-flash",
        gemini_max_retries_per_model=1,
    )
    service = GeminiCuratorService(settings)

    expected = DigestSynthesisSchema(
        executive_overview="Síntese gerada pelo modelo secundário.",
        selected_articles=[
            SynthesizedArticleSchema(
                candidate_id="C01",
                bibliographic_reference="Costa, A., & Lima, P. (2026). High-accuracy mitogenome assembly.",
                executive_summary="Estudo demonstrou alta acurácia em mitogenomas.",
                problem_statement="Erros em homopolímeros em sequenciamento longo.",
                methodology="Sequenciamento Oxford Nanopore R10.4.1 com montagem via Flye e polimento Medaka.",
                key_findings=["12 mitogenomas circulares montados.", "Alta acurácia de consenso."],
                limitations_and_impact="Amostragem focada em 12 espécies animais.",
                relevance_to_topic="Diretamente relacionado a mitogenômica.",
                relevance_score=9.5,
            )
        ],
    )

    def fake_behavior(model: str, _call_num: int):
        if model == "gemini-3.5-flash-lite":
            raise RuntimeError("503 UNAVAILABLE. This model is currently experiencing high demand.")
        return SimpleNamespace(parsed=expected, text="")

    fake_models = _FakeModelsAPI(fake_behavior)
    service._client = SimpleNamespace(models=fake_models)

    result = await service.synthesize_verified_digest(
        topic="Mitogenômica",
        keywords=["nanopore"],
        language="pt-BR",
        max_articles=3,
        candidates=[_sample_candidate()],
    )

    assert fake_models.calls == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    assert service.last_model_used == "gemini-3.1-flash-lite"
    assert service.last_synthesis_error is None
    assert "Oxford Nanopore R10.4.1" in result.selected_articles[0].methodology


@pytest.mark.asyncio
async def test_fallback_message_distinguishes_api_error_from_missing_key():
    settings = Settings(
        gemini_api_key="test-key-configured",
        gemini_model="gemini-3.5-flash-lite",
        gemini_fallback_models="gemini-3.1-flash-lite",
        gemini_max_retries_per_model=1,
    )
    service = GeminiCuratorService(settings)

    def always_fail(model: str, _call_num: int):
        raise RuntimeError(f"503 UNAVAILABLE on {model}")

    service._client = SimpleNamespace(models=_FakeModelsAPI(always_fail))

    result = await service.synthesize_verified_digest(
        topic="Mitogenômica",
        keywords=[],
        language="pt-BR",
        max_articles=2,
        candidates=[_sample_candidate()],
    )

    assert service.last_synthesis_error is not None
    assert "503 UNAVAILABLE" in service.last_synthesis_error
    findings_joined = " ".join(result.selected_articles[0].key_findings)
    assert "indisponibilidade temporária da API Gemini" in findings_joined
    assert "configure GEMINI_API_KEY" not in findings_joined


def test_schema_normalizes_key_findings_and_clamps_score():
    item = SynthesizedArticleSchema(
        candidate_id="C01",
        bibliographic_reference="Ref",
        executive_summary="Summary",
        problem_statement="Problem",
        methodology="Method",
        key_findings=["f1", "f2", "f3", "f4", "f5", "f6", "  "],
        limitations_and_impact="Impact",
        relevance_to_topic="Relevant",
        relevance_score=12.7,
    )
    assert len(item.key_findings) == 5
    assert item.relevance_score == 10.0


def test_clean_crossref_abstract_strips_jats_xml():
    raw = "<jats:title>Abstract</jats:title><jats:p>Sequenced &amp; assembled <i>12</i> mitogenomes.</jats:p>"
    assert _clean_crossref_abstract(raw) == "Abstract Sequenced & assembled 12 mitogenomes."


@pytest.mark.asyncio
async def test_translate_search_terms_to_english_for_portuguese_query():
    assert _needs_english_translation("Genômica mitocondrial de peixes", ["evolução"]) is True
    assert _needs_english_translation("mitochondrial genome assembly", ["nanopore"]) is False

    settings = Settings(gemini_api_key="test-key-configured", gemini_model="gemini-3.1-flash-lite")
    service = GeminiCuratorService(settings)

    def fake_translate(_model: str, _call_num: int):
        return SimpleNamespace(
            text='{"topic_en": "mitochondrial genomics of fish", "keywords_en": ["evolution", "nanopore"]}'
        )

    service._client = SimpleNamespace(models=_FakeModelsAPI(fake_translate))

    topic_en, kws_en = await service.translate_search_terms_to_english(
        topic="Genômica mitocondrial de peixes",
        keywords=["evolução", "nanopore"],
    )
    assert topic_en == "mitochondrial genomics of fish"
    assert kws_en == ["evolution", "nanopore"]


def test_balanced_pool_interleaves_across_sources():
    candidates = [
        CandidateArticle(
            candidate_id=f"O{i}",
            title=f"OpenAlex paper {i}",
            doi=f"10.1000/oa.{i}",
            source_platform="openalex",
            verification_status="verified_doi",
        )
        for i in range(15)
    ] + [
        CandidateArticle(
            candidate_id=f"P{i}",
            title=f"PubMed paper {i}",
            doi=f"10.1000/pm.{i}",
            source_platform="pubmed",
            verification_status="verified_doi",
        )
        for i in range(5)
    ] + [
        CandidateArticle(
            candidate_id=f"E{i}",
            title=f"Europe PMC paper {i}",
            doi=f"10.1000/epmc.{i}",
            source_platform="europepmc",
            verification_status="verified_doi",
        )
        for i in range(5)
    ]
    pool = _select_balanced_pool(candidates, max_pool=12)
    assert len(pool) == 12
    platforms = {c.source_platform for c in pool}
    assert platforms == {"openalex", "pubmed", "europepmc"}
