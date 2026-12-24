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
        raise ValueError("The topic must have at least 3 characters.")
    return cleaned


def _clean_string_list(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        s = " ".join(item.split())
        if len(s) > MAX_LIST_ITEM_LENGTH:
            raise ValueError(f"Each item must have at most {MAX_LIST_ITEM_LENGTH} characters.")
        if s and s.lower() not in seen:
            seen.add(s.lower())
            result.append(s)
    return result


def _clean_sources(items: list[str]) -> list[str]:
    cleaned = [s.strip().lower() for s in items if s.strip().lower() in VALID_SOURCES]
    if not cleaned:
        raise ValueError(f"Choose at least one valid source: {sorted(VALID_SOURCES)}")
    return list(dict.fromkeys(cleaned))


def _clean_time(v: str) -> str:
    if not TIME_PATTERN.match(v.strip()):
        raise ValueError("preferred_time must be in HH:MM format (00:00 to 23:59).")
    return v.strip()


def _clean_timezone(v: str) -> str:
    tz = v.strip()
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Invalid IANA time zone: {tz}") from exc
    return tz


def _clean_language(v: str) -> str:
    lang = v.strip()
    if not LANGUAGE_PATTERN.match(lang):
        raise ValueError("language must be a language code such as 'en' or 'pt-BR'.")
    return lang


class SubscriptionCreate(BaseModel):
    email: EmailStr
    topic: str = Field(..., min_length=3, max_length=300)
    keywords: list[str] = Field(default_factory=list, max_length=15)
    preferred_domains: list[str] = Field(default_factory=list, max_length=15)
    sources: list[str] = Field(
        default_factory=lambda: list(DEFAULT_SOURCES)
    )
    language: str = Field(default="en-US", max_length=16)
    day_of_week: int = Field(default=0, ge=0, le=6, description="0=Monday .. 6=Sunday")
    preferred_time: str = Field(default="08:00", description="HH:MM format")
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
            raise ValueError("Null is not allowed; omit the field to leave it unchanged.")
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
        description="Exactly the candidate_id given in the input list for this article.",
    )
    bibliographic_reference: str = Field(
        ...,
        description="Full bibliographic reference (APA style with the authors, year, title, journal and DOI/URL provided).",
    )
    executive_summary: str = Field(
        ...,
        description="Clear, objective executive summary in 2-4 sentences.",
    )
    problem_statement: str = Field(
        ...,
        description="Scientific problem or gap investigated by the study.",
    )
    methodology: str = Field(
        ...,
        description="Experimental, computational or review approach taken by the authors (detail the methods, organisms/samples, tools and analyses described in the abstract).",
    )
    key_findings: list[str] = Field(
        ...,
        description="List of 2 to 4 main concrete findings of the article.",
    )
    limitations_and_impact: str = Field(
        ...,
        description="Reported limitations and scientific or practical impact.",
    )
    relevance_to_topic: str = Field(
        ...,
        description="Why this study is relevant to the subscriber's topic.",
    )
    relevance_score: float = Field(
        ...,
        description="Relevance score for the subscriber's topic (number from 0.0 to 10.0).",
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
            return ["Main findings are described in the executive summary."]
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
        description="One-paragraph weekly executive overview connecting the main selected advances.",
    )
    selected_articles: list[SynthesizedArticleSchema] = Field(
        default_factory=list,
        description="Articles selected and summarized exclusively from the candidates provided.",
    )
