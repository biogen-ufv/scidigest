from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any, Optional

import httpx

from app.config import Settings
from app.connectors.base import CandidateArticle, build_search_query

logger = logging.getLogger(__name__)

OPENALEX_WORKS_URL = "https://api.openalex.org/works"


def reconstruct_abstract(inverted_index: Optional[dict[str, list[int]]]) -> str:
    """Reconstruct plain-text abstract from OpenAlex abstract_inverted_index."""
    if not inverted_index or not isinstance(inverted_index, dict):
        return ""
    position_words: list[tuple[int, str]] = []
    for word, positions in inverted_index.items():
        for pos in positions:
            position_words.append((pos, word))
    position_words.sort(key=lambda item: item[0])
    return " ".join(word for _, word in position_words).strip()


def parse_openalex_work(work: dict[str, Any]) -> Optional[CandidateArticle]:
    title = (work.get("display_name") or work.get("title") or "").strip()
    if not title:
        return None

    authors: list[str] = []
    for authorship in work.get("authorships") or []:
        author_obj = authorship.get("author") or {}
        name = (author_obj.get("display_name") or "").strip()
        if name:
            authors.append(name)

    primary_location = work.get("primary_location") or {}
    source_obj = primary_location.get("source") or {}
    journal = (source_obj.get("display_name") or "").strip() or None
    landing_url = (
        primary_location.get("landing_page_url")
        or work.get("doi")
        or work.get("id")
        or ""
    )

    doi = work.get("doi")
    ids = work.get("ids") or {}
    pmid_raw = ids.get("pmid") or ""
    pmid = pmid_raw.rstrip("/").split("/")[-1] if pmid_raw else None

    abstract = reconstruct_abstract(work.get("abstract_inverted_index"))
    pub_date = work.get("publication_date")

    verification = "verified_doi" if doi else ("verified_pmid" if pmid else "grounded_web")
    return CandidateArticle(
        title=title,
        authors=authors[:12],
        journal=journal,
        published_date=pub_date,
        doi=doi,
        pmid=pmid,
        url=landing_url,
        abstract=abstract[:2500],
        source_platform="openalex",
        verification_status=verification,
    )


async def fetch_openalex_articles(
    *,
    topic: str,
    keywords: list[str],
    lookback_days: int,
    limit: int,
    settings: Settings,
    client: Optional[httpx.AsyncClient] = None,
) -> list[CandidateArticle]:
    since_date = (date.today() - timedelta(days=lookback_days)).isoformat()
    query = build_search_query(topic, keywords)

    params: dict[str, Any] = {
        "search": query,
        "filter": f"from_publication_date:{since_date},type:article|preprint|review",
        "sort": "publication_date:desc",
        "per-page": min(max(limit * 2, 10), 25),
    }
    if settings.academic_contact_email:
        params["mailto"] = settings.academic_contact_email

    headers = {"User-Agent": f"SciDigest/1.0 ({settings.academic_contact_email or 'mailto:support@scidigest.local'})"}
    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=settings.http_timeout_seconds)

    try:
        response = await http_client.get(OPENALEX_WORKS_URL, params=params, headers=headers)
        response.raise_for_status()
        payload = response.json()
        results: list[CandidateArticle] = []
        for work in payload.get("results") or []:
            parsed = parse_openalex_work(work)
            if parsed:
                results.append(parsed)
        return results
    except Exception as exc:
        logger.warning("OpenAlex fetch failed for topic=%r: %s", topic, exc)
        return []
    finally:
        if owns_client:
            await http_client.aclose()
