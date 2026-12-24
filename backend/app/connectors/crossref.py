from __future__ import annotations

import html
import logging
import re
from typing import Any, Optional
from urllib.parse import quote

import httpx

from app.config import Settings
from app.connectors.base import CandidateArticle, date_from_parts, first_date_parts
from app.utils.normalization import normalize_doi, title_similarity

logger = logging.getLogger(__name__)

CROSSREF_WORKS_URL = "https://api.crossref.org/works"


def _extract_crossref_date(item: dict[str, Any]) -> Optional[str]:
    for field_name in ("published-online", "published-print", "issued", "created"):
        parsed = date_from_parts(first_date_parts(item, field_name))
        if parsed:
            return parsed
    return None


_TAG_RE = re.compile(r"<[^>]+>")


def _clean_crossref_abstract(raw: Optional[str]) -> str:
    if not raw or not isinstance(raw, str):
        return ""
    plain = html.unescape(_TAG_RE.sub(" ", raw))
    return " ".join(plain.split()).strip()


def _extract_crossref_authors(item: dict[str, Any]) -> list[str]:
    authors: list[str] = []
    for author in item.get("author") or []:
        given = (author.get("given") or "").strip()
        family = (author.get("family") or "").strip()
        name = (author.get("name") or "").strip()
        full = f"{given} {family}".strip() or name
        if full:
            authors.append(full)
    return authors[:12]


async def verify_doi_with_crossref(
    doi: str,
    *,
    settings: Settings,
    client: Optional[httpx.AsyncClient] = None,
) -> Optional[dict[str, Any]]:
    norm = normalize_doi(doi)
    if not norm:
        return None
    headers = {"User-Agent": f"SciDigest/1.0 (mailto:{settings.academic_contact_email or 'support@scidigest.local'})"}
    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=settings.http_timeout_seconds)
    try:
        resp = await http_client.get(f"{CROSSREF_WORKS_URL}/{quote(norm, safe='')}", headers=headers)
        if resp.status_code != 200:
            return None
        return (resp.json() or {}).get("message")
    except Exception as exc:
        logger.debug("Crossref DOI check failed for %s: %s", norm, exc)
        return None
    finally:
        if owns_client:
            await http_client.aclose()


async def search_crossref_by_title(
    title: str,
    *,
    settings: Settings,
    client: Optional[httpx.AsyncClient] = None,
) -> Optional[dict[str, Any]]:
    if not title or len(title.strip()) < 8:
        return None
    headers = {"User-Agent": f"SciDigest/1.0 (mailto:{settings.academic_contact_email or 'support@scidigest.local'})"}
    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=settings.http_timeout_seconds)
    try:
        resp = await http_client.get(
            CROSSREF_WORKS_URL,
            params={"query.title": title, "rows": 3},
            headers=headers,
        )
        if resp.status_code != 200:
            return None
        items = ((resp.json() or {}).get("message") or {}).get("items") or []
        for item in items:
            cr_titles = item.get("title") or []
            cr_title = cr_titles[0] if cr_titles else ""
            if title_similarity(title, cr_title) >= 0.72:
                return item
        return None
    except Exception as exc:
        logger.debug("Crossref title lookup failed for %r: %s", title, exc)
        return None
    finally:
        if owns_client:
            await http_client.aclose()


async def enrich_and_verify_candidate(
    candidate: CandidateArticle,
    *,
    settings: Settings,
    client: Optional[httpx.AsyncClient] = None,
) -> CandidateArticle:
    """
    Validate a candidate against Crossref to eliminate hallucinated DOIs/authors.
    If a candidate came from web discovery with a DOI, verify the DOI actually exists
    and matches the article title; if not, discard the hallucinated DOI.
    """
    cr_item: Optional[dict[str, Any]] = None

    if candidate.doi:
        cr_item = await verify_doi_with_crossref(candidate.doi, settings=settings, client=client)
        if cr_item:
            cr_titles = cr_item.get("title") or []
            cr_title = cr_titles[0] if cr_titles else ""
            # Guard against mismatched DOI pointing to a completely different paper
            if cr_title and candidate.title and title_similarity(candidate.title, cr_title) < 0.35:
                logger.warning(
                    "Discarding mismatched DOI %s (candidate=%r, crossref=%r)",
                    candidate.doi,
                    candidate.title,
                    cr_title,
                )
                candidate.doi = None
                cr_item = None
        else:
            # If the candidate wasn't already DOI-verified and its DOI doesn't resolve on Crossref,
            # strip the potentially invalid DOI before attempting title lookup.
            if candidate.verification_status != "verified_doi":
                logger.warning("Stripping unresolvable DOI %s for %r", candidate.doi, candidate.title)
                candidate.doi = None

    if cr_item is None and candidate.verification_status != "verified_doi" and candidate.title:
        cr_item = await search_crossref_by_title(candidate.title, settings=settings, client=client)

    if cr_item:
        cr_doi = normalize_doi(cr_item.get("DOI"))
        cr_titles = cr_item.get("title") or []
        cr_title = cr_titles[0] if cr_titles else candidate.title
        cr_authors = _extract_crossref_authors(cr_item)
        cr_journal_list = cr_item.get("container-title") or []
        cr_journal = cr_journal_list[0] if cr_journal_list else candidate.journal
        cr_date = _extract_crossref_date(cr_item)

        if cr_doi:
            candidate.doi = cr_doi
            candidate.verification_status = "verified_doi"
        if cr_title:
            candidate.title = " ".join(cr_title.split())
        if cr_authors:
            candidate.authors = cr_authors
        if cr_journal:
            candidate.journal = cr_journal
        if cr_date:
            candidate.published_date = cr_date
        if cr_doi:
            candidate.url = f"https://doi.org/{cr_doi}"
        if not candidate.abstract:
            cr_abstract = _clean_crossref_abstract(cr_item.get("abstract"))
            if cr_abstract:
                candidate.abstract = cr_abstract[:2500]

    return candidate
