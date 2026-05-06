"""
CitiCompli — Hybrid Search with RRF + Cohere Re-ranking

Implements ADR-003: BM25 (Elasticsearch) + dense (pgvector) retrieval,
fused with Reciprocal Rank Fusion, then re-ranked by Cohere.

Why RRF over weighted combination: parameter-free, robust across corpus
sizes, consistently outperforms weighted alpha tuning. See ADR-003.

Interview: "Pattern 1 is exact regulation IDs (§165, Article 47) —
BM25 nails these. Pattern 2 is conceptual ('liquidity coverage ratios
under stress') — dense search excels. Neither alone is enough.
RRF gives us both without tuning an alpha."
"""
from __future__ import annotations

from dataclasses import dataclass, field

import cohere
import structlog
from elasticsearch import Elasticsearch
from openai import OpenAI
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from citicompli.config import settings

log = structlog.get_logger(__name__)


# ─── Result types ─────────────────────────────────────────────────────────────

@dataclass
class RetrievedChunk:
    chunk_id: str
    policy_id: str
    policy_title: str
    owner_team: str
    chunk_text: str
    chunk_index: int
    # Retrieval scores
    bm25_rank: int | None = None
    dense_rank: int | None = None
    rrf_score: float = 0.0
    rerank_score: float | None = None
    # Source tracking
    sources: list[str] = field(default_factory=list)  # ["bm25", "dense"]


# ─── RRF implementation ───────────────────────────────────────────────────────

def rrf_score(rank: int, k: int = settings.rrf_k) -> float:
    """
    Reciprocal Rank Fusion score.
    k=60 is the standard default from the original RRF paper (Cormack 2009).
    Higher k → less weight on top-ranked results. 60 works well in practice.
    """
    return 1.0 / (k + rank)


def merge_with_rrf(
    bm25_results: list[RetrievedChunk],
    dense_results: list[RetrievedChunk],
) -> list[RetrievedChunk]:
    """
    Merge two ranked lists using RRF. Returns merged list sorted by RRF score.
    """
    scores: dict[str, float] = {}
    chunks: dict[str, RetrievedChunk] = {}

    for rank, chunk in enumerate(bm25_results, start=1):
        scores[chunk.chunk_id] = scores.get(chunk.chunk_id, 0.0) + rrf_score(rank)
        chunk.bm25_rank = rank
        chunk.sources.append("bm25")
        chunks[chunk.chunk_id] = chunk

    for rank, chunk in enumerate(dense_results, start=1):
        scores[chunk.chunk_id] = scores.get(chunk.chunk_id, 0.0) + rrf_score(rank)
        if chunk.chunk_id in chunks:
            chunks[chunk.chunk_id].dense_rank = rank
            chunks[chunk.chunk_id].sources.append("dense")
        else:
            chunk.dense_rank = rank
            chunk.sources.append("dense")
            chunks[chunk.chunk_id] = chunk

    # Attach RRF scores and sort
    for chunk_id, score in scores.items():
        chunks[chunk_id].rrf_score = score

    return sorted(chunks.values(), key=lambda c: c.rrf_score, reverse=True)


# ─── BM25 retriever ───────────────────────────────────────────────────────────

class BM25Retriever:
    """Queries Elasticsearch for exact + keyword retrieval."""

    def __init__(self) -> None:
        self._es = Elasticsearch(settings.elasticsearch_url)
        self._index = settings.es_policy_index

    def retrieve(self, query: str, top_k: int = settings.retrieval_top_k_bm25) -> list[RetrievedChunk]:
        response = self._es.search(
            index=self._index,
            body={
                "query": {
                    "multi_match": {
                        "query": query,
                        "fields": ["chunk_text^3", "policy_title^2", "owner_team"],
                        "type": "best_fields",
                    }
                },
                "size": top_k,
            },
        )
        results = []
        for hit in response["hits"]["hits"]:
            src = hit["_source"]
            results.append(
                RetrievedChunk(
                    chunk_id=src["chunk_id"],
                    policy_id=src["policy_id"],
                    policy_title=src["policy_title"],
                    owner_team=src.get("owner_team", ""),
                    chunk_text=src["chunk_text"],
                    chunk_index=src["chunk_index"],
                )
            )
        log.debug("bm25_retrieved", count=len(results), query=query[:60])
        return results


# ─── Dense retriever ─────────────────────────────────────────────────────────

