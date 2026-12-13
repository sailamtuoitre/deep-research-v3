from datetime import timedelta
from uuid import UUID

from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy.orm import Session

from .domain import AttemptFacts, AttemptStatus, IdentityConflict, SearchHit, identity_keys, likely_same_work, normalize_arxiv_id, provider_timeout_seconds
from .models import Paper, RunCandidate, SearchAttempt


SEARCH_ITERATION = 1


RUNNING_ATTEMPT_INDEX = "uq_search_attempt_running_pair"


def _stale_cutoff():
    provider_timeout = provider_timeout_seconds()
    return func.clock_timestamp() - timedelta(seconds=2 * provider_timeout + 30)


def insert_attempt(
    db: Session, *, plan_id: UUID, source: str, query: str, iteration: int = SEARCH_ITERATION,
) -> SearchAttempt:
    count = db.scalar(select(func.count()).select_from(SearchAttempt).where(
        SearchAttempt.plan_id == plan_id, SearchAttempt.iteration == iteration,
        SearchAttempt.source == source, SearchAttempt.query == query,
    ))
    attempt = SearchAttempt(
        plan_id=plan_id, iteration=iteration, source=source, query=query,
        attempt_no=count + 1, status=AttemptStatus.RUNNING.value,
    )
    db.add(attempt)
    db.flush()
    return attempt


def count_attempted_rounds(db: Session, *, plan_id: UUID) -> int:
    return db.scalar(
        select(func.count(SearchAttempt.iteration.distinct())).where(SearchAttempt.plan_id == plan_id)
    ) or 0


def attempt_facts(db: Session, *, plan_id: UUID, iteration: int) -> list[AttemptFacts]:
    attempt = SearchAttempt
    in_flight = and_(attempt.status == AttemptStatus.RUNNING.value, attempt.started_at >= _stale_cutoff())
    rows = db.execute(
        select(attempt.source, attempt.query, attempt.status, attempt.error_code, in_flight)
        .where(attempt.plan_id == plan_id, attempt.iteration == iteration)
        .order_by(attempt.attempt_no, attempt.id)
    )
    return [AttemptFacts(*row) for row in rows]


def mark_interrupted(db: Session, *, plan_id: UUID, iteration: int) -> int:
    attempt = SearchAttempt
    ids = db.scalars(
        update(attempt).where(
            attempt.plan_id == plan_id,
            attempt.iteration == iteration,
            attempt.status == AttemptStatus.RUNNING.value,
            attempt.started_at < _stale_cutoff(),
        ).values(
            status=AttemptStatus.FAILED.value, error_code="interrupted",
            finished_at=func.clock_timestamp(),
        ).returning(attempt.id)
    )
    return len(list(ids))


def list_attempts(db: Session, *, plan_ids: list[UUID]) -> list[SearchAttempt]:
    if not plan_ids:
        return []
    stmt = (
        select(SearchAttempt)
        .where(SearchAttempt.plan_id.in_(plan_ids))
        .order_by(SearchAttempt.started_at, SearchAttempt.id)
    )
    return list(db.scalars(stmt))


def list_candidates(db: Session, *, plan_ids: list[UUID]) -> list[RunCandidate]:
    if not plan_ids:
        return []
    stmt = (
        select(RunCandidate)
        .where(RunCandidate.plan_id.in_(plan_ids))
        .order_by(RunCandidate.first_seen_at, RunCandidate.id)
    )
    return list(db.scalars(stmt))


