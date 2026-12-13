import re
from collections import Counter
from collections.abc import Iterable, Sequence
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from html.parser import HTMLParser
from os import getenv
from typing import NamedTuple

from app.module_planning.domain import PlanQuery


class SearchConflict(ValueError):
    """The run or approved plan does not allow Search to proceed."""


class IdentityConflict(ValueError):
    """A result cannot be assigned safely to a single catalog paper."""


class SearchProviderError(RuntimeError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class SearchHit:
    pmid: str | None
    title: str
    authors: tuple[str, ...]
    published_year: int | None = None
    doi: str | None = None
    source_record_id: str | None = None
    source_collection: str | None = None
    arxiv_id: str | None = None
    abstract: str | None = None

    def __post_init__(self) -> None:
        # Snapshot mutable lists supplied by existing callers.
        object.__setattr__(self, "authors", tuple(self.authors))


_ABSTRACT_BLOCK_TAGS = frozenset({"br", "div", "h1", "h2", "h3", "li", "p", "section"})


class _AbstractTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _ABSTRACT_BLOCK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _ABSTRACT_BLOCK_TAGS:
            self.parts.append(" ")


def normalize_abstract(value: str | None) -> str | None:
    if not value:
        return None
    parser = _AbstractTextParser()
    parser.feed(value)
    parser.close()
    return " ".join("".join(parser.parts).split()) or None


def normalize_doi(value: str | None) -> str | None:
    if value is None:
        return None
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip().lower())
    return doi if re.fullmatch(r"10\.\d{4,}/\S+", doi) else None

_ARXIV = re.compile(
    r"(?:arxiv:|https?://(?:export\.)?arxiv\.org/(?:abs|pdf)/)?"
    r"(?P<id>[0-9]{4}\.[0-9]{4,5}|[a-z-]+(?:\.[a-z]{2})?/[0-9]{7})"
    r"(?:v[0-9]+)?(?:\.pdf)?"
)


def normalize_pmid(value: str | None) -> str | None:
    if value is None:
        return None
    pmid = value.strip()
    return pmid if re.fullmatch(r"[1-9][0-9]{0,8}", pmid) else None


def normalize_arxiv_id(value: str | None) -> str | None:
    """Return the version-independent arXiv identifier."""
    if value is None:
        return None
    match = _ARXIV.fullmatch(value.strip().lower())
    return match["id"] if match else None


def normalize_title(title: str) -> str:
    title = unicodedata.normalize("NFKD", title.casefold())
    title = "".join(char for char in title if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^\w\s]|_", " ", title).split())


def identity_keys(hit: SearchHit) -> list[tuple[str, str]]:
    """Return normalized identifiers in DOI, PMID, arXiv order."""
    keys: list[tuple[str, str]] = []
    if doi := normalize_doi(hit.doi):
        keys.append(("doi", doi))
    if pmid := normalize_pmid(hit.pmid):
        keys.append(("pmid", pmid))
    if arxiv_id := normalize_arxiv_id(hit.arxiv_id):
        keys.append(("arxiv", arxiv_id))
    return keys


def _first_author_surname(authors: tuple[str, ...]) -> str | None:
    parts = normalize_title(authors[0]).split() if authors else []
    # Europe PMC may supply a surname followed by initials (for example, Smith JA).
    if len(parts) == 2 and authors[0].split()[-1].isupper() and len(parts[-1]) <= 3:
        return parts[0]
    return parts[-1] if parts else None


def likely_same_work(a: SearchHit, b: SearchHit) -> bool:
    """Compare metadata conservatively when no stable identifier is shared."""
    title = normalize_title(a.title)
    if not title or title != normalize_title(b.title):
        return False
    a_keys, b_keys = dict(identity_keys(a)), dict(identity_keys(b))
    if any(a_keys[key] != b_keys[key] for key in a_keys.keys() & b_keys.keys()):
        return False
    if a.published_year and b.published_year and a.published_year != b.published_year:
        return False
    a_surname = _first_author_surname(a.authors)
    b_surname = _first_author_surname(b.authors)
    if a_surname and b_surname and a_surname != b_surname:
        return False
    return bool(
        (a.published_year and a.published_year == b.published_year)
        or (a_surname and a_surname == b_surname)
    )


