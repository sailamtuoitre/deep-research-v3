from typing import Protocol

from .domain import SearchHit


class SearchSourcePort(Protocol):
    def search(self, query: str) -> list[SearchHit]: ...
