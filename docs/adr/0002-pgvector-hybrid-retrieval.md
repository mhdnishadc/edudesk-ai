# ADR 0002: Hybrid retrieval in Postgres (pgvector + full-text, fused with RRF)

**Status:** accepted · **Date:** 2026-12-20

## Context
Tickets mix paraphrase ("can't get in to the app") with exact identifiers (`ERR-IMP-04`,
`PG-88412`, "Timetable Builder"). Pure vector search misses identifiers; pure keyword search
misses paraphrase. A separate vector DB (Pinecone, which I have used before) would add a second
datastore to secure, back up and keep consistent with tenant data.

## Decision
- `kb_chunks.embedding vector(1536)` with an **HNSW** index (cosine). It needs no training step
  (unlike IVFFlat) and recall holds as documents are added incrementally.
- `kb_chunks.search_vector` is a **generated** `tsvector` (heading weight A, body weight B) with a GIN
  index.
- Each retriever returns its top 20 candidates. They are fused with **Reciprocal Rank Fusion**
  (k = 60), which needs no score normalisation between cosine distance and `ts_rank_cd`.
- The keyword query is an **OR** of sanitised terms (`to_tsquery('a | b | c')`), since
  `websearch_to_tsquery` ANDs every word and long tickets match nothing.
- Chunks are embedded with their document title and heading path (contextual embeddings).
- A `Reranker` protocol sits after fusion (pass-through now; LLM/cross-encoder in Week 2).

## Consequences
- \+ One transaction for re-ingesting a document; tenant filtering is a `WHERE` clause.
- \+ Measurable: the eval compares `hybrid`, `vector` and `fts` modes on the golden set.
- − HNSW with a `tenant_id` filter post-filters candidates. With many tenants, use pgvector ≥ 0.8
  iterative scans, or partition / partial indexes per large tenant.
- − The `english` FTS config does not stem Hindi, Malayalam or Tamil. Multilingual recall relies on the embeddings;
  a per-language `regconfig` column is a possible follow-up.
