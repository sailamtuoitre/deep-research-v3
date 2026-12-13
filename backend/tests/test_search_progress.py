from app.module_search.domain import (
    MAX_ATTEMPTS_PER_PAIR, AttemptFacts, AttemptStatus, SearchPair, SearchStatus,
    build_progress, source_pairs,
)


def test_pairs_of_deduplicates_scoped_and_legacy_queries():
    assert source_pairs([
        {"id": "q1", "source": "arxiv", "text": "sleep"},
        {"id": "q2", "source": "arxiv", "text": "sleep"},
        {"id": "q3", "source": "europe_pmc", "text": "sleep"},
    ], []) == [SearchPair("arxiv", "sleep"), SearchPair("europe_pmc", "sleep")]
    assert source_pairs(["sleep", "sleep"], sources=["arxiv", "europe_pmc"]) == [
        SearchPair("arxiv", "sleep"), SearchPair("europe_pmc", "sleep"),
    ]


def test_search_progress_classifies_pending_success_and_exhausted_pairs():
    arxiv, pmc = source_pairs(["sleep"], sources=["arxiv", "europe_pmc"])
    pmc_failure = AttemptFacts(pmc.source, pmc.query, AttemptStatus.FAILED)
    pmc_failures = [pmc_failure] * MAX_ATTEMPTS_PER_PAIR
    arxiv_success = AttemptFacts(arxiv.source, arxiv.query, AttemptStatus.SUCCEEDED)

    progress = build_progress([arxiv, pmc], [
        *pmc_failures[:-1],
        AttemptFacts(pmc.source, pmc.query, AttemptStatus.RUNNING),
        AttemptFacts(pmc.source, pmc.query, AttemptStatus.SUPERSEDED),
        AttemptFacts("arxiv", "unapproved", AttemptStatus.SUCCEEDED),
    ])
    assert progress.status == SearchStatus.INCOMPLETE
    assert progress.pending == {arxiv, pmc}
    assert not progress.succeeded

    progress = build_progress([arxiv, pmc], [*pmc_failures, arxiv_success])
    assert progress.status == SearchStatus.PARTIAL
    assert progress.exhausted == {pmc}
    assert progress.succeeded == {arxiv}
    assert not progress.pending
    assert build_progress([pmc], pmc_failures).status == SearchStatus.FAILED

    pmc_success = AttemptFacts(pmc.source, pmc.query, AttemptStatus.SUCCEEDED)
    progress = build_progress([arxiv, pmc], [*pmc_failures, pmc_success, arxiv_success])
    assert progress.status == SearchStatus.COMPLETED
    assert progress.succeeded == {arxiv, pmc}
    assert not progress.exhausted
    assert build_progress([], []).status == SearchStatus.COMPLETED


def test_permanent_failure_and_in_flight_attempt():
    pair = SearchPair("arxiv", "sleep")
    permanent = AttemptFacts(*pair, AttemptStatus.FAILED, error_code="bad_request")
    transient = AttemptFacts(*pair, AttemptStatus.FAILED, error_code="timeout")
    success = AttemptFacts(*pair, AttemptStatus.SUCCEEDED)
    live = AttemptFacts(*pair, AttemptStatus.RUNNING, in_flight=True)
    assert build_progress([pair], [permanent]).exhausted == {pair}
    assert build_progress([pair], [permanent, transient]).pending == {pair}
    assert build_progress([pair], [transient, transient, success]).succeeded == {pair}
    progress = build_progress([pair], [live])
    assert progress.in_flight == {pair}
    assert not progress.pending
    assert progress.status == SearchStatus.INCOMPLETE
