from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, timedelta
from typing import Any, Optional

import httpx

from app.config import Settings
from app.connectors.base import CandidateArticle

logger = logging.getLogger(__name__)

SEMANTIC_SCHOLAR_BULK_URL = "https://api.semanticscholar.org/graph/v1/paper/search/bulk"
SEMANTIC_SCHOLAR_FIELDS = (
    "paperId,title,abstract,authors,venue,publicationVenue,year,publicationDate,externalIds,url"
)
_OPERATOR_RE = re.compile(r'["()\[\]{}+|~*\-]')


def _sanitize_term(text: str) -> str:
    cleaned = _OPERATOR_RE.sub(" ", text or "")
    return " ".join(cleaned.split()).strip()


def _format_clause(term: str) -> str:
    cleaned = _sanitize_term(term)
    if not cleaned:
        return ""
    if " " in cleaned:
        return f'"{cleaned}"'
    return cleaned


def build_semantic_scholar_queries(topic: str, keywords: list[str]) -> list[str]:
    """
    Build progressive Semantic Scholar bulk boolean queries:
      1. Focused: (topic) + (kw1 | kw2 | ...)
      2. Broad fallback: topic
    """
    topic_clean = _sanitize_term(topic)
    if not topic_clean:
        return []

    kw_clauses: list[str] = []
    topic_lower = topic_clean.lower()
    for kw in keywords[:6]:
        formatted = _format_clause(kw)
        if formatted and formatted.strip('"').lower() not in topic_lower:
            kw_clauses.append(formatted)

    queries: list[str] = []
    if kw_clauses:
        or_block = " | ".join(kw_clauses)
        queries.append(f"({topic_clean}) + ({or_block})")
    queries.append(topic_clean)
    return queries


def parse_semantic_scholar_paper(item: dict[str, Any]) -> Optional[CandidateArticle]:
    title = " ".join(str(item.get("title") or "").split()).strip()
    if not title:
        return None

    authors: list[str] = []
    for author_obj in item.get("authors") or []:
        name = " ".join(str(author_obj.get("name") or "").split()).strip()
        if name:
            authors.append(name)

    pub_venue = item.get("publicationVenue") or {}
    journal = (
        " ".join(str(pub_venue.get("name") or "").split()).strip()
        or " ".join(str(item.get("venue") or "").split()).strip()
        or None
    )

    ext_ids = item.get("externalIds") or {}
    doi = str(ext_ids.get("DOI") or "").strip() or None
    arxiv_id = str(ext_ids.get("ArXiv") or "").strip() or None
    pmid_raw = str(ext_ids.get("PubMed") or "").strip()
    pmid = pmid_raw if pmid_raw.isdigit() else None

    paper_id = str(item.get("paperId") or "").strip()
    url = str(item.get("url") or "").strip()
    if not url and paper_id:
        url = f"https://www.semanticscholar.org/paper/{paper_id}"

    pub_date = str(item.get("publicationDate") or "").strip() or None
    if not pub_date:
        year = item.get("year")
        if isinstance(year, int) and 1900 <= year <= 2100:
            pub_date = f"{year:04d}-01-01"

    abstract = " ".join(str(item.get("abstract") or "").split()).strip()

    if doi:
        verification = "verified_doi"
    elif pmid:
        verification = "verified_pmid"
    elif arxiv_id:
        verification = "verified_preprint"
    else:
        verification = "grounded_web"

    return CandidateArticle(
        title=title,
        authors=authors[:12],
        journal=journal,
        published_date=pub_date,
        doi=doi,
        arxiv_id=arxiv_id,
        pmid=pmid,
        url=url,
        abstract=abstract[:2500],
        source_platform="semantic_scholar",
        verification_status=verification,
    )


async def fetch_semantic_scholar_articles(
    *,
    topic: str,
    keywords: list[str],
    lookback_days: int,
    limit: int,
    settings: Settings,
    client: Optional[httpx.AsyncClient] = None,
) -> list[CandidateArticle]:
    today = date.today()
    since = today - timedelta(days=lookback_days)
    queries = build_semantic_scholar_queries(topic, keywords)
    if not queries:
        return []

    max_items = min(max(limit * 2, 10), 25)
    headers = {
        "User-Agent": f"SciDigest/1.0 ({settings.academic_contact_email or 'mailto:support@scidigest.local'})"
    }
    api_key = (settings.semantic_scholar_api_key or "").strip()
    if api_key:
        headers["x-api-key"] = api_key

    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=settings.http_timeout_seconds)

    try:
        for query in queries:
            params: dict[str, Any] = {
                "query": query,
                "fields": SEMANTIC_SCHOLAR_FIELDS,
                "publicationDateOrYear": f"{since.isoformat()}:{today.isoformat()}",
                "sort": "publicationDate:desc",
            }
            payload: Optional[dict[str, Any]] = None
            try:
                for attempt in range(1, 4):
                    resp = await http_client.get(
                        SEMANTIC_SCHOLAR_BULK_URL,
                        params=params,
                        headers=headers,
                    )
                    if resp.status_code in (429, 503) and attempt < 3:
                        retry_after_raw = resp.headers.get("Retry-After", "")
                        try:
                            delay = min(float(retry_after_raw), 4.0)
                        except ValueError:
                            delay = 1.0 * attempt
                        await asyncio.sleep(max(0.5, delay))
                        continue
                    resp.raise_for_status()
                    payload = resp.json()
                    break
            except Exception as exc:
                # Try the next (broader) query instead of giving up on the whole source.
                logger.info("Semantic Scholar query failed (%s); trying fallback query.", exc)
                continue

            if not payload:
                continue

            results: list[CandidateArticle] = []
            for item in payload.get("data") or []:
                parsed = parse_semantic_scholar_paper(item)
                if parsed:
                    results.append(parsed)
                    if len(results) >= max_items:
                        break
            if results:
                return results
        return []
    except Exception as exc:
        logger.warning("Semantic Scholar fetch failed for topic=%r: %s", topic, exc)
        return []
    finally:
        if owns_client:
            await http_client.aclose()
