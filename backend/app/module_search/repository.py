from uuid import UUID

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from .domain import IdentityConflict, SearchHit, normalize_doi
from .models import Paper, RunCandidate, SearchAttempt


def insert_attempt(db: Session, *, plan_id: UUID, source: str, query: str) -> SearchAttempt:
    last = db.scalar(select(func.max(SearchAttempt.attempt_no)).where(
        SearchAttempt.plan_id == plan_id, SearchAttempt.iteration == 1,
        SearchAttempt.source == source, SearchAttempt.query == query,
    ))
    attempt = SearchAttempt(
        plan_id=plan_id, iteration=1, source=source, query=query,
        attempt_no=(last or 0) + 1, status="running",
    )
    db.add(attempt)
    db.flush()
    return attempt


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
    doi = normalize_doi(hit.doi)
    europe_pmc_id = (
        f"{hit.source_collection}:{hit.source_record_id}"
        if hit.source_collection and hit.source_record_id else None
    )
    identities = []
    if hit.pmid:
        identities.append(Paper.pmids.contains([hit.pmid]))
    if doi:
        identities.append(Paper.normalized_doi == doi)
    if europe_pmc_id:
        identities.append(Paper.europe_pmc_ids.contains([europe_pmc_id]))
    if hit.arxiv_id:
        identities.append(Paper.arxiv_ids.contains([hit.arxiv_id]))
    if not identities:
        raise IdentityConflict("Search result has no stable identifier.")
    matches = list(db.scalars(select(Paper).where(or_(*identities))))
    if len(matches) > 1:
        raise IdentityConflict("Search identifiers match different stored papers.")
    if not matches:
        paper = Paper(
            normalized_doi=doi, pmids=[hit.pmid] if hit.pmid else [],
            europe_pmc_ids=[europe_pmc_id] if europe_pmc_id else [],
            arxiv_ids=[hit.arxiv_id] if hit.arxiv_id else [], title=hit.title,
            authors=hit.authors, published_year=hit.published_year,
        )
        db.add(paper)
        db.flush()
        return paper

    paper = matches[0]
    if doi and paper.normalized_doi and doi != paper.normalized_doi:
        raise IdentityConflict("The matched paper has a conflicting DOI.")
    paper.normalized_doi = paper.normalized_doi or doi
    if hit.pmid and hit.pmid not in paper.pmids:
        paper.pmids = [*paper.pmids, hit.pmid]
    if europe_pmc_id and europe_pmc_id not in paper.europe_pmc_ids:
        paper.europe_pmc_ids = [*paper.europe_pmc_ids, europe_pmc_id]
    if hit.arxiv_id and hit.arxiv_id not in paper.arxiv_ids:
        paper.arxiv_ids = [*paper.arxiv_ids, hit.arxiv_id]
    return paper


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
