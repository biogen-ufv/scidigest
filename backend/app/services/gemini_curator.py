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
                executive_overview="No new article matching the criteria and the time window was found this week.",
                selected_articles=[],
            )

        if not self.is_configured:
            logger.info("GEMINI_API_KEY not configured; using deterministic fallback synthesis.")
            self.last_synthesis_error = "GEMINI_API_KEY is not configured."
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
                "journal": c.journal or "Not specified",
                "published_date": c.published_date or "Not reported",
                "doi": c.doi,
                "canonical_url": c.canonical_url,
                "source_platform": c.source_platform,
                "verification_status": c.verification_status,
                "abstract": c.abstract[:2500] if c.abstract else "Abstract not available from the source; rely only on the title and metadata, without speculating.",
            }
            for c in pool
        ]

        prompt = f"""
You are a senior scientific editor responsible for a detailed, rigorous weekly report written in the language "{language}".

Subscriber's research topic: {topic}
Keywords of interest: {", ".join(keywords) if keywords else "none specified"}
Maximum number of articles to select: up to {min(max_articles, len(pool))} of the most relevant ones.

VERIFIED CANDIDATE ARTICLES (SOLE SOURCE OF TRUTH):
{json.dumps(serialized_candidates, ensure_ascii=False, indent=2)}

STRICT RULES:
1. Select ONLY articles from the list above, using exactly the same `candidate_id`.
2. NEVER invent articles, authors, numerical results, DOIs or URLs that are not in the candidates provided.
3. For `bibliographic_reference`, build the full citation faithful to the authors, year, title, journal and DOI/URL provided.
4. For each selected article, write a substantive, in-depth scientific analysis in the language "{language}" based on the title and abstract provided:
   - `executive_summary`: objective, complete executive summary (3-4 sentences on context, what was done and the main conclusion).
   - `problem_statement`: the scientific problem, biological/technical question or knowledge gap the study addresses.
   - `methodology`: extract and describe in detail the methods stated in the abstract (e.g. experimental/observational design, organisms/samples, sequencing technologies or platforms, computational tools, statistical models or protocols). Only if the abstract is really empty or mentions no method, state what can be inferred from the title and that the source abstract did not detail the methods.
   - `key_findings`: list of 2 to 4 main results, metrics or concrete contributions found in the abstract.
   - `limitations_and_impact`: limitations stated or implied by the study's scope, and its scientific/practical impact on the field.
   - `relevance_to_topic`: direct, specific connection to the subscriber's topic and keywords.
   - `relevance_score`: numerical score from 0.0 to 10.0.
5. Order `selected_articles` from most to least relevant.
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
                    err_summary = f"{model_name} (attempt {attempt}/{max_attempts}): {_format_concise_error(exc)}"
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
            raise ValueError("The Gemini API returned an empty response.")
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
                "Summary generated in fallback mode (set GEMINI_API_KEY in .env for in-depth AI analysis)."
            )
            limitations_note = (
                "Detailed analysis of limitations is available once GEMINI_API_KEY is configured."
            )
        else:
            short_reason = error_reason or "temporary Gemini API error"
            contingency_note = (
                f"Summary generated in fallback mode because the Gemini API is temporarily unavailable ({short_reason})."
            )
            limitations_note = (
                "The in-depth AI analysis could not be completed in this run; try running it again manually in a few moments."
            )

        items: list[SynthesizedArticleSchema] = []
        for idx, c in enumerate(candidates):
            abstract_snippet = (c.abstract or "").strip()
            if len(abstract_snippet) > 600:
                abstract_snippet = abstract_snippet[:597].rsplit(" ", 1)[0] + "..."
            summary_text = (
                abstract_snippet
                if abstract_snippet
                else "The full abstract is available in the original publication through the verified link."
            )
            items.append(
                SynthesizedArticleSchema(
                    candidate_id=c.candidate_id,
                    bibliographic_reference=c.format_fallback_citation(),
                    executive_summary=summary_text,
                    problem_statement=f"Recent study related to the topic '{topic}'.",
                    methodology="Automatic analysis of methods is not available in fallback mode; see the summary above or the original article.",
                    key_findings=[
                        f"Publication verified through {c.source_platform} ({c.verification_status}).",
                        contingency_note,
                    ],
                    limitations_and_impact=limitations_note,
                    relevance_to_topic=f"Automatically selected for its direct match with '{topic}'.",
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
