from app.module_search.schemas import PaperResponse

from ..domain import FullText, FullTextError
from .arxiv import ArxivFullText
from .europe_pmc import EuropePmcFullText


class ReadingSources:
    def fetch(self, paper: PaperResponse) -> FullText:
        if paper.pmids:
            try:
                return EuropePmcFullText().fetch(paper)
            except FullTextError as error:
                if error.code != "full_text_unavailable" or not paper.arxiv_ids:
                    raise
        return ArxivFullText().fetch(paper)
