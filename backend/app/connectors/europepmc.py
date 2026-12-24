from __future__ import annotations

import html
import logging
import re
from datetime import date, timedelta
from typing import Any, Optional

import httpx

from app.config import Settings
from app.connectors.base import CandidateArticle

logger = logging.getLogger(__name__)

EUROPEPMC_SEARCH_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _clean_text(raw: Optional[str]) -> str:
    if not raw or not isinstance(raw, str):
        return ""
    plain = html.unescape(_HTML_TAG_RE.sub(" ", raw))
    return " ".join(plain.split()).strip()


def _sanitize_clause(text: str) -> str:
    cleaned = re.sub(r'["()\[\]{}]', " ", text or "")
    return " ".join(cleaned.split()).strip()


def _format_term(term: str) -> str:
    cleaned = _sanitize_clause(term)
    if not cleaned:
        return ""
    if " " in cleaned:
        return f'"{cleaned}"'
    return cleaned


def build_europepmc_queries(
    topic: str,
    keywords: list[str],
    *,
    since: date,
    today: date,
) -> list[str]:
    """
    Build progressive Europe PMC queries:
      1. Focused: (topic) AND (kw1 OR kw2 OR ...) within date window
      2. Broad fallback: (topic) within date window
    """
    topic_clean = _sanitize_clause(topic)
    if not topic_clean:
        return []

    date_filter = f"FIRST_PDATE:[{since.isoformat()} TO {today.isoformat()}]"
    kw_clauses: list[str] = []
    topic_lower = topic_clean.lower()
    for kw in keywords[:6]:
        formatted = _format_term(kw)
        if formatted and formatted.strip('"').lower() not in topic_lower:
            kw_clauses.append(formatted)

    queries: list[str] = []
    if kw_clauses:
        or_block = " OR ".join(kw_clauses)
        queries.append(f"({topic_clean}) AND ({or_block}) AND ({date_filter})")
    queries.append(f"({topic_clean}) AND ({date_filter})")
    return queries


def parse_europepmc_result(item: dict[str, Any]) -> Optional[CandidateArticle]:
    title = _clean_text(item.get("title")).rstrip(".")
    if not title:
        return None

    authors: list[str] = []
    author_list = ((item.get("authorList") or {}).get("author")) or []
    for author_obj in author_list:
        first = (author_obj.get("firstName") or "").strip()
        last = (author_obj.get("lastName") or "").strip()
        full = (author_obj.get("fullName") or "").strip()
        collective = (author_obj.get("collectiveName") or "").strip()
        if first and last:
            authors.append(f"{first} {last}")
        elif full:
            authors.append(full)
        elif last:
            authors.append(last)
        elif collective:
            authors.append(collective)

    if not authors:
        author_string = (item.get("authorString") or "").strip().rstrip(".")
        if author_string:
            authors = [a.strip() for a in author_string.split(",") if a.strip()]

    journal_info = item.get("journalInfo") or {}
    journal_obj = journal_info.get("journal") or {}
    book_details = item.get("bookOrReportDetails") or {}
    source_code = (item.get("source") or "").strip().upper()

    journal = (
        (journal_obj.get("title") or "").strip()
        or (item.get("journalTitle") or "").strip()
        or (book_details.get("publisher") or "").strip()
        or ("Preprint (Europe PMC)" if source_code == "PPR" else None)
    )

    doi = (item.get("doi") or "").strip() or None
    pmid = (item.get("pmid") or "").strip() or None
    if pmid and not pmid.isdigit():
        pmid = None

    ext_id = (item.get("id") or "").strip()
    if doi:
        landing_url = f"https://doi.org/{doi}"
    elif pmid:
        landing_url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"
    elif source_code and ext_id:
        landing_url = f"https://europepmc.org/article/{source_code}/{ext_id}"
    else:
        landing_url = ""

    pub_date = (
        (item.get("firstPublicationDate") or "").strip()
        or (item.get("electronicPublicationDate") or "").strip()
        or None
    )
    if not pub_date:
        pub_year = str(item.get("pubYear") or "").strip()
        if pub_year.isdigit() and len(pub_year) == 4:
            pub_date = f"{pub_year}-01-01"

    abstract = _clean_text(item.get("abstractText"))

    if doi:
        verification = "verified_doi"
    elif pmid or item.get("pmcid"):
        verification = "verified_pmid"
    elif source_code == "PPR":
        verification = "verified_preprint"
    else:
        verification = "grounded_web"

    return CandidateArticle(
        title=title,
        authors=authors[:12],
        journal=journal,
        published_date=pub_date,
        doi=doi,
        pmid=pmid,
        url=landing_url,
        abstract=abstract[:2500],
        source_platform="europepmc",
        verification_status=verification,
    )


async def fetch_europepmc_articles(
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
    queries = build_europepmc_queries(topic, keywords, since=since, today=today)
    if not queries:
        return []

    page_size = min(max(limit * 2, 10), 25)
    headers = {
        "User-Agent": f"SciDigest/1.0 ({settings.academic_contact_email or 'mailto:support@scidigest.local'})"
    }
    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=settings.http_timeout_seconds)

    try:
        for query in queries:
            params: dict[str, Any] = {
                "query": query,
                "format": "json",
                "resultType": "core",
                "pageSize": page_size,
                "sort": "P_PDATE_D desc",
            }
            resp = await http_client.get(EUROPEPMC_SEARCH_URL, params=params, headers=headers)
            resp.raise_for_status()
            payload = resp.json()
            raw_items = ((payload.get("resultList") or {}).get("result")) or []
            parsed = [
                cand
                for item in raw_items
                if (cand := parse_europepmc_result(item)) is not None
            ]
            if parsed:
                return parsed
        return []
    except Exception as exc:
        logger.warning("Europe PMC fetch failed for topic=%r: %s", topic, exc)
        return []
    finally:
        if owns_client:
            await http_client.aclose()
