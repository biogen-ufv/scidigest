from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

DOI_REGEX = re.compile(r"(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", re.IGNORECASE)
ARXIV_ID_REGEX = re.compile(
    r"(?:arxiv\.org/(?:abs|pdf)/|arxiv:)([0-9]{4}\.[0-9]{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?",
    re.IGNORECASE,
)
# Prefix match only for utm_*; everything else must match exactly, so meaningful parameters
# such as "reference_id" or "sourceid" are not stripped (which could merge distinct articles).
TRACKING_QUERY_PREFIXES = ("utm_",)
TRACKING_QUERY_KEYS = {"fbclid", "gclid", "mc_cid", "mc_eid", "_hsenc", "_hsmkt", "ref", "source"}


def normalize_doi(raw_doi: Optional[str]) -> Optional[str]:
    """Extract and canonicalize a DOI (lowercase, no URL prefix, no trailing punctuation)."""
    if not raw_doi:
        return None
    text = raw_doi.strip()
    match = DOI_REGEX.search(text)
    if not match:
        return None
    doi = match.group(1).strip().rstrip(".,;)]}")
    return doi.lower()


def extract_arxiv_id(raw_value: Optional[str]) -> Optional[str]:
    """Extract base arXiv identifier without version suffix (e.g., 2501.12345)."""
    if not raw_value:
        return None
    match = ARXIV_ID_REGEX.search(raw_value.strip())
    if match:
        return match.group(1).lower()
    # Direct new-style id e.g. 2501.12345v2
    direct = re.match(r"^(\d{4}\.\d{4,5})(?:v\d+)?$", raw_value.strip(), re.IGNORECASE)
    if direct:
        return direct.group(1).lower()
    return None


def normalize_url(raw_url: Optional[str]) -> str:
    """Normalize a URL for stable deduplication (strip tracking params, fragments, trailing slash)."""
    if not raw_url:
        return ""
    parsed = urlparse(raw_url.strip())
    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    path = re.sub(r"/+", "/", parsed.path).rstrip("/")
    query_pairs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in TRACKING_QUERY_KEYS
        and not any(k.lower().startswith(prefix) for prefix in TRACKING_QUERY_PREFIXES)
    ]
    query_pairs.sort()
    query = urlencode(query_pairs)
    return urlunparse((scheme, netloc, path, "", query, ""))


def normalize_title(title: str) -> str:
    """Fold accents, lowercase, and strip punctuation for fuzzy title comparison."""
    nfkd = unicodedata.normalize("NFKD", title or "")
    ascii_text = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^a-z0-9]+", " ", ascii_text.lower()).strip()
    return cleaned


def title_similarity(title_a: str, title_b: str) -> float:
    """Token Jaccard similarity between two normalized titles."""
    tokens_a = set(normalize_title(title_a).split())
    tokens_b = set(normalize_title(title_b).split())
    if not tokens_a or not tokens_b:
        return 0.0
    intersection = tokens_a & tokens_b
    union = tokens_a | tokens_b
    return len(intersection) / len(union)


def compute_article_hash(
    *,
    doi: Optional[str] = None,
    arxiv_id: Optional[str] = None,
    pmid: Optional[str] = None,
    url: Optional[str] = None,
    title: Optional[str] = None,
) -> str:
    """
    Compute deterministic SHA-256 canonical identifier for idempotency & deduplication.
    Priority: DOI > arXiv ID > PMID > normalized URL > normalized title.
    """
    norm_doi = normalize_doi(doi)
    if norm_doi:
        key = f"doi:{norm_doi}"
    else:
        norm_arxiv = extract_arxiv_id(arxiv_id) or extract_arxiv_id(url)
        if norm_arxiv:
            key = f"arxiv:{norm_arxiv}"
        elif pmid and str(pmid).strip().isdigit():
            key = f"pmid:{str(pmid).strip()}"
        else:
            norm_url = normalize_url(url)
            if norm_url:
                key = f"url:{norm_url}"
            else:
                key = f"title:{normalize_title(title or '')}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def canonical_url_from_identifiers(
    *,
    doi: Optional[str] = None,
    arxiv_id: Optional[str] = None,
    pmid: Optional[str] = None,
    fallback_url: Optional[str] = None,
) -> str:
    norm_doi = normalize_doi(doi)
    if norm_doi:
        return f"https://doi.org/{norm_doi}"
    norm_arxiv = extract_arxiv_id(arxiv_id)
    if norm_arxiv:
        return f"https://arxiv.org/abs/{norm_arxiv}"
    if pmid and str(pmid).strip().isdigit():
        return f"https://pubmed.ncbi.nlm.nih.gov/{str(pmid).strip()}/"
    return safe_http_url(fallback_url)


def safe_http_url(raw_url: Optional[str]) -> str:
    """Return the URL only if it is an absolute http(s) URL; blocks javascript:/data: links from upstream APIs."""
    text = (raw_url or "").strip()
    if not text:
        return ""
    parsed = urlparse(text)
    if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
        return text
    return ""
