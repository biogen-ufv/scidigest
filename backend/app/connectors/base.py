from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from app.utils.normalization import (
    canonical_url_from_identifiers,
    compute_article_hash,
    extract_arxiv_id,
    normalize_doi,
)


@dataclass
class CandidateArticle:
    title: str
    authors: list[str] = field(default_factory=list)
    journal: Optional[str] = None
    published_date: Optional[str] = None  # YYYY-MM-DD
    doi: Optional[str] = None
    arxiv_id: Optional[str] = None
    pmid: Optional[str] = None
    url: str = ""
    abstract: str = ""
    source_platform: str = "openalex"  # openalex | europepmc | pubmed | arxiv | semantic_scholar | scielo
    verification_status: str = "unverified"  # verified_doi | verified_pmid | verified_preprint | grounded_web | unverified
    grounding_urls: list[str] = field(default_factory=list)
    candidate_id: str = ""

    def __post_init__(self) -> None:
        self.title = " ".join((self.title or "").split())
        self.doi = normalize_doi(self.doi)
        self.arxiv_id = extract_arxiv_id(self.arxiv_id) or extract_arxiv_id(self.url)
        if not self.url:
            self.url = canonical_url_from_identifiers(
                doi=self.doi,
                arxiv_id=self.arxiv_id,
                pmid=self.pmid,
            )

    @property
    def canonical_url(self) -> str:
        return canonical_url_from_identifiers(
            doi=self.doi,
            arxiv_id=self.arxiv_id,
            pmid=self.pmid,
            fallback_url=self.url,
        )

    @property
    def article_hash(self) -> str:
        return compute_article_hash(
            doi=self.doi,
            arxiv_id=self.arxiv_id,
            pmid=self.pmid,
            url=self.canonical_url,
            title=self.title,
        )

    def format_fallback_citation(self) -> str:
        if self.authors:
            if len(self.authors) > 3:
                author_str = f"{self.authors[0]} et al."
            else:
                author_str = ", ".join(self.authors)
        else:
            author_str = "Autores não informados"
        year = (self.published_date or "")[:4] or "s.d."
        venue = f" {self.journal}." if self.journal else ""
        ref_link = f" https://doi.org/{self.doi}" if self.doi else (f" {self.canonical_url}" if self.canonical_url else "")
        return f"{author_str} ({year}). {self.title}.{venue}{ref_link}".strip()


def build_search_query(topic: str, keywords: list[str]) -> str:
    parts = [topic.strip()]
    for kw in keywords[:4]:
        k = kw.strip()
        if k and k.lower() not in topic.lower():
            parts.append(k)
    return " ".join(parts)


def date_from_parts(date_parts: object) -> Optional[str]:
    """
    Convert Crossref-style ``[year, month, day]`` parts into ``YYYY-MM-DD``.
    Crossref sometimes returns ``[[null]]`` or out-of-range values; those yield None
    instead of raising and aborting a whole batch of results.
    """
    if not isinstance(date_parts, (list, tuple)) or not date_parts:
        return None
    try:
        year = int(date_parts[0])
        month = int(date_parts[1]) if len(date_parts) >= 2 and date_parts[1] is not None else 1
        day = int(date_parts[2]) if len(date_parts) >= 3 and date_parts[2] is not None else 1
        return date(year, month, day).isoformat()
    except (TypeError, ValueError):
        return None


def first_date_parts(item: dict, field_name: str) -> list:
    part_obj = item.get(field_name) or {}
    if not isinstance(part_obj, dict):
        return []
    raw = part_obj.get("date-parts") or [[]]
    first = raw[0] if isinstance(raw, list) and raw else []
    return first if isinstance(first, list) else []


def parse_iso_date(raw: Optional[str]) -> Optional[date]:
    if not raw:
        return None
    cleaned = raw.strip()[:10]
    try:
        return date.fromisoformat(cleaned)
    except ValueError:
        return None
