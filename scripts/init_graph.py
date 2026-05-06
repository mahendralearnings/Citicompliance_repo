"""
CitiCompli — Neo4j Graph Schema Initialisation

Run this once against a fresh Neo4j instance to create:
  - Node label indexes (fast lookup by id)
  - Uniqueness constraints (idempotent upserts)
  - Full-text search indexes (for keyword traversal within graph)

Entity model (ADR-002):
  (:Regulation)  -[:IMPACTS]->    (:Policy)
  (:Policy)      -[:ENFORCES]->   (:Control)
  (:Control)     -[:MITIGATES]->  (:Risk)
  (:Risk)        -[:OWNED_BY]->   (:Team)
  (:Regulation)  -[:SUPERSEDES]-> (:Regulation)
  (:Policy)      -[:DEPENDS_ON]-> (:Policy)

Run:
    uv run python scripts/init_graph.py
"""
from neo4j import GraphDatabase
from citicompli.config import settings


SCHEMA_QUERIES = [
    # ── Uniqueness constraints (also creates B-tree index) ───────────────────
    "CREATE CONSTRAINT reg_id_unique IF NOT EXISTS FOR (r:Regulation) REQUIRE r.id IS UNIQUE",
    "CREATE CONSTRAINT policy_id_unique IF NOT EXISTS FOR (p:Policy) REQUIRE p.id IS UNIQUE",
    "CREATE CONSTRAINT control_id_unique IF NOT EXISTS FOR (c:Control) REQUIRE c.id IS UNIQUE",
    "CREATE CONSTRAINT risk_id_unique IF NOT EXISTS FOR (r:Risk) REQUIRE r.id IS UNIQUE",
    "CREATE CONSTRAINT team_id_unique IF NOT EXISTS FOR (t:Team) REQUIRE t.id IS UNIQUE",

    # ── Full-text indexes (semantic keyword search within graph) ─────────────
    """
    CREATE FULLTEXT INDEX regulation_text IF NOT EXISTS
    FOR (r:Regulation)
    ON EACH [r.title, r.summary, r.jurisdiction]
    """,
    """
    CREATE FULLTEXT INDEX policy_text IF NOT EXISTS
    FOR (p:Policy)
    ON EACH [p.title, p.description, p.owner_team]
    """,

    # ── Range index on effective_date for time-filtered queries ─────────────
    "CREATE INDEX reg_effective_date IF NOT EXISTS FOR (r:Regulation) ON (r.effective_date)",
    "CREATE INDEX policy_status IF NOT EXISTS FOR (p:Policy) ON (p.status)",
    "CREATE INDEX risk_severity IF NOT EXISTS FOR (r:Risk) ON (r.severity)",
]


def init_schema() -> None:
    driver = GraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_user, settings.neo4j_password),
    )
    with driver.session() as session:
        for query in SCHEMA_QUERIES:
            session.run(query.strip())
            print(f"  OK: {query.strip()[:70]}...")
    driver.close()
    print("\nNeo4j schema initialised.")


if __name__ == "__main__":
    init_schema()
