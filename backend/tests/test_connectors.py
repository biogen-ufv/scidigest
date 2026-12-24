from datetime import date, timedelta

import httpx
import pytest

from app.connectors.aggregator import merge_and_deduplicate_candidates
from app.connectors.arxiv import build_arxiv_queries, parse_arxiv_atom
from app.connectors.base import CandidateArticle
from app.connectors.crossref import enrich_and_verify_candidate
from app.connectors.europepmc import build_europepmc_queries, parse_europepmc_result
from app.connectors.openalex import parse_openalex_work, reconstruct_abstract
from app.connectors.pubmed import build_pubmed_queries, parse_pubmed_xml
from app.connectors.scielo import (
    build_scielo_queries,
    fetch_scielo_articles,
    parse_scielo_crossref_item,
)
from app.connectors.semantic_scholar import (
    build_semantic_scholar_queries,
    fetch_semantic_scholar_articles,
    parse_semantic_scholar_paper,
)


def test_openalex_abstract_reconstruction_and_parsing():
    inv = {"Mitochondrial": [0], "genomes": [1], "reveal": [2], "deep": [3], "phylogeny.": [4]}
    assert reconstruct_abstract(inv) == "Mitochondrial genomes reveal deep phylogeny."

    work = {
        "display_name": "Deep mitogenomics of Characiformes",
        "doi": "https://doi.org/10.1093/molbev/msaf001",
        "publication_date": "2026-12-08",
        "authorships": [
            {"author": {"display_name": "Ana Silva"}},
            {"author": {"display_name": "Carlos Souza"}},
        ],
        "primary_location": {
            "landing_page_url": "https://academic.oup.com/mbe/article/123",
            "source": {"display_name": "Molecular Biology and Evolution"},
        },
        "ids": {"pmid": "https://pubmed.ncbi.nlm.nih.gov/40123456"},
        "abstract_inverted_index": inv,
    }
    parsed = parse_openalex_work(work)
    assert parsed is not None
    assert parsed.doi == "10.1093/molbev/msaf001"
    assert parsed.pmid == "40123456"
    assert parsed.journal == "Molecular Biology and Evolution"
    assert parsed.authors == ["Ana Silva", "Carlos Souza"]
    assert parsed.verification_status == "verified_doi"


def test_pubmed_xml_parsing():
    xml_sample = """<?xml version="1.0"?>
    <PubmedArticleSet>
      <PubmedArticle>
        <MedlineCitation>
          <PMID>40998877</PMID>
          <Article>
            <Journal>
              <JournalIssue><PubDate><Year>2026</Year><Month>Dec</Month><Day>05</Day></PubDate></JournalIssue>
              <Title>Bioinformatics</Title>
            </Journal>
            <ArticleTitle>Fast assembly of vertebrate mitogenomes from long reads.</ArticleTitle>
            <Abstract>
              <AbstractText Label="RESULTS">Achieved 99.9% completeness across 50 species.</AbstractText>
            </Abstract>
            <AuthorList>
              <Author><LastName>Pereira</LastName><ForeName>Lucas</ForeName></Author>
            </AuthorList>
          </Article>
        </MedlineCitation>
        <PubmedData>
          <ArticleIdList>
            <ArticleId IdType="doi">10.1093/bioinformatics/btaf900</ArticleId>
          </ArticleIdList>
        </PubmedData>
      </PubmedArticle>
    </PubmedArticleSet>
    """
    items = parse_pubmed_xml(xml_sample)
    assert len(items) == 1
    art = items[0]
    assert art.pmid == "40998877"
    assert art.doi == "10.1093/bioinformatics/btaf900"
    assert art.published_date == "2026-12-05"
    assert art.authors == ["Lucas Pereira"]
    assert "99.9% completeness" in art.abstract


