from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring as safe_fromstring
from datetime import date, timedelta
from typing import Any, Optional

import httpx

from app.config import Settings
from app.connectors.base import CandidateArticle

logger = logging.getLogger(__name__)

ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
EFETCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"

MONTH_MAP = {
    "jan": "01", "feb": "02", "mar": "03", "apr": "04",
    "may": "05", "jun": "06", "jul": "07", "aug": "08",
    "sep": "09", "oct": "10", "nov": "11", "dec": "12",
}


def _extract_pub_date(article_el: ET.Element) -> Optional[str]:
    # Prefer electronic ArticleDate if present, otherwise JournalIssue PubDate
    for path in (".//ArticleDate", ".//Journal/JournalIssue/PubDate"):
        node = article_el.find(path)
        if node is None:
            continue
        year = (node.findtext("Year") or "").strip()
        if not year.isdigit():
            continue
        month_raw = (node.findtext("Month") or "01").strip()
        if month_raw.isdigit():
            month = month_raw.zfill(2)
        else:
            month = MONTH_MAP.get(month_raw[:3].lower(), "01")
        day_raw = (node.findtext("Day") or "01").strip()
        day = day_raw.zfill(2) if day_raw.isdigit() else "01"
        return f"{year}-{month}-{day}"
    return None


def parse_pubmed_xml(xml_text: str) -> list[CandidateArticle]:
    results: list[CandidateArticle] = []
    if not xml_text.strip():
        return results
    try:
        # defusedxml: upstream XML is untrusted (entity expansion / external entities).
        root = safe_fromstring(xml_text)
    except (ET.ParseError, DefusedXmlException) as exc:
        logger.warning("Failed to parse PubMed XML: %s", exc)
        return results

    for pubmed_article in root.findall(".//PubmedArticle"):
        pmid = (pubmed_article.findtext(".//MedlineCitation/PMID") or "").strip() or None
        article_el = pubmed_article.find(".//Article")
        if article_el is None:
            continue

        title_el = article_el.find("ArticleTitle")
        title = "".join(title_el.itertext()).strip() if title_el is not None else ""
        if not title:
            continue

        authors: list[str] = []
        for author_el in article_el.findall(".//AuthorList/Author"):
            last = (author_el.findtext("LastName") or "").strip()
            fore = (author_el.findtext("ForeName") or author_el.findtext("Initials") or "").strip()
            collective = (author_el.findtext("CollectiveName") or "").strip()
            if last:
                authors.append(f"{fore} {last}".strip())
            elif collective:
                authors.append(collective)

        journal = (article_el.findtext(".//Journal/Title") or "").strip() or None

        abstract_parts: list[str] = []
        for abs_el in article_el.findall(".//Abstract/AbstractText"):
            label = abs_el.attrib.get("Label")
            text = "".join(abs_el.itertext()).strip()
            if text:
                abstract_parts.append(f"{label}: {text}" if label else text)
        abstract = " ".join(abstract_parts)

        doi: Optional[str] = None
        for id_el in pubmed_article.findall(".//PubmedData/ArticleIdList/ArticleId"):
            if (id_el.attrib.get("IdType") or "").lower() == "doi" and id_el.text:
                doi = id_el.text.strip()
                break

        pub_date = _extract_pub_date(article_el)
        verification = "verified_doi" if doi else "verified_pmid"
        results.append(
            CandidateArticle(
                title=title,
                authors=authors[:12],
                journal=journal,
                published_date=pub_date,
                doi=doi,
                pmid=pmid,
                url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else "",
                abstract=abstract[:2500],
                source_platform="pubmed",
                verification_status=verification,
            )
        )
    return results


def _sanitize_pubmed_term(text: str) -> str:
    cleaned = re.sub(r'["()\[\]{}]', " ", text or "")
    return " ".join(cleaned.split()).strip()


def build_pubmed_queries(topic: str, keywords: list[str]) -> list[str]:
    """
    Build progressive PubMed queries avoiding overly strict implicit AND across all keywords:
      1. Focused: (topic) AND (kw1 OR kw2 OR ...)
      2. Broad fallback: topic
    """
    topic_clean = _sanitize_pubmed_term(topic)
    if not topic_clean:
        return []

    kw_terms: list[str] = []
    topic_lower = topic_clean.lower()
    for kw in keywords[:6]:
        k = _sanitize_pubmed_term(kw)
        if k and k.lower() not in topic_lower:
            kw_terms.append(f'"{k}"' if " " in k else k)

    queries: list[str] = []
    if kw_terms:
        or_clause = " OR ".join(kw_terms)
        queries.append(f"({topic_clean}) AND ({or_clause})")
    queries.append(topic_clean)
    return queries


async def fetch_pubmed_articles(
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
    queries = build_pubmed_queries(topic, keywords)
    if not queries:
        return []

    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=settings.http_timeout_seconds)

    try:
        id_list: list[str] = []
        for query in queries:
            search_params: dict[str, Any] = {
                "db": "pubmed",
                "term": query,
                "retmode": "json",
                "retmax": min(max(limit * 2, 10), 20),
                "sort": "pub_date",
                "datetype": "edat",
                "mindate": since.strftime("%Y/%m/%d"),
                "maxdate": today.strftime("%Y/%m/%d"),
            }
            if settings.ncbi_api_key:
                search_params["api_key"] = settings.ncbi_api_key
            if settings.academic_contact_email:
                search_params["email"] = settings.academic_contact_email

            search_resp = await http_client.get(ESEARCH_URL, params=search_params)
            search_resp.raise_for_status()
            id_list = (search_resp.json().get("esearchresult") or {}).get("idlist") or []
            if id_list:
                break

        if not id_list:
            return []

        fetch_params: dict[str, Any] = {
            "db": "pubmed",
            "id": ",".join(id_list),
            "retmode": "xml",
        }
        if settings.ncbi_api_key:
            fetch_params["api_key"] = settings.ncbi_api_key
        if settings.academic_contact_email:
            fetch_params["email"] = settings.academic_contact_email

        fetch_resp = await http_client.get(EFETCH_URL, params=fetch_params)
        fetch_resp.raise_for_status()
        return parse_pubmed_xml(fetch_resp.text)
    except Exception as exc:
        logger.warning("PubMed fetch failed for topic=%r: %s", topic, exc)
        return []
    finally:
        if owns_client:
            await http_client.aclose()