class DenseRetriever:
    """Queries pgvector for semantic / embedding-based retrieval."""

    def __init__(self) -> None:
        self._engine = create_engine(settings.postgres_dsn, pool_pre_ping=True)
        self._openai = OpenAI(api_key=settings.openai_api_key)

    def _embed_query(self, query: str) -> list[float]:
        resp = self._openai.embeddings.create(input=query, model=settings.embedding_model)
        return resp.data[0].embedding

    def retrieve(self, query: str, top_k: int = settings.retrieval_top_k_dense) -> list[RetrievedChunk]:
        query_embedding = self._embed_query(query)
        embedding_str = "[" + ",".join(str(v) for v in query_embedding) + "]"

        with Session(self._engine) as session:
            rows = session.execute(
                text("""
                    SELECT
                        id::text            AS chunk_id,
                        policy_id,
                        policy_title,
                        owner_team,
                        chunk_text,
                        chunk_index,
                        1 - (embedding <=> :embedding::vector) AS cosine_similarity
                    FROM policy_chunks
                    ORDER BY embedding <=> :embedding::vector
                    LIMIT :top_k
                """),
                {"embedding": embedding_str, "top_k": top_k},
            ).fetchall()

        results = []
        for row in rows:
            results.append(
                RetrievedChunk(
                    chunk_id=row.chunk_id,
                    policy_id=row.policy_id,
                    policy_title=row.policy_title,
                    owner_team=row.owner_team or "",
                    chunk_text=row.chunk_text,
                    chunk_index=row.chunk_index,
                )
            )
        log.debug("dense_retrieved", count=len(results), query=query[:60])
        return results


# ─── Cohere re-ranker ─────────────────────────────────────────────────────────

class CohereReranker:
    """
    Re-ranks top-N hybrid candidates using Cohere Rerank.

    Why Cohere over local BGE (see ADR-005 when written):
    - No GPU required locally — API call
    - Compliance-specific relevance scoring > generic cross-encoder
    - Swappable: replace with BGE in restricted environments without changing interface
    """

    def __init__(self) -> None:
        self._client = cohere.Client(api_key=settings.cohere_api_key)
        self._model = settings.cohere_rerank_model

    def rerank(
        self,
        query: str,
        chunks: list[RetrievedChunk],
        top_n: int = settings.cohere_rerank_top_n,
    ) -> list[RetrievedChunk]:
        if not chunks:
            return []

        documents = [c.chunk_text for c in chunks]
        response = self._client.rerank(
            query=query,
            documents=documents,
            model=self._model,
            top_n=min(top_n, len(chunks)),
        )

        reranked: list[RetrievedChunk] = []
        for result in response.results:
            chunk = chunks[result.index]
            chunk.rerank_score = result.relevance_score
            reranked.append(chunk)

        log.debug("cohere_reranked", input_count=len(chunks), output_count=len(reranked))
        return reranked


# ─── HybridSearch — the full pipeline ────────────────────────────────────────

class HybridSearch:
    """
    Full retrieval pipeline: BM25 + dense → RRF fusion → Cohere re-rank.

    Usage:
        search = HybridSearch()
        results = search.search("capital adequacy requirements under stress scenarios")
        # Returns top-5 chunks, ranked by Cohere compliance relevance
    """

    def __init__(self) -> None:
        self._bm25     = BM25Retriever()
        self._dense    = DenseRetriever()
        self._reranker = CohereReranker()

    def search(
        self,
        query: str,
        final_top_k: int = settings.cohere_rerank_top_n,
    ) -> list[RetrievedChunk]:
        """
        Full hybrid search. Returns re-ranked top-k chunks.

        Latency budget (local dev):
          BM25:     ~20ms
          Dense:    ~100ms (embedding API call)
          RRF:      <1ms
          Rerank:   ~200ms (Cohere API call)
          Total:    ~320ms
        """
        log.info("hybrid_search_started", query=query[:80])

        # Step 1: Parallel retrieval (BM25 + dense)
        # In production: use asyncio.gather for true parallelism
        bm25_results   = self._bm25.retrieve(query)
        dense_results  = self._dense.retrieve(query)

        # Step 2: RRF fusion
        merged = merge_with_rrf(bm25_results, dense_results)
        candidates = merged[: settings.cohere_rerank_candidate_n]
        log.info("rrf_merged", candidates=len(candidates))

        # Step 3: Cohere re-ranking
        if settings.cohere_api_key:
            final = self._reranker.rerank(query, candidates, top_n=final_top_k)
        else:
            # Fallback: return top-k by RRF score (no Cohere key in local dev)
            log.warning("cohere_api_key_missing_falling_back_to_rrf")
            final = candidates[:final_top_k]

        log.info("hybrid_search_complete", results=len(final))
        return final
