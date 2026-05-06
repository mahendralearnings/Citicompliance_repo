# ADR-002 — Data Model: Knowledge Graph Entity Design

**Status:** Accepted  
**Date:** 2026-05-01  
**Author:** Mahendra Nali  

---

## Context

The core retrieval challenge is relational: a single regulatory change can
propagate impacts across multiple policy domains through ownership chains.
A flat document store answers "which policies mention capital adequacy?"
It cannot answer "which controls are under-resourced because of this rule,
and which risk categories remain unmitigated?"

Two data model options were evaluated:

**Option A — Flat vector store only**  
Documents chunked and embedded. Retrieval by cosine similarity.  
Pro: simple, fast to build.  
Con: cannot express typed relationships. Cannot traverse multi-hop chains.
Cannot answer "what does this policy enforce, and what does that control mitigate?"

**Option B — Knowledge graph (Neo4j) + vector store (pgvector)**  
Entities as graph nodes. Relationships as typed edges.
Embeddings stored on nodes for hybrid traversal.  
Pro: expresses the full regulatory impact chain. Supports multi-hop queries.  
Con: more complex to build and maintain.

---

## Decision

Use **Option B**: Neo4j knowledge graph as the primary knowledge store,
pgvector for embedding-based retrieval, with graph-augmented retrieval
(GraphRAG) as the default retrieval strategy.

---

## Entity Model

```
(:Regulation {id, title, source, effective_date, jurisdiction, text, embedding})
    -[:IMPACTS]->
(:Policy {id, title, owner_team, version, status, text, embedding})
    -[:ENFORCES]->
(:Control {id, name, type, frequency, text, embedding})
    -[:MITIGATES]->
(:Risk {id, name, category, severity, text, embedding})
    -[:OWNED_BY]->
(:Team {id, name, department, compliance_lead})

(:Regulation)-[:SUPERSEDES]->(:Regulation)
(:Policy)-[:DEPENDS_ON]->(:Policy)
(:Control)-[:IMPLEMENTS]->(:Policy)
```

---

## Retrieval Strategy

**Impact query (given a regulation, find all affected nodes):**
```cypher
MATCH (r:Regulation {id: $reg_id})
      -[:IMPACTS]->(p:Policy)
      -[:ENFORCES]->(c:Control)
      -[:MITIGATES]->(risk:Risk)
      -[:OWNED_BY]->(t:Team)
RETURN r, p, c, risk, t
```

**Semantic augmentation:** after graph traversal, embed the regulation
change text and retrieve the top-k semantically similar policy chunks
from pgvector to surface non-obvious relationships the graph doesn't
yet encode. Merge results with RRF.

---

## Consequences

- Neo4j required in local docker-compose and as AWS Neptune in production
- All ingestion pipelines must extract and create graph edges, not just store documents
- Initial graph population requires a schema migration script per regulatory source
- Graph traversal depth is capped at 4 hops to prevent runaway queries
