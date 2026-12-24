from __future__ import annotations

import asyncio
import logging
from datetime import date, timedelta
from typing import Optional

import httpx

from app.config import Settings
from app.connectors.arxiv import fetch_arxiv_articles
from app.connectors.base import CandidateArticle, parse_iso_date
from app.connectors.crossref import enrich_and_verify_candidate
from app.connectors.europepmc import fetch_europepmc_articles
from app.connectors.openalex import fetch_openalex_articles
from app.connectors.pubmed import fetch_pubmed_articles
from app.connectors.scielo import fetch_scielo_articles
from app.connectors.semantic_scholar import fetch_semantic_scholar_articles
from app.utils.normalization import normalize_title, title_similarity

logger = logging.getLogger(__name__)

VERIFICATION_RANK = {
    "verified_doi": 4,
    "verified_pmid": 3,
    "verified_preprint": 2,
    "grounded_web": 1,
    "unverified": 0,
}

# Tie-breaker preference when identical DOIs are returned by multiple sources.
# Curated biomedical/regional/semantic records provide cleaner prose abstracts than inverted-index
# reconstructions and prevent OpenAlex from hiding discoveries from specialized connectors.
SOURCE_TIE_RANK = {
    "pubmed": 5,
    "europepmc": 4,
    "scielo": 4,
    "semantic_scholar": 3,
    "arxiv": 2,
    "openalex": 1,
}


def merge_and_deduplicate_candidates(
    candidates: list[CandidateArticle],
    *,
    exclude_hashes: set[str],
    lookback_days: int,
    strict_verification: bool = True,
    exclude_titles: Optional[set[str]] = None,
) -> list[CandidateArticle]:
    """
    Deduplicate candidates by canonical article_hash AND fuzzy title match,
    filter out previously sent hashes and stale articles outside the lookback window.
    `exclude_titles` holds normalized titles already sent, so that the same work
    resurfacing under a different identifier (preprint -> DOI version) is not resent.
    """
    sent_titles = exclude_titles or set()
    # Allow small buffer (+5 days) for journal indexing lag
    earliest_allowed = date.today() - timedelta(days=lookback_days + 5)
    by_hash: dict[str, CandidateArticle] = {}
    accepted: list[CandidateArticle] = []

    # Sort higher-verification / richer metadata first
    ordered = sorted(
        candidates,
        key=lambda c: (
            VERIFICATION_RANK.get(c.verification_status, 0),
            1 if c.abstract else 0,
            1 if c.doi else 0,
            c.published_date or "",
            SOURCE_TIE_RANK.get(c.source_platform, 0),
        ),
        reverse=True,
    )

    for candidate in ordered:
        if not candidate.title or not candidate.canonical_url:
            continue
        if strict_verification and candidate.verification_status == "unverified":
            continue

        pub_date = parse_iso_date(candidate.published_date)
        if pub_date and pub_date < earliest_allowed:
            continue

        h = candidate.article_hash
        if h in exclude_hashes:
            continue
        if sent_titles and normalize_title(candidate.title) in sent_titles:
            continue
        if h in by_hash:
            existing = by_hash[h]
            if candidate.abstract and (
                not existing.abstract or len(candidate.abstract) > len(existing.abstract) + 80
            ):
                existing.abstract = candidate.abstract
            if not existing.pmid and candidate.pmid:
                existing.pmid = candidate.pmid
            for u in candidate.grounding_urls:
                if u not in existing.grounding_urls:
                    existing.grounding_urls.append(u)
            continue

        # Fuzzy title dedup across platforms (e.g. arXiv preprint vs OpenAlex/DOI version)
        if any(title_similarity(candidate.title, other.title) >= 0.85 for other in accepted):
            continue

        by_hash[h] = candidate
        accepted.append(candidate)

    for idx, item in enumerate(accepted, start=1):
        item.candidate_id = f"C{idx:02d}"
    return accepted