def test_arxiv_atom_parsing_respects_date_window():
    recent_date = (date.today() - timedelta(days=3)).isoformat()
    old_date = (date.today() - timedelta(days=40)).isoformat()
    atom_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
      <entry>
        <id>http://arxiv.org/abs/2612.01111v1</id>
        <published>{recent_date}T12:00:00Z</published>
        <title>Recent Transformer for Genomics</title>
        <summary>We propose a linear-time genomic transformer.</summary>
        <author><name>Maria Costa</name></author>
      </entry>
      <entry>
        <id>http://arxiv.org/abs/2610.00001v1</id>
        <published>{old_date}T12:00:00Z</published>
        <title>Stale Paper Outside Window</title>
        <summary>Too old.</summary>
        <author><name>Old Author</name></author>
      </entry>
    </feed>
    """
    items = parse_arxiv_atom(atom_xml, since_date=date.today() - timedelta(days=14))
    assert len(items) == 1
    assert items[0].arxiv_id == "2612.01111"
    assert items[0].verification_status == "verified_preprint"


@pytest.mark.asyncio
async def test_crossref_strips_hallucinated_doi_and_recovers_real_metadata(test_settings):
    def handler(request: httpx.Request) -> httpx.Response:
        if "10.9999%2Ffake.doi" in str(request.url):
            return httpx.Response(404)
        if "query.title=" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "message": {
                        "items": [
                            {
                                "DOI": "10.1038/s41592-026-02100-5",
                                "title": ["Accurate Nanopore Mitogenome Assembly"],
                                "container-title": ["Nature Methods"],
                                "author": [{"given": "Elena", "family": "Mendes"}],
                                "issued": {"date-parts": [[2026, 12, 6]]},
                            }
                        ]
                    }
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        candidate = CandidateArticle(
            title="Accurate Nanopore Mitogenome Assembly",
            doi="10.9999/fake.doi",
            url="https://nature.com/articles/example",
            source_platform="semantic_scholar",
            verification_status="grounded_web",
        )
        enriched = await enrich_and_verify_candidate(candidate, settings=test_settings, client=client)

    assert enriched.doi == "10.1038/s41592-026-02100-5"
    assert enriched.journal == "Nature Methods"
    assert enriched.authors == ["Elena Mendes"]
    assert enriched.verification_status == "verified_doi"


def test_europepmc_result_parsing_and_query_builder():
    today = date(2026, 12, 11)
    since = date(2026, 11, 27)
    queries = build_europepmc_queries(
        "mitochondrial genome",
        ["phylogenomics", "long reads"],
        since=since,
        today=today,
    )
    assert len(queries) == 2
    assert 'phylogenomics OR "long reads"' in queries[0]
    assert "FIRST_PDATE:[2026-11-27 TO 2026-12-11]" in queries[0]
    assert queries[1] == "(mitochondrial genome) AND (FIRST_PDATE:[2026-11-27 TO 2026-12-11])"

    item = {
        "id": "43152017",
        "source": "MED",
        "pmid": "43152017",
        "doi": "10.1016/j.bioactmat.2026.11.029",
        "title": "Complete <i>mitogenomes</i> of neotropical fish.",
        "authorList": {
            "author": [
                {"firstName": "Ana", "lastName": "Silva"},
                {"fullName": "Souza C"},
            ]
        },
        "journalInfo": {"journal": {"title": "Genome Biology and Evolution"}},
        "firstPublicationDate": "2026-12-01",
        "abstractText": "<h4>Background</h4><p>We assembled 20 &amp; analyzed mitogenomes.</p>",
    }
    parsed = parse_europepmc_result(item)
    assert parsed is not None
    assert parsed.source_platform == "europepmc"
    assert parsed.title == "Complete mitogenomes of neotropical fish"
    assert parsed.authors == ["Ana Silva", "Souza C"]
    assert parsed.journal == "Genome Biology and Evolution"
    assert parsed.pmid == "43152017"
    assert parsed.doi == "10.1016/j.bioactmat.2026.11.029"
    assert parsed.published_date == "2026-12-01"
    assert parsed.abstract == "Background We assembled 20 & analyzed mitogenomes."
    assert parsed.verification_status == "verified_doi"

    preprint = {
        "id": "PPR999111",
        "source": "PPR",
        "title": "Fast nanopore mitogenome assembler",
        "authorString": "Lima P, Costa M.",
        "bookOrReportDetails": {"publisher": "bioRxiv"},
        "firstPublicationDate": "2026-12-09",
        "abstractText": "Preprint abstract.",
    }
    parsed_pp = parse_europepmc_result(preprint)
    assert parsed_pp is not None
    assert parsed_pp.journal == "bioRxiv"
    assert parsed_pp.verification_status == "verified_preprint"
    assert parsed_pp.url == "https://europepmc.org/article/PPR/PPR999111"


def test_pubmed_and_arxiv_query_builders_avoid_all_and_keywords():
    pm_queries = build_pubmed_queries("mitogenomics", ["phylogenomics", "nanopore", "long reads"])
    assert len(pm_queries) == 2
    assert pm_queries[0] == '(mitogenomics) AND (phylogenomics OR nanopore OR "long reads")'
    assert pm_queries[1] == "mitogenomics"

    arxiv_queries = build_arxiv_queries("mitochondrial genomics", ["nanopore", "deep learning"])
    assert len(arxiv_queries) == 2
    assert " OR " in arxiv_queries[0]
    assert arxiv_queries[1] == "all:mitochondrial AND all:genomics"


def test_aggregator_dedup_preserves_pubmed_on_tie_and_merges_richer_abstract():
    today_str = (date.today() - timedelta(days=2)).isoformat()
    oa = CandidateArticle(
        title="Complete Mitogenomes via Nanopore",
        authors=["Ana Costa"],
        journal="Genome Biology",
        published_date=today_str,
        doi="10.1186/s13059-026-01001-1",
        abstract="Short snippet.",
        source_platform="openalex",
        verification_status="verified_doi",
    )
    pm = CandidateArticle(
        title="Complete Mitogenomes via Nanopore",
        authors=["Ana Costa"],
        journal="Genome Biology",
        published_date=today_str,
        doi="10.1186/s13059-026-01001-1",
        pmid="43152017",
        abstract="Detailed PubMed abstract with methodology and quantitative results across 40 samples.",
        source_platform="pubmed",
        verification_status="verified_doi",
    )
    merged = merge_and_deduplicate_candidates([oa, pm], exclude_hashes=set(), lookback_days=14)
    assert len(merged) == 1
    assert merged[0].source_platform == "pubmed"
    assert merged[0].pmid == "43152017"
    assert "40 samples" in merged[0].abstract


def test_semantic_scholar_query_builder_and_parsing():
    queries = build_semantic_scholar_queries(
        "mitochondrial genome",
        ["phylogenomics", "long-reads", "nanopore"],
    )
    assert len(queries) == 2
    assert queries[0] == '(mitochondrial genome) + (phylogenomics | "long reads" | nanopore)'
    assert queries[1] == "mitochondrial genome"

    item = {
        "paperId": "abc123def456",
        "title": "Deep mitogenomics of freshwater fishes",
        "abstract": "We sequenced 35 mitochondrial genomes using long reads.",
        "authors": [{"name": "Ana Silva"}, {"name": "Carlos Souza"}],
        "venue": "Mol Biol Evol",
        "publicationVenue": {"name": "Molecular Biology and Evolution"},
        "year": 2026,
        "publicationDate": "2026-12-09",
        "externalIds": {
            "DOI": "10.1093/molbev/msaf999",
            "PubMed": "43156226",
        },
        "url": "https://www.semanticscholar.org/paper/abc123def456",
    }
    parsed = parse_semantic_scholar_paper(item)
    assert parsed is not None
    assert parsed.source_platform == "semantic_scholar"
    assert parsed.doi == "10.1093/molbev/msaf999"
    assert parsed.pmid == "43156226"
    assert parsed.journal == "Molecular Biology and Evolution"
    assert parsed.published_date == "2026-12-09"
    assert parsed.authors == ["Ana Silva", "Carlos Souza"]
    assert parsed.verification_status == "verified_doi"
    assert "35 mitochondrial genomes" in parsed.abstract


@pytest.mark.asyncio
async def test_semantic_scholar_fetch_retries_429_and_sends_api_key(test_settings):
    test_settings.semantic_scholar_api_key = "s2-secret-key"
    attempts = {"count": 0}
    seen_headers = {}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        seen_headers.update(dict(request.headers))
        if attempts["count"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(
            200,
            json={
                "total": 1,
                "data": [
                    {
                        "paperId": "p1",
                        "title": "Nanopore genomics benchmark",
                        "abstract": "Detailed benchmark.",
                        "authors": [{"name": "Maria Costa"}],
                        "venue": "Bioinformatics",
                        "publicationDate": date.today().isoformat(),
                        "externalIds": {"DOI": "10.1093/bioinformatics/btz001"},
                    }
                ],
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        results = await fetch_semantic_scholar_articles(
            topic="nanopore genomics",
            keywords=[],
            lookback_days=14,
            limit=5,
            settings=test_settings,
            client=client,
        )

    assert attempts["count"] == 2
    assert seen_headers.get("x-api-key") == "s2-secret-key"
    assert len(results) == 1
    assert results[0].source_platform == "semantic_scholar"
    assert results[0].doi == "10.1093/bioinformatics/btz001"


def test_scielo_query_builder_and_date_extraction():
    queries = build_scielo_queries("genética de peixes", ["Characiformes", "filogenia"])
    assert len(queries) == 2
    assert "Characiformes" in queries[0]
    assert queries[1] == "genética de peixes"

    # SciELO item where `issued` has only [2026] while `created` has exact deposit date
    recent_item = {
        "DOI": "10.1590/1982-0224-2026-0115",
        "type": "journal-article",
        "title": ["Diversidade genética de <i>Astyanax</i> na bacia do São Francisco."],
        "container-title": ["Neotropical Ichthyology"],
        "author": [
            {"given": "João", "family": "Pereira"},
            {"given": "Marina", "family": "Oliveira"},
        ],
        "issued": {"date-parts": [[2026]]},
        "created": {"date-parts": [[2026, 12, 8]]},
        "abstract": "<jats:p>Analisamos 45 amostras &amp; sequências mitocondriais.</jats:p>",
    }
    parsed = parse_scielo_crossref_item(recent_item)
    assert parsed is not None
    assert parsed.source_platform == "scielo"
    assert parsed.doi == "10.1590/1982-0224-2026-0115"
    assert parsed.title == "Diversidade genética de Astyanax na bacia do São Francisco"
    assert parsed.journal == "Neotropical Ichthyology"
    assert parsed.published_date == "2026-12-08"
    assert parsed.authors == ["João Pereira", "Marina Oliveira"]
    assert parsed.abstract == "Analisamos 45 amostras & sequências mitocondriais."
    assert parsed.verification_status == "verified_doi"

    # Retroactive deposit from 2018 deposited in 2026 must NOT adopt 2026 created date
    retro_item = {
        "DOI": "10.1590/retro-2018-0001",
        "type": "journal-article",
        "title": ["Estudo histórico retroativo"],
        "container-title": ["Revista Brasileira"],
        "issued": {"date-parts": [[2018]]},
        "created": {"date-parts": [[2026, 12, 8]]},
    }
    parsed_retro = parse_scielo_crossref_item(retro_item)
    assert parsed_retro is not None
    assert parsed_retro.published_date == "2018-01-01"


@pytest.mark.asyncio
async def test_scielo_fetch_filters_official_scielo_members(test_settings):
    captured_params = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_params.update(dict(request.url.params))
        return httpx.Response(
            200,
            json={
                "message": {
                    "items": [
                        {
                            "DOI": "10.1590/s0104-12902026260417pt",
                            "type": "journal-article",
                            "title": ["Saúde pública e vigilância genômica no Brasil"],
                            "container-title": ["Saúde e Sociedade"],
                            "author": [{"given": "Beatriz", "family": "Lima"}],
                            "issued": {"date-parts": [[2026]]},
                            "created": {"date-parts": [[2026, 12, 9]]},
                            "abstract": "<jats:p>Vigilância epidemiológica integrada.</jats:p>",
                        }
                    ]
                }
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        results = await fetch_scielo_articles(
            topic="vigilância genômica",
            keywords=["saúde pública"],
            lookback_days=14,
            limit=5,
            settings=test_settings,
            client=client,
        )

    assert "member:530" in captured_params.get("filter", "")
    assert "from-created-date:" in captured_params.get("filter", "")
    assert len(results) == 1
    assert results[0].source_platform == "scielo"
    assert results[0].journal == "Saúde e Sociedade"
