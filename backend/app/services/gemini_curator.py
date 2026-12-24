from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any, Optional

from app.config import Settings
from app.connectors.base import CandidateArticle
from app.schemas import (
    DigestSynthesisSchema,
    SynthesizedArticleSchema,
)

logger = logging.getLogger(__name__)


def _extract_json_block(text: str) -> Optional[str]:
    """Extract JSON payload from plain or markdown-fenced model output."""
    if not text:
        return None
    stripped = text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        return stripped
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", stripped, re.DOTALL)
    if fence:
        return fence.group(1)
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end > start:
        return stripped[start : end + 1]
    return None


def _is_transient_api_error(exc: Exception) -> bool:
    msg = str(exc).upper()
    transient_markers = (
        "503",
        "UNAVAILABLE",
        "429",
        "RESOURCE_EXHAUSTED",
        "500",
        "INTERNAL",
        "502",
        "504",
        "DEADLINE_EXCEEDED",
        "TIMEOUT",
        "TIMED OUT",
        "CONNECTION",
    )
    return any(marker in msg for marker in transient_markers)


def _format_concise_error(exc: Exception) -> str:
    text = " ".join(str(exc).split())
    if len(text) > 220:
        text = text[:217] + "..."
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


_NON_ENGLISH_MARKERS = re.compile(
    r"[áàâãéêíóôõúüçñÁÀÂÃÉÊÍÓÔÕÚÜÇÑ]"
    r"|\b(de|da|do|das|dos|em|para|com|sem|sobre|entre|como|estudo|estudos|analise|análise|"
    r"sequenciamento|genoma|genomas|evolucao|evolução|filogenia|saude|saúde|doenca|doença|"
    r"peixes|plantas|insetos|celulas|células|proteinas|proteínas|diagnostico|diagnóstico|"
    r"tratamento|terapia|aprendizado|maquina|máquina|inteligencia|inteligência|dados)\b",
    re.IGNORECASE,
)


def _needs_english_translation(topic: str, keywords: list[str]) -> bool:
    combined = " ".join([topic, *keywords]).strip()
    return bool(combined and _NON_ENGLISH_MARKERS.search(combined))


def _select_balanced_pool(candidates: list[CandidateArticle], max_pool: int = 18) -> list[CandidateArticle]:
    """
    Select up to `max_pool` candidates while balancing representation across source platforms
    so that no single connector crowds out verified results from PubMed, Europe PMC, Semantic Scholar, SciELO, or arXiv.
    """
    if len(candidates) <= max_pool:
        return list(candidates)

    buckets: dict[str, list[CandidateArticle]] = {}
    for cand in candidates:
        buckets.setdefault(cand.source_platform, []).append(cand)

    platform_order = list(buckets.keys())
    selected: list[CandidateArticle] = []
    idx = 0
    while len(selected) < max_pool:
        added_this_round = False
        for platform in platform_order:
            bucket = buckets[platform]
            if idx < len(bucket):
                selected.append(bucket[idx])
                added_this_round = True
                if len(selected) >= max_pool:
                    break
        if not added_this_round:
            break
        idx += 1
    return selected


