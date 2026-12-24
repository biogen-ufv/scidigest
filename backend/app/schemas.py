from __future__ import annotations

import re
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

VALID_SOURCES = {"openalex", "europepmc", "pubmed", "arxiv", "semantic_scholar", "scielo"}
DEFAULT_SOURCES = ["openalex", "europepmc", "pubmed", "arxiv", "semantic_scholar", "scielo"]
TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
LANGUAGE_PATTERN = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?$")
MAX_LIST_ITEM_LENGTH = 120


def _clean_topic(v: str) -> str:
    # Collapsing whitespace also strips CR/LF, preventing broken e-mail Subject headers.
    cleaned = " ".join(v.split())
    if len(cleaned) < 3:
        raise ValueError("O tópico deve ter pelo menos 3 caracteres.")
    return cleaned


def _clean_string_list(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        s = " ".join(item.split())
        if len(s) > MAX_LIST_ITEM_LENGTH:
            raise ValueError(f"Cada item deve ter no máximo {MAX_LIST_ITEM_LENGTH} caracteres.")
        if s and s.lower() not in seen:
            seen.add(s.lower())
            result.append(s)
    return result


def _clean_sources(items: list[str]) -> list[str]:
    cleaned = [s.strip().lower() for s in items if s.strip().lower() in VALID_SOURCES]
    if not cleaned:
        raise ValueError(f"Escolha ao menos uma fonte válida: {sorted(VALID_SOURCES)}")
    return list(dict.fromkeys(cleaned))


def _clean_time(v: str) -> str:
    if not TIME_PATTERN.match(v.strip()):
        raise ValueError("preferred_time deve estar no formato HH:MM (00:00 a 23:59).")
    return v.strip()


def _clean_timezone(v: str) -> str:
    tz = v.strip()
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Fuso horário IANA inválido: {tz}") from exc
    return tz


def _clean_language(v: str) -> str:
    lang = v.strip()
    if not LANGUAGE_PATTERN.match(lang):
        raise ValueError("language deve ser um código de idioma como 'pt-BR' ou 'en'.")
    return lang


class SubscriptionCreate(BaseModel):
    email: EmailStr
    topic: str = Field(..., min_length=3, max_length=300)
    keywords: list[str] = Field(default_factory=list, max_length=15)
    preferred_domains: list[str] = Field(default_factory=list, max_length=15)
    sources: list[str] = Field(
        default_factory=lambda: list(DEFAULT_SOURCES)
    )
    language: str = Field(default="pt-BR", max_length=16)
    day_of_week: int = Field(default=0, ge=0, le=6, description="0=Segunda .. 6=Domingo")
    preferred_time: str = Field(default="08:00", description="Formato HH:MM")
    timezone: str = Field(default="America/Sao_Paulo")
    lead_minutes: int = Field(default=30, ge=5, le=120)
    max_articles: int = Field(default=6, ge=1, le=15)
    lookback_days: int = Field(default=14, ge=3, le=30)

    @field_validator("topic")
    @classmethod
    def clean_topic(cls, v: str) -> str:
        return _clean_topic(v)

    @field_validator("keywords", "preferred_domains")
    @classmethod
    def clean_string_list(cls, items: list[str]) -> list[str]:
        return _clean_string_list(items)

    @field_validator("sources")
    @classmethod
    def validate_sources(cls, items: list[str]) -> list[str]:
        return _clean_sources(items)

    @field_validator("preferred_time")
    @classmethod
    def validate_preferred_time(cls, v: str) -> str:
        return _clean_time(v)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, v: str) -> str:
        return _clean_timezone(v)

    @field_validator("language")
    @classmethod
    def validate_language(cls, v: str) -> str:
        return _clean_language(v)


class SubscriptionUpdate(BaseModel):
    topic: Optional[str] = Field(default=None, min_length=3, max_length=300)
    keywords: Optional[list[str]] = Field(default=None, max_length=15)
    preferred_domains: Optional[list[str]] = Field(default=None, max_length=15)
    sources: Optional[list[str]] = None
    language: Optional[str] = Field(default=None, max_length=16)
    day_of_week: Optional[int] = Field(default=None, ge=0, le=6)
    preferred_time: Optional[str] = None
    timezone: Optional[str] = None
    lead_minutes: Optional[int] = Field(default=None, ge=5, le=120)
    max_articles: Optional[int] = Field(default=None, ge=1, le=15)
    lookback_days: Optional[int] = Field(default=None, ge=3, le=30)
    is_active: Optional[bool] = None

    @field_validator("*", mode="before")
    @classmethod
    def reject_explicit_null(cls, v):
        # Every column is NOT NULL: an explicit null must be a 422, not a 500 on commit.
        if v is None:
            raise ValueError("Valor nulo não permitido; omita o campo para não alterá-lo.")
        return v

    @field_validator("topic")
    @classmethod
    def clean_topic(cls, v: str) -> str:
        return _clean_topic(v)

    @field_validator("keywords", "preferred_domains")
    @classmethod
    def clean_string_list(cls, items: list[str]) -> list[str]:
        return _clean_string_list(items)

    @field_validator("sources")
    @classmethod
    def validate_sources(cls, items: list[str]) -> list[str]:
        return _clean_sources(items)

    @field_validator("preferred_time")
    @classmethod
    def validate_preferred_time(cls, v: str) -> str:
        return _clean_time(v)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, v: str) -> str:
        return _clean_timezone(v)

    @field_validator("language")
    @classmethod
    def validate_language(cls, v: str) -> str:
        return _clean_language(v)


class SubscriptionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    topic: str
    keywords: list[str]
    preferred_domains: list[str]
    sources: list[str]
    language: str
    day_of_week: int
    preferred_time: str
    timezone: str
    lead_minutes: int
    max_articles: int
    lookback_days: int
    access_token: str
    manage_token: str
    is_active: bool
    is_confirmed: bool = True
    # True on signup when the tokens were withheld and sent by e-mail instead (double opt-in).
    confirmation_required: bool = False
    digest_url: str = ""
    manage_url: str = ""
    created_at: datetime
    updated_at: datetime


class PublicSubscriptionInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    topic: str
    keywords: list[str]
    sources: list[str]
    language: str
    day_of_week: int
    preferred_time: str
    timezone: str
    is_active: bool
    access_token: str


class ArticleSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    article_hash: str
    title: str
    authors: list[str]
    journal: Optional[str]
    published_date: Optional[str]
    doi: Optional[str]
    canonical_url: str
    source_platform: str
    verification_status: str
    bibliographic_reference: str
    executive_summary: str
    problem_statement: str
    methodology: str
    key_findings: list[str]
    limitations_and_impact: str
    relevance_to_topic: str
    relevance_score: float
    grounding_urls: list[str]


class WeeklyDigestSummaryItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    week_key: str
    is_manual: bool
    period_start: datetime
    period_end: datetime
    status: str
    article_count: int
    email_status: str
    email_sent_at: Optional[datetime]
    created_at: datetime


class WeeklyDigestDetailResponse(WeeklyDigestSummaryItem):
    executive_overview: str
    error_message: Optional[str] = None
    articles: list[ArticleSummaryResponse] = Field(default_factory=list)


class DigestPageResponse(BaseModel):
    subscription: PublicSubscriptionInfo
    available_weeks: list[WeeklyDigestSummaryItem]
    selected_digest: Optional[WeeklyDigestDetailResponse] = None
    total_sent_articles: int = 0


class TriggerCurationRequest(BaseModel):
    send_email: bool = True
    # Deprecated: kept for API compatibility; manual triggers are always manual runs.
    force_manual_slot: bool = True


class TriggerCurationResponse(BaseModel):
    digest: WeeklyDigestDetailResponse
    email_dispatched: bool
    email_message: str


class TestEmailResponse(BaseModel):
    sent: bool
    message: str


# ==============================================================================
# Gemini Strict Structured Output Schemas (Pydantic -> response_schema)
# ==============================================================================


class SynthesizedArticleSchema(BaseModel):
    candidate_id: str = Field(
        ...,
        description="Exatamente o candidate_id fornecido na lista de entrada para este artigo.",
    )
    bibliographic_reference: str = Field(
        ...,
        description="Referência bibliográfica completa (formato APA/ABNT com autores, ano, título, periódico e DOI/URL fornecidos).",
    )
    executive_summary: str = Field(
        ...,
        description="Resumo executivo claro e objetivo em 2-4 frases.",
    )
    problem_statement: str = Field(
        ...,
        description="Problema científico ou lacuna investigada pelo estudo.",
    )
    methodology: str = Field(
        ...,
        description="Abordagem experimental, computacional ou revisão adotada pelos autores (detalhe métodos, organismos/amostras, ferramentas e análises descritas no resumo).",
    )
    key_findings: list[str] = Field(
        ...,
        description="Lista de 2 a 4 principais achados concretos do artigo.",
    )
    limitations_and_impact: str = Field(
        ...,
        description="Limitações relatadas e impacto científico ou prático.",
    )
    relevance_to_topic: str = Field(
        ...,
        description="Por que este estudo é relevante para o tópico pesquisado pelo assinante.",
    )
    relevance_score: float = Field(
        ...,
        description="Nota de relevância para o tópico do assinante (número de 0.0 a 10.0).",
    )

    @field_validator("key_findings", mode="before")
    @classmethod
    def normalize_key_findings(cls, value):
        if isinstance(value, str):
            items = [value.strip()] if value.strip() else []
        elif isinstance(value, list):
            items = [str(item).strip() for item in value if str(item).strip()]
        else:
            items = []
        if not items:
            return ["Principais achados descritos no resumo executivo."]
        return items[:5]

    @field_validator("relevance_score", mode="before")
    @classmethod
    def clamp_relevance_score(cls, value):
        try:
            score = float(value)
        except (TypeError, ValueError):
            return 5.0
        return round(min(10.0, max(0.0, score)), 1)


class DigestSynthesisSchema(BaseModel):
    executive_overview: str = Field(
        ...,
        description="Panorama executivo semanal em 1 parágrafo conectando os principais avanços selecionados.",
    )
    selected_articles: list[SynthesizedArticleSchema] = Field(
        default_factory=list,
        description="Artigos selecionados e sintetizados exclusivamente a partir dos candidatos fornecidos.",
    )
