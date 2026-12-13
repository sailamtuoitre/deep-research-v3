import json
from dataclasses import replace
from io import BytesIO
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree

from app.module_search.adapters.arxiv import _to_hit as arxiv_hit
from app.module_search.adapters import europe_pmc
from app.module_search.adapters.europe_pmc import _to_hit as europe_pmc_hit
from app.module_search.domain import SearchHit, identity_keys, likely_same_work


def test_search_hit_snapshots_authors_and_is_hashable():
    authors = ["Ana Smith"]
    hit = SearchHit(None, "Example", authors)

    authors.append("Another author")

    assert hit.authors == ("Ana Smith",)
    assert {hit} == {SearchHit(None, "Example", ("Ana Smith",))}


def test_arxiv_and_europe_pmc_share_normalized_preprint_doi():
    arxiv = arxiv_hit(ElementTree.fromstring("""
        <entry xmlns="http://www.w3.org/2005/Atom"
               xmlns:arxiv="http://arxiv.org/schemas/atom">
            <id>https://arxiv.org/abs/2401.01234v2</id>
            <title>Preprint</title>
            <summary>&lt;p&gt; A &amp;amp; B &lt;/p&gt;&lt;p&gt; Results &lt;/p&gt;</summary>
            <author><name>Ana Smith</name></author>
            <arxiv:doi>https://doi.org/10.48550/arXiv.2401.01234</arxiv:doi>
        </entry>
    """))
    europe_pmc = europe_pmc_hit({
        "id": "PPR123", "source": "PPR", "title": "Preprint",
        "doi": " 10.48550/ARXIV.2401.01234 ", "authorString": "Smith A",
    })
    assert identity_keys(arxiv) == [
        ("doi", "10.48550/arxiv.2401.01234"), ("arxiv", "2401.01234"),
    ]
    assert identity_keys(europe_pmc) == [("doi", "10.48550/arxiv.2401.01234")]
    assert arxiv.source_record_id == "2401.01234v2"
    assert arxiv.authors == ("Ana Smith",)
    assert arxiv.abstract == "A & B Results"
    assert europe_pmc.authors == ("Smith A",)
    assert europe_pmc.abstract is None


def test_identity_keys_validate_pmid_and_strip_arxiv_versions():
    hit = SearchHit(" 123 ", "Example", (), arxiv_id="https://arxiv.org/pdf/math.GT/0309136v2.pdf")
    assert identity_keys(hit) == [("pmid", "123"), ("arxiv", "math.gt/0309136")]
    assert identity_keys(replace(hit, pmid="1\u0662", arxiv_id="invalid")) == []


def test_metadata_matching_needs_shared_evidence_and_rejects_conflicts():
    a = SearchHit(None, "Caf\u00e9 study: outcomes", ("Ana Smith",), published_year=2024)
    b = SearchHit(None, "Cafe study outcomes", ("Smith A",))

    assert likely_same_work(a, b)
    assert likely_same_work(b, a)
    assert not likely_same_work(a, replace(b, authors=("Omar Jones",), published_year=2024))
    assert not likely_same_work(a, replace(b, published_year=2023))
    assert not likely_same_work(a, replace(b, authors=("  ---  ",)))
    assert not likely_same_work(replace(a, pmid="123"), replace(b, pmid="456"))
    assert not likely_same_work(replace(a, title="---"), replace(b, title="..."))


def test_europe_pmc_core_request_normalizes_abstract(monkeypatch):
    record = {"id": "123", "source": "MED", "title": "Example"}
    response = {"resultList": {"result": [
        {**record, "abstractText": "<p>A<sub>1</sub> &amp; B</p><p>  More&nbsp; text</p>"},
        {**record, "abstractText": "<p> &nbsp; </p>"},
        record,
    ]}}

    def fetch(url, *, timeout):
        assert parse_qs(urlsplit(url).query)["resultType"] == ["core"]
        return BytesIO(json.dumps(response).encode())

    monkeypatch.setattr(europe_pmc, "urlopen", fetch)
    hits = europe_pmc.EuropePmcSource().search("example")

    assert [hit.abstract for hit in hits] == ["A1 & B More text", None, None]
