from __future__ import annotations

import html
import logging
import re
from datetime import date, timedelta
from typing import Any, Optional

import httpx

from app.config import Settings
from app.connectors.base import CandidateArticle, build_search_query, date_from_parts, first_date_parts
from app.connectors.crossref import CROSSREF_WORKS_URL
from app.utils.normalization import normalize_doi

logger = logging.getLogger(__name__)

# Official Crossref member IDs belonging to the SciELO network:
#   530  -> FapUNIFESP (SciELO Brazil, SciELO Preprints, SciELO Books; 10.1590, etc.)
#   2516 -> SciELO ANID (Chile; 10.4067, etc.)
#   2868 -> SciELO España / Repisalud (Spain; 10.4321)
#   6689 -> Academy of Science of South Africa / SciELO SA (10.17159)
SCIELO_CROSSREF_MEMBERS = ("530", "2516", "2868", "6689")

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _clean_text(raw: Optional[str]) -> str:
    if not raw or not isinstance(raw, str):
        return ""
    plain = html.unescape(_HTML_TAG_RE.sub(" ", raw))
    return " ".join(plain.split()).strip()


def _extract_scielo_date(item: dict[str, Any]) -> Optional[str]:
    """
    Extract an ISO date from a SciELO Crossref record.
    SciELO deposits often provide only `[year]` in `issued` while recording the exact
    deposit date `[year, month, day]` in `created` or `published-online`.
    Prefer a full 3-part publication date; if publication date only has a year and matches
    (or is ahead of) the Crossref `created` year, use the exact `created` date so newly
    published articles aren't treated as Jan 1st while retroactive historical deposits stay filtered.
    """
    pub_fields = ("published-online", "published-print", "published", "issued")
    earliest_pub_year: Optional[int] = None
    for field_name in pub_fields:
        date_parts = first_date_parts(item, field_name)
        if not date_parts or date_from_parts(date_parts) is None:
            continue
        year = int(date_parts[0])
        if earliest_pub_year is None:
            earliest_pub_year = year
        if len(date_parts) >= 3:
            full = date_from_parts(date_parts)
            if full:
                return full

    created_parts = first_date_parts(item, "created")
    if len(created_parts) >= 3:
        created = date_from_parts(created_parts)
        if created and (earliest_pub_year is None or earliest_pub_year >= int(created_parts[0])):
            return created

    for field_name in (*pub_fields, "created"):
        parsed = date_from_parts(first_date_parts(item, field_name))
        if parsed:
            return parsed

    return None


def _extract_authors(item: dict[str, Any]) -> list[str]:
    authors: list[str] = []
    for author in item.get("author") or []:
        given = (author.get("given") or "").strip()
        family = (author.get("family") or "").strip()
        name = (author.get("name") or "").strip()
        full = f"{given} {family}".strip() or name
        if full:
            authors.append(full)
    return authors[:12]


def build_scielo_queries(topic: str, keywords: list[str]) -> list[str]:
    """Build focused (topic + keywords) and broad (topic only) queries for SciELO."""
    topic_clean = " ".join((topic or "").split()).strip()
    if not topic_clean:
        return []

    focused = build_search_query(topic_clean, keywords)
    queries = [focused]
    if topic_clean.lower() != focused.lower():
        queries.append(topic_clean)
    return queries


def parse_scielo_crossref_item(item: dict[str, Any]) -> Optional[CandidateArticle]:
    titles = item.get("title") or []
    raw_title = titles[0] if isinstance(titles, list) and titles else ""
    title = _clean_text(raw_title).rstrip(".")
    if not title:
        return None

    doi = normalize_doi(item.get("DOI"))
    item_type = str(item.get("type") or "").strip().lower()
    is_preprint = item_type == "posted-content" or (doi is not None and "scielopreprints" in doi.lower())

    container = item.get("container-title") or []
    journal_raw = container[0] if isinstance(container, list) and container else ""
    journal = _clean_text(journal_raw) or ("SciELO Preprints" if is_preprint else "SciELO")

    authors = _extract_authors(item)
    pub_date = _extract_scielo_date(item)
    abstract = _clean_text(item.get("abstract"))
    url = f"https://doi.org/{doi}" if doi else str(item.get("URL") or "").strip()

    if doi:
        verification = "verified_doi"
    elif is_preprint:
        verification = "verified_preprint"
    else:
        verification = "grounded_web"

    return CandidateArticle(
        title=title,
        authors=authors,
        journal=journal,
        published_date=pub_date,
        doi=doi,
        url=url,
        abstract=abstract[:2500],
        source_platform="scielo",
        verification_status=verification,
    )


async def fetch_scielo_articles(
    *,
    topic: str,
    keywords: list[str],
    lookback_days: int,
    limit: int,
    settings: Settings,
    client: Optional[httpx.AsyncClient] = None,
) -> list[CandidateArticle]:
    queries = build_scielo_queries(topic, keywords)
    if not queries:
        return []

    since_date = (date.today() - timedelta(days=lookback_days)).isoformat()
    member_filters = ",".join(f"member:{member_id}" for member_id in SCIELO_CROSSREF_MEMBERS)
    filter_expr = f"{member_filters},from-created-date:{since_date}"
    rows = min(max(limit * 2, 10), 25)

    headers = {
        "User-Agent": f"SciDigest/1.0 (mailto:{settings.academic_contact_email or 'support@scidigest.local'})"
    }
    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=settings.http_timeout_seconds)

    try:
        for query in queries:
            params: dict[str, Any] = {
                "query": query,
                "filter": filter_expr,
                "sort": "relevance",
                "rows": rows,
            }
            if settings.academic_contact_email:
                params["mailto"] = settings.academic_contact_email

            resp = await http_client.get(CROSSREF_WORKS_URL, params=params, headers=headers)
            resp.raise_for_status()
            payload = resp.json()
            raw_items = ((payload.get("message") or {}).get("items")) or []
            parsed = [
                cand
                for item in raw_items
                if (cand := parse_scielo_crossref_item(item)) is not None
            ]
            if parsed:
                return parsed
        return []
    except Exception as exc:
        logger.warning("SciELO fetch failed for topic=%r: %s", topic, exc)
        return []
    finally:
        if owns_client:
            await http_client.aclose()