async def collect_academic_candidates(
    *,
    topic: str,
    keywords: list[str],
    sources: list[str],
    lookback_days: int,
    max_articles: int,
    settings: Settings,
    extra_candidates: Optional[list[CandidateArticle]] = None,
    verify_web_candidates: bool = True,
    english_topic: Optional[str] = None,
    english_keywords: Optional[list[str]] = None,
) -> list[CandidateArticle]:
    """Fan-out across selected academic connectors concurrently and verify web discoveries."""
    intl_topic = (english_topic or topic).strip() or topic
    intl_keywords = list(english_keywords) if english_keywords is not None else list(keywords)
    has_distinct_translation = intl_topic.lower() != topic.strip().lower()

    async with httpx.AsyncClient(timeout=settings.http_timeout_seconds) as client:
        named_tasks: list[tuple[str, object]] = []
        if "openalex" in sources:
            named_tasks.append(
                (
                    "openalex",
                    fetch_openalex_articles(
                        topic=topic,
                        keywords=keywords,
                        lookback_days=lookback_days,
                        limit=max_articles,
                        settings=settings,
                        client=client,
                    ),
                )
            )
            if has_distinct_translation:
                named_tasks.append(
                    (
                        "openalex_en",
                        fetch_openalex_articles(
                            topic=intl_topic,
                            keywords=intl_keywords,
                            lookback_days=lookback_days,
                            limit=max_articles,
                            settings=settings,
                            client=client,
                        ),
                    )
                )
        if "europepmc" in sources:
            named_tasks.append(
                (
                    "europepmc",
                    fetch_europepmc_articles(
                        topic=intl_topic,
                        keywords=intl_keywords,
                        lookback_days=lookback_days,
                        limit=max_articles,
                        settings=settings,
                        client=client,
                    ),
                )
            )
        if "pubmed" in sources:
            named_tasks.append(
                (
                    "pubmed",
                    fetch_pubmed_articles(
                        topic=intl_topic,
                        keywords=intl_keywords,
                        lookback_days=lookback_days,
                        limit=max_articles,
                        settings=settings,
                        client=client,
                    ),
                )
            )
        if "arxiv" in sources:
            named_tasks.append(
                (
                    "arxiv",
                    fetch_arxiv_articles(
                        topic=intl_topic,
                        keywords=intl_keywords,
                        lookback_days=lookback_days,
                        limit=max_articles,
                        settings=settings,
                        client=client,
                    ),
                )
            )
        if "semantic_scholar" in sources:
            named_tasks.append(
                (
                    "semantic_scholar",
                    fetch_semantic_scholar_articles(
                        topic=intl_topic,
                        keywords=intl_keywords,
                        lookback_days=lookback_days,
                        limit=max_articles,
                        settings=settings,
                        client=client,
                    ),
                )
            )
        if "scielo" in sources:
            named_tasks.append(
                (
                    "scielo",
                    fetch_scielo_articles(
                        topic=topic,
                        keywords=keywords,
                        lookback_days=lookback_days,
                        limit=max_articles,
                        settings=settings,
                        client=client,
                    ),
                )
            )
            if has_distinct_translation:
                named_tasks.append(
                    (
                        "scielo_en",
                        fetch_scielo_articles(
                            topic=intl_topic,
                            keywords=intl_keywords,
                            lookback_days=lookback_days,
                            limit=max_articles,
                            settings=settings,
                            client=client,
                        ),
                    )
                )

        collected: list[CandidateArticle] = []
        if named_tasks:
            nested = await asyncio.gather(*(coro for _, coro in named_tasks), return_exceptions=True)
            counts_summary: list[str] = []
            for (name, _), item in zip(named_tasks, nested):
                if isinstance(item, Exception):
                    logger.warning("Connector %s raised error: %s", name, item)
                    counts_summary.append(f"{name}=ERR")
                else:
                    collected.extend(item)
                    counts_summary.append(f"{name}={len(item)}")
            logger.info("Connector discovery counts for topic=%r: %s", topic, ", ".join(counts_summary))

        web_items = list(extra_candidates or [])
        if web_items and verify_web_candidates:
            verified_web = await asyncio.gather(
                *[
                    enrich_and_verify_candidate(c, settings=settings, client=client)
                    for c in web_items
                ],
                return_exceptions=True,
            )
            for item in verified_web:
                if isinstance(item, CandidateArticle):
                    collected.append(item)
        else:
            collected.extend(web_items)

        # Enrich up to 10 DOI-bearing candidates that lack an abstract via Crossref
        missing_abstract = [c for c in collected if not c.abstract and c.doi][:10]
        if missing_abstract:
            await asyncio.gather(
                *[
                    enrich_and_verify_candidate(c, settings=settings, client=client)
                    for c in missing_abstract
                ],
                return_exceptions=True,
            )

        return collected
