from xml.etree import ElementTree

from .domain import FullTextError, normalize_text
from .schemas import Locator, Passage


def read_passages(xml: bytes) -> tuple[str | None, list[Passage]]:
    try:
        article = ElementTree.fromstring(xml)
    except ElementTree.ParseError as error:
        raise FullTextError("invalid_full_text_xml", 502) from error

    if article.tag != "article":
        raise FullTextError("invalid_full_text_xml", 502)
    body = article.find("body")
    if body is None:
        raise FullTextError("full_text_unavailable", 404)

    passages = []
    stack = [(body, [])]
    while stack:
        element, section = stack.pop()
        if element.tag == "sec":
            title = element.find("title")
            if title is not None:
                section = [*section, normalize_text("".join(title.itertext()))]
        if element.tag == "p":
            text = normalize_text("".join(element.itertext()))
            if text:
                locator = Locator(paragraph=len(passages) + 1, section=section)
                passages.append(Passage(locator=locator, text=text))
        else:
            stack.extend(
                (child, section) for child in reversed(element) if child.tag in {"sec", "p"}
            )
    if not passages:
        raise FullTextError("full_text_unavailable", 404)
    return article.findtext("./front/article-meta/article-version"), passages
