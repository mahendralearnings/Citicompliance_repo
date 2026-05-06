"""
CitiCompli — /api/v1 Router: Basic RAG (no agents)

Week 1 deliverable. Demonstrates:
    - Hybrid search (BM25 + pgvector + RRF + Cohere rerank)
    - JWT RBAC (viewer+ can query)
    - Structured JSON response with source citations
    - Hallucination guard: NOT FOUND IN DOCUMENT rule

This is /api/v1 — the baseline. v2 adds a single LangGraph agent,
v3 adds the full CrewAI crew. Clients can call any version.
ADR-versioned-microservices: existing clients never break.
"""
from __future__ import annotations

from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException
from openai import OpenAI

from citicompli.auth.rbac import TokenPayload, Role, require_role
from citicompli.retrieval.hybrid_search import HybridSearch, RetrievedChunk
from citicompli.config import settings

router = APIRouter()

_search = HybridSearch()
_llm    = OpenAI(api_key=settings.openai_api_key)


# ─── Request / Response models ────────────────────────────────────────────────

class QueryRequest(BaseModel):
    question: str
    regulation_id: str | None = None   # optionally scope to one regulation


class SourceCitation(BaseModel):
    policy_id: str
    policy_title: str
    owner_team: str
    chunk_index: int
    relevance_score: float


class QueryResponse(BaseModel):
    answer: str
    sources: list[SourceCitation]
    confidence: str           # HIGH | MEDIUM | LOW | NOT_FOUND
    model_used: str
    retrieval_chunks_used: int


# ─── System prompt ────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are CitiCompli AI, a regulatory compliance intelligence assistant
for Citibank's compliance team.

CRITICAL RULES:
1. Answer ONLY from the provided policy document excerpts.
2. If the answer is not explicitly stated in the excerpts, respond with exactly:
   NOT FOUND IN DOCUMENT
   Do NOT infer, guess, or use general knowledge.
3. Always cite the specific policy title and section you are drawing from.
4. Use precise regulatory language. Do not paraphrase legal obligations.
5. If asked for advice that constitutes legal opinion, decline and say:
   This is an analysis aid. Consult legal counsel for legal opinion.

You are helping compliance analysts, not replacing them."""


# ─── V1 endpoint ──────────────────────────────────────────────────────────────

@router.post("/query", response_model=QueryResponse)
async def query_v1(
    request: QueryRequest,
    user: TokenPayload = Depends(require_role(Role.VIEWER)),
) -> QueryResponse:
    """
    Basic RAG query. No agents. Hybrid search → LLM answer with citations.
    Accessible to all roles (viewer+).
    """
    # 1. Retrieve
    chunks: list[RetrievedChunk] = _search.search(request.question)
    if not chunks:
        return QueryResponse(
            answer="NOT FOUND IN DOCUMENT",
            sources=[],
            confidence="NOT_FOUND",
            model_used=settings.openai_model_classification,
            retrieval_chunks_used=0,
        )

    # 2. Build context from top chunks
    context_parts = []
    for i, chunk in enumerate(chunks, start=1):
        context_parts.append(
            f"[Source {i}] Policy: {chunk.policy_title} | Team: {chunk.owner_team}\n"
            f"{chunk.chunk_text}"
        )
    context = "\n\n---\n\n".join(context_parts)

    # 3. LLM call with hallucination guard
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"POLICY DOCUMENT EXCERPTS:\n{context}\n\n"
                f"QUESTION: {request.question}"
            ),
        },
    ]

    response = _llm.chat.completions.create(
        model=settings.openai_model_classification,  # Haiku equivalent — fast, cheap
        messages=messages,
        temperature=0.0,   # Deterministic for compliance use case
        max_tokens=1024,
    )
    answer = response.choices[0].message.content or "NOT FOUND IN DOCUMENT"

    # 4. Determine confidence from rerank scores
    top_score = chunks[0].rerank_score or chunks[0].rrf_score
    if answer == "NOT FOUND IN DOCUMENT":
        confidence = "NOT_FOUND"
    elif top_score > 0.8:
        confidence = "HIGH"
    elif top_score > 0.5:
        confidence = "MEDIUM"
    else:
        confidence = "LOW"

    # 5. Build source citations
    sources = [
        SourceCitation(
            policy_id=c.policy_id,
            policy_title=c.policy_title,
            owner_team=c.owner_team,
            chunk_index=c.chunk_index,
            relevance_score=round(c.rerank_score or c.rrf_score, 4),
        )
        for c in chunks
    ]

    return QueryResponse(
        answer=answer,
        sources=sources,
        confidence=confidence,
        model_used=settings.openai_model_classification,
        retrieval_chunks_used=len(chunks),
    )


@router.post("/ingest", response_model=dict)
async def ingest_document(
    reg_id: str,
    title: str,
    source: str,
    jurisdiction: str,
    text: str,
    policy_id: str,
    user: TokenPayload = Depends(require_role(Role.ANALYST)),
) -> dict:
    """
    Ingest a regulatory document into the knowledge base.
    Requires analyst role or higher.
    """
    from citicompli.ingestion.pipeline import IngestionPipeline, RegulatoryDocument
    pipeline = IngestionPipeline()
    doc = RegulatoryDocument(
        reg_id=reg_id, title=title, source=source,
        jurisdiction=jurisdiction, effective_date=None, full_text=text,
    )
    chunks_written = pipeline.ingest(doc, policy_id=policy_id)
    return {"status": "ok", "reg_id": reg_id, "chunks_written": chunks_written}