def _resolve_paper(db: Session, hit: SearchHit) -> Paper:
    keys = dict(identity_keys(hit))
    doi, pmid, arxiv_id = (keys.get(kind) for kind in ("doi", "pmid", "arxiv"))
    europe_pmc_id = (
        f"{hit.source_collection}:{hit.source_record_id}"
        if hit.source_collection and hit.source_record_id else None
    )
    identities = []
    if pmid:
        identities.append(Paper.pmids.contains([pmid]))
    if doi:
        identities.append(Paper.normalized_doi == doi)
    if europe_pmc_id:
        identities.append(Paper.europe_pmc_ids.contains([europe_pmc_id]))
    if arxiv_id:
        identities.append(Paper.arxiv_ids.contains([arxiv_id]))
        archive, separator, number = arxiv_id.partition("/")
        if separator and "." in archive:
            name, category = archive.split(".")
            legacy_id = f"{name}.{category.upper()}/{number}"
            identities.append(Paper.arxiv_ids.contains([legacy_id]))
    matches = list(db.scalars(select(Paper).where(or_(*identities)))) if identities else []
    if len(matches) > 1:
        raise IdentityConflict("Search identifiers match different stored papers.")
    if not matches:
        matches = _metadata_matches(db, hit, europe_pmc_id)
        if len(matches) > 1:
            raise IdentityConflict("Search metadata matches different stored papers.")
    if not matches:
        if not identities:
            raise IdentityConflict("Search result has no stable identifier.")
        paper = Paper(
            normalized_doi=doi, pmids=[pmid] if pmid else [],
            europe_pmc_ids=[europe_pmc_id] if europe_pmc_id else [],
            arxiv_ids=[arxiv_id] if arxiv_id else [], title=hit.title,
            authors=list(hit.authors), published_year=hit.published_year, abstract=hit.abstract,
        )
        db.add(paper)
        db.flush()
        return paper

    paper = matches[0]
    if doi and paper.normalized_doi and doi != paper.normalized_doi:
        raise IdentityConflict("The matched paper has a conflicting DOI.")
    paper.normalized_doi = paper.normalized_doi or doi
    if paper.abstract is None and hit.abstract is not None:
        paper.abstract = hit.abstract
    if pmid and pmid not in paper.pmids:
        paper.pmids = [*paper.pmids, pmid]
    if europe_pmc_id and europe_pmc_id not in paper.europe_pmc_ids:
        paper.europe_pmc_ids = [*paper.europe_pmc_ids, europe_pmc_id]
    if arxiv_id and all(normalize_arxiv_id(value) != arxiv_id for value in paper.arxiv_ids):
        paper.arxiv_ids = [*paper.arxiv_ids, arxiv_id]
    return paper


def _metadata_matches(db: Session, hit: SearchHit, europe_pmc_id: str | None) -> list[Paper]:
    if not (hit.published_year or hit.authors):
        return []

    stmt = select(Paper)
    if hit.published_year:
        stmt = stmt.where(or_(Paper.published_year == hit.published_year, Paper.published_year.is_(None)))

    matches: list[Paper] = []
    keys = dict(identity_keys(hit))
    papers = db.scalars(stmt.execution_options(yield_per=100))
    try:
        for paper in papers:
            if europe_pmc_id and any(
                stored_id.partition(":")[0] == hit.source_collection for stored_id in paper.europe_pmc_ids
            ):
                continue
            stored_hit = SearchHit(
                pmid=None, title=paper.title, authors=tuple(paper.authors),
                published_year=paper.published_year, doi=paper.normalized_doi,
            )
            if keys.get("pmid") and paper.pmids and keys["pmid"] not in paper.pmids:
                continue
            if keys.get("arxiv") and paper.arxiv_ids:
                continue
            if likely_same_work(hit, stored_hit):
                matches.append(paper)
                if len(matches) == 2:
                    break
    finally:
        papers.close()
    return matches


def store_hits(db: Session, *, attempt: SearchAttempt, hits: list[SearchHit]) -> None:
    if not hits:
        return
    # Serialize catalog writes across runs while resolving DOI and PMID together.
    db.execute(text("LOCK TABLE papers IN SHARE ROW EXCLUSIVE MODE"))
    for hit in hits:
        paper = _resolve_paper(db, hit)
        candidate = db.scalar(select(RunCandidate).where(
            RunCandidate.plan_id == attempt.plan_id, RunCandidate.paper_id == paper.id,
        ))
        if candidate is None:
            candidate = RunCandidate(plan_id=attempt.plan_id, paper_id=paper.id, provenance=[])
            db.add(candidate)
        discovery = {
            "attempt_id": str(attempt.id), "source": attempt.source,
            "query": attempt.query, "pmid": hit.pmid,
            "source_record_id": hit.source_record_id, "source_collection": hit.source_collection,
        }
        if discovery not in candidate.provenance:
            candidate.provenance = [*candidate.provenance, discovery]

def find_candidate_plan(
    db: Session, *, candidate_id: UUID, plan_ids: list[UUID],
) -> UUID | None:
    return db.scalar(
        select(RunCandidate.plan_id)
        .where(RunCandidate.id == candidate_id, RunCandidate.plan_id.in_(plan_ids))
    )


def find_candidate(
    db: Session, *, candidate_id: UUID, plan_ids: list[UUID],
) -> RunCandidate | None:
    return db.scalar(
        select(RunCandidate)
        .where(RunCandidate.id == candidate_id, RunCandidate.plan_id.in_(plan_ids))
    )
