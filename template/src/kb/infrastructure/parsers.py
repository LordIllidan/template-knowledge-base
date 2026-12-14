"""Conversion of source formats to Markdown. Built in: Markdown, plain text, HTML, PDF (text layer).
For scanned PDFs, Office files and tables, plug in a richer converter (e.g. docling) behind `Parser`."""

import io
import re
from html.parser import HTMLParser
from typing import ClassVar

from pypdf import PdfReader

from kb.application.ports import RawDocument
from kb.domain.model import ParsedDocument

_FRONT_TITLE = re.compile(r"^#\s+(.+)$", re.MULTILINE)


class _HtmlToMarkdown(HTMLParser):
    _BLOCK: ClassVar[frozenset[str]] = frozenset(
        {"p", "div", "section", "article", "li", "tr", "br", "table", "ul", "ol"}
    )
    _SKIP: ClassVar[frozenset[str]] = frozenset({"script", "style", "nav", "footer", "header", "noscript", "svg"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif re.fullmatch(r"h[1-6]", tag):
            self.parts.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag in self._BLOCK:
            self.parts.append("\n\n" if tag != "li" else "\n- ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False
        elif re.fullmatch(r"h[1-6]", tag):
            self.parts.append("\n\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data.strip()
        elif not self._skip:
            self.parts.append(re.sub(r"\s+", " ", data))


def _title(text: str, fallback: str) -> str:
    match = _FRONT_TITLE.search(text)
    return match.group(1).strip() if match else fallback


class DefaultParser:
    def parse(self, raw: RawDocument) -> ParsedDocument:
        name = raw.uri.rstrip("/").rsplit("/", 1)[-1] or raw.uri
        if raw.media_type == "application/pdf":
            reader = PdfReader(io.BytesIO(raw.content))
            pages = [page.extract_text() or "" for page in reader.pages]
            text = "\n\n".join(
                f"## Strona {number}\n\n{page.strip()}" for number, page in enumerate(pages, 1) if page.strip()
            )
            title = str(reader.metadata.title) if reader.metadata and reader.metadata.title else name
            return ParsedDocument(raw.uri, title, text, raw.acl)
        decoded = raw.content.decode("utf-8", errors="replace")
        if raw.media_type in {"text/html", "application/xhtml+xml"}:
            parser = _HtmlToMarkdown()
            parser.feed(decoded)
            text = re.sub(r"\n{3,}", "\n\n", "".join(parser.parts)).strip()
            return ParsedDocument(raw.uri, parser.title or _title(text, name), text, raw.acl)
        return ParsedDocument(raw.uri, _title(decoded, name), decoded.strip(), raw.acl)
