import json
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from ..domain import SearchHit, SearchProviderError, normalize_abstract, provider_timeout_seconds


class EuropePmcSource:
    url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"

    def search(self, query: str) -> list[SearchHit]:
        params = urlencode({"query": query, "format": "json", "resultType": "core", "pageSize": 20})
        try:
            with urlopen(f"{self.url}?{params}", timeout=provider_timeout_seconds()) as response:
                payload = json.load(response)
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
        except ValueError as error:
            raise SearchProviderError("invalid_provider_response") from error

        try:
            records = payload["resultList"]["result"]
            if not isinstance(records, list):
                raise ValueError("Invalid Europe PMC result list")
            return [_to_hit(record) for record in records]
        except (KeyError, TypeError, ValueError) as error:
            raise SearchProviderError("invalid_provider_response") from error


def _to_hit(record: dict) -> SearchHit:
    record_id, collection, title = record["id"], record["source"], record["title"]
    pmid = record.get("pmid") or (record_id if collection == "MED" else None)
    doi = record.get("doi")
    abstract = record.get("abstractText")
    author_string = record.get("authorString") or ""
    if (
        any(not isinstance(value, str) or not value.strip() for value in (record_id, collection, title))
        or not isinstance(author_string, str)
        or (pmid is not None and (not isinstance(pmid, str) or not pmid.isascii() or not pmid.isdecimal()))
        or (doi is not None and not isinstance(doi, str))
        or (abstract is not None and not isinstance(abstract, str))
    ):
        raise ValueError("Invalid Europe PMC record")
    year = record.get("pubYear")
    return SearchHit(
        pmid=pmid, title=title,
        authors=tuple(author.strip() for author in author_string.split(",") if author.strip()),
        published_year=int(year) if str(year).isascii() and str(year).isdecimal() else None,
        doi=doi, source_record_id=record_id, source_collection=collection,
        abstract=normalize_abstract(abstract),
    )
