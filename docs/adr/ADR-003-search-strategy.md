# ADR-003 — Search Strategy: Hybrid BM25 + pgvector + RRF

**Status:** Accepted  
**Date:** 2026-05-01  
**Author:** Mahendra Nali  

---

## Context

Regulatory document retrieval has two distinct query patterns:

**Pattern 1 — Exact reference lookup:**
"Find all policies referencing CCAR §165(d)(2) or Basel III Article 47."
These are precise identifiers. Semantic search misses them if the exact
string doesn't appear near a semantically similar passage.

**Pattern 2 — Conceptual search:**
"Find policies related to liquidity coverage ratios under stress scenarios."
No exact identifier. Semantic search excels; keyword search misses paraphrases.

No single retrieval method handles both patterns well.

---

## Options Evaluated

| Option | Pattern 1 | Pattern 2 | Complexity |
|---|---|---|---|
| BM25 only (Elasticsearch) | Excellent | Poor | Low |
| Dense vector only (pgvector) | Poor | Excellent | Medium |
| Hybrid BM25 + dense | Excellent | Excellent | Medium |
| Hybrid + re-ranking | Best | Best | Medium-high |

---

## Decision

**Hybrid retrieval with Reciprocal Rank Fusion (RRF), followed by Cohere re-ranking.**

### Step 1 — BM25 retrieval (Elasticsearch)
- Query: full regulation change text + extracted key terms
- Returns: top-30 by BM25 score
- Strength: exact regulation IDs, article references, section numbers

### Step 2 — Dense retrieval (pgvector HNSW)
- Query: embedding of regulation change text (Bedrock Titan / OpenAI)
- Returns: top-30 by cosine similarity
- Strength: semantic concepts, paraphrased requirements

### Step 3 — RRF score fusion
```python
def rrf_score(rank: int, k: int = 60) -> float:
    return 1.0 / (k + rank)

# Merge and re-rank by combined RRF score
for doc in bm25_results:
    scores[doc.id] += rrf_score(doc.bm25_rank)
for doc in dense_results:
    scores[doc.id] += rrf_score(doc.dense_rank)
```

### Step 4 — Cohere Rerank (final top-5)
- Input: top-30 merged candidates + original regulation change query
- Output: top-5 re-ranked by compliance-specific relevance
- Why Cohere over BGE local: see ADR-005

---

## Why RRF over weighted score combination

Weighted combination (alpha * BM25 + (1-alpha) * dense) requires tuning alpha,
which is domain-specific and drifts as the corpus grows. RRF is parameter-free,
robust across corpus sizes, and consistently outperforms weighted combination
in information retrieval benchmarks without the tuning overhead.

---

## RAGAS Evaluation Targets

| Metric | Baseline (dense only) | Target (hybrid + rerank) |
|---|---|---|
| Context Precision | — | > 0.80 |
| Context Recall | — | > 0.78 |
| Faithfulness | — | > 0.85 |
| Answer Relevance | — | > 0.82 |

CI/CD gate: PR blocked if any metric drops more than 0.05 below target.

---

## Consequences

- Elasticsearch required in local docker-compose (opensearch or ES 8)
- BM25 index must be kept in sync with pgvector inserts (dual-write on ingestion)
- Cohere API key required (or swap to local BGE via ADR-005 guidance)
- Re-ranking adds ~200ms latency — acceptable for compliance analysis, not real-time
