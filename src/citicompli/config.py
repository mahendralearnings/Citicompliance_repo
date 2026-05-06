"""
CitiCompli — central application configuration.
All settings loaded from environment variables (or .env file).
Pydantic Settings validates types and raises on missing required vars.
"""
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # ── App ───────────────────────────────────────────────────────────────────
    app_name: str = "CitiCompli AI"
    app_version: str = "0.1.0"
    environment: str = "local"           # local | staging | production
    log_level: str = "INFO"

    # ── PostgreSQL (pgvector) ─────────────────────────────────────────────────
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "citicompli"
    postgres_user: str = "citicompli"
    postgres_password: str = "citicompli_dev"

    @property
    def postgres_dsn(self) -> str:
        return (
            f"postgresql+psycopg2://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def postgres_async_dsn(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    # ── Elasticsearch (BM25) ─────────────────────────────────────────────────
    elasticsearch_url: str = "http://localhost:9200"
    es_policy_index: str = "citicompli_policies"
    es_regulation_index: str = "citicompli_regulations"

    # ── Neo4j (GraphRAG) ─────────────────────────────────────────────────────
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "citicompli_dev"

    # ── Redis (agent long-term memory) ───────────────────────────────────────
    redis_url: str = "redis://localhost:6379"
    redis_ttl_seconds: int = 86400 * 30    # 30-day memory retention

    # ── LLM — OpenAI (local dev) ─────────────────────────────────────────────
    openai_api_key: str = ""
    openai_model_reasoning: str = "gpt-4o"          # maps to Sonnet in prod
    openai_model_classification: str = "gpt-4o-mini" # maps to Haiku in prod
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536

    # ── LLM — AWS Bedrock (production) ───────────────────────────────────────
    aws_region: str = "us-east-1"
    bedrock_model_reasoning: str = "anthropic.claude-sonnet-4-6-20251001-v1:0"
    bedrock_model_classification: str = "anthropic.claude-haiku-4-5-20251001-v1:0"
    bedrock_embedding_model: str = "amazon.titan-embed-text-v2:0"

    # ── Cohere (re-ranking) ──────────────────────────────────────────────────
    cohere_api_key: str = ""
    cohere_rerank_model: str = "rerank-english-v3.0"
    cohere_rerank_top_n: int = 5
    cohere_rerank_candidate_n: int = 30

    # ── LangSmith (observability) ────────────────────────────────────────────
    langchain_api_key: str = ""
    langchain_project: str = "citicompli-ai"
    langchain_tracing_v2: bool = True

    # ── JWT Auth ─────────────────────────────────────────────────────────────
    jwt_secret_key: str = "dev-secret-replace-in-production-with-256bit-key"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 60

    # ── Retrieval ─────────────────────────────────────────────────────────────
    chunk_size_tokens: int = 512
    chunk_overlap_tokens: int = 50
    retrieval_top_k_bm25: int = 30
    retrieval_top_k_dense: int = 30
    rrf_k: int = 60                        # RRF parameter (default 60 is standard)

    # ── Graph traversal ───────────────────────────────────────────────────────
    graph_max_hops: int = 4
    graph_max_nodes_per_hop: int = 20

    # ── Agent behaviour ───────────────────────────────────────────────────────
    agent_confidence_threshold: float = 0.80   # below this → self-correction loop
    agent_max_retries: int = 2
    agent_memory_ttl_days: int = 90


@lru_cache
def get_settings() -> Settings:
    """Cached settings — loaded once per process."""
    return Settings()


# Module-level convenience import
settings = get_settings()
