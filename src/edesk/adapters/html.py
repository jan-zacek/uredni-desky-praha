from __future__ import annotations

from urllib.parse import urljoin

from bs4 import BeautifulSoup

from edesk.normalize import canonicalize_url
from edesk.models import Notice, SourceConfig


def parse_html(source: SourceConfig, payload: str) -> list[Notice]:
    """Placeholder parser for per-source HTML adapters."""
    _ = source
    _ = payload
    return []


DOCUMENT_EXTENSIONS = (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".odt", ".ods", ".zip")


def extract_document_urls(base_url: str, html: str) -> tuple[str, ...]:
    """Extract likely document attachment URLs from a notice detail page."""
    soup = BeautifulSoup(html, "html.parser")
    urls: list[str] = []
    seen = set()

    for anchor in soup.find_all("a"):
        href = anchor.get("href")
        if not href:
            continue
        absolute = urljoin(base_url, href)
        text = anchor.get_text(" ", strip=True)
        if not _looks_like_document_link(absolute, text):
            continue
        canonical = canonicalize_url(absolute)
        if canonical and canonical not in seen:
            seen.add(canonical)
            urls.append(absolute)

    return tuple(urls)


def _looks_like_document_link(url: str, text: str) -> bool:
    folded_url = url.casefold()
    folded_text = text.casefold()
    if "download.jsp" in folded_url or "file.ashx" in folded_url:
        return True
    return any(folded_url.endswith(ext) or ext in folded_text for ext in DOCUMENT_EXTENSIONS)
