from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring as safe_fromstring
from datetime import date, timedelta
from typing import Optional

import httpx

from app.config import Settings
from app.connectors.base import CandidateArticle, parse_iso_date
from app.utils.normalization import extract_arxiv_id

logger = logging.getLogger(__name__)

ARXIV_API_URL = "https://export.arxiv.org/api/query"
ATOM_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
}


def parse_arxiv_atom(xml_text: str, since_date: Optional[date] = None) -> list[CandidateArticle]:
    results: list[CandidateArticle] = []
    if not xml_text.strip():
        return results
    try:
        # defusedxml: upstream XML is untrusted (entity expansion / external entities).
        root = safe_fromstring(xml_text)
    except (ET.ParseError, DefusedXmlException) as exc:
        logger.warning("Failed to parse arXiv Atom XML: %s", exc)
        return results

    for entry in root.findall("atom:entry", ATOM_NS):
        title = " ".join((entry.findtext("atom:title", default="", namespaces=ATOM_NS)).split())
        if not title:
            continue

        published_raw = (entry.findtext("atom:published", default="", namespaces=ATOM_NS) or "").strip()
        pub_iso = published_raw[:10] if len(published_raw) >= 10 else None
        pub_date_obj = parse_iso_date(pub_iso)
        if since_date and pub_date_obj and pub_date_obj < since_date:
            continue

        entry_id = (entry.findtext("atom:id", default="", namespaces=ATOM_NS) or "").strip()
        arxiv_id = extract_arxiv_id(entry_id)

        authors = [
            " ".join((a.findtext("atom:name", default="", namespaces=ATOM_NS)).split())
            for a in entry.findall("atom:author", ATOM_NS)
        ]
        authors = [a for a in authors if a]

        summary = " ".join((entry.findtext("atom:summary", default="", namespaces=ATOM_NS)).split())
        doi = (entry.findtext("arxiv:doi", default="", namespaces=ATOM_NS) or "").strip() or None
        journal_ref = (entry.findtext("arxiv:journal_ref", default="", namespaces=ATOM_NS) or "").strip()
        journal = journal_ref or "arXiv (Preprint)"

        verification = "verified_doi" if doi else "verified_preprint"
        results.append(
            CandidateArticle(
                title=title,
                authors=authors[:12],
                journal=journal,
                published_date=pub_iso,
                doi=doi,
                arxiv_id=arxiv_id,
                url=entry_id,
                abstract=summary[:2500],
                source_platform="arxiv",
                verification_status=verification,
            )
        )
    return results


_ARXIV_STOPWORDS = {
    "and", "for", "the", "with", "from", "using", "into", "about", "over",
    "com", "para", "por", "dos", "das", "nos", "nas", "uma", "sobre",
}


def _tokenize_arxiv(text: str) -> list[str]:
    raw_tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9_-]{2,}", text or "")
    seen: set[str] = set()
    result: list[str] = []
    for tok in raw_tokens:
        low = tok.lower()
        if low in _ARXIV_STOPWORDS or low in seen:
            continue
        seen.add(low)
        result.append(tok)
    return result


def build_arxiv_queries(topic: str, keywords: list[str]) -> list[str]:
    """
    Build progressive arXiv queries:
      1. Focused: (topic_tokens ANDed) AND (kw1 OR kw2 ...)
      2. Broad fallback: topic_tokens ANDed
    """
    topic_tokens = _tokenize_arxiv(topic)[:4]
    if not topic_tokens:
        return []

    topic_clause = " AND ".join(f"all:{tok}" for tok in topic_tokens)
    topic_set = {t.lower() for t in topic_tokens}

    kw_clauses: list[str] = []
    for kw in keywords[:5]:
        kw_tokens = [t for t in _tokenize_arxiv(kw) if t.lower() not in topic_set][:2]
        if not kw_tokens:
            continue
        if len(kw_tokens) == 1:
            kw_clauses.append(f"all:{kw_tokens[0]}")
        else:
            kw_clauses.append("(" + " AND ".join(f"all:{t}" for t in kw_tokens) + ")")

    queries: list[str] = []
    if kw_clauses:
        queries.append(f"({topic_clause}) AND ({' OR '.join(kw_clauses)})")
    queries.append(topic_clause)
    return queries


async def fetch_arxiv_articles(
    *,
    topic: str,
    keywords: list[str],
    lookback_days: int,
    limit: int,
    settings: Settings,
    client: Optional[httpx.AsyncClient] = None,
) -> list[CandidateArticle]:
    since_date = date.today() - timedelta(days=lookback_days)
    queries = build_arxiv_queries(topic, keywords)
    if not queries:
        return []

    headers = {"User-Agent": f"SciDigest/1.0 ({settings.academic_contact_email or 'mailto:support@scidigest.local'})"}
    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=settings.http_timeout_seconds)

    try:
        for search_query in queries:
            params = {
                "search_query": search_query,
                "start": 0,
                "max_results": min(max(limit * 2, 10), 25),
                "sortBy": "submittedDate",
                "sortOrder": "descending",
            }
            resp = await http_client.get(ARXIV_API_URL, params=params, headers=headers)
            resp.raise_for_status()
            parsed = parse_arxiv_atom(resp.text, since_date=since_date)
            if parsed:
                return parsed
        return []
    except Exception as exc:
        logger.warning("arXiv fetch failed for topic=%r: %s", topic, exc)
        return []
    finally:
        if owns_client:
            await http_client.aclose()
