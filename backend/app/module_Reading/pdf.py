from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from .domain import FullTextError, normalize_text
from .schemas import Passage, PdfLocator


def read_pdf_passages(content: bytes) -> list[Passage]:
    if not content.startswith(b"%PDF-"):
        raise FullTextError("invalid_full_text_pdf", 502)
    try:
        document = PdfReader(BytesIO(content))
        if len(document.pages) > 500:
            raise FullTextError("full_text_too_large", 502)
        passages = []
        for page_number, page in enumerate(document.pages, start=1):
            text = normalize_text(page.extract_text())
            if text:
                passages.append(Passage(locator=PdfLocator(page=page_number), text=text))
    except (PyPdfError, ValueError, RecursionError) as error:
        raise FullTextError("invalid_full_text_pdf", 502) from error
    if not passages:
        raise FullTextError("full_text_unavailable", 404)
    return passages