class GeminiCuratorService:
    """
    Gemini scientific curator:
      1. Optional Portuguese/Spanish -> English scientific search term translation.
      2. Strict Structured Synthesis via `response_schema` using ONLY verified academic candidates,
         with automatic retries and multi-model fallback on transient 503/429 errors.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client = None
        self.last_synthesis_error: Optional[str] = None
        self.last_model_used: Optional[str] = None

    @property
    def is_configured(self) -> bool:
        return bool(self.settings.gemini_api_key and self.settings.gemini_api_key != "sua_chave_gemini_aqui")

    def _get_client(self):
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    async def translate_search_terms_to_english(
        self,
        *,
        topic: str,
        keywords: list[str],
    ) -> tuple[str, list[str]]:
        """
        Translate non-English (e.g. Portuguese/Spanish) search topic & keywords into concise
        English scientific terms so PubMed, Europe PMC, and arXiv return relevant hits.
        Falls back safely to original terms on any error or when already in English.
        """
        if not self.is_configured or not _needs_english_translation(topic, keywords):
            return topic, list(keywords)

        try:
            return await asyncio.to_thread(
                self._translate_terms_sync,
                topic,
                keywords,
            )
        except Exception as exc:
            logger.info("Query English translation skipped due to error: %s", _format_concise_error(exc))
            return topic, list(keywords)

    def _translate_terms_sync(
        self,
        topic: str,
        keywords: list[str],
    ) -> tuple[str, list[str]]:
        from google.genai import types

        prompt = (
            "Translate the following scientific literature search topic and keywords into concise, "
            "standard English academic search terms suitable for PubMed, Europe PMC, and arXiv. "
            "Keep proper taxon names, acronyms, and already-English terms unchanged. "
            "Respond ONLY with valid JSON: {\"topic_en\": \"...\", \"keywords_en\": [\"...\"]}.\n\n"
            f"Topic: {topic}\n"
            f"Keywords: {json.dumps(keywords, ensure_ascii=False)}"
        )

        client = self._get_client()
        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.0,
            # Thinking models count reasoning tokens against this budget; 256 could yield empty text.
            max_output_tokens=2048,
        )
        models_to_try = self.settings.gemini_model_candidates or [self.settings.gemini_model]

        for model_name in models_to_try:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=config,
                )
                raw_text = getattr(response, "text", "") or ""
                json_blob = _extract_json_block(raw_text) or raw_text
                data = json.loads(json_blob)
                topic_en = " ".join(str(data.get("topic_en") or "").split()).strip()
                raw_kws = data.get("keywords_en")
                keywords_en = (
                    [" ".join(str(k).split()).strip() for k in raw_kws if str(k).strip()]
                    if isinstance(raw_kws, list)
                    else list(keywords)
                )
                if topic_en:
                    logger.info(
                        "Translated search query to English: %r -> %r (keywords=%r)",
                        topic,
                        topic_en,
                        keywords_en,
                    )
                    return topic_en, keywords_en
            except Exception as exc:
                logger.debug("Term translation failed on model=%s: %s", model_name, exc)
                continue

        return topic, list(keywords)

    async def synthesize_verified_digest(
        self,
        *,
        topic: str,
        keywords: list[str],
        language: str,
        max_articles: int,
        candidates: list[CandidateArticle],
    ) -> DigestSynthesisSchema:
        """
        Synthesize structured scientific summaries using strict JSON Structured Outputs.
        Retries transient errors and tries fallback Gemini models before falling back to
        deterministic metadata summaries.
        """
        self.last_synthesis_error = None
        self.last_model_used = None

        if not candidates:
            return DigestSynthesisSchema(
                executive_overview="Nenhum artigo novo correspondente aos critérios e à janela temporal foi encontrado nesta semana.",
                selected_articles=[],
            )

        if not self.is_configured:
            logger.info("GEMINI_API_KEY not configured; using deterministic fallback synthesis.")
            self.last_synthesis_error = "GEMINI_API_KEY não configurada."
            return self._fallback_synthesis(
                topic=topic,
                candidates=candidates[:max_articles],
                language=language,
                api_configured=False,
                error_reason=None,
            )

        try:
            return await asyncio.to_thread(
                self._synthesize_sync,
                topic,
                keywords,
                language,
                max_articles,
                candidates,
            )
        except Exception as exc:
            concise_err = _format_concise_error(exc)
            self.last_synthesis_error = concise_err
            logger.exception("Gemini structured synthesis failed across all configured models; falling back gracefully: %s", concise_err)
            return self._fallback_synthesis(
                topic=topic,
                candidates=candidates[:max_articles],
                language=language,
                api_configured=True,
                error_reason=concise_err,
            )

    def _synthesize_sync(
        self,
        topic: str,
        keywords: list[str],
        language: str,
        max_articles: int,
        candidates: list[CandidateArticle],
    ) -> DigestSynthesisSchema:
        from google.genai import types

        # Cap prompt input to top 18 candidates balanced across source platforms
        pool = _select_balanced_pool(candidates, max_pool=18)
        serialized_candidates = [
            {
                "candidate_id": c.candidate_id,
                "title": c.title,
                "authors": c.authors[:8],
                "journal": c.journal or "Não especificado",
                "published_date": c.published_date or "Não informada",
                "doi": c.doi,
                "canonical_url": c.canonical_url,
                "source_platform": c.source_platform,
                "verification_status": c.verification_status,
                "abstract": c.abstract[:2500] if c.abstract else "Resumo indisponível na fonte; baseie-se apenas no título e metadados sem especular.",
            }
            for c in pool
        ]

        prompt = f"""
Você é um editor científico sênior responsável por produzir um relatório semanal detalhado e rigoroso no idioma "{language}".

Tópico de pesquisa do assinante: {topic}
Palavras-chave de interesse: {", ".join(keywords) if keywords else "nenhuma especificada"}
Quantidade máxima de artigos a selecionar: até {min(max_articles, len(pool))} artigos mais relevantes.

ARTIGOS CANDIDATOS VERIFICADOS (FONTE ÚNICA DE VERDADE):
{json.dumps(serialized_candidates, ensure_ascii=False, indent=2)}

REGRAS ESTRITAS:
1. Selecione EXCLUSIVAMENTE artigos da lista acima usando exatamente o mesmo `candidate_id`.
2. NUNCA invente artigos, autores, resultados numéricos, DOIs ou URLs que não estejam nos candidatos fornecidos.
3. Para `bibliographic_reference`, monte a citação completa fiel aos autores, ano, título, periódico e DOI/URL fornecidos.
4. Para cada artigo selecionado, redija uma análise científica substantiva e aprofundada no idioma "{language}" com base no título e no resumo fornecidos:
   - `executive_summary`: resumo executivo objetivo e completo (3-4 frases explicando contexto, o que foi feito e conclusão principal).
   - `problem_statement`: qual problema científico, questão biológica/técnica ou lacuna de conhecimento o estudo aborda.
   - `methodology`: extraia e descreva em detalhes os aspectos metodológicos presentes no resumo (ex.: delineamento experimental/observacional, organismos/amostras, tecnologias de sequenciamento ou plataformas, ferramentas computacionais, modelos estatísticos ou protocolos). Apenas se o resumo for realmente vazio ou não mencionar nenhum método, informe explicitamente o que pode ser inferido do título e que o resumo da fonte não detalhou os métodos.
   - `key_findings`: lista de 2 a 4 principais resultados, métricas ou contribuições concretas observáveis no resumo.
   - `limitations_and_impact`: limitações apontadas ou implícitas no escopo do estudo e seu impacto científico/prático para a área.
   - `relevance_to_topic`: conexão direta e específica com o tópico e palavras-chave do assinante.
   - `relevance_score`: nota numérica de 0.0 a 10.0.
