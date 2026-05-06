"""
CitiCompli — Regulatory Document Ingestion Pipeline

Handles the full ingestion flow:
1. Parse regulatory document (PDF / text)
2. Chunk into 512-token windows with 50-token overlap
3. Generate embeddings (OpenAI local / Bedrock Titan in prod)
4. Dual-write: pgvector (semantic) + Elasticsearch (BM25)
5. Extract entities for Neo4j graph population (Phase 2)

This mirrors the AWS Glue PySpark ingestion job in production.
Locally it runs as a Python script or FastAPI background task.
"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from typing import Generator

import structlog
from elasticsearch import Elasticsearch
from openai import OpenAI
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from citicompli.config import settings

log = structlog.get_logger(__name__)


# ─── Data classes ─────────────────────────────────────────────────────────────

@dataclass
class RegulatoryDocument:
    """Parsed regulatory document before chunking."""
    reg_id: str                   # e.g. "FED-2025-CAP-047"
    title: str
    source: str                   # RBI | FED | ECB | BIS | FINCEN
    jurisdiction: str
    effective_date: str | None    # ISO date string
    full_text: str


@dataclass
class DocumentChunk:
    """Single chunk ready for embedding and indexing."""
    chunk_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    reg_id: str = ""
    policy_id: str = ""
    policy_title: str = ""
    owner_team: str = ""
    chunk_index: int = 0
    chunk_text: str = ""
    token_count: int = 0
    embedding: list[float] = field(default_factory=list)

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.chunk_text.encode()).hexdigest()[:16]


# ─── Chunker ──────────────────────────────────────────────────────────────────

class TokenAwareChunker:
    """
    Splits document text into overlapping chunks.

    Uses a simple word-based approximation (1 token ≈ 0.75 words)
    for local dev. In production, use tiktoken for exact token counts.

    ADR-003 target: 512-token chunks, 50-token overlap.
    """

    def __init__(
        self,
        chunk_size: int = settings.chunk_size_tokens,
        overlap: int = settings.chunk_overlap_tokens,
    ) -> None:
        self.chunk_size = chunk_size
        self.overlap = overlap
        # Approximate: 1 token ≈ 0.75 words → 512 tokens ≈ 384 words
        self._words_per_chunk = int(chunk_size * 0.75)
        self._overlap_words = int(overlap * 0.75)

    def chunk(self, text: str) -> Generator[tuple[str, int], None, None]:
        """
        Yields (chunk_text, estimated_token_count) tuples.
        """
        words = text.split()
        start = 0
        chunk_idx = 0

        while start < len(words):
            end = min(start + self._words_per_chunk, len(words))
            chunk_words = words[start:end]
            chunk_text = " ".join(chunk_words)
            token_estimate = int(len(chunk_words) / 0.75)
            yield chunk_text, token_estimate
            chunk_idx += 1
            # Slide window forward with overlap
            start += self._words_per_chunk - self._overlap_words
            if end == len(words):
                break


# ─── Embedding client ─────────────────────────────────────────────────────────

class EmbeddingClient:
    """
    Wraps OpenAI embeddings locally.
    In production, swap to Bedrock Titan via langchain-aws.

    Model routing note (ADR model routing):
    - Local dev:  text-embedding-3-small (1536 dims, cheap)
    - Production: amazon.titan-embed-text-v2:0 (1024 dims — adjust VECTOR dim)
    """

    def __init__(self) -> None:
        self._client = OpenAI(api_key=settings.openai_api_key)
        self._model = settings.embedding_model

    def embed(self, text: str) -> list[float]:
        response = self._client.embeddings.create(input=text, model=self._model)
        return response.data[0].embedding

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Batch embed up to 100 texts in a single API call."""
        response = self._client.embeddings.create(input=texts, model=self._model)
        return [item.embedding for item in response.data]


# ─── Stores ───────────────────────────────────────────────────────────────────

class PgvectorStore:
    """
    Writes chunks + embeddings to PostgreSQL/pgvector.
    HNSW index (m=16, ef_construction=64) is created in init_postgres.sql.
    """

    def __init__(self) -> None:
        self._engine = create_engine(settings.postgres_dsn, pool_pre_ping=True)

    def upsert_regulation(self, doc: RegulatoryDocument) -> None:
        with Session(self._engine) as session:
            session.execute(
                text("""
                    INSERT INTO regulations (reg_id, title, source, jurisdiction, effective_date, full_text)
                    VALUES (:reg_id, :title, :source, :jurisdiction, :effective_date, :full_text)
                    ON CONFLICT (reg_id) DO UPDATE
                        SET title = EXCLUDED.title,
                            full_text = EXCLUDED.full_text,
                            updated_at = NOW()
                """),
                {
                    "reg_id": doc.reg_id,
                    "title": doc.title,
                    "source": doc.source,
                    "jurisdiction": doc.jurisdiction,
                    "effective_date": doc.effective_date,
                    "full_text": doc.full_text,
                },
            )
            session.commit()
        log.info("regulation_upserted", reg_id=doc.reg_id)

    def upsert_chunk(self, chunk: DocumentChunk) -> None:
        with Session(self._engine) as session:
            session.execute(
                text("""
                    INSERT INTO policy_chunks
                        (id, policy_id, policy_title, owner_team, chunk_index, chunk_text, embedding, token_count)
                    VALUES
                        (:id, :policy_id, :policy_title, :owner_team, :chunk_index, :chunk_text, :embedding, :token_count)
                    ON CONFLICT DO NOTHING
                """),
                {
                    "id": chunk.chunk_id,
                    "policy_id": chunk.policy_id,
                    "policy_title": chunk.policy_title,
                    "owner_team": chunk.owner_team,
                    "chunk_index": chunk.chunk_index,
                    "chunk_text": chunk.chunk_text,
                    "embedding": str(chunk.embedding),  # pgvector accepts '[0.1, 0.2, ...]'
                    "token_count": chunk.token_count,
                },
            )
            session.commit()


