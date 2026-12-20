import pytest

from edudesk.modules.knowledge.chunking import (
    chunk_markdown,
    estimate_tokens,
    parse_markdown,
)

DOC = """---
title: Refund Policy
language: en
---
# Refund Policy

Intro paragraph.

## Duplicate payments

Second payment is refunded in full.

## Timeline

### Cards

Five to seven working days.

```
# not a heading inside code
```
"""


def test_front_matter_and_title() -> None:
    parsed = parse_markdown(DOC, fallback_title="x")
    assert parsed.title == "Refund Policy"
    assert parsed.metadata["language"] == "en"
    assert not parsed.body.startswith("---")


def test_title_falls_back_to_h1_then_filename() -> None:
    assert parse_markdown("# Hello\n\nbody", fallback_title="f").title == "Hello"
    assert parse_markdown("just text", fallback_title="file name").title == "file name"


def test_heading_paths_are_tracked() -> None:
    body = parse_markdown(DOC, fallback_title="x").body
    headings = [c.heading for c in chunk_markdown(body)]
    assert headings == [
        "Refund Policy",
        "Refund Policy > Duplicate payments",
        "Refund Policy > Timeline > Cards",
    ]


def test_hash_inside_code_block_is_not_a_heading() -> None:
    body = parse_markdown(DOC, fallback_title="x").body
    last = chunk_markdown(body)[-1]
    assert "# not a heading inside code" in last.content


def test_long_section_respects_budget_and_overlaps() -> None:
    paras = [f"Paragraph {i} " + "word " * 60 for i in range(12)]
    chunks = chunk_markdown("# H\n\n" + "\n\n".join(paras), max_tokens=200, overlap_tokens=90)
    assert len(chunks) > 1
    assert all(c.token_count <= 200 for c in chunks)
    # The last paragraph of chunk n is repeated at the start of chunk n+1.
    assert chunks[0].content.split("\n\n")[-1] == chunks[1].content.split("\n\n")[0]
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_single_huge_paragraph_is_hard_split() -> None:
    text = " ".join(f"Sentence number {i} is here." for i in range(400))
    chunks = chunk_markdown(text, max_tokens=100, overlap_tokens=0)
    assert len(chunks) > 5
    assert all(c.token_count <= 100 for c in chunks)
    assert "Sentence number 399" in chunks[-1].content


def test_unbroken_token_longer_than_budget() -> None:
    chunks = chunk_markdown("x" * 5000, max_tokens=100, overlap_tokens=0)
    assert all(c.token_count <= 100 for c in chunks)
    assert sum(len(c.content) for c in chunks) == 5000


def test_empty_and_invalid_input() -> None:
    assert chunk_markdown("") == []
    assert estimate_tokens("") == 0
    with pytest.raises(ValueError):
        chunk_markdown("x", max_tokens=50, overlap_tokens=50)
