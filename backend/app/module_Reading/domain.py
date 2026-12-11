from dataclasses import dataclass
from hashlib import sha256
from typing import Literal


class ReadingConflict(ValueError):
    pass


class FullTextError(RuntimeError):
    def __init__(self, code: str, status_code: int):
        super().__init__(code)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class FullText:
    source_url: str
    source_version: str | None
    content: bytes
    format: Literal["jats", "pdf"] = "jats"

    @property
    def source_hash(self) -> str:
        return sha256(self.content).hexdigest()


def normalize_text(value: str) -> str:
    return " ".join(value.split())