MAX_ATTEMPTS_PER_PAIR = 3
PERMANENT_ERROR_CODES = frozenset({"bad_request"})


def provider_timeout_seconds() -> float:
    return float(getenv("SEARCH_PROVIDER_TIMEOUT_SECONDS", "10"))


class AttemptStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SUPERSEDED = "superseded"


class SearchStatus(StrEnum):
    INCOMPLETE = "incomplete"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"


class SearchPair(NamedTuple):
    source: str
    query: str


def source_pairs(queries: Sequence[PlanQuery | str], sources: Sequence[str]) -> list[SearchPair]:
    """Derive unique pairs in execution order, including legacy unscoped queries."""
    legacy_queries = [query for query in queries if isinstance(query, str)]
    if legacy_queries:
        pairs = (SearchPair(source, query) for source in sources for query in legacy_queries)
    else:
        pairs = (
            SearchPair(query["source"], query["text"])
            for query in queries if not isinstance(query, str)
        )
    return list(dict.fromkeys(pairs))


def pairs_of(queries: Sequence[PlanQuery | str], *, sources: Sequence[str] = ()) -> list[SearchPair]:
    return source_pairs(queries, sources)


@dataclass(frozen=True)
class SearchProgress:
    expected: frozenset[SearchPair]
    succeeded: frozenset[SearchPair]
    exhausted: frozenset[SearchPair]
    in_flight: frozenset[SearchPair] = frozenset()

    exhausted_errors: tuple[tuple[SearchPair, str | None], ...] = ()

    @property
    def pending(self) -> frozenset[SearchPair]:
        return self.expected - self.succeeded - self.exhausted - self.in_flight

    @property
    def status(self) -> SearchStatus:
        if self.pending or self.in_flight:
            return SearchStatus.INCOMPLETE
        if self.expected and not self.succeeded:
            return SearchStatus.FAILED
        if self.exhausted:
            return SearchStatus.PARTIAL
        return SearchStatus.COMPLETED


@dataclass(frozen=True)
class AttemptFacts:
    source: str
    query: str
    status: str
    error_code: str | None = None
    in_flight: bool = False


def build_progress(
    expected: Iterable[SearchPair], attempts: Iterable[AttemptFacts],
) -> SearchProgress:
    """Classify attempt facts supplied in attempt number order."""
    expected = frozenset(expected)
    succeeded: set[SearchPair] = set()
    in_flight: set[SearchPair] = set()
    failures: Counter[SearchPair] = Counter()
    last_error: dict[SearchPair, str | None] = {}
    for attempt in attempts:
        pair = SearchPair(attempt.source, attempt.query)
        if pair not in expected:
            continue
        if attempt.status == AttemptStatus.SUCCEEDED:
            succeeded.add(pair)
        elif attempt.status == AttemptStatus.FAILED:
            failures[pair] += 1
            last_error[pair] = attempt.error_code
        elif attempt.status == AttemptStatus.RUNNING and attempt.in_flight:
            in_flight.add(pair)

    exhausted = frozenset(
        pair for pair, count in failures.items()
        if pair not in succeeded
        and (count >= MAX_ATTEMPTS_PER_PAIR or last_error[pair] in PERMANENT_ERROR_CODES)
    )
    return SearchProgress(
        expected, frozenset(succeeded), exhausted, frozenset(in_flight),
        tuple((pair, last_error[pair]) for pair in sorted(exhausted)),
    )


def classify_search_progress(
    pairs: Iterable[SearchPair], attempts: Iterable[AttemptFacts],
) -> SearchProgress:
    return build_progress(pairs, attempts)
