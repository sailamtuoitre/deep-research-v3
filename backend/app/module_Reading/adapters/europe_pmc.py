import json
import re
from urllib.parse import urlencode

from app.module_search.schemas import PaperResponse

from ..domain import FullText, FullTextError
from .http import download


class EuropePmcFullText:
    base_url = "https://www.ebi.ac.uk/europepmc/webservices/rest"
    max_bytes = 8 * 1024 * 1024

    def _download(self, url: str) -> bytes:
        content, _ = download(url, max_bytes=self.max_bytes)
        return content

    def _resolve_pmcid(self, pmids: list[str]) -> str:
        for pmid in pmids:
            if not re.fullmatch(r"[0-9]+", pmid):
                continue
            params = urlencode({
                "query": f"EXT_ID:{pmid} AND SRC:MED", "format": "json", "resultType": "core",
            })
            try:
                rows = json.loads(self._download(f"{self.base_url}/search?{params}"))["resultList"]["result"]
                for row in rows:
                    pmcid = row.get("pmcid") or ""
                    if row.get("source") == "MED" and row.get("id") == pmid and re.fullmatch(r"PMC[0-9]+", pmcid):
                        return pmcid
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                raise FullTextError("invalid_provider_response", 502) from error
        raise FullTextError("full_text_unavailable", 404)

    def fetch(self, paper: PaperResponse) -> FullText:
        pmcid = self._resolve_pmcid(paper.pmids)
        url = f"{self.base_url}/{pmcid}/fullTextXML"
        return FullText(source_url=url, source_version=None, content=self._download(url))