class ElasticsearchStore:
    """
    Writes chunks to Elasticsearch for BM25 retrieval.
    Index mapping optimised for regulatory text (English analyzer).
    """

    def __init__(self) -> None:
        self._es = Elasticsearch(settings.elasticsearch_url)
        self._index = settings.es_policy_index
        self._ensure_index()

    def _ensure_index(self) -> None:
        if not self._es.indices.exists(index=self._index):
            self._es.indices.create(
                index=self._index,
                body={
                    "settings": {
                        "analysis": {
                            "analyzer": {
                                "regulatory_analyzer": {
                                    "type": "custom",
                                    "tokenizer": "standard",
                                    "filter": ["lowercase", "stop", "snowball"],
                                }
                            }
                        }
                    },
                    "mappings": {
                        "properties": {
                            "chunk_id":     {"type": "keyword"},
                            "policy_id":    {"type": "keyword"},
                            "policy_title": {"type": "text", "analyzer": "regulatory_analyzer"},
                            "owner_team":   {"type": "keyword"},
                            "chunk_index":  {"type": "integer"},
                            "chunk_text": {
                                "type": "text",
                                "analyzer": "regulatory_analyzer",
                                # Also store term vectors for BM25 explanation
                                "term_vector": "with_positions_offsets",
                            },
                            "token_count": {"type": "integer"},
                        }
                    },
                },
            )
            log.info("es_index_created", index=self._index)

    def upsert_chunk(self, chunk: DocumentChunk) -> None:
        self._es.index(
            index=self._index,
            id=chunk.chunk_id,
            document={
                "chunk_id":     chunk.chunk_id,
                "policy_id":    chunk.policy_id,
                "policy_title": chunk.policy_title,
                "owner_team":   chunk.owner_team,
                "chunk_index":  chunk.chunk_index,
                "chunk_text":   chunk.chunk_text,
                "token_count":  chunk.token_count,
            },
        )


# ─── Ingestion Pipeline ───────────────────────────────────────────────────────

class IngestionPipeline:
    """
    Orchestrates the full ingestion flow for a regulatory document.

    Flow:
        RegulatoryDocument
            → TokenAwareChunker          (split into 512-token windows)
            → EmbeddingClient.embed_batch (vectorise in batches of 32)
            → PgvectorStore.upsert_chunk  (semantic search store)
            → ElasticsearchStore.upsert_chunk (BM25 keyword store)

    This is the local equivalent of the AWS Glue PySpark job
    that runs in production (batch_size=32 mirrors GPU kernel batching).

    Interview note: batch_size=32 is deliberate — same reasoning as
    SmartDesk Phase 5. Single-doc loop = N embedding API calls.
    Batch of 32 = 1 API call. 10x throughput difference at scale.
    """

    EMBED_BATCH_SIZE = 32

    def __init__(self) -> None:
        self._chunker  = TokenAwareChunker()
        self._embedder = EmbeddingClient()
        self._pg       = PgvectorStore()
        self._es       = ElasticsearchStore()

    def ingest(self, doc: RegulatoryDocument, policy_id: str, owner_team: str = "") -> int:
        """
        Ingest a regulatory document. Returns number of chunks created.
        """
        log.info("ingestion_started", reg_id=doc.reg_id, policy_id=policy_id)

        # 1. Persist the regulation record
        self._pg.upsert_regulation(doc)

        # 2. Chunk the document
        raw_chunks = list(self._chunker.chunk(doc.full_text))
        log.info("chunks_created", count=len(raw_chunks), reg_id=doc.reg_id)

        # 3. Build chunk objects
        chunks: list[DocumentChunk] = []
        for idx, (text, token_count) in enumerate(raw_chunks):
            chunks.append(
                DocumentChunk(
                    reg_id=doc.reg_id,
                    policy_id=policy_id,
                    policy_title=doc.title,
                    owner_team=owner_team,
                    chunk_index=idx,
                    chunk_text=text,
                    token_count=token_count,
                )
            )

        # 4. Embed in batches of 32 (production GPU kernel batch = same)
        for batch_start in range(0, len(chunks), self.EMBED_BATCH_SIZE):
            batch = chunks[batch_start : batch_start + self.EMBED_BATCH_SIZE]
            texts = [c.chunk_text for c in batch]
            embeddings = self._embedder.embed_batch(texts)
            for chunk, emb in zip(batch, embeddings, strict=True):
                chunk.embedding = emb

        # 5. Dual-write: pgvector + Elasticsearch
        for chunk in chunks:
            self._pg.upsert_chunk(chunk)
            self._es.upsert_chunk(chunk)

        log.info("ingestion_complete", reg_id=doc.reg_id, chunks_written=len(chunks))
        return len(chunks)
