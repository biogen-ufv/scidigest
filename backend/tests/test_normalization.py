from app.utils.normalization import (
    canonical_url_from_identifiers,
    compute_article_hash,
    extract_arxiv_id,
    normalize_doi,
    normalize_url,
    title_similarity,
)


def test_normalize_doi_variants():
    assert normalize_doi("https://doi.org/10.1038/s41586-026-00001-X.") == "10.1038/s41586-026-00001-x"
    assert normalize_doi("doi: 10.1101/2026.12.01.600123;") == "10.1101/2026.12.01.600123"
    assert normalize_doi("not-a-doi") is None


def test_extract_arxiv_id_strips_version():
    assert extract_arxiv_id("https://arxiv.org/abs/2612.01234v2") == "2612.01234"
    assert extract_arxiv_id("arXiv:2612.01234v1") == "2612.01234"
    assert extract_arxiv_id("2612.01234v3") == "2612.01234"


def test_normalize_url_removes_tracking_and_trailing_slash():
    u1 = normalize_url("https://www.Nature.com/articles/s41586-026-001/?utm_source=twitter&ref=abc")
    u2 = normalize_url("https://nature.com/articles/s41586-026-001")
    assert u1 == u2


def test_compute_article_hash_is_stable_across_doi_formats():
    h1 = compute_article_hash(doi="https://doi.org/10.1038/S41586-026-00001-X", url="https://nature.com/a")
    h2 = compute_article_hash(doi="10.1038/s41586-026-00001-x", url="https://pubmed.ncbi.nlm.nih.gov/999/")
    assert h1 == h2


def test_canonical_url_prefers_doi_then_arxiv_then_pmid():
    assert canonical_url_from_identifiers(doi="10.1000/ABC", pmid="12345") == "https://doi.org/10.1000/abc"
    assert canonical_url_from_identifiers(arxiv_id="2612.00011v2") == "https://arxiv.org/abs/2612.00011"
    assert canonical_url_from_identifiers(pmid="987654") == "https://pubmed.ncbi.nlm.nih.gov/987654/"


def test_title_similarity():
    assert title_similarity(
        "Nanopore sequencing of Neotropical fish mitogenomes",
        "Nanopore Sequencing of Neotropical Fish Mitogenomes!",
    ) == 1.0
    assert title_similarity("Quantum error correction", "Neotropical fish mitogenomes") == 0.0
