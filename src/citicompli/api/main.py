"""
CitiCompli — FastAPI Application Entry Point

Versioned API routing:
    /api/v1  — Basic RAG (no agents)
    /api/v2  — Single LangGraph agent
    /api/v3  — Full CrewAI multi-agent crew  ← Week 4 target

Auth:
    POST /auth/token  — returns JWT

Health:
    GET /health       — liveness check
    GET /health/ready — readiness (checks all dependencies)
"""
from __future__ import annotations

import time
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from citicompli.api.v1.router import router as v1_router
from citicompli.api.auth import router as auth_router
from citicompli.config import settings

log = structlog.get_logger(__name__)


# ─── Lifespan ─────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("citicompli_starting", version=settings.app_version, env=settings.environment)
    yield
    log.info("citicompli_shutdown")


# ─── App factory ──────────────────────────────────────────────────────────────

app = FastAPI(
    title="CitiCompli AI",
    description="Autonomous Regulatory Intelligence & Compliance Orchestration Platform",
    version=settings.app_version,
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if settings.environment == "local" else ["https://citicompli.internal"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ─── Request timing middleware ─────────────────────────────────────────────────

@app.middleware("http")
async def add_timing(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - start) * 1000
    response.headers["X-Response-Time-Ms"] = f"{elapsed_ms:.1f}"
    log.info("request", method=request.method, path=request.url.path, status=response.status_code, ms=f"{elapsed_ms:.1f}")
    return response


# ─── Routers ──────────────────────────────────────────────────────────────────

app.include_router(auth_router, prefix="/auth", tags=["auth"])
app.include_router(v1_router,   prefix="/api/v1", tags=["v1 — RAG"])
# Week 3: app.include_router(v2_router, prefix="/api/v2", tags=["v2 — Agent"])
# Week 4: app.include_router(v3_router, prefix="/api/v3", tags=["v3 — Crew"])


# ─── Health endpoints ─────────────────────────────────────────────────────────

@app.get("/health", tags=["health"])
async def health() -> dict:
    return {"status": "ok", "version": settings.app_version}


@app.get("/health/ready", tags=["health"])
async def readiness() -> JSONResponse:
    """Check connectivity to all required services."""
    checks: dict[str, str] = {}

    # PostgreSQL
    try:
        from sqlalchemy import create_engine, text
        engine = create_engine(settings.postgres_dsn, pool_pre_ping=True)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception as e:
        checks["postgres"] = f"error: {e}"

    # Elasticsearch
  
    try:
        import requests
        resp = requests.get("http://localhost:9200", timeout=3)
        if resp.status_code == 200:
            checks["elasticsearch"] = "ok"
        else:
            checks["elasticsearch"] = f"error: status {resp.status_code}"
    except Exception as e:
        checks["elasticsearch"] = f"error: {e}"

    # Neo4j
    try:
        from neo4j import GraphDatabase
        driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
        )
        driver.verify_connectivity()
        driver.close()
        checks["neo4j"] = "ok"
    except Exception as e:
        checks["neo4j"] = f"error: {e}"

    # Redis
    try:
        import redis
        r = redis.from_url(settings.redis_url)
        r.ping()
        checks["redis"] = "ok"
    except Exception as e:
        checks["redis"] = f"error: {e}"

    all_ok = all(v == "ok" for v in checks.values())
    status_code = 200 if all_ok else 503
    return JSONResponse(
        status_code=status_code,
        content={"status": "ready" if all_ok else "degraded", "checks": checks},
    )
