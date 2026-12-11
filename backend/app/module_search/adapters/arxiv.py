import re
from datetime import date
from http.client import HTTPException
from threading import Lock
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen
from xml.etree import ElementTree as ET

from ..domain import SearchHit, SearchProviderError


_ATOM = "{http://www.w3.org/2005/Atom}"
_ARXIV = "{http://arxiv.org/schemas/atom}"
_ARXIV_ID = re.compile(r"(\d{4}\.\d{4,5}|[a-zA-Z.-]+/\d{7})(?:v\d+)?")
_request_lock = Lock()
_next_request = 0.0


class ArxivSource:
    url = "https://export.arxiv.org/api/query"

    def search(self, query: str) -> list[SearchHit]:
        params = urlencode({"search_query": f"all:{query}", "start": 0, "max_results": 20})
        try:
            feed = ET.fromstring(_fetch(f"{self.url}?{params}"))
            if feed.tag != f"{_ATOM}feed":
                raise ValueError("Invalid arXiv feed")
            return [_to_hit(entry) for entry in feed.findall(f"{_ATOM}entry")]
        except TimeoutError as error:
            raise SearchProviderError("timeout") from error
        except HTTPError as error:
            code = "rate_limited" if error.code == 429 else "provider_http_error"
            raise SearchProviderError(code) from error
        except URLError as error:
            code = "timeout" if isinstance(error.reason, TimeoutError) else "provider_unavailable"
            raise SearchProviderError(code) from error
        except (OSError, HTTPException) as error:
            raise SearchProviderError("provider_unavailable") from error
        except (ET.ParseError, ValueError) as error:
            raise SearchProviderError("invalid_provider_response") from error


def _fetch(url: str) -> bytes:
    global _next_request
    with _request_lock:
        sleep(max(0.0, _next_request - monotonic()))
        _next_request = monotonic() + 3
        with urlopen(url, timeout=10) as response:
            return response.read()


def _to_hit(entry: ET.Element) -> SearchHit:
    url = urlsplit(entry.findtext(f"{_ATOM}id", "").strip())
    arxiv_id = _ARXIV_ID.fullmatch(url.path.removeprefix("/abs/"))
    title = " ".join(entry.findtext(f"{_ATOM}title", "").split())
    if url.hostname not in ("arxiv.org", "export.arxiv.org") or not url.path.startswith("/abs/") or not arxiv_id or not title:
        raise ValueError("Invalid arXiv entry")
    published = entry.findtext(f"{_ATOM}published", "").strip()
    return SearchHit(
        pmid=None,
        title=title,
        authors=[
            name.strip() for name in (
                author.findtext(f"{_ATOM}name", "") for author in entry.findall(f"{_ATOM}author")
            ) if name.strip()
        ],
        published_year=date.fromisoformat(published[:10]).year if published else None,
        doi=entry.findtext(f"{_ARXIV}doi"),
        source_record_id=arxiv_id[0],
        arxiv_id=arxiv_id[1],
    )