5. Ordene `selected_articles` do mais relevante para o menos relevante.
""".strip()

        client = self._get_client()
        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=DigestSynthesisSchema,
            temperature=0.2,
            # Headroom for thinking tokens plus up to 15 detailed article analyses.
            max_output_tokens=32768,
        )

        models_to_try = self.settings.gemini_model_candidates or [self.settings.gemini_model]
        max_attempts = max(1, int(self.settings.gemini_max_retries_per_model))
        errors_by_model: list[str] = []

        for model_name in models_to_try:
            for attempt in range(1, max_attempts + 1):
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=config,
                    )
                    result = self._parse_synthesis_response(response)
                    self.last_model_used = model_name
                    if model_name != self.settings.gemini_model:
                        logger.info(
                            "Gemini structured synthesis succeeded using fallback model=%s (primary=%s)",
                            model_name,
                            self.settings.gemini_model,
                        )
                    return result
                except Exception as exc:
                    err_summary = f"{model_name} (tentativa {attempt}/{max_attempts}): {_format_concise_error(exc)}"
                    errors_by_model.append(err_summary)
                    transient = _is_transient_api_error(exc)
                    logger.warning("Gemini synthesis attempt failed: %s", err_summary)
                    if transient and attempt < max_attempts:
                        time.sleep(1.2 * attempt)
                        continue
                    # Move on to next model in fallback chain
                    break

        raise RuntimeError(" | ".join(errors_by_model))

    @staticmethod
    def _parse_synthesis_response(response: Any) -> DigestSynthesisSchema:
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, DigestSynthesisSchema):
            return parsed

        raw_text = getattr(response, "text", "") or ""
        json_blob = _extract_json_block(raw_text) or raw_text
        if not json_blob.strip():
            raise ValueError("Resposta vazia retornada pela API Gemini.")
        return DigestSynthesisSchema.model_validate_json(json_blob)

    @staticmethod
    def _fallback_synthesis(
        *,
        topic: str,
        candidates: list[CandidateArticle],
        language: str,
        api_configured: bool = False,
        error_reason: Optional[str] = None,
    ) -> DigestSynthesisSchema:
        if not api_configured:
            contingency_note = (
                "Síntese gerada em modo de contingência (configure GEMINI_API_KEY no .env para análise aprofundada por IA)."
            )
            limitations_note = (
                "Análise detalhada de limitações disponível após configuração de GEMINI_API_KEY."
            )
        else:
            short_reason = error_reason or "erro temporário na API Gemini"
            contingency_note = (
                f"Síntese gerada em modo de contingência devido à indisponibilidade temporária da API Gemini ({short_reason})."
            )
            limitations_note = (
                "Não foi possível concluir a análise aprofundada via IA nesta execução; tente reexecutar manualmente em alguns instantes."
            )

        items: list[SynthesizedArticleSchema] = []
        for idx, c in enumerate(candidates):
            abstract_snippet = (c.abstract or "").strip()
            if len(abstract_snippet) > 600:
                abstract_snippet = abstract_snippet[:597].rsplit(" ", 1)[0] + "..."
            summary_text = (
                abstract_snippet
                if abstract_snippet
                else "Resumo completo disponível diretamente na publicação original através do link verificado."
            )
            items.append(
                SynthesizedArticleSchema(
                    candidate_id=c.candidate_id,
                    bibliographic_reference=c.format_fallback_citation(),
                    executive_summary=summary_text,
                    problem_statement=f"Estudo recente relacionado ao tema '{topic}'.",
                    methodology="Análise metodológica automática indisponível no modo de contingência; consulte o resumo acima ou o artigo original.",
                    key_findings=[
                        f"Publicação verificada via {c.source_platform} ({c.verification_status}).",
                        contingency_note,
                    ],
                    limitations_and_impact=limitations_note,
                    relevance_to_topic=f"Selecionado automaticamente pela correspondência direta com '{topic}'.",
                    relevance_score=round(max(5.0, 9.0 - idx * 0.4), 1),
                )
            )

        overview = (
            f"Foram identificados {len(items)} novos artigos científicos verificados para o tópico "
            f"\"{topic}\" na janela recente. Consulte os cartões abaixo para referências e links diretos."
            if language.lower().startswith("pt")
            else f"Identified {len(items)} newly verified scientific articles for \"{topic}\"."
        )
        return DigestSynthesisSchema(executive_overview=overview, selected_articles=items)
