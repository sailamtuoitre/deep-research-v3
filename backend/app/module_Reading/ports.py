from typing import Protocol

from app.module_search.schemas import PaperResponse

from .domain import FullText


class FullTextProvider(Protocol):
    def fetch(self, paper: PaperResponse) -> FullText: ...
