import re
from urllib.parse import urlsplit

from app.module_search.schemas import PaperResponse

from ..domain import FullText, FullTextError
from .http import download

ARXIV_ID = re.compile(r"(?P<identifier>[0-9]{4}\.[0-9]{4,5}|[a-zA-Z.-]+/[0-9]{7})(?P<version>v[1-9][0-9]*)?")


class ArxivFullText:
    def fetch(self, paper: PaperResponse) -> FullText:
        for arxiv_id in paper.arxiv_ids:
            requested = ARXIV_ID.fullmatch(arxiv_id)
            if requested is None:
                continue
            url = f"https://arxiv.org/pdf/{arxiv_id}"
            try:
                content, source_url = download(url, max_bytes=16 * 1024 * 1024)
            except FullTextError as error:
                if error.code != "full_text_unavailable":
                    raise
                continue
            resolved_id = urlsplit(source_url).path.removeprefix("/pdf/").removesuffix(".pdf")
            match = ARXIV_ID.fullmatch(resolved_id)
            if (
                match is None
                or urlsplit(source_url).hostname != "arxiv.org"
                or match.group("identifier") != requested.group("identifier")
                or (requested.group("version") and requested.group("version") != match.group("version"))
            ):
                raise FullTextError("invalid_provider_response", 502)
            return FullText(source_url, match.group("version"), content, format="pdf")
        raise FullTextError("full_text_unavailable", 404)
