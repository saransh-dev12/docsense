"""Upload validation and text extraction.

Content is decided from the file's bytes, never from the client's declared type or extension alone:
a PDF must start with the %PDF- signature, and a text file must decode as UTF-8 with no NUL bytes.
"""

from __future__ import annotations

import io
import unicodedata
from dataclasses import dataclass
from typing import Final

from pypdf import PdfReader
from pypdf.errors import PdfReadError

PDF_CONTENT_TYPE: Final = "application/pdf"
TEXT_CONTENT_TYPE: Final = "text/plain"
MARKDOWN_CONTENT_TYPE: Final = "text/markdown"
MIN_EXTRACTED_CHARS: Final = 20


class UploadRejected(Exception):
    """The upload is refused. `status_code` is the HTTP status the API should return."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


@dataclass(frozen=True)
class ParsedDocument:
    text: str
    content_type: str
    page_count: int | None


def parse_upload(data: bytes, *, filename: str, max_pdf_pages: int) -> ParsedDocument:
    if not data:
        raise UploadRejected(422, "the file is empty")
    if data.startswith(b"%PDF-"):
        return _parse_pdf(data, max_pdf_pages=max_pdf_pages)
    lowered = filename.lower()
    if lowered.endswith((".txt", ".md", ".markdown")):
        return _parse_text(data, filename=lowered)
    raise UploadRejected(415, "only PDF and UTF-8 text (.txt, .md) files are accepted")


def _parse_pdf(data: bytes, *, max_pdf_pages: int) -> ParsedDocument:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise UploadRejected(422, "encrypted PDFs are not supported")
        page_count = len(reader.pages)
        if page_count == 0:
            raise UploadRejected(422, "the PDF has no pages")
        if page_count > max_pdf_pages:
            raise UploadRejected(
                422, f"the PDF has {page_count} pages; the limit is {max_pdf_pages}"
            )
        pages = [page.extract_text() or "" for page in reader.pages]
    except UploadRejected:
        raise
    except (PdfReadError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise UploadRejected(422, f"the PDF could not be read ({type(exc).__name__})") from None
    text = normalize_text("\n\n".join(pages))
    if len(text) < MIN_EXTRACTED_CHARS:
        raise UploadRejected(
            422, "the PDF has no extractable text (scanned PDFs are not supported)"
        )
    return ParsedDocument(text=text, content_type=PDF_CONTENT_TYPE, page_count=page_count)


def _parse_text(data: bytes, *, filename: str) -> ParsedDocument:
    if b"\x00" in data:
        raise UploadRejected(415, "binary content is not accepted in text files")
    try:
        raw = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise UploadRejected(415, "text files must be UTF-8 encoded") from None
    text = normalize_text(raw)
    if len(text) < MIN_EXTRACTED_CHARS:
        raise UploadRejected(422, "the text file is too short to be a document")
    content_type = (
        MARKDOWN_CONTENT_TYPE if filename.endswith((".md", ".markdown")) else TEXT_CONTENT_TYPE
    )
    return ParsedDocument(text=text, content_type=content_type, page_count=None)


def normalize_text(raw: str) -> str:
    """Canonical text used for hashing, chunking and storage.

    Line endings are unified, Unicode is NFC-normalised, control characters are removed, whitespace
    inside each line collapses to single spaces, and blank lines are capped at one.
    """
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = unicodedata.normalize("NFC", text)
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch) != "Cc")
    lines = [" ".join(line.split()) for line in text.split("\n")]
    text = "\n".join(lines)
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return text.strip()
