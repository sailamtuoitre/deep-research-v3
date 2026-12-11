import re
from dataclasses import dataclass


class SearchConflict(ValueError):
    pass


class IdentityConflict(ValueError):
    pass


class SearchProviderError(RuntimeError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class SearchHit:
    pmid: str | None
    title: str
    authors: list[str]
    published_year: int | None = None
    doi: str | None = None
    source_record_id: str | None = None
    source_collection: str | None = None
    arxiv_id: str | None = None


def normalize_doi(value: str | None) -> str | None:
    if value is None:
        return None
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip().lower())
    return doi if re.fullmatch(r"10\.\d{4,}/\S+", doi) else None
