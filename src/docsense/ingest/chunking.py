"""Section-aware chunking.

Documents are first split at headings (Markdown `#`, numbered headings, short all-caps lines,
"Section N" lines). Each section is then split into paragraphs, and paragraphs are packed into
chunks of at most `max_chars` characters. A paragraph longer than the limit is cut at word
boundaries. Chunks never cross a section boundary, so every chunk has one section title, and
character offsets always point into the normalised document text.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

MAX_CHUNK_CHARS = 900

_HEADING_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^#{1,6}\s+(?P<title>\S.{0,120})$"),
    # "3. Cleaning schedule", "2.1 Receiving goods" (but not menu lines that end in a price)
    re.compile(r"^(?P<title>\d+(?:\.\d+)*[.)]?\s+[A-Z][^.!?\d]{2,80})$"),
    re.compile(r"^(?P<title>[A-Z][A-Z0-9 &/,'\-]{3,60})$"),
    re.compile(r"^(?P<title>(?:Section|SECTION|Article|ARTICLE)\s+\w+.{0,60})$"),
)


@dataclass(frozen=True)
class ChunkDraft:
    ordinal: int
    section_title: str | None
    text: str
    char_start: int
    char_end: int

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


def heading_title(line: str) -> str | None:
    stripped = line.strip()
    if not stripped:
        return None
    for pattern in _HEADING_PATTERNS:
        match = pattern.match(stripped)
        if match:
            return match.group("title").strip().rstrip(":")
    return None


def chunk_document(text: str, *, max_chars: int = MAX_CHUNK_CHARS) -> list[ChunkDraft]:
    if max_chars < 100:
        raise ValueError("max_chars must be at least 100")
    sections = _split_sections(text)
    drafts: list[ChunkDraft] = []
    for title, lines in sections:
        for start, end in _pack(text, _paragraph_spans(lines), max_chars):
            trimmed_start, trimmed_end = _trim(text, start, end)
            if trimmed_end <= trimmed_start:
                continue
            drafts.append(
                ChunkDraft(
                    ordinal=len(drafts),
                    section_title=title,
                    text=text[trimmed_start:trimmed_end],
                    char_start=trimmed_start,
                    char_end=trimmed_end,
                )
            )
    return drafts


def embedding_text(chunk: ChunkDraft | str, section_title: str | None = None) -> str:
    """Text sent to the embedding model: the section title is prepended for context."""
    if isinstance(chunk, ChunkDraft):
        body, title = chunk.text, chunk.section_title
    else:
        body, title = chunk, section_title
    return f"{title}\n{body}" if title else body


# -- internals ------------------------------------------------------------------------------------

_Line = tuple[int, int, str]  # (absolute start, absolute end, content)


def _split_sections(text: str) -> list[tuple[str | None, list[_Line]]]:
    sections: list[tuple[str | None, list[_Line]]] = [(None, [])]
    offset = 0
    for raw in text.split("\n"):
        line: _Line = (offset, offset + len(raw), raw)
        title = heading_title(raw)
        if title is not None:
            sections.append((title, []))
        else:
            sections[-1][1].append(line)
        offset += len(raw) + 1
    return sections


def _paragraph_spans(lines: list[_Line]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    current: tuple[int, int] | None = None
    for start, end, content in lines:
        if not content.strip():
            if current is not None:
                spans.append(current)
                current = None
            continue
        current = (start, end) if current is None else (current[0], end)
    if current is not None:
        spans.append(current)
    return spans


def _pack(text: str, paragraphs: list[tuple[int, int]], max_chars: int) -> list[tuple[int, int]]:
    packed: list[tuple[int, int]] = []
    current: tuple[int, int] | None = None
    for para_start, para_end in paragraphs:
        for piece_start, piece_end in _windows(text, para_start, para_end, max_chars):
            if current is None:
                current = (piece_start, piece_end)
            elif piece_end - current[0] <= max_chars:
                current = (current[0], piece_end)
            else:
                packed.append(current)
                current = (piece_start, piece_end)
    if current is not None:
        packed.append(current)
    return packed


def _windows(text: str, start: int, end: int, max_chars: int) -> list[tuple[int, int]]:
    if end - start <= max_chars:
        return [(start, end)]
    pieces: list[tuple[int, int]] = []
    position = start
    while end - position > max_chars:
        cut = text.rfind(" ", position + max_chars // 2, position + max_chars)
        if cut <= position:
            cut = position + max_chars
        pieces.append((position, cut))
        position = cut + 1
    pieces.append((position, end))
    return pieces


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end
