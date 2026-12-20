"""Markdown-aware chunking.

Strategy:
1. Split on headings and keep the heading path ("Fees > Late fees") as chunk metadata.
   Support articles are organised by heading, so a section is usually one answer.
2. Pack paragraphs greedily up to `max_tokens`. Carry a tail of `overlap_tokens` into
   the next chunk, so a fact that spans a boundary is still retrievable.
3. Hard-split a single paragraph that alone exceeds the budget, on sentence or word
   boundaries.

Token counts are estimated (~4 characters per token). The budget is a soft target
for retrieval quality, not a model's context limit, so a tokenizer dependency isn't needed.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_SENTENCE_RE = re.compile(r"(?<=[.!?؟])\s+")
_FRONT_MATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def estimate_tokens(text: str) -> int:
    return max(1, math.ceil(len(text) / 4)) if text else 0


@dataclass(frozen=True, slots=True)
class Chunk:
    index: int
    heading: str | None
    content: str
    token_count: int


@dataclass(slots=True)
class ParsedDocument:
    title: str
    body: str
    metadata: dict[str, str] = field(default_factory=dict)


def parse_markdown(raw: str, *, fallback_title: str) -> ParsedDocument:
    """Read optional `key: value` front matter. Title precedence: front matter, the first
    H1, then the fallback (usually the filename)."""
    metadata: dict[str, str] = {}
    body = raw.replace("\r\n", "\n")
    if m := _FRONT_MATTER_RE.match(body):
        for line in m.group(1).splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                metadata[key.strip()] = value.strip().strip('"')
        body = body[m.end() :]
    title = metadata.get("title")
    if not title:
        for line in body.splitlines():
            if (hm := _HEADING_RE.match(line)) and len(hm.group(1)) == 1:
                title = hm.group(2)
                break
    return ParsedDocument(title=title or fallback_title, body=body.strip(), metadata=metadata)


def _split_sections(body: str) -> list[tuple[str | None, str]]:
    """Return (heading_path, text) for each heading section."""
    sections: list[tuple[str | None, str]] = []
    stack: list[tuple[int, str]] = []
    buf: list[str] = []
    in_code = False

    def flush() -> None:
        text = "\n".join(buf).strip()
        if text:
            path = " > ".join(h for _, h in stack) or None
            sections.append((path, text))
        buf.clear()

    for line in body.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        hm = None if in_code else _HEADING_RE.match(line)
        if hm:
            flush()
            level = len(hm.group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, hm.group(2)))
        else:
            buf.append(line)
    flush()
    return sections


def _hard_split(paragraph: str, max_tokens: int) -> list[str]:
    """Split an oversized paragraph on sentences, and on words as a last resort."""
    pieces: list[str] = []
    current = ""
    units = _SENTENCE_RE.split(paragraph)
    if len(units) == 1:
        units = paragraph.split(" ")
    for unit in units:
        candidate = f"{current} {unit}".strip()
        if current and estimate_tokens(candidate) > max_tokens:
            pieces.append(current)
            current = unit
        else:
            current = candidate
    if current:
        pieces.append(current)
    # A single "word" longer than the budget (a URL, say) is cut by characters.
    out: list[str] = []
    for p in pieces:
        while estimate_tokens(p) > max_tokens:
            out.append(p[: max_tokens * 4])
            p = p[max_tokens * 4 :]
        if p:
            out.append(p)
    return out


def _overlap_tail(paragraphs: list[str], overlap_tokens: int) -> list[str]:
    tail: list[str] = []
    used = 0
    for p in reversed(paragraphs):
        t = estimate_tokens(p)
        if used + t > overlap_tokens:
            break
        tail.insert(0, p)
        used += t
    return tail


def chunk_markdown(body: str, *, max_tokens: int = 350, overlap_tokens: int = 50) -> list[Chunk]:
    if max_tokens <= 0 or overlap_tokens < 0 or overlap_tokens >= max_tokens:
        raise ValueError("require 0 <= overlap_tokens < max_tokens")

    chunks: list[Chunk] = []

    def emit(heading: str | None, paragraphs: list[str]) -> None:
        content = "\n\n".join(paragraphs).strip()
        if content:
            chunks.append(Chunk(len(chunks), heading, content, estimate_tokens(content)))

    for heading, text in _split_sections(body):
        paragraphs: list[str] = []
        for para in re.split(r"\n\s*\n", text):
            para = para.strip()
            if not para:
                continue
            if estimate_tokens(para) > max_tokens:
                paragraphs.extend(_hard_split(para, max_tokens))
            else:
                paragraphs.append(para)

        current: list[str] = []
        for para in paragraphs:
            candidate = "\n\n".join([*current, para])
            if current and estimate_tokens(candidate) > max_tokens:
                emit(heading, current)
                current = _overlap_tail(current, overlap_tokens)
                # Drop the overlap if it would still overflow alongside this paragraph.
                if estimate_tokens("\n\n".join([*current, para])) > max_tokens:
                    current = []
            current.append(para)
        emit(heading, current)
    return chunks
